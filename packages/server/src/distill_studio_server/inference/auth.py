"""API key loading, hot reload and scope checks.

Reload rules (documented in the README):

- On every authenticated request the file ``(mtime_ns, size)`` is compared with
  the last read. When it changed the file is re-read.
- A failed re-read (bad JSON, wrong shape, permissions) keeps the last valid
  keys and records ``last_error``; the gateway never crashes on a bad key file.
- A deleted file is an explicit state: zero keys, so every authenticated
  request gets ``401 unauthorized`` with the ``--init-keys`` hint.
- Keys are compared with ``hmac.compare_digest`` against every stored key
  without early exit, so timing does not reveal which key matched.
"""

from __future__ import annotations

import hmac
import threading
from dataclasses import dataclass
from pathlib import Path

from . import errors, keys


@dataclass(frozen=True)
class AuthContext:
    """The authenticated caller for one request."""

    name: str
    scopes: frozenset[str]


def _strip_bearer(value: str) -> str | None:
    prefix = "bearer "
    if value.lower().startswith(prefix):
        return value[len(prefix) :].strip() or None
    return None


class KeyStore:
    """Thread-safe key store with mtime-based hot reload."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._entries: list[keys.StoredKey] = []
        self._signature: object = _UNREAD
        self.last_error: str | None = None
        self._load_initial()

    @property
    def path(self) -> Path:
        return self._path

    @property
    def key_count(self) -> int:
        with self._lock:
            self._maybe_reload()
            return len(self._entries)

    def repoint(self, path: Path) -> None:
        """Point the store at a new file and reload it immediately.

        Used by ``POST /v1/admin/reload`` when ``inference.keys_path`` changed.
        """
        with self._lock:
            self._path = Path(path)
            self._entries = []
            self._signature = _UNREAD
            self.last_error = None
            self._load_initial()

    def _load_initial(self) -> None:
        try:
            self._entries = keys.load_key_file(self._path)
            self._signature = self._stat_signature()
        except keys.KeyFileError as exc:
            self._entries = []
            self._signature = self._stat_signature()
            if self._path.exists():
                self.last_error = str(exc)

    def _stat_signature(self) -> tuple[int, int] | None:
        try:
            stat = self._path.stat()
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def _maybe_reload(self) -> None:
        signature = self._stat_signature()
        if signature == self._signature:
            return
        self._signature = signature
        if signature is None:
            self._entries = []
            self.last_error = None
            return
        try:
            self._entries = keys.load_key_file(self._path)
            self.last_error = None
        except keys.KeyFileError as exc:
            self.last_error = str(exc)

    def authenticate(self, headers: dict[str, str], required_scope: str) -> AuthContext:
        """Resolve the caller or raise a ``GatewayError`` (401/403)."""
        presented = _strip_bearer(headers.get("authorization", ""))
        if presented is None:
            presented = headers.get("x-api-key") or None
        with self._lock:
            self._maybe_reload()
            entries = list(self._entries)
        if not entries:
            raise errors.GatewayError(
                "unauthorized",
                "no inference API keys are configured",
                hint="run the gateway with --init-keys to create a key file",
            )
        if presented is None:
            raise errors.GatewayError(
                "unauthorized",
                "missing API key",
                hint="send Authorization: Bearer <key> or X-API-Key: <key>",
            )
        # Compare bytes: compare_digest rejects str values with non-ASCII
        # characters, which would turn a hostile header into a 500.
        presented_bytes = presented.encode("utf-8", "surrogateescape")
        matches = [
            entry
            for entry in entries
            if hmac.compare_digest(entry.key.encode("utf-8"), presented_bytes)
        ]
        if not matches:
            raise errors.GatewayError("unauthorized", "unknown API key")
        entry = matches[0]
        if required_scope not in entry.scopes:
            raise errors.GatewayError(
                "forbidden",
                f"key '{entry.name}' lacks the '{required_scope}' scope",
                hint="use a key whose scopes include " + required_scope,
            )
        return AuthContext(name=entry.name, scopes=entry.scopes)

    def snapshot(self) -> list[dict[str, object]]:
        """Return a redacted view for diagnostics (names and scopes only)."""
        with self._lock:
            self._maybe_reload()
            return [
                {"name": entry.name, "scopes": sorted(entry.scopes)} for entry in self._entries
            ]


class _Unread:
    """Sentinel: the file signature has never been sampled."""


_UNREAD = _Unread()
