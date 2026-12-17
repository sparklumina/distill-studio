"""Error envelope, request ids and exception conversion for the gateway.

Every ``/v1`` response (success or failure) carries an ``X-Request-Id`` header.
Errors always use the same shape so clients can parse one contract::

    {"error": {"code": ..., "message": ..., "hint"?: ..., "field_path"?: ...},
     "request_id": "..."}

The code table is the public contract; see ``README.md`` for HTTP statuses.
"""

from __future__ import annotations

import logging
import re
import secrets
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware

LOGGER = logging.getLogger("distill_studio_server.inference")

REQUEST_ID_HEADER = "X-Request-Id"
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

CODE_STATUS: dict[str, int] = {
    "invalid_value": 400,
    "unauthorized": 401,
    "forbidden": 403,
    "not_found": 404,
    "rate_limited": 429,
    "engine_failed": 500,
    "upstream_auth": 502,
    "line_unavailable": 503,
    "upstream_timeout": 504,
}

DEFAULT_MESSAGES: dict[str, str] = {
    "invalid_value": "the request is not valid",
    "unauthorized": "missing or unknown API key",
    "forbidden": "the API key lacks the required scope",
    "not_found": "no such endpoint",
    "rate_limited": "the upstream endpoint is rate limiting requests",
    "engine_failed": "the engine failed to serve the request",
    "upstream_auth": "the upstream endpoint rejected the credentials",
    "line_unavailable": "the line is not available",
    "upstream_timeout": "the upstream endpoint did not answer in time",
}


class GatewayError(Exception):
    """An error that maps onto the public envelope."""

    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        hint: str | None = None,
        field_path: str | None = None,
        http_status: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.message = message or DEFAULT_MESSAGES.get(code, code)
        self.hint = hint
        self.field_path = field_path
        self.http_status = http_status or CODE_STATUS.get(code, 500)
        self.extra = extra or {}
        super().__init__(self.message)


def sanitize_request_id(value: str | None) -> str | None:
    """Return the client request id when it matches the safe shape, else ``None``."""
    if not value or len(value) > 64:
        return None
    return value if _REQUEST_ID_RE.match(value) else None


def new_request_id() -> str:
    """Return a fresh ``req-`` prefixed request id."""
    return "req-" + secrets.token_hex(8)


def error_body(
    code: str,
    message: str | None = None,
    *,
    hint: str | None = None,
    field_path: str | None = None,
    request_id: str = "",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the wire envelope for one error."""
    error: dict[str, Any] = {
        "code": code,
        "message": message or DEFAULT_MESSAGES.get(code, code),
    }
    if hint:
        error["hint"] = hint
    if field_path:
        error["field_path"] = field_path
    body: dict[str, Any] = {"error": error}
    if extra:
        body.update(extra)
    body["request_id"] = request_id
    return body


def request_id_of(request: Request) -> str:
    """Return the request id stored by the middleware (fallback: fresh id)."""
    return getattr(request.state, "request_id", None) or new_request_id()


class RequestIdMiddleware(BaseHTTPMiddleware):
    """Attach a safe request id to every response, including errors."""

    async def dispatch(self, request: Request, call_next: Any) -> Any:
        request_id = sanitize_request_id(request.headers.get(REQUEST_ID_HEADER))
        if request_id is None:
            request_id = new_request_id()
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response


class ValidationFailure(Exception):
    """Raised by request parsing helpers; converted into ``invalid_value``."""

    def __init__(self, field_path: str, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.field_path = field_path
        self.message = message
        self.hint = hint

    def as_gateway_error(self) -> GatewayError:
        return GatewayError(
            "invalid_value", self.message, hint=self.hint, field_path=self.field_path
        )


def _json_error(request: Request, gateway_error: GatewayError) -> JSONResponse:
    request_id = request_id_of(request)
    body = error_body(
        gateway_error.code,
        gateway_error.message,
        hint=gateway_error.hint,
        field_path=gateway_error.field_path,
        request_id=request_id,
        extra=gateway_error.extra,
    )
    return JSONResponse(
        body,
        status_code=gateway_error.http_status,
        headers={REQUEST_ID_HEADER: request_id},
    )


def _first_field_path(errors_list: list[dict[str, Any]]) -> str | None:
    for item in errors_list:
        location = [str(part) for part in item.get("loc", ()) if part not in ("body", "query")]
        if location:
            return ".".join(location)
    return None


def install_error_handlers(app: FastAPI) -> None:
    """Register the envelope handlers for every error class FastAPI emits."""

    @app.exception_handler(GatewayError)
    async def _gateway_error(request: Request, exc: GatewayError) -> JSONResponse:
        return _json_error(request, exc)

    @app.exception_handler(ValidationFailure)
    async def _validation_failure(request: Request, exc: ValidationFailure) -> JSONResponse:
        return _json_error(request, exc.as_gateway_error())

    @app.exception_handler(RequestValidationError)
    async def _request_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        field_path = _first_field_path(exc.errors())
        first = exc.errors()[0] if exc.errors() else {}
        message = str(first.get("msg") or "invalid request")
        return _json_error(
            request,
            GatewayError("invalid_value", message, field_path=field_path),
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_exception(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        if exc.status_code == 404:
            error = GatewayError("not_found", "no such endpoint: " + request.url.path)
        elif exc.status_code == 405:
            error = GatewayError(
                "invalid_value",
                "method not allowed",
                hint="use one of the documented methods for this endpoint",
                http_status=405,
            )
        elif exc.status_code == 401:
            error = GatewayError("unauthorized", http_status=401)
        elif exc.status_code == 403:
            error = GatewayError("forbidden", http_status=403)
        else:
            error = GatewayError(
                "invalid_value",
                str(exc.detail) if exc.detail else "request rejected",
                http_status=exc.status_code,
            )
        return _json_error(request, error)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        LOGGER.error("unhandled gateway error: %s", type(exc).__name__)
        return _json_error(
            request,
            GatewayError("engine_failed", "the gateway hit an internal error"),
        )
