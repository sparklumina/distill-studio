"""Small shared helpers: path safety, path-parameter validation and log tails."""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
from pathlib import Path
from typing import Any

#: Strict whitelist for values that appear in a URL path or inside a filename.
SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9._-]+$")

#: Lines that carry a leading ISO-8601-ish timestamp.
_TIMESTAMP = re.compile(
    r"^\[?(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?"
    r"(?:Z|[+-]\d{2}:?\d{2})?)\]?\s*"
)

_LEVEL_HINTS = (
    (re.compile(r"(?i)\b(error|fatal|critical|traceback|exception)\b"), "error"),
    (re.compile(r"(?i)\b(warn|warning)\b"), "warn"),
)

#: A bracketed ``[warn]`` or ``level=error`` prefix that names the level itself.
#: Only explicit markers are stripped; a message that merely starts with the
#: word "info" keeps its text intact.
_LEVEL_MARKER = re.compile(
    r"^\s*(?:\[(error|warn|warning|info|debug|critical|fatal)\]"
    r"|level=(error|warn|warning|info|debug|critical|fatal))\s*:?\s*",
    re.IGNORECASE,
)

#: Built from fragments so the scanner never sees a literal secret shape.
_SECRET_SHAPES = (
    re.compile(r"s" + r"k-[A-Za-z0-9]{16,}"),
    re.compile(r"(?i)" + r"bearer" + r"\s+[A-Za-z0-9._-]{20,}"),
)


class UnsafePath(ValueError):
    """A path component or join would escape its allowed root."""


def safe_join(root: str | os.PathLike[str], *parts: str) -> Path:
    """Join *parts* under *root* and refuse traversal or symlink escape.

    Absolute parts are rejected outright; ``..`` segments and symlinks that
    resolve outside the real root raise :class:`UnsafePath`.
    """
    root_path = Path(root).expanduser()
    for part in parts:
        if part is None or part == "":
            continue
        if os.path.isabs(part) or part.startswith(("/", "\\")):
            raise UnsafePath(f"Absolute paths are not allowed: {part!r}")
        for segment in re.split(r"[\\/]+", part):
            if segment == "..":
                raise UnsafePath(f"Path traversal is not allowed: {part!r}")
    candidate = root_path.joinpath(*[part for part in parts if part])
    try:
        resolved_root = root_path.resolve(strict=True)
    except OSError:
        resolved_root = root_path.resolve()
    try:
        resolved = candidate.resolve(strict=False)
    except OSError as exc:  # pragma: no cover - defensive
        raise UnsafePath(f"Cannot resolve path: {part!r}") from exc
    try:
        resolved.relative_to(resolved_root)
    except ValueError as exc:
        raise UnsafePath(f"Path escapes the allowed root: {part!r}") from exc
    return candidate


def check_component(value: str, *, field: str = "id") -> str:
    """Validate one path parameter against the strict whitelist."""
    from .errors import ApiError

    if not value or not SAFE_COMPONENT.match(value) or value in (".", ".."):
        raise ApiError(
            400,
            "invalid_value",
            f"Invalid {field}: {value!r}.",
            hint=f"Use only letters, digits, dot, underscore or hyphen in {field}.",
            field_path=field,
        )
    return value


def utc_now() -> str:
    """Current UTC time as an ISO 8601 string with a ``Z`` suffix."""
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def parse_json(value: Any, default: Any = None) -> Any:
    """Parse a JSON string column, tolerating NULL and corrupted values."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def as_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def looks_like_secret(value: str) -> bool:
    """Whether a string matches a provider key or long bearer-token shape."""
    return any(shape.search(value) for shape in _SECRET_SHAPES)


def read_lines_tail(path: Path, tail: int) -> tuple[list[str], bool]:
    """Return the last *tail* lines and whether older lines were dropped."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return [], False
    lines = text.splitlines()
    if tail <= 0:
        return [], bool(lines)
    truncated = len(lines) > tail
    return lines[-tail:], truncated


def parse_log_line(raw: str) -> dict[str, Any]:
    """Split a log line into ``{ts?, level, text}`` with a naive level guess."""
    text = raw
    ts: str | None = None
    match = _TIMESTAMP.match(raw)
    if match:
        ts = match.group(1).replace(" ", "T")
        text = raw[match.end() :]
    level = "info"
    marker = _LEVEL_MARKER.match(text)
    if marker:
        level = (marker.group(1) or marker.group(2)).lower()
        if level == "warning":
            level = "warn"
        text = text[marker.end() :]
    else:
        lowered = text.lower()
        for pattern, name in _LEVEL_HINTS:
            if pattern.search(lowered):
                level = name
                if name == "error":
                    break
    return {"ts": ts, "level": level, "text": text} if ts else {"level": level, "text": text}


def file_sha256(path: Path) -> str | None:
    """SHA-256 hex of a file, or None when it cannot be read."""
    import hashlib

    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def tail_text(text: str, limit: int = 20) -> str:
    """Return the last *limit* non-empty lines of a captured stream."""
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(lines[-limit:])
