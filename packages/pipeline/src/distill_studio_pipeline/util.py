"""Small deterministic helpers shared by the pipeline stages."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
_SECRET_SHAPES = (
    re.compile(r"sk-[A-Za-z0-9]{16,}"),
    re.compile(r"(?i)" + "bear" + r"er\s+[A-Za-z0-9._-]{20,}"),
)


def redact_secrets(text: str, secrets: Iterable[str] = ()) -> str:
    """Remove known secret values and key-shaped strings from *text*.

    Used before a provider error message, HTTP body or log line can leave the
    process. Exact values are replaced first (a key may not match a generic
    shape), then generic key/token shapes are scrubbed.
    """
    result = str(text)
    for secret in secrets:
        if secret and len(secret) >= 4:
            result = result.replace(secret, "[REDACTED]")
    for pattern in _SECRET_SHAPES:
        result = pattern.sub("[REDACTED]", result)
    return result


def utc_now() -> str:
    """Return a stable ISO-8601 UTC timestamp with second precision."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_json(value: Any) -> str:
    """Serialise with sorted keys and compact separators (deterministic)."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            text = line.strip()
            if not text:
                continue
            value = json.loads(text)
            if not isinstance(value, dict):
                raise ValueError(f"{path}:{number}: each JSONL line must be an object")
            rows.append(value)
    return rows


def jsonl_text(rows: Iterable[dict[str, Any]]) -> str:
    return "".join(canonical_json(row) + "\n" for row in rows)


def write_json_atomic(path: str | Path, value: Any) -> str:
    """Write JSON through a temporary sibling then rename it into place."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    return str(target)


def write_text_atomic(path: str | Path, text: str) -> str:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    return str(target)


def render_template(template: str, values: dict[str, Any]) -> str:
    """Replace ``{name}`` placeholders for known names only.

    Braces that are not placeholders (for example a JSON example inside a
    prompt) stay untouched, so templates can show literal JSON.
    """

    def substitute(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in values:
            value = values[name]
            return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        return match.group(0)

    return _PLACEHOLDER.sub(substitute, template)


def relative_to(base: Path, path: Path) -> str:
    """Return a POSIX path relative to *base* (or the absolute path if outside)."""
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path)


def resolve_under(base: Path, value: str, *, field: str = "path") -> Path:
    """Resolve *value* and reject relative paths that escape *base*."""
    from .errors import PipelineError

    if not value or "\x00" in value:
        raise PipelineError(
            "path_out_of_bounds",
            f"'{field}' must be a non-empty path without NUL bytes.",
            exit_code=2,
            field_path=field,
        )
    candidate = Path(value)
    if not candidate.is_absolute():
        candidate = base / candidate
    resolved = candidate.resolve()
    if not Path(value).is_absolute():
        try:
            resolved.relative_to(base.resolve())
        except ValueError as exc:
            raise PipelineError(
                "path_out_of_bounds",
                f"'{field}' escapes the project directory: {value}",
                hint="Use a path inside the project directory or an absolute path.",
                exit_code=2,
                field_path=field,
            ) from exc
    return resolved


def file_artifacts(paths: Iterable[Path | str], *, base: Path, kind: str = "file") -> list[dict]:
    """Describe existing files as artifact records relative to *base*."""
    artifacts = []
    for path in paths:
        target = Path(path)
        if not target.is_file():
            continue
        artifacts.append(
            {
                "name": target.name,
                "path": relative_to(base, target),
                "sha256": sha256_file(target),
                "bytes": target.stat().st_size,
                "kind": kind,
            }
        )
    return artifacts
