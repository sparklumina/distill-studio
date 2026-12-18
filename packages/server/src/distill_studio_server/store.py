"""SQLite lineage reads (read-only) and Studio UI state (own tables).

The lineage database ``work_root/state.sqlite`` belongs to the pipeline engine.
This server opens it exclusively through a read-only URI and never creates or
writes lineage tables. Studio UI state (wizard draft, server metadata) lives in
the same file but in its own tables, created lazily on the first write through
a separate writable connection.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .settings import ProjectContext
from .util import (
    UnsafePath,
    as_float,
    as_int,
    parse_json,
    parse_log_line,
    read_lines_tail,
    safe_join,
)

logger = logging.getLogger("distill_studio_server")

LINEAGE_TABLES = (
    "projects",
    "data_versions",
    "runs",
    "stages",
    "artifacts",
    "seals",
    "evals",
    "reports",
)

UI_TABLE_SQL = (
    (
        "wizard_state",
        """
        CREATE TABLE IF NOT EXISTS wizard_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            data TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
    ),
    (
        "server_meta",
        """
        CREATE TABLE IF NOT EXISTS server_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
    ),
)


def _row_get(row: sqlite3.Row | dict[str, Any], key: str, default: Any = None) -> Any:
    try:
        value = row[key]
    except (KeyError, IndexError):
        return default
    return default if value is None else value


def _canonical(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError):  # pragma: no cover - defensive
        return str(value)


GUARD_STATUSES = ("pass", "warn", "fail", "skip")


def _normalise_guards(
    raw: Any,
) -> tuple[list[dict[str, Any]], dict[str, int] | None]:
    """Return ``(items, summary)`` from either stored guards shape.

    The pipeline writes ``{"items": [...], "summary": {...}}`` to
    ``data_versions.guards_json`` while the read contract exposes a bare list.
    A stored summary is only honoured when it carries all four statuses.
    """
    items: list[dict[str, Any]] = []
    summary: dict[str, int] | None = None
    if isinstance(raw, dict):
        raw_items = raw.get("items")
        if isinstance(raw_items, list):
            items = [item for item in raw_items if isinstance(item, dict)]
        raw_summary = raw.get("summary")
        if isinstance(raw_summary, dict) and all(key in raw_summary for key in GUARD_STATUSES):
            summary = {key: as_int(raw_summary.get(key)) for key in GUARD_STATUSES}
    elif isinstance(raw, list):
        items = [item for item in raw if isinstance(item, dict)]
    return items, summary


def _guard_summary(items: Iterable[dict[str, Any]]) -> dict[str, int]:
    summary = {key: 0 for key in GUARD_STATUSES}
    for guard in items:
        status = guard.get("status") if isinstance(guard, dict) else None
        if status in summary:
            summary[status] += 1
    return summary


class LineageStore:
    """Read-only views over the engine-owned lineage database."""

    def __init__(self, ctx: ProjectContext) -> None:
        self.ctx = ctx

    # ------------------------------------------------------------- connection

    @property
    def db_path(self) -> Path:
        return self.ctx.work_root / "state.sqlite"

    def _connect(self) -> sqlite3.Connection | None:
        path = self.db_path
        if not path.is_file():
            return None
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0)
            conn.row_factory = sqlite3.Row
            return conn
        except sqlite3.Error as exc:  # pragma: no cover - defensive
            logger.warning("Cannot open the lineage store read-only: %s", exc)
            return None

    def _query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        conn = self._connect()
        if conn is None:
            return []
        try:
            return list(conn.execute(sql, tuple(params)))
        except sqlite3.Error:
            return []
        finally:
            conn.close()

    def _table_exists(self, conn: sqlite3.Connection, name: str) -> bool:
        try:
            row = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
            ).fetchone()
        except sqlite3.Error:
            return False
        return row is not None

    # ----------------------------------------------------------- data versions

    def _version_row(self, version_id: str) -> sqlite3.Row | None:
        rows = self._query("SELECT * FROM data_versions WHERE id = ?", (version_id,))
        return rows[0] if rows else None

    def version_payload(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        source = parse_json(_row_get(row, "source_json"), {}) or {}
        if isinstance(source, dict):
            source_payload = dict(source)
            source_payload.setdefault("type", _row_get(row, "source_type", "upload"))
        else:
            source_payload = {"type": _row_get(row, "source_type", "upload")}
        counts = parse_json(_row_get(row, "counts_json"), {}) or {}
        guards, _summary = _normalise_guards(parse_json(_row_get(row, "guards_json"), []))
        return {
            "id": _row_get(row, "id", ""),
            "name": _row_get(row, "name", ""),
            "sha": _row_get(row, "sha256", ""),
            "created_at": _row_get(row, "created_at", ""),
            "source": source_payload,
            "counts": counts if isinstance(counts, dict) else {},
            "parent_id": _row_get(row, "parent_id"),
            "guards": guards,
            "frozen": bool(_row_get(row, "frozen", 1)),
            "format": "jsonl",
            "path": _row_get(row, "path", ""),
        }

    def version_lite(self, payload: dict[str, Any]) -> dict[str, Any]:
        counts = payload.get("counts") or {}
        return {
            "id": payload["id"],
            "name": payload["name"],
            "sha": payload["sha"],
            "created_at": payload["created_at"],
            "source": payload["source"],
            "counts": counts,
            "train_count": as_int(counts.get("train")),
            "heldout_count": as_int(counts.get("heldout")),
        }

    def list_versions(self) -> list[dict[str, Any]]:
        rows = self._query("SELECT * FROM data_versions ORDER BY created_at DESC, id DESC")
        return [self.version_payload(row) for row in rows]

    def get_version(self, version_id: str) -> dict[str, Any] | None:
        row = self._version_row(version_id)
        return self.version_payload(row) if row is not None else None

    def guards(self, version_id: str) -> tuple[list[dict[str, Any]], dict[str, int]]:
        row = self._version_row(version_id)
        if row is None:
            return [], {key: 0 for key in GUARD_STATUSES}
        items, stored_summary = _normalise_guards(
            parse_json(_row_get(row, "guards_json"), [])
        )
        return items, stored_summary if stored_summary is not None else _guard_summary(items)

    def _version_file(self, version_id: str, split: str) -> Path | None:
        try:
            base = safe_join(self.ctx.work_root, "data", "versions", version_id)
        except UnsafePath:
            return None
        candidate = base / f"{split}.jsonl"
        if candidate.is_file():
            return candidate
        row = self._version_row(version_id)
        stored = _row_get(row, "path") if row is not None else None
        if isinstance(stored, str) and stored:
            try:
                stored_path = Path(stored)
                if not stored_path.is_absolute():
                    stored_path = safe_join(self.ctx.work_root, stored)
                if stored_path.is_dir():
                    stored_path = stored_path / f"{split}.jsonl"
                elif stored_path.suffix != ".jsonl":
                    stored_path = stored_path / f"{split}.jsonl"
                if stored_path.is_file() and self._inside_work_root(stored_path):
                    return stored_path
            except UnsafePath:
                return None
        return None

    def _inside_work_root(self, path: Path) -> bool:
        try:
            path.resolve().relative_to(self.ctx.work_root.resolve())
            return True
        except (OSError, ValueError):
            return False

    def _read_jsonl(self, path: Path | None) -> list[Any]:
        if path is None or not path.is_file():
            return []
        items: list[Any] = []
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        items.append(json.loads(line))
                    except ValueError:
                        items.append({"text": line})
        except OSError:
            return []
        return items

    def split_samples(self, version_id: str, split: str) -> list[dict[str, Any]]:
        version = self.get_version(version_id)
        source = (version or {}).get("source") or {}
        source_type = source.get("type", "upload") if isinstance(source, dict) else "upload"
        items = self._read_jsonl(self._version_file(version_id, split))
        samples: list[dict[str, Any]] = []
        for index, item in enumerate(items):
            raw = item if isinstance(item, dict) else {"text": item}
            meta: dict[str, Any] = {"source": source_type}
            for key in ("source", "teacher_model", "template"):
                if isinstance(raw.get(key), str):
                    meta[key] = raw[key]
            sample: dict[str, Any] = {"row": index + 1, "raw": raw, "meta": meta}
            if isinstance(raw.get("messages"), list):
                sample["messages"] = raw["messages"]
            samples.append(sample)
        return samples

    def samples(
        self, version_id: str, split: str, offset: int, limit: int, query: str | None
    ) -> dict[str, Any] | None:
        if self.get_version(version_id) is None:
            return None
        samples = self.split_samples(version_id, split)
        if query:
            needle = query.lower()
            samples = [s for s in samples if needle in _canonical(s.get("raw", {})).lower()]
        total = len(samples)
        page = samples[offset : offset + limit]
        return {
            "total": total,
            "offset": offset,
            "limit": limit,
            "split": split,
            "samples": page,
        }

    def diff(self, version_id: str, against_id: str) -> dict[str, Any] | None:
        base = self.get_version(version_id)
        against = self.get_version(against_id)
        if base is None or against is None:
            return None
        base_counts = base.get("counts") or {}
        other_counts = against.get("counts") or {}
        counts: dict[str, Any] = {}
        for key in ("train", "heldout", "corpus"):
            a = as_int(base_counts.get(key))
            b = as_int(other_counts.get(key))
            counts[key] = {"a": a, "b": b, "delta": b - a}

        base_guards = {g.get("id"): g for g in base.get("guards") or [] if isinstance(g, dict)}
        other_guards = {
            g.get("id"): g for g in against.get("guards") or [] if isinstance(g, dict)
        }
        added = [other_guards[key] for key in other_guards if key not in base_guards]
        removed = [base_guards[key] for key in base_guards if key not in other_guards]
        changed = [
            {"id": key, "from": base_guards[key], "to": other_guards[key]}
            for key in base_guards
            if key in other_guards and base_guards[key] != other_guards[key]
        ]

        split = "corpus" if self._version_file(version_id, "corpus") else "train"
        base_items = self._read_jsonl(self._version_file(version_id, split))
        other_items = self._read_jsonl(self._version_file(against_id, split))
        base_set = {_canonical(item) for item in base_items}
        other_set = {_canonical(item) for item in other_items}

        def _key(item: Any) -> str | None:
            if isinstance(item, dict):
                for field in ("id", "text", "query", "prompt"):
                    value = item.get(field)
                    if isinstance(value, str) and value:
                        return f"{field}:{value}"
            return None

        base_by_key = {_key(item): item for item in base_items if _key(item)}
        matched_keys: set[str] = set()
        added_samples: list[dict[str, Any]] = []
        changed_samples: list[dict[str, Any]] = []
        for index, item in enumerate(other_items):
            canonical = _canonical(item)
            if canonical in base_set:
                key = _key(item)
                if key:
                    matched_keys.add(key)
                continue
            key = _key(item)
            if key and key in base_by_key:
                matched_keys.add(key)
                changed_samples.append({"a": base_by_key[key], "b": item})
            else:
                added_samples.append({"row": index + 1, "raw": item})
        removed_samples: list[dict[str, Any]] = []
        for index, item in enumerate(base_items):
            if _canonical(item) in other_set:
                continue
            key = _key(item)
            if key and key in matched_keys:
                continue
            removed_samples.append({"row": index + 1, "raw": item})

        truncated = (
            len(added_samples) > 50 or len(removed_samples) > 50 or len(changed_samples) > 50
        )
        return {
            "base": {"id": base["id"], "sha": base["sha"]},
            "against": {"id": against["id"], "sha": against["sha"]},
            "counts": counts,
            "guards": {"added": added, "removed": removed, "changed": changed},
            "meta": {
                "sha_changed": base["sha"] != against["sha"],
                "source_changed": base.get("source") != against.get("source"),
                "time": {"a": base["created_at"], "b": against["created_at"]},
            },
            "samples": {
                "added_count": len(added_samples),
                "removed_count": len(removed_samples),
                "changed_count": len(changed_samples),
                "added": added_samples[:50],
                "removed": removed_samples[:50],
                "changed": changed_samples[:50],
                "truncated": truncated,
            },
        }

    # ------------------------------------------------------------------- runs

    def list_runs(self) -> list[dict[str, Any]]:
        rows = self._query("SELECT * FROM runs ORDER BY created_at DESC, id DESC")
        return [self.run_lite(row) for row in rows]

    def run_lite(self, row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        error = parse_json(_row_get(row, "error_json"), None)
        return {
            "id": _row_get(row, "id", ""),
            "status": _row_get(row, "status", "queued"),
            "verdict": _row_get(row, "verdict"),
            "started_at": _row_get(row, "started_at"),
            "finished_at": _row_get(row, "finished_at"),
            "duration_s": as_float(_row_get(row, "duration_s")),
            "adapter": _row_get(row, "adapter", ""),
            "preset": _row_get(row, "preset", ""),
            "data_version": _row_get(row, "data_version_id"),
            "current_stage": self._current_stage(_row_get(row, "id", "")),
            "created_by": _row_get(row, "created_by"),
            "error": error if isinstance(error, dict) else None,
        }

    def _run_row(self, run_id: str) -> sqlite3.Row | None:
        rows = self._query("SELECT * FROM runs WHERE id = ?", (run_id,))
        return rows[0] if rows else None

    def run_exists(self, run_id: str) -> bool:
        """Whether the engine has written this run to the lineage table yet."""
        return self._run_row(run_id) is not None

    def _current_stage(self, run_id: str) -> str | None:
        rows = self._query(
            "SELECT stage_id, status FROM stages WHERE run_id = ? ORDER BY seq ASC", (run_id,)
        )
        running = [row["stage_id"] for row in rows if row["status"] == "running"]
        if running:
            return running[0]
        return None

    def stages(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM stages WHERE run_id = ? ORDER BY seq ASC", (run_id,)
        )
        stages: list[dict[str, Any]] = []
        for row in rows:
            artifacts = parse_json(_row_get(row, "artifacts_json"), []) or []
            error = parse_json(_row_get(row, "error_json"), None)
            stages.append(
                {
                    "id": _row_get(row, "stage_id", ""),
                    "status": _row_get(row, "status", "idle"),
                    "started_at": _row_get(row, "started_at"),
                    "finished_at": _row_get(row, "finished_at"),
                    "duration_s": as_float(_row_get(row, "duration_s")),
                    "progress": parse_json(_row_get(row, "progress_json"), None),
                    "artifacts": self._normalise_artifacts(artifacts),
                    "error": error if isinstance(error, dict) else None,
                    "logs_path": _row_get(row, "logs_path"),
                }
            )
        return stages

    def stage(self, run_id: str, stage_id: str) -> dict[str, Any] | None:
        for stage in self.stages(run_id):
            if stage["id"] == stage_id:
                return stage
        return None

    def _normalise_artifacts(self, items: Any) -> list[dict[str, Any]]:
        artifacts: list[dict[str, Any]] = []
        if not isinstance(items, list):
            return artifacts
        for item in items:
            if isinstance(item, str):
                artifacts.append({"name": Path(item).name, "path": item, "sha": ""})
            elif isinstance(item, dict):
                artifacts.append(
                    {
                        "name": item.get("name") or Path(str(item.get("path", ""))).name,
                        "path": item.get("path", ""),
                        "sha": item.get("sha") or item.get("sha256") or "",
                        **({"bytes": item["bytes"]} if "bytes" in item else {}),
                        **({"created_at": item["created_at"]} if "created_at" in item else {}),
                        **({"kind": item["kind"]} if "kind" in item else {}),
                    }
                )
        return artifacts

    def artifacts(self, run_id: str) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM artifacts WHERE run_id = ? ORDER BY id ASC", (run_id,)
        )
        artifacts: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        for row in rows:
            artifact = {
                "name": _row_get(row, "name", ""),
                "path": _row_get(row, "path", ""),
                "sha": _row_get(row, "sha256", ""),
            }
            if _row_get(row, "bytes") is not None:
                artifact["bytes"] = as_int(_row_get(row, "bytes"))
            if _row_get(row, "kind") is not None:
                artifact["kind"] = _row_get(row, "kind")
            if _row_get(row, "created_at") is not None:
                artifact["created_at"] = _row_get(row, "created_at")
            seen.add((artifact["name"], artifact["path"]))
            artifacts.append(artifact)
        for stage in self.stages(run_id):
            for artifact in stage.get("artifacts") or []:
                key = (artifact.get("name", ""), artifact.get("path", ""))
                if key not in seen:
                    seen.add(key)
                    artifacts.append(artifact)
        return artifacts

    def train_metrics(self, run_id: str) -> dict[str, Any] | None:
        base = self.ctx.work_root / "runs" / run_id
        live = self._read_json(base / "train_live.json")
        metrics = self._read_json(base / "metrics.json")
        if live is None and metrics is None:
            return None
        source: dict[str, Any] = {}
        if isinstance(live, dict):
            source.update(live)
        if isinstance(metrics, dict):
            for key, value in metrics.items():
                source.setdefault(key, value)
        loss_items = _normalise_loss(source.get("loss"))
        downsampled = False
        if len(loss_items) > 500:
            loss_items = _downsample(loss_items, 500)
            downsampled = True
        step = as_int(source.get("step") if "step" in source else source.get("steps"))
        total_steps = as_int(
            source.get("total_steps")
            if source.get("total_steps") is not None
            else source.get("steps")
        )
        payload: dict[str, Any] = {
            "step": step,
            "total_steps": total_steps,
            "loss": loss_items,
            "downsampled": downsampled,
        }
        for key in ("eta_s", "lr", "tokens_per_s", "progress", "final_loss", "device"):
            if key in source and source[key] is not None:
                payload[key] = source[key]
        if "final_loss" not in payload and loss_items:
            payload["final_loss"] = loss_items[-1]["loss"]
        return payload

    def _read_json(self, path: Path) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def run_detail(
        self, run_id: str, *, pending: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        row = self._run_row(run_id)
        if row is None:
            if pending is None:
                return None
            return self._synthetic_run(run_id, pending)
        data_version_id = _row_get(row, "data_version_id")
        version = self.get_version(data_version_id) if data_version_id else None
        params = parse_json(_row_get(row, "params_json"), {}) or {}
        error = parse_json(_row_get(row, "error_json"), None)
        links = parse_json(_row_get(row, "links_json"), {}) or {}
        detail: dict[str, Any] = {
            "id": _row_get(row, "id", ""),
            "status": _row_get(row, "status", "queued"),
            "verdict": _row_get(row, "verdict"),
            "created_at": _row_get(row, "created_at", ""),
            "started_at": _row_get(row, "started_at"),
            "finished_at": _row_get(row, "finished_at"),
            "duration_s": as_float(_row_get(row, "duration_s")),
            "created_by": _row_get(row, "created_by", "ui"),
            "config_sha": _row_get(row, "config_sha"),
            "run_sha": _row_get(row, "run_sha"),
            "data_version": (
                {
                    "id": version["id"],
                    "name": version["name"],
                    "sha": version["sha"],
                }
                if version
                else None
            ),
            "training": {
                "adapter": _row_get(row, "adapter", ""),
                "preset": _row_get(row, "preset", ""),
                "base_model": _row_get(row, "base_model"),
                "params": params if isinstance(params, dict) else {},
            },
            "stages": self.stages(run_id),
            "train": self.train_metrics(run_id),
            "artifacts": self.artifacts(run_id),
            "error": error if isinstance(error, dict) else None,
            "links": {
                "eval": links.get("eval", f"/eval?run={run_id}"),
                "report": links.get("report", f"/reports?id={run_id}"),
            },
        }
        return detail

    def _synthetic_run(self, run_id: str, pending: dict[str, Any]) -> dict[str, Any]:
        status = pending.get("status", "queued")
        error = pending.get("error")
        return {
            "id": run_id,
            "status": status,
            "verdict": None,
            "created_at": pending.get("created_at", ""),
            "started_at": pending.get("started_at") or pending.get("created_at"),
            "finished_at": pending.get("finished_at"),
            "duration_s": pending.get("duration_s"),
            "created_by": pending.get("created_by", "ui"),
            "config_sha": pending.get("config_sha"),
            "run_sha": None,
            "data_version": (
                {"id": pending["data_version"], "name": "", "sha": ""}
                if pending.get("data_version")
                else None
            ),
            "training": {
                "adapter": pending.get("adapter", ""),
                "preset": pending.get("preset", ""),
                "base_model": None,
                "params": pending.get("params") or {},
            },
            "stages": [],
            "train": None,
            "artifacts": [],
            "error": error if isinstance(error, dict) else None,
            "links": {
                "eval": f"/eval?run={run_id}",
                "report": f"/reports?id={run_id}",
            },
        }

    def active_run(self) -> dict[str, Any] | None:
        rows = self._query(
            "SELECT id, status FROM runs WHERE status IN ('queued', 'running') "
            "ORDER BY created_at ASC, id ASC LIMIT 1"
        )
        if not rows:
            return None
        row = rows[0]
        return {"id": row["id"], "status": row["status"], "stage": self._current_stage(row["id"])}

    def run_logs(self, run_id: str, stage: str | None, tail: int) -> dict[str, Any] | None:
        if self._run_row(run_id) is None:
            return None
        base = self.ctx.work_root / "runs" / run_id
        candidates: list[Path] = []
        if stage:
            candidates.append(base / "logs" / f"{stage}.log")
        candidates.append(base / "train.log")
        candidates.append(base / "logs" / "train.log")
        path = next((candidate for candidate in candidates if candidate.is_file()), None)
        raw_lines, truncated = read_lines_tail(path, tail) if path else ([], False)
        return {
            "stage": stage,
            "lines": [parse_log_line(line) for line in raw_lines],
            "truncated": truncated,
            "available": path is not None,
        }

    # ------------------------------------------------------------------ evals

    def _eval_row(self, run_id: str) -> sqlite3.Row | None:
        rows = self._query("SELECT * FROM evals WHERE run_id = ?", (run_id,))
        return rows[0] if rows else None

    def _eval_files(self, run_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        base = self.ctx.work_root
        summary = self._read_json(base / "eval" / run_id / "summary.json")
        result = self._read_json(base / "gate" / run_id / "result.json")
        return (
            summary if isinstance(summary, dict) else None,
            result if isinstance(result, dict) else None,
        )

    def eval_lite(self, row: sqlite3.Row) -> dict[str, Any]:
        run_id = _row_get(row, "run_id", "")
        suites = parse_json(_row_get(row, "suites_json"), []) or []
        gates = parse_json(_row_get(row, "gates_json"), []) or []
        summary = parse_json(_row_get(row, "summary_json"), {}) or {}
        suite_ids = [
            suite.get("id") for suite in suites if isinstance(suite, dict) and suite.get("id")
        ]
        gates_total = len(gates) if isinstance(gates, list) else 0
        gates_passed = sum(
            1
            for gate in gates
            if isinstance(gate, dict) and gate.get("status") == "pass"
        )
        pass_rate = summary.get("pass_rate") if isinstance(summary, dict) else None
        return {
            "run_id": run_id,
            "status": _row_get(row, "status", "pending"),
            "verdict": _row_get(row, "verdict"),
            "completed_at": _row_get(row, "completed_at"),
            "suites": suite_ids,
            "pass_rate": pass_rate,
            "gates_passed": gates_passed,
            "gates_total": gates_total,
            "comparable": bool(_row_get(row, "comparable", 1)),
            "baseline_run_id": _row_get(row, "baseline_run_id"),
        }

    def list_evals(self) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM evals ORDER BY COALESCE(completed_at, created_at) DESC, run_id DESC"
        )
        return [self.eval_lite(row) for row in rows]

    def eval_detail(self, run_id: str) -> dict[str, Any] | None:
        row = self._eval_row(run_id)
        summary, result = self._eval_files(run_id)
        if row is None and summary is None and result is None:
            return None
        row_suites = parse_json(_row_get(row, "suites_json", None), []) or []
        row_gates = parse_json(_row_get(row, "gates_json", None), []) or []
        summary_suites = summary.get("suites") if summary else None
        suites = _normalise_suites(
            summary_suites if isinstance(summary_suites, list) else row_suites
        )
        gates = _normalise_gates(
            result.get("gates") if result and isinstance(result.get("gates"), list) else row_gates
        )
        verdict = None
        for source in (summary, result, row):
            if source is not None and _row_get(source, "verdict") is not None:
                verdict = _row_get(source, "verdict")
                break
        verdict_reason = None
        for source in (summary, result, row):
            if source is not None and _row_get(source, "verdict_reason") is not None:
                verdict_reason = _row_get(source, "verdict_reason")
                break
        baseline = _row_get(row, "baseline_run_id") if row is not None else None
        if summary and summary.get("baseline_run_id"):
            baseline = summary["baseline_run_id"]
        comparable = _row_get(row, "comparable", 1) if row is not None else 1
        if summary is not None and "comparable" in summary:
            comparable = summary["comparable"]
        delta_pp = as_float(_row_get(row, "delta_pp")) if row is not None else None
        if summary is not None and "delta_pp" in summary:
            delta_pp = as_float(summary.get("delta_pp"))
        status = _row_get(row, "status", "pending") if row is not None else "completed"
        completed_at = _row_get(row, "completed_at") if row is not None else None
        if summary and summary.get("completed_at"):
            completed_at = summary["completed_at"]
        failures = [
            item for item in self.failure_items(run_id) if item.get("status") == "fail"
        ]
        by_suite: dict[str, int] = {}
        for item in failures:
            suite = item.get("suite") or "default"
            by_suite[suite] = by_suite.get(suite, 0) + 1
        failure_summary = {
            "total": len(failures),
            "by_suite": [
                {"suite": suite, "failed": count} for suite, count in sorted(by_suite.items())
            ],
        }
        if summary and isinstance(summary.get("failure_summary"), dict):
            failure_summary = summary["failure_summary"]
        limit = 20
        return {
            "run_id": run_id,
            "status": status,
            "verdict": verdict,
            "verdict_reason": verdict_reason,
            "baseline_run_id": baseline,
            "comparable": bool(comparable),
            "delta_pp": delta_pp,
            "completed_at": completed_at,
            "suites": suites,
            "gates": gates,
            "failure_summary": failure_summary,
            "failures": {
                "total": len(failures),
                "offset": 0,
                "limit": limit,
                "items": failures[:limit],
            },
        }

    def failure_items(self, run_id: str) -> list[dict[str, Any]]:
        row = self._eval_row(run_id)
        predicted_path = _row_get(row, "predictions_path") if row is not None else None
        candidates: list[Path] = []
        if isinstance(predicted_path, str) and predicted_path:
            candidate = Path(predicted_path)
            if not candidate.is_absolute():
                try:
                    candidate = safe_join(self.ctx.work_root, predicted_path)
                except UnsafePath:
                    candidate = self.ctx.work_root / predicted_path
            candidates.append(candidate)
        candidates.append(self.ctx.work_root / "eval" / run_id / "predictions.jsonl")
        path = next((item for item in candidates if item.is_file()), None)
        raw_items = self._read_jsonl(path)
        default_suite = "default"
        if row is not None:
            suites = parse_json(_row_get(row, "suites_json"), []) or []
            first = next(
                (
                    suite.get("id")
                    for suite in suites
                    if isinstance(suite, dict) and suite.get("id")
                ),
                None,
            )
            default_suite = first or "default"
        items: list[dict[str, Any]] = []
        for index, raw in enumerate(raw_items):
            if not isinstance(raw, dict):
                continue
            item_id = str(raw.get("id") or f"{run_id}-{index + 1}")
            input_value = raw.get("input")
            if isinstance(input_value, dict):
                input_payload = input_value
            elif input_value is not None:
                input_payload = {"query": input_value}
            elif isinstance(raw.get("messages"), list):
                input_payload = {"messages": raw["messages"]}
            else:
                input_payload = {"query": raw.get("query") or raw.get("prompt") or ""}
            predicted = raw.get("predicted", raw.get("prediction", raw.get("output")))
            reference = raw.get("reference", raw.get("expected", raw.get("label")))
            passed = raw.get("passed")
            if passed is None:
                status = raw.get("status")
                passed = status == "pass" if isinstance(status, str) else False
            item: dict[str, Any] = {
                "id": item_id,
                "suite": raw.get("suite") or default_suite,
                "input": input_payload,
                "predicted": predicted,
                "reference": reference,
                "reason": raw.get("reason") or raw.get("detail") or "",
                "status": "pass" if passed else "fail",
            }
            if raw.get("row") is not None:
                item["row"] = as_int(raw.get("row"))
            if raw.get("score") is not None:
                item["score"] = raw.get("score")
            if isinstance(raw.get("meta"), dict):
                item["meta"] = raw["meta"]
            items.append(item)
        return items

    def board(self) -> dict[str, Any]:
        rows = self._query(
            "SELECT * FROM evals ORDER BY COALESCE(completed_at, created_at) ASC, run_id ASC"
        )
        if not rows:
            return {
                "metrics": [],
                "baseline": None,
                "iterations": [],
                "series": {},
                "comparability_note": "",
            }
        signatures: list[tuple[tuple[str, ...], str]] = []
        summaries: list[dict[str, Any]] = []
        for row in rows:
            suites = parse_json(_row_get(row, "suites_json"), []) or []
            signature = tuple(
                sorted(
                    suite.get("id", "")
                    for suite in suites
                    if isinstance(suite, dict) and suite.get("id")
                )
            )
            signatures.append((signature, str(_row_get(row, "target_kind", ""))))
            summary = parse_json(_row_get(row, "summary_json"), {}) or {}
            summaries.append(summary if isinstance(summary, dict) else {})
        baseline_signature, baseline_target = signatures[0]
        baseline_id = _row_get(rows[0], "run_id")
        comparable_flags = [
            signature == baseline_signature and target == baseline_target
            for signature, target in signatures
        ]
        metrics: list[dict[str, Any]] = []
        metric_order: list[str] = []
        metric_meta: dict[str, dict[str, Any]] = {}
        values: list[dict[str, float | None]] = []
        for summary, row in zip(summaries, rows, strict=False):
            run_values: dict[str, float | None] = {}
            for metric in _summary_metrics(summary):
                metric_id = metric.get("id")
                if not isinstance(metric_id, str) or not metric_id:
                    continue
                if metric_id not in metric_meta:
                    metric_meta[metric_id] = {
                        "id": metric_id,
                        "label": metric.get("label", metric_id),
                        "unit": metric.get("unit", "ratio"),
                        "higher_is_better": bool(metric.get("higher_is_better", True)),
                    }
                    metric_order.append(metric_id)
                run_values[metric_id] = as_float(metric.get("value"))
            if not run_values and row is not None:
                for gate in parse_json(_row_get(row, "gates_json"), []) or []:
                    if isinstance(gate, dict) and isinstance(gate.get("id"), str):
                        metric_id = gate["id"]
                        if metric_id not in metric_meta:
                            metric_meta[metric_id] = {
                                "id": metric_id,
                                "label": gate.get("label", metric_id),
                                "unit": gate.get("unit", "ratio"),
                                "higher_is_better": True,
                            }
                            metric_order.append(metric_id)
                        run_values[metric_id] = as_float(gate.get("rate", gate.get("value")))
            values.append(run_values)
        metrics = [metric_meta[key] for key in metric_order]
        series: dict[str, list[dict[str, Any]]] = {}
        for metric in metrics:
            metric_id = metric["id"]
            points: list[dict[str, Any]] = []
            for index, row in enumerate(rows):
                value = values[index].get(metric_id)
                percent = (
                    round(value * 100.0, 1)
                    if value is not None and metric["unit"] in ("ratio", "percent")
                    else None
                )
                points.append(
                    {
                        "run_id": _row_get(row, "run_id"),
                        "value": value,
                        "percent": percent,
                        "measured": value is not None,
                        "comparable": comparable_flags[index],
                    }
                )
            series[metric_id] = points
        iterations = [
            {
                "run_id": _row_get(row, "run_id"),
                "label": f"v{index + 1}",
                "index": index,
                "created_at": _row_get(row, "completed_at") or _row_get(row, "created_at"),
                "verdict": _row_get(row, "verdict"),
                "is_current": index == len(rows) - 1,
                "comparable": comparable_flags[index],
            }
            for index, row in enumerate(rows)
        ]
        incomparable = [
            _row_get(row, "run_id")
            for row, flag in zip(rows, comparable_flags, strict=False)
            if not flag
        ]
        note = ""
        if incomparable:
            note = (
                "Runs " + ", ".join(incomparable) + " use a different evaluation set or "
                "target and are shown for reference only."
            )
        return {
            "metrics": metrics,
            "baseline": {"run_id": baseline_id, "label": "baseline"},
            "iterations": iterations,
            "series": series,
            "comparability_note": note,
        }

    # ---------------------------------------------------------------- reports

    def list_reports(self) -> list[dict[str, Any]]:
        rows = self._query("SELECT * FROM reports ORDER BY created_at DESC, id DESC")
        reports: list[dict[str, Any]] = []
        for row in rows:
            run_id = _row_get(row, "run_id", "")
            markdown = self._report_markdown(run_id)
            status = _row_get(row, "status", "pending")
            if markdown:
                status = "ready"
            reports.append(
                {
                    "id": _row_get(row, "id", ""),
                    "run_id": run_id,
                    "title": _row_get(row, "title") or f"Distillation report · {run_id}",
                    "verdict": _row_get(row, "verdict"),
                    "status": status,
                    "created_at": _row_get(row, "created_at", ""),
                }
            )
        return reports

    def _report_dir(self, run_id: str) -> Path:
        return self.ctx.work_root / "reports" / run_id

    def _report_markdown(self, run_id: str) -> str:
        path = self._report_dir(run_id) / "REPORT.md"
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def _report_json(self, run_id: str) -> dict[str, Any]:
        data = self._read_json(self._report_dir(run_id) / "report.json")
        if isinstance(data, dict):
            return data
        row = next(
            (
                item
                for item in self._query("SELECT * FROM reports WHERE run_id = ?", (run_id,))
            ),
            None,
        )
        stored = parse_json(_row_get(row, "report_json"), {}) if row is not None else {}
        return stored if isinstance(stored, dict) else {}

    def report_detail(self, report_id: str) -> dict[str, Any] | None:
        row = next(
            (
                item
                for item in self._query(
                    "SELECT * FROM reports WHERE id = ? OR run_id = ?", (report_id, report_id)
                )
            ),
            None,
        )
        run_id = _row_get(row, "run_id", report_id) if row is not None else report_id
        markdown = self._report_markdown(run_id)
        report_json = self._report_json(run_id)
        if row is None and not markdown and not report_json:
            return None
        run_row = self._run_row(run_id)
        run_payload = {
            "preset": _row_get(run_row, "preset", "") if run_row is not None else "",
            "adapter": _row_get(run_row, "adapter", "") if run_row is not None else "",
            "data_version": (
                _row_get(run_row, "data_version_id") if run_row is not None else None
            ),
            "config_sha": _row_get(run_row, "config_sha") if run_row is not None else None,
            "duration_s": as_float(_row_get(run_row, "duration_s"))
            if run_row is not None
            else None,
        }
        if isinstance(report_json.get("run"), dict):
            run_payload = {**run_payload, **report_json["run"]}
        numbers = report_json.get("numbers")
        if not isinstance(numbers, list):
            numbers = []
        links = report_json.get("links")
        if not isinstance(links, list):
            links = [
                {"label": "Evaluation and gates", "href": f"/eval?run={run_id}"},
                {"label": "Training", "href": f"/train?run={run_id}"},
                {"label": "Playground", "href": "/playground"},
            ]
        status = _row_get(row, "status", "pending") if row is not None else "pending"
        if markdown:
            status = "ready"
        return {
            "id": _row_get(row, "id", report_id) if row is not None else report_id,
            "run_id": run_id,
            "title": _row_get(row, "title") if row is not None else None,
            "verdict": _row_get(row, "verdict") if row is not None else None,
            "status": status,
            "created_at": _row_get(row, "created_at", "") if row is not None else "",
            "run": run_payload,
            "numbers": numbers,
            "markdown": markdown or report_json.get("markdown", ""),
            "links": links,
        }


# --------------------------------------------------------------------- UI state


class UiStateStore:
    """Writable Studio state (its own tables; never lineage rows)."""

    def __init__(self, ctx: ProjectContext) -> None:
        self.ctx = ctx

    @property
    def db_path(self) -> Path:
        return self.ctx.work_root / "state.sqlite"

    def _connect(self) -> sqlite3.Connection | None:
        try:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.db_path), timeout=5.0)
            conn.row_factory = sqlite3.Row
            for _, ddl in UI_TABLE_SQL:
                conn.execute(ddl)
            conn.commit()
            return conn
        except (OSError, sqlite3.Error) as exc:
            logger.warning("Cannot open the Studio state store for writing: %s", exc)
            return None

    def _read_row(self, key: str) -> dict[str, Any] | None:
        if not self.db_path.is_file():
            return None
        try:
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=2.0)
            conn.row_factory = sqlite3.Row
        except sqlite3.Error:
            return None
        try:
            row = conn.execute("SELECT data FROM wizard_state WHERE id = 1").fetchone()
            if row is not None:
                data = parse_json(row["data"], {})
                return data if isinstance(data, dict) else None
            return None
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    def get_wizard(self) -> dict[str, Any]:
        return self._read_row("wizard") or {}

    def put_wizard(self, data: dict[str, Any]) -> dict[str, Any]:
        from .util import utc_now

        existing = self.get_wizard()
        merged = _merge_dict(existing, data)
        conn = self._connect()
        if conn is None:
            return merged
        try:
            conn.execute(
                "INSERT INTO wizard_state (id, data, updated_at) VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET data = excluded.data, "
                "updated_at = excluded.updated_at",
                (json.dumps(merged, ensure_ascii=False), utc_now()),
            )
            conn.commit()
        except sqlite3.Error as exc:  # pragma: no cover - defensive
            logger.warning("Cannot persist the wizard state: %s", exc)
        finally:
            conn.close()
        return merged

    def get_meta(self, key: str) -> dict[str, Any] | None:
        if not self.db_path.is_file():
            return None
        try:
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=2.0)
            conn.row_factory = sqlite3.Row
        except sqlite3.Error:
            return None
        try:
            row = conn.execute("SELECT value FROM server_meta WHERE key = ?", (key,)).fetchone()
            if row is None:
                return None
            value = parse_json(row["value"], {})
            return value if isinstance(value, dict) else None
        except sqlite3.Error:
            return None
        finally:
            conn.close()

    def set_meta(self, key: str, value: dict[str, Any]) -> None:
        from .util import utc_now

        conn = self._connect()
        if conn is None:
            return
        try:
            conn.execute(
                "INSERT INTO server_meta (key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, json.dumps(value, ensure_ascii=False), utc_now()),
            )
            conn.commit()
        except sqlite3.Error as exc:  # pragma: no cover - defensive
            logger.warning("Cannot persist server metadata %s: %s", key, exc)
        finally:
            conn.close()

    def state_status(self) -> str:
        if not self.ctx.work_root.exists():
            return "unavailable"
        if not self.db_path.exists():
            return "read_only"
        try:
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True, timeout=2.0)
            conn.close()
            return "ok"
        except sqlite3.Error:
            return "unavailable"


def _merge_dict(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _merge_dict(merged[key], value)
        else:
            merged[key] = value
    return merged


# ------------------------------------------------------------------ normalisers


def _normalise_loss(value: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not isinstance(value, list):
        return items
    for entry in value:
        if isinstance(entry, dict):
            step = as_int(entry.get("step"))
            loss = as_float(entry.get("loss"))
            if loss is not None:
                items.append({"step": step, "loss": loss})
        elif isinstance(entry, (int, float)):
            items.append({"step": len(items) + 1, "loss": float(entry)})
    items.sort(key=lambda item: item["step"])
    return items


def _downsample(items: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    if len(items) <= limit:
        return items
    stride = (len(items) - 1) / (limit - 1)
    picked = [items[round(index * stride)] for index in range(limit)]
    return sorted({item["step"]: item for item in picked}.values(), key=lambda item: item["step"])


def _normalise_suites(value: Any) -> list[dict[str, Any]]:
    suites: list[dict[str, Any]] = []
    if not isinstance(value, list):
        return suites
    for entry in value:
        if not isinstance(entry, dict):
            continue
        suites.append(
            {
                "id": entry.get("id", ""),
                "name": entry.get("name", entry.get("id", "")),
                "total": as_int(entry.get("total")),
                "passed": as_int(entry.get("passed")),
                "failed": as_int(entry.get("failed")),
                "metrics": entry.get("metrics") if isinstance(entry.get("metrics"), list) else [],
            }
        )
    return suites


def _normalise_gates(value: Any) -> list[dict[str, Any]]:
    gates: list[dict[str, Any]] = []
    if not isinstance(value, list):
        return gates
    for entry in value:
        if not isinstance(entry, dict):
            continue
        status = entry.get("status")
        if status not in ("pass", "fail", "warn", "skip", "idle"):
            status = "pass" if entry.get("passed") is True else "fail"
        gate: dict[str, Any] = {
            "id": entry.get("id", ""),
            "status": status,
            "label": entry.get("label", entry.get("id", "")),
            "group": entry.get("group", "blocking"),
            "metric": entry.get("metric", entry.get("id", "")),
            "op": entry.get("op", ">="),
            "value": entry.get("value"),
            "unit": entry.get("unit", "ratio"),
            "measured": bool(entry.get("measured", True)),
            "missing": as_int(entry.get("missing")),
        }
        for key in (
            "passed",
            "total",
            "rate",
            "delta_pp",
            "reason",
            "suite",
            "failure_count",
        ):
            if key in entry:
                gate[key] = entry[key]
        if "comparable" in entry:
            gate["comparable"] = bool(entry["comparable"])
        gates.append(gate)
    return gates


def _summary_metrics(summary: dict[str, Any]) -> list[dict[str, Any]]:
    metrics = summary.get("metrics")
    if isinstance(metrics, list):
        return [metric for metric in metrics if isinstance(metric, dict)]
    collected: list[dict[str, Any]] = []
    suites = summary.get("suites")
    if isinstance(suites, list):
        for suite in suites:
            if not isinstance(suite, dict):
                continue
            for metric in suite.get("metrics", []):
                if isinstance(metric, dict) and metric.get("id") not in {
                    item.get("id") for item in collected
                }:
                    collected.append(metric)
    return collected
