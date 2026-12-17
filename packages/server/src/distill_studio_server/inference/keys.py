"""API key files: generation, fingerprints and atomic 0600 writes.

The on-disk format is::

    {"version": 1, "keys": [{"name": "infer", "key": "...", "scopes": ["infer"]}]}

Plaintext keys exist only in this file (mode 0600) and in the one-time
``--init-keys`` output. Nothing else prints or logs them; fingerprints are the
first 12 hex characters of ``sha256(key)``.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

KNOWN_SCOPES = frozenset({"infer", "admin"})
DEFAULT_ROLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("infer", ("infer",)),
    ("admin", ("infer", "admin")),
)


class KeyFileError(Exception):
    """The key file exists but cannot be used."""


@dataclass(frozen=True)
class StoredKey:
    """One validated entry from ``keys.json``."""

    name: str
    key: str
    scopes: frozenset[str]


@dataclass(frozen=True)
class GeneratedKey:
    """A freshly generated key, safe to print once."""

    name: str
    key: str
    scopes: tuple[str, ...]

    @property
    def fingerprint(self) -> str:
        return fingerprint(self.key)

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "key": self.key,
            "fingerprint": self.fingerprint,
            "scopes": list(self.scopes),
        }


@dataclass
class GenerateResult:
    """Outcome of ``generate_keys``."""

    keys_path: Path
    created: bool
    keys: list[GeneratedKey] = field(default_factory=list)
    message: str = ""
    hint: str = ""
    backup_path: Path | None = None

    def as_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "keys_path": str(self.keys_path),
            "created": self.created,
            "keys": [key.as_dict() for key in self.keys],
        }
        if self.message:
            data["message"] = self.message
        if self.hint:
            data["hint"] = self.hint
        if self.backup_path is not None:
            data["backup_path"] = str(self.backup_path)
        return data


def fingerprint(key: str) -> str:
    """Return the stable 12-hex fingerprint of ``key`` (never reversible)."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _atomic_write_0600(path: Path, payload: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    tmp = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.chmod(path, 0o600)


def generate_keys(path: Path, *, apply: bool = False) -> GenerateResult:
    """Create a key file with an ``infer`` and an ``admin`` key.

    Existing files are left untouched unless ``apply`` is true, in which case
    the old file is copied to ``<path>.bak-<utc stamp>`` (0600) first.
    """
    path = Path(path)
    if path.exists() and not apply:
        return GenerateResult(
            keys_path=path,
            created=False,
            message="key file already exists; it was not modified",
            hint="re-run with --apply to overwrite (the old file is backed up)",
        )
    backup: Path | None = None
    if path.exists():
        backup = path.with_name(f"{path.name}.bak-{_utc_stamp()}")
        _atomic_write_0600(backup, path.read_text(encoding="utf-8"))
    generated = [
        GeneratedKey(
            name=name,
            key=secrets.token_urlsafe(32),
            scopes=scopes,
        )
        for name, scopes in DEFAULT_ROLES
    ]
    payload = {
        "version": 1,
        "keys": [
            {"name": item.name, "key": item.key, "scopes": list(item.scopes)}
            for item in generated
        ],
    }
    _atomic_write_0600(path, json.dumps(payload, indent=2) + "\n")
    return GenerateResult(keys_path=path, created=True, keys=generated, backup_path=backup)


def load_key_file(path: Path) -> list[StoredKey]:
    """Read and validate ``keys.json``; raises ``KeyFileError`` on any problem."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise KeyFileError(f"key file not found: {path}") from exc
    except OSError as exc:
        raise KeyFileError(f"cannot read key file {path}: {exc.strerror}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise KeyFileError(f"key file is not valid JSON (line {exc.lineno})") from exc
    if not isinstance(data, dict):
        raise KeyFileError("key file must contain a JSON object")
    if data.get("version") != 1:
        raise KeyFileError("key file must declare version 1")
    entries = data.get("keys")
    if not isinstance(entries, list) or not entries:
        raise KeyFileError("key file must contain a non-empty 'keys' list")
    stored: list[StoredKey] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise KeyFileError(f"keys[{index}] must be an object")
        name = entry.get("name")
        secret = entry.get("key")
        scopes = entry.get("scopes")
        if not isinstance(name, str) or not name:
            raise KeyFileError(f"keys[{index}].name must be a non-empty string")
        if not isinstance(secret, str) or len(secret) < 16:
            raise KeyFileError(f"keys[{index}].key must be a string of at least 16 characters")
        if not isinstance(scopes, list) or not scopes:
            raise KeyFileError(f"keys[{index}].scopes must be a non-empty list")
        if not all(isinstance(scope, str) for scope in scopes):
            raise KeyFileError(f"keys[{index}].scopes must be strings")
        unknown = sorted(set(scopes) - KNOWN_SCOPES)
        if unknown:
            raise KeyFileError(
                f"keys[{index}].scopes has unknown scope(s): {', '.join(unknown)}"
            )
        stored.append(StoredKey(name=name, key=secret, scopes=frozenset(scopes)))
    return stored


def mask(value: str) -> str:
    """Return a non-reversible label for logs (never the value itself)."""
    return f"fingerprint:{fingerprint(value)}"
