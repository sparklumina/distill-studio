"""Structured pipeline errors that map onto the shared JSON envelope.

Every stage raises :class:`PipelineError` (or a subclass) instead of calling
``sys.exit`` so the runner can record the failure in the lineage database and
the CLI can emit exactly one envelope.
"""

from __future__ import annotations

from typing import Any

ENVELOPE_ERROR_KEYS = ("code", "message", "hint", "field_path", "did_you_mean")


class PipelineError(Exception):
    """A structured, user-readable pipeline failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        hint: str = "",
        exit_code: int = 1,
        field_path: str | None = None,
        did_you_mean: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.exit_code = exit_code
        self.field_path = field_path
        self.did_you_mean = did_you_mean
        self.data = data or {}

    def as_error(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
            "field_path": self.field_path,
            "did_you_mean": self.did_you_mean,
            "data": self.data,
        }

    def envelope_error(self) -> dict[str, Any]:
        """Project onto the five public envelope keys."""
        return {key: self.as_error().get(key) for key in ENVELOPE_ERROR_KEYS}


class DatasetError(PipelineError):
    """A problem with a data source, split or guard."""


class DomainPackError(PipelineError):
    """A domain pack is incomplete or malformed."""

    def __init__(
        self,
        message: str,
        *,
        missing: list[str] | None = None,
        hint: str = "",
        field_path: str | None = "paths.domain_pack",
        data: dict[str, Any] | None = None,
    ) -> None:
        self.missing = missing or []
        payload = dict(data or {})
        payload.setdefault("missing", self.missing)
        super().__init__(
            "domain_pack_invalid",
            message,
            hint=hint or "Add the missing items to the domain pack and re-run validate.",
            exit_code=2,
            field_path=field_path,
            data=payload,
        )


class AdapterFailed(PipelineError):
    """A training adapter exited non-zero."""

    def __init__(
        self,
        message: str,
        *,
        exit_code: int,
        stderr_tail: str,
        log_path: str,
        hint: str = "",
    ) -> None:
        super().__init__(
            "adapter_failed",
            message,
            hint=hint or f"The adapter exited with code {exit_code}; see {log_path}.",
            exit_code=1,
            data={
                "exit_code": exit_code,
                "stderr_tail": stderr_tail,
                "log_path": log_path,
            },
        )


class AdapterContractError(PipelineError):
    """A training adapter exited zero but did not honour its output contract."""

    def __init__(self, message: str, *, log_path: str, hint: str = "") -> None:
        super().__init__(
            "adapter_contract",
            message,
            hint=hint or "Write a valid metrics.json before exiting 0.",
            exit_code=1,
            data={"log_path": log_path},
        )
