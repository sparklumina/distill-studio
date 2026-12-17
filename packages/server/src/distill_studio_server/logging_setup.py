"""Logging for the Studio server: a redaction filter and an in-memory ring buffer.

Nothing here logs request headers or bodies. The filter additionally scrubs any
provider-key or long bearer-token shape that a library might put in a message.
"""

from __future__ import annotations

import logging
import re
from collections import deque
from threading import Lock
from typing import Any

from .util import looks_like_secret

REDACTED = "[redacted]"
_HEADER_PATTERN = re.compile(
    r"(?i)\b(authorization|x-api-token|x-api-key|api_key|api-key)\b\s*[:=]\s*\S+"
)
_KEY_FIELD = re.compile(r'(?i)"?(key|api_key|token)"?\s*[:=]\s*"[^"]*"')


class RedactionFilter(logging.Filter):
    """Scrub header values and secret shapes from formatted log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001 - never break logging
            return True
        cleaned = _HEADER_PATTERN.sub(lambda match: f"{match.group(1)}: {REDACTED}", message)
        cleaned = _KEY_FIELD.sub(lambda match: f'"{match.group(1)}": "{REDACTED}"', cleaned)
        if looks_like_secret(cleaned):
            for match in list(re.finditer(r"s" + r"k-[A-Za-z0-9]{16,}", cleaned)):
                cleaned = cleaned.replace(match.group(0), REDACTED)
            cleaned = re.sub(
                r"(?i)" + r"bearer" + r"\s+[A-Za-z0-9._-]{20,}", "Bearer " + REDACTED, cleaned
            )
        if cleaned != message:
            record.msg = cleaned
            record.args = ()
        return True


class RingBufferHandler(logging.Handler):
    """Keep the last *capacity* records for ``GET /api/service/logs``."""

    def __init__(self, capacity: int = 500) -> None:
        super().__init__()
        self._buffer: deque[dict[str, Any]] = deque(maxlen=capacity)
        self._lock = Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
        except Exception:  # noqa: BLE001
            return
        entry = {
            "ts": _format_ts(record.created),
            "level": _level_name(record.levelno),
            "text": message,
        }
        with self._lock:
            self._buffer.append(entry)

    def snapshot(self, tail: int) -> tuple[list[dict[str, Any]], bool]:
        with self._lock:
            items = list(self._buffer)
        if tail <= 0:
            return [], bool(items)
        truncated = len(items) > tail
        return items[-tail:], truncated


def _format_ts(created: float) -> str:
    import datetime as _dt

    return (
        _dt.datetime.fromtimestamp(created, _dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _level_name(levelno: int) -> str:
    if levelno >= logging.ERROR:
        return "error"
    if levelno >= logging.WARNING:
        return "warn"
    return "info"


RING_BUFFER = RingBufferHandler()


def configure_logging(level: int = logging.INFO) -> None:
    """Attach the redaction filter and the ring buffer to the server logger."""
    logger = logging.getLogger("distill_studio_server")
    logger.setLevel(level)
    logger.addFilter(RedactionFilter())
    if not any(isinstance(handler, RingBufferHandler) for handler in logger.handlers):
        logger.addHandler(RING_BUFFER)
        if not any(
            type(handler) is logging.StreamHandler for handler in logger.handlers
        ):
            stream = logging.StreamHandler()
            stream.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            logger.addHandler(stream)


def ring_buffer() -> RingBufferHandler:
    return RING_BUFFER


__all__ = [
    "REDACTED",
    "RING_BUFFER",
    "RedactionFilter",
    "RingBufferHandler",
    "configure_logging",
    "ring_buffer",
]
