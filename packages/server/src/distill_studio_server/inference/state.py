"""Atomic JSON files and checkpoint identity for the supervisor.

Layout under ``<work_root>/inference/<line>/``:

- ``pointer.json`` — the checkpoint the line should serve
- ``state.json`` — the last persisted supervisor state
- ``auto-update.json`` — auto-update toggle
- ``vllm.log`` — append-only engine log

Every JSON write goes to a sibling temp file first and is then moved into
place with ``os.replace`` so a reader never observes a partial document.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..checkpoints import WEIGHT_NAMES as WEIGHT_NAMES
from ..checkpoints import WEIGHT_SUFFIXES as WEIGHT_SUFFIXES
from ..checkpoints import (
    candidate_dir,
    is_available_ckpt,
    looks_temporary,
)
from ..checkpoints import checkpoint_fingerprint as checkpoint_fingerprint
from ..checkpoints import iter_visible_files as iter_visible_files

POINTER_SOURCES = frozenset({"manual", "auto-update", "initial"})


class StateError(Exception):
    """A state/pointer/checkpoint problem."""


def utc_now() -> str:
    """Return the current UTC time as an ISO 8601 string with a ``Z`` suffix."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write ``payload`` as JSON via a same-directory temp file and rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def read_json(path: Path) -> dict[str, Any] | None:
    """Read a JSON object, returning ``None`` when the file is absent."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StateError(f"cannot read {path}: {exc.strerror}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise StateError(f"{path.name} is not valid JSON") from exc
    if not isinstance(data, dict):
        raise StateError(f"{path.name} must contain a JSON object")
    return data


@dataclass(frozen=True)
class Pointer:
    """A parsed, validated ``pointer.json``."""

    ckpt_path: str
    sha: str
    source: str
    ts: str
    model: str

    def as_dict(self) -> dict[str, str]:
        return {
            "ckpt_path": self.ckpt_path,
            "sha": self.sha,
            "source": self.source,
            "ts": self.ts,
            "model": self.model,
        }


def make_pointer(
    ckpt_path: Path | str, sha: str, source: str, model: str, *, ts: str | None = None
) -> Pointer:
    if source not in POINTER_SOURCES:
        raise StateError(f"unknown pointer source: {source}")
    return Pointer(
        ckpt_path=str(ckpt_path),
        sha=sha,
        source=source,
        ts=ts or utc_now(),
        model=model,
    )


def read_pointer(path: Path) -> Pointer | None:
    """Read ``pointer.json``; malformed or incomplete files yield ``None``."""
    data = read_json(path)
    if data is None:
        return None
    ckpt_path = data.get("ckpt_path")
    source = data.get("source")
    if not isinstance(ckpt_path, str) or not ckpt_path:
        return None
    if source not in POINTER_SOURCES:
        return None
    return Pointer(
        ckpt_path=ckpt_path,
        sha=str(data.get("sha") or ""),
        source=str(source),
        ts=str(data.get("ts") or ""),
        model=str(data.get("model") or Path(ckpt_path).name),
    )


def line_dir(work_root: Path, line: str) -> Path:
    return Path(work_root) / "inference" / line


def pointer_path(work_root: Path, line: str) -> Path:
    return line_dir(work_root, line) / "pointer.json"


def state_path(work_root: Path, line: str) -> Path:
    return line_dir(work_root, line) / "state.json"


def auto_update_path(work_root: Path, line: str) -> Path:
    return line_dir(work_root, line) / "auto-update.json"


def log_path(work_root: Path, line: str) -> Path:
    return line_dir(work_root, line) / "vllm.log"


def read_auto_update(path: Path) -> bool:
    """Return the enabled flag from ``auto-update.json`` (default false)."""
    try:
        data = read_json(path)
    except StateError:
        return False
    return bool(data and data.get("enabled") is True)


# ------------------------------------------------------------ checkpoints ---
# Discovery and identity rules live in ``..checkpoints`` so the gateway and the
# studio proxy cannot drift apart. They are re-exported here for the gateway's
# existing imports.


@dataclass(frozen=True)
class Candidate:
    """One checkpoint directory found by a scan."""

    name: str
    path: Path
    mtime: float

    @property
    def model(self) -> str:
        """Checkpoint identity: the candidate directory name."""
        return self.name

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "path": str(self.path), "mtime": self.mtime}


def resolve_within(root: Path, value: str | Path) -> Path:
    """Resolve a path and assert it stays inside ``root`` (symlinks included)."""
    root = Path(root).resolve()
    raw = Path(value).expanduser()
    candidate = raw if raw.is_absolute() else root / raw
    resolved = candidate.resolve()
    if resolved != root and root not in resolved.parents:
        raise StateError("path is outside the checkpoint root")
    return resolved


def scan_candidates(root: Path) -> list[Candidate]:
    """List available checkpoints under ``root``, newest first.

    Rules: immediate subdirectories only; names starting with ``.`` or looking
    temporary (``*.tmp``, ``*.part``, ``tmp-*``, ``*-tmp``) are skipped; a
    subdirectory counts as ``<subdir>/ckpt`` when that nested directory is
    available, else ``<subdir>`` itself when it contains ``config.json`` and
    weights. Symlinks that resolve outside ``root`` are rejected. Ordering is
    by directory mtime descending with the name as deterministic tiebreak.
    """
    root = Path(root)
    if not root.is_dir():
        return []
    resolved_root = root.resolve()
    candidates: list[Candidate] = []
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError:
        return []
    for entry in entries:
        if looks_temporary(entry.name) or not entry.is_dir():
            continue
        try:
            resolved_candidate = entry.resolve()
        except OSError:
            continue
        if resolved_root not in resolved_candidate.parents:
            continue
        chosen = candidate_dir(entry)
        try:
            resolved_chosen = chosen.resolve()
        except OSError:
            continue
        if resolved_root not in resolved_chosen.parents:
            continue
        if not is_available_ckpt(resolved_chosen):
            continue
        try:
            mtime = resolved_chosen.stat().st_mtime
        except OSError:
            mtime = 0.0
        candidates.append(Candidate(name=entry.name, path=resolved_chosen, mtime=mtime))
    candidates.sort(key=lambda item: (-item.mtime, item.name))
    return candidates


def candidate_by_name(root: Path, name: str) -> Path:
    """Resolve a candidate name (or relative path) under ``root``.

    A run directory may keep its files directly or in a nested ``ckpt``
    directory, so ``run-123``, ``run-123/ckpt`` and the absolute path of either
    all resolve to the directory that actually holds the checkpoint.
    """
    resolved = resolve_within(root, name)
    if not resolved.is_dir():
        raise StateError("candidate is not an available checkpoint")
    chosen = candidate_dir(resolved)
    if not is_available_ckpt(chosen):
        raise StateError("candidate is not an available checkpoint")
    return chosen
