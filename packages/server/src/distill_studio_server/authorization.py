"""Authorization for the local Studio API.

The default deployment is single-user and bound to loopback, so every request
is allowed. Setting ``DISTILL_API_TOKEN`` turns on a static shared-secret check
for ``/api/*`` (except ``/api/health`` and static resources). The comparison is
constant-time and the token value is never logged.

An ``Authorizer`` can also be injected into ``create_app`` for tests or for a
future multi-user mode: ``authorize(request) -> Allowed | Deny``.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from typing import Protocol

from starlette.requests import Request


@dataclass(frozen=True)
class Allowed:
    """The request may proceed."""


@dataclass(frozen=True)
class Deny:
    """The request is rejected; ``reason`` is safe to show to the user."""

    reason: str = "A valid API token is required."


Decision = Allowed | Deny


class Authorizer(Protocol):
    """Pluggable authorization decision for one request."""

    def authorize(self, request: Request) -> Decision:  # pragma: no cover - protocol
        ...


class LocalAuthorizer:
    """Single-user allow, optionally guarded by ``DISTILL_API_TOKEN``."""

    def __init__(self, token: str | None) -> None:
        self._token = token or None

    def authorize(self, request: Request) -> Decision:
        if not self._token:
            return Allowed()
        supplied = _supplied_token(request)
        if supplied is not None and secrets.compare_digest(supplied, self._token):
            return Allowed()
        return Deny("A valid API token is required. Send Authorization: Bearer <token>.")


def _supplied_token(request: Request) -> str | None:
    header = request.headers.get("authorization")
    if header:
        scheme, _, value = header.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip()
    value = request.headers.get("x-api-token")
    if value and value.strip():
        return value.strip()
    return None


def token_from_environment(environ: dict[str, str] | None = None) -> str | None:
    """Return the configured token (never logged or returned to clients)."""
    source = os.environ if environ is None else environ
    value = source.get("DISTILL_API_TOKEN")
    return value if value else None


def default_authorizer(environ: dict[str, str] | None = None) -> Authorizer:
    """Build the documented local authorizer for the current environment."""
    return LocalAuthorizer(token_from_environment(environ))


def api_token_required(environ: dict[str, str] | None = None) -> bool:
    """Whether the static token check is active."""
    return token_from_environment(environ) is not None
