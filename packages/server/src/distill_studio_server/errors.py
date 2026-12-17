"""Unified error envelope and HTTP exception handlers.

Every failure the API returns has the shape::

    {"error": {"code": ..., "message": ..., "hint"?, "field_path"?, "did_you_mean"?}}

Extra top-level keys (for example ``data`` next to ``error`` for a 409 run
conflict) are added by :class:`ApiError.extra`. The catch-all handler logs the
traceback server-side and never leaks it to the client.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("distill_studio_server")

DEFAULT_CODES: dict[int, str] = {
    400: "invalid_value",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    422: "invalid_value",
    429: "rate_limit",
    500: "internal_error",
    501: "not_implemented",
    502: "upstream_error",
    503: "engine_failed",
    504: "upstream_timeout",
}

DEFAULT_MESSAGES: dict[int, str] = {
    400: "The request contains an invalid value.",
    401: "Authentication is required.",
    403: "This action is not allowed.",
    404: "The requested resource does not exist.",
    405: "This HTTP method is not allowed for the resource.",
    409: "The request conflicts with the current state.",
    413: "The request body is too large.",
    422: "The request could not be validated.",
    429: "Too many requests.",
    500: "An unexpected server error occurred.",
    501: "This operation is not implemented yet.",
    502: "An upstream service returned an unexpected response.",
    503: "A required engine or service is unavailable.",
    504: "An upstream service timed out.",
}


class ApiError(Exception):
    """An error that maps directly onto the public envelope."""

    def __init__(
        self,
        status_code: int,
        code: str | None = None,
        message: str | None = None,
        *,
        hint: str | None = None,
        field_path: str | None = None,
        did_you_mean: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code or DEFAULT_CODES.get(status_code, "internal_error")
        self.message = message or DEFAULT_MESSAGES.get(status_code, "Request failed.")
        self.hint = hint
        self.field_path = field_path
        self.did_you_mean = did_you_mean
        self.extra = extra or {}
        super().__init__(self.message)


def error_object(
    code: str,
    message: str,
    *,
    hint: str | None = None,
    field_path: str | None = None,
    did_you_mean: str | None = None,
) -> dict[str, Any]:
    """Build the ``error`` object, keeping only the documented keys."""
    error: dict[str, Any] = {"code": code, "message": message}
    if hint:
        error["hint"] = hint
    if field_path:
        error["field_path"] = field_path
    if did_you_mean:
        error["did_you_mean"] = did_you_mean
    return error


def error_response(
    status_code: int,
    code: str | None = None,
    message: str | None = None,
    *,
    hint: str | None = None,
    field_path: str | None = None,
    did_you_mean: str | None = None,
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build a JSON response carrying one error envelope."""
    payload: dict[str, Any] = {
        "error": error_object(
            code or DEFAULT_CODES.get(status_code, "internal_error"),
            message or DEFAULT_MESSAGES.get(status_code, "Request failed."),
            hint=hint,
            field_path=field_path,
            did_you_mean=did_you_mean,
        )
    }
    if extra:
        payload.update(extra)
    return JSONResponse(status_code=status_code, content=payload, headers=headers)


def _validation_field_path(loc: tuple[Any, ...]) -> str | None:
    parts = [str(part) for part in loc if part not in ("body", "query", "path", "header")]
    return ".".join(parts) if parts else None


def _validation_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    for item in exc.errors():
        loc = tuple(item.get("loc", ()))
        errors.append(
            {
                "code": "invalid_value",
                "message": item.get("msg", "invalid value"),
                "field_path": _validation_field_path(loc),
                "type": item.get("type"),
            }
        )
    return errors


def install_error_handlers(app: FastAPI) -> None:
    """Register the handlers that keep every response inside the envelope."""

    @app.exception_handler(ApiError)
    async def _api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return error_response(
            exc.status_code,
            exc.code,
            exc.message,
            hint=exc.hint,
            field_path=exc.field_path,
            did_you_mean=exc.did_you_mean,
            extra=exc.extra,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = _validation_errors(exc)
        first = errors[0] if errors else {}
        response = error_response(
            400,
            "invalid_value",
            "The request could not be validated.",
            hint="Fix the highlighted field(s) and retry.",
            field_path=first.get("field_path"),
            extra={"errors": errors},
        )
        return response

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        status = exc.status_code
        detail = exc.detail
        message = detail if isinstance(detail, str) and detail else DEFAULT_MESSAGES.get(status)
        hint = None
        if status == 404:
            hint = "Check the path against /openapi.json."
        elif status == 405:
            hint = "Check the HTTP method against /openapi.json."
        return error_response(status, DEFAULT_CODES.get(status), message, hint=hint)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error for %s %s", request.method, request.url.path)
        return error_response(
            500,
            "internal_error",
            "An unexpected server error occurred.",
            hint="Inspect the server log (GET /api/service/logs?target=studio) for details.",
        )
