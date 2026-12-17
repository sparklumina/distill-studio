"""The lineage store: ``work_root/state.sqlite``.

Column names and types follow the shared contract (D-301 note 10). Only the
pipeline package writes these tables; the server opens the file read-only.

Every stage completion runs in one transaction: the caller groups the stage row,
its artifacts and its seals inside a ``with connect(...)`` block.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .util import utc_now

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, config_path TEXT, config_sha TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS data_versions (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL,
  source_type TEXT NOT NULL, source_json TEXT NOT NULL, parent_id TEXT,
  created_at TEXT NOT NULL, counts_json TEXT NOT NULL, guards_json TEXT NOT NULL,
  path TEXT NOT NULL, frozen INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, project_id TEXT, status TEXT NOT NULL, verdict TEXT,
  created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, duration_s REAL,
  config_sha TEXT, run_sha TEXT, data_version_id TEXT, adapter TEXT, preset TEXT,
  base_model TEXT, params_json TEXT, error_json TEXT, created_by TEXT, links_json TEXT
);
CREATE TABLE IF NOT EXISTS stages (
  run_id TEXT NOT NULL, stage_id TEXT NOT NULL, seq INTEGER NOT NULL,
  status TEXT NOT NULL, started_at TEXT, finished_at TEXT, duration_s REAL,
  progress_json TEXT, error_json TEXT, artifacts_json TEXT, logs_path TEXT,
  PRIMARY KEY (run_id, stage_id)
);
CREATE TABLE IF NOT EXISTS artifacts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, stage_id TEXT,
  name TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER,
  kind TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seals (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, stage_id TEXT,
  artifact_path TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evals (
  run_id TEXT PRIMARY KEY, status TEXT NOT NULL, verdict TEXT, verdict_reason TEXT,
  target_kind TEXT, suites_json TEXT, gates_json TEXT, summary_json TEXT,
  summary_path TEXT, predictions_path TEXT, baseline_run_id TEXT, comparable INTEGER,
  delta_pp REAL, completed_at TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reports (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL, title TEXT, verdict TEXT,
  status TEXT NOT NULL, created_at TEXT NOT NULL, markdown_path TEXT, report_json TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS seals_artifact_unique ON seals (artifact_path, sha256);
CREATE INDEX IF NOT EXISTS artifacts_run_idx ON artifacts (run_id);
CREATE INDEX IF NOT EXISTS data_versions_created_idx ON data_versions (created_at);
"""

RUN_COLUMNS = {
    "project_id",
    "status",
    "verdict",
    "created_at",
    "started_at",
    "finished_at",
    "duration_s",
    "config_sha",
    "run_sha",
    "data_version_id",
    "adapter",
    "preset",
    "base_model",
    "params_json",
    "error_json",
    "created_by",
    "links_json",
}

STAGE_COLUMNS = {
    "seq",
    "status",
    "started_at",
    "finished_at",
    "duration_s",
    "progress_json",
    "error_json",
    "artifacts_json",
    "logs_path",
}

RUN_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")
RUN_VERDICTS = ("pass", "fail", "partial")
STAGE_STATUSES = ("idle", "running", "succeeded", "failed", "skipped")
EVAL_VERDICTS = ("pass", "fail", "partial")


def state_path(work_root: str | Path) -> Path:
    return Path(work_root) / "state.sqlite"


def ensure_schema(work_root: str | Path) -> Path:
    """Create ``work_root/state.sqlite`` with the contract schema (idempotent)."""
    root = Path(work_root)
    root.mkdir(parents=True, exist_ok=True)
    path = state_path(root)
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    return path


