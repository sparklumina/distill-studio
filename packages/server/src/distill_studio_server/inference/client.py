"""HTTP client for OpenAI-compatible upstreams (proxy and local vLLM).

URL rule: a ``base_url`` whose path already ends with ``/v1`` gets
``/chat/completions`` appended, otherwise ``/v1/chat/completions``. The same
rule applies to ``/models``. This keeps both ``https://host`` and
``https://host/v1`` working.

Error mapping (never echoes the API key):

- read timeout -> ``504 upstream_timeout``; connect failure -> ``500 engine_failed``
- upstream 401/403 -> ``502 upstream_auth`` (hint names the env variable only)
- upstream 429 -> ``429 rate_limited``
- other non-2xx -> ``500 engine_failed`` with the upstream status code
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from . import errors
from .config import LineConfig

DEFAULT_TIMEOUT_S = 60.0
_TIMEOUT_ENV = "DISTILL_GATEWAY_UPSTREAM_TIMEOUT_S"


def resolve_timeout(line: LineConfig, *, env: dict[str, str] | None = None) -> float:
    """Per-line timeout: raw ``line.timeout_s`` > env override > 60 seconds."""
    if line.timeout_s is not None:
        return float(line.timeout_s)
    environ = os.environ if env is None else env
    raw = environ.get(_TIMEOUT_ENV)
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return DEFAULT_TIMEOUT_S


def sanitize_base_url(base_url: str | None) -> str:
    """Strip userinfo, query and fragment so URLs are safe to report."""
    if not base_url:
        return ""
    parts = urlsplit(base_url)
    host = parts.hostname or ""
    netloc = host
    if parts.port:
        netloc = f"{host}:{parts.port}"
    return urlunsplit((parts.scheme, netloc, parts.path.rstrip("/"), "", ""))


def _endpoint(base_url: str, suffix: str) -> str:
    base = base_url.strip().rstrip("/")
    if base.endswith("/v1"):
        return base + suffix
    return base + "/v1" + suffix


def chat_completions_url(base_url: str) -> str:
    return _endpoint(base_url, "/chat/completions")


def models_url(base_url: str) -> str:
    return _endpoint(base_url, "/models")


def api_key_for(line: LineConfig, *, env: dict[str, str] | None = None) -> str | None:
    """Return the upstream key from the configured env var.

    Raises ``upstream_auth`` when ``api_key_env`` names a missing/empty variable.
    Only the variable *name* ever appears in the error.
    """
    if line.api_key_env is None:
        return None
    environ = os.environ if env is None else env
    value = environ.get(line.api_key_env, "")
    if not value:
        raise errors.GatewayError(
            "upstream_auth",
            "upstream API key is not configured",
            hint=f"set environment variable {line.api_key_env}",
        )
    return value


def headers_for(line: LineConfig, *, env: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    key = api_key_for(line, env=env)
    if key is not None:
        headers["Authorization"] = "Bearer " + key
    return headers


def _map_status(status_code: int, line: LineConfig) -> errors.GatewayError:
    if status_code in (401, 403):
        hint = (
            f"check the environment variable {line.api_key_env}"
            if line.api_key_env
            else "the upstream endpoint requires credentials"
        )
        return errors.GatewayError(
            "upstream_auth",
            "the upstream endpoint rejected the credentials",
            hint=hint,
        )
    if status_code == 429:
        return errors.GatewayError(
            "rate_limited", "the upstream endpoint is rate limiting requests"
        )
    return errors.GatewayError(
        "engine_failed", f"upstream endpoint returned HTTP {status_code}"
    )


def _map_transport_error(exc: Exception, line: LineConfig) -> errors.GatewayError:
    if isinstance(exc, httpx.TimeoutException):
        return errors.GatewayError(
            "upstream_timeout", "the upstream endpoint did not answer in time"
        )
    if isinstance(exc, httpx.ConnectError):
        return errors.GatewayError(
            "engine_failed",
            "could not connect to the upstream endpoint",
            hint="check the configured base_url and that the engine is running",
        )
    return errors.GatewayError("engine_failed", "upstream request failed")


def post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str],
    timeout: float,
    line: LineConfig,
) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=timeout) as client:
            response = client.post(url, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise _map_transport_error(exc, line) from exc
    if response.status_code >= 400:
        raise _map_status(response.status_code, line)
    try:
        data = response.json()
    except ValueError as exc:
        raise errors.GatewayError(
            "engine_failed", "upstream endpoint returned a non-JSON response"
        ) from exc
    if not isinstance(data, dict):
        raise errors.GatewayError("engine_failed", "upstream endpoint returned an invalid body")
    return data


def stream_chat(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str],
    timeout: float,
    line: LineConfig,
) -> Iterator[dict[str, Any]]:
    """Yield canonical upstream SSE JSON objects; filters ``[DONE]`` frames."""
    try:
        with httpx.Client(timeout=timeout) as client:
            with client.stream("POST", url, json=payload, headers=headers) as response:
                if response.status_code >= 400:
                    raise _map_status(response.status_code, line)
                for raw in response.iter_lines():
                    if not raw:
                        continue
                    line_text = raw.strip()
                    if not line_text.startswith("data:"):
                        continue
                    data = line_text[len("data:") :].strip()
                    if not data or data == "[DONE]":
                        continue
                    try:
                        frame = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(frame, dict):
                        yield frame
    except httpx.HTTPError as exc:
        raise _map_transport_error(exc, line) from exc