@contextmanager
def connect(work_root: str | Path) -> Iterator[sqlite3.Connection]:
    """Open the lineage database; commit on success and always close."""
    path = ensure_schema(work_root)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def upsert_project(
    conn: sqlite3.Connection,
    name: str,
    config_path: str | None,
    config_sha: str | None,
) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO projects (id, name, config_path, config_sha, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            config_path = excluded.config_path,
            config_sha = excluded.config_sha,
            updated_at = excluded.updated_at
        """,
        (name, name, config_path, config_sha, now, now),
    )


def insert_data_version(
    conn: sqlite3.Connection,
    *,
    version_id: str,
    name: str,
    sha256: str,
    source_type: str,
    source: dict[str, Any],
    parent_id: str | None,
    counts: dict[str, Any],
    guards: dict[str, Any],
    path: str,
    created_at: str | None = None,
) -> bool:
    """Insert a data version, keeping the existing row on a repeat freeze."""
    cursor = conn.execute(
        """
        INSERT OR IGNORE INTO data_versions
            (id, name, sha256, source_type, source_json, parent_id, created_at,
             counts_json, guards_json, path, frozen)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
        """,
        (
            version_id,
            name,
            sha256,
            source_type,
            _json(source),
            parent_id,
            created_at or utc_now(),
            _json(counts),
            _json(guards),
            path,
        ),
    )
    return cursor.rowcount > 0


def get_data_version(conn: sqlite3.Connection, version_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM data_versions WHERE id = ?", (version_id,)).fetchone()


def latest_data_version(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM data_versions ORDER BY created_at DESC, rowid DESC LIMIT 1"
    ).fetchone()


def create_run(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    project_id: str | None,
    status: str = "queued",
    data_version_id: str | None = None,
    adapter: str | None = None,
    preset: str | None = None,
    base_model: str | None = None,
    params: dict[str, Any] | None = None,
    config_sha: str | None = None,
    created_by: str | None = None,
    created_at: str | None = None,
) -> None:
    now = created_at or utc_now()
    conn.execute(
        """
        INSERT INTO runs
            (id, project_id, status, verdict, created_at, started_at, finished_at,
             duration_s, config_sha, run_sha, data_version_id, adapter, preset,
             base_model, params_json, error_json, created_by, links_json)
        VALUES (?, ?, ?, NULL, ?, NULL, NULL, NULL, ?, NULL, ?, ?, ?, ?, ?, NULL, ?, NULL)
        """,
        (
            run_id,
            project_id,
            status,
            now,
            config_sha,
            data_version_id,
            adapter,
            preset,
            base_model,
            _json(params or {}),
            created_by,
        ),
    )


def update_run(conn: sqlite3.Connection, run_id: str, **fields: Any) -> None:
    unknown = set(fields) - RUN_COLUMNS
    if unknown:
        raise ValueError(f"unknown runs columns: {sorted(unknown)}")
    if not fields:
        return
    assignments = ", ".join(f"{name} = ?" for name in fields)
    conn.execute(
        f"UPDATE runs SET {assignments} WHERE id = ?",  # noqa: S608 - names are whitelisted
        (*fields.values(), run_id),
    )


def get_run(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()


def latest_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM runs ORDER BY created_at DESC, rowid DESC LIMIT 1"
    ).fetchone()


def list_runs(conn: sqlite3.Connection, limit: int = 5) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM runs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)
        )
    )


def upsert_stage(
    conn: sqlite3.Connection,
    run_id: str,
    stage_id: str,
    *,
    seq: int,
    status: str,
    started_at: str | None = None,
    finished_at: str | None = None,
    duration_s: float | None = None,
    progress: dict[str, Any] | None = None,
    error: dict[str, Any] | None = None,
    artifacts: list[dict[str, Any]] | None = None,
    logs_path: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO stages
            (run_id, stage_id, seq, status, started_at, finished_at, duration_s,
             progress_json, error_json, artifacts_json, logs_path)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id, stage_id) DO UPDATE SET
            seq = excluded.seq,
            status = excluded.status,
            started_at = excluded.started_at,
            finished_at = excluded.finished_at,
            duration_s = excluded.duration_s,
            progress_json = excluded.progress_json,
            error_json = excluded.error_json,
            artifacts_json = excluded.artifacts_json,
            logs_path = excluded.logs_path
        """,
        (
            run_id,
            stage_id,
            seq,
            status,
            started_at,
            finished_at,
            duration_s,
            _json(progress) if progress is not None else None,
            _json(error) if error is not None else None,
            _json(artifacts) if artifacts is not None else None,
            logs_path,
        ),
    )


def get_stage(conn: sqlite3.Connection, run_id: str, stage_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM stages WHERE run_id = ? AND stage_id = ?", (run_id, stage_id)
    ).fetchone()


def list_stages(conn: sqlite3.Connection, run_id: str) -> list[sqlite3.Row]:
    return list(
        conn.execute("SELECT * FROM stages WHERE run_id = ? ORDER BY seq", (run_id,))
    )


def insert_artifact(
    conn: sqlite3.Connection,
    *,
    run_id: str | None,
    stage_id: str | None,
    name: str,
    path: str,
    sha256: str,
    bytes: int | None = None,
    kind: str | None = None,
    created_at: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO artifacts (run_id, stage_id, name, path, sha256, bytes, kind, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (run_id, stage_id, name, path, sha256, bytes, kind, created_at or utc_now()),
    )


def replace_stage_artifacts(
    conn: sqlite3.Connection,
    run_id: str,
    stage_id: str,
    artifacts: list[dict[str, Any]],
) -> None:
    """Replace the artifact rows for one re-run stage (seals stay append-only)."""
    conn.execute(
        "DELETE FROM artifacts WHERE run_id = ? AND stage_id = ?", (run_id, stage_id)
    )
    for artifact in artifacts:
        insert_artifact(
            conn,
            run_id=run_id,
            stage_id=stage_id,
            name=artifact["name"],
            path=artifact["path"],
            sha256=artifact["sha256"],
            bytes=artifact.get("bytes"),
            kind=artifact.get("kind"),
        )


def list_artifacts(conn: sqlite3.Connection, run_id: str) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            "SELECT * FROM artifacts WHERE run_id = ? ORDER BY id", (run_id,)
        )
    )


def insert_eval(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    status: str,
    verdict: str | None,
    verdict_reason: str | None,
    target_kind: str | None,
    suites: list[dict[str, Any]],
    gates: list[dict[str, Any]],
    summary: dict[str, Any],
    summary_path: str,
    predictions_path: str,
    baseline_run_id: str | None,
    comparable: bool,
    delta_pp: float | None,
    completed_at: str | None,
    created_at: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO evals
            (run_id, status, verdict, verdict_reason, target_kind, suites_json,
             gates_json, summary_json, summary_path, predictions_path, baseline_run_id,
             comparable, delta_pp, completed_at, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            status,
            verdict,
            verdict_reason,
            target_kind,
            _json(suites),
            _json(gates),
            _json(summary),
            summary_path,
            predictions_path,
            baseline_run_id,
            1 if comparable else 0,
            delta_pp,
            completed_at,
            created_at or utc_now(),
        ),
    )


def get_eval(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM evals WHERE run_id = ?", (run_id,)).fetchone()


def insert_report(
    conn: sqlite3.Connection,
    *,
    report_id: str,
    run_id: str,
    title: str,
    verdict: str | None,
    status: str,
    created_at: str | None,
    markdown_path: str,
    report: dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO reports
            (id, run_id, title, verdict, status, created_at, markdown_path, report_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            report_id,
            run_id,
            title,
            verdict,
            status,
            created_at or utc_now(),
            markdown_path,
            _json(report),
        ),
    )


def get_report(conn: sqlite3.Connection, report_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
