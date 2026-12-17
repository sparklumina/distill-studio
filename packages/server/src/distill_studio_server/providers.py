"""Provider listing and lightweight reachability probes.

Keys are read from the environment by name only. This module never returns a
key value, never logs one, and treats a missing key as a normal state (the
probe simply reports ``key_present: false``).
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from .errors import ApiError
from .settings import ProjectContext
from .util import tail_text

DEFAULT_PROBE_TIMEOUT = 10.0


def provider_list(ctx: ProjectContext) -> dict[str, Any]:
    providers: list[dict[str, Any]] = []
    for provider in ctx.providers():
        env_name = provider.get("api_key_env")
        key_present = bool(
            isinstance(env_name, str) and (ctx.environ.get(env_name) or "").strip()
        )
        roles = provider.get("roles") if isinstance(provider.get("roles"), list) else []
        providers.append(
            {
                "name": provider.get("name", ""),
                "base_url": provider.get("base_url", ""),
                "model": provider.get("model", ""),
                "api_key_env": env_name,
                "key_present": key_present,
                "roles": roles,
                "timeout_s": provider.get("timeout_s", 120),
                "concurrency": provider.get("concurrency", 4),
            }
        )
    return {"providers": providers}


def _resolve_probe(ctx: ProjectContext, body: dict[str, Any]) -> dict[str, Any]:
    name = body.get("name")
    if name is not None:
        if not isinstance(name, str):
            raise ApiError(400, "invalid_value", "`name` must be a string.", field_path="name")
        for provider in ctx.providers():
            if provider.get("name") == name:
                return provider
        raise ApiError(
            404,
            "not_found",
            f"Unknown provider {name!r}.",
            hint="List providers with GET /api/providers.",
        )
    base_url = body.get("base_url")
    if not isinstance(base_url, str) or not base_url.strip():
        raise ApiError(
            400,
            "invalid_value",
            "Provide either `name` or `base_url`.",
            hint="Send {name} for a configured provider, or {base_url, model, api_key_env}.",
            field_path="base_url",
        )
    return {
        "name": None,
        "base_url": base_url.strip(),
        "model": body.get("model"),
        "api_key_env": body.get("api_key_env"),
        "timeout_s": body.get("timeout_s", 120),
    }


def _expand(value: str | None, environ: dict[str, str]) -> str | None:
    if not value:
        return None
    text = value.strip()
    if text.startswith("${") and text.endswith("}"):
        return environ.get(text[2:-1]) or None
    return text


def check_provider(
    ctx: ProjectContext, body: dict[str, Any], *, timeout: float = DEFAULT_PROBE_TIMEOUT
) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_value", "The request body must be an object.")
    resolved = _resolve_probe(ctx, body)
    base_url = _expand(resolved.get("base_url"), ctx.environ)
    if not base_url:
        return {
            "name": resolved.get("name"),
            "key_present": False,
            "reachable": False,
            "error": {
                "kind": "network",
                "message": "The provider base_url is an unresolved environment reference.",
                "hint": "Export the referenced variable, or pass a literal base_url.",
            },
        }
    env_name = resolved.get("api_key_env")
    key_value = ctx.environ.get(str(env_name)) if env_name else None
    key_present = bool(key_value and str(key_value).strip())
    headers: dict[str, str] = {}
    if key_present and key_value:
        headers["Authorization"] = f"Bearer {key_value}"
    probe_timeout = min(
        timeout, float(resolved.get("timeout_s") or timeout)
    )
    url = base_url.rstrip("/") + "/models"
    started = time.monotonic()
    try:
        response = httpx.get(url, headers=headers, timeout=probe_timeout)
    except httpx.TimeoutException:
        return _failure(
            resolved,
            key_present,
            "timeout",
            f"The provider did not answer within {probe_timeout:g}s.",
            "Check the endpoint and network, or raise timeout_s.",
        )
    except httpx.HTTPError as exc:
        return _failure(
            resolved,
            key_present,
            "network",
            f"Cannot reach the provider: {type(exc).__name__}.",
            "Check base_url, DNS and the local network.",
            detail=tail_text(str(exc), 3),
        )
    latency_ms = int((time.monotonic() - started) * 1000)
    if response.status_code in (401, 403):
        return {
            "name": resolved.get("name"),
            "key_present": key_present,
            "reachable": True,
            "latency_ms": latency_ms,
            "error": {
                "kind": "auth",
                "message": f"The provider rejected the credentials (HTTP {response.status_code}).",
                "hint": "Check the key in the named environment variable and the provider's scope.",
            },
        }
    if response.status_code == 429:
        return {
            "name": resolved.get("name"),
            "key_present": key_present,
            "reachable": True,
            "latency_ms": latency_ms,
            "error": {
                "kind": "rate_limit",
                "message": "The provider rate-limited the probe.",
                "hint": "Lower concurrency or retry later.",
            },
        }
    if response.status_code >= 400:
        return {
            "name": resolved.get("name"),
            "key_present": key_present,
            "reachable": True,
            "latency_ms": latency_ms,
            "error": {
                "kind": "unknown",
                "message": f"The provider answered HTTP {response.status_code}.",
                "hint": "Confirm the base_url points at an OpenAI-compatible API root.",
            },
        }
    model_echo: str | None = None
    try:
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, list) and data and isinstance(data[0], dict):
            model_echo = data[0].get("id")
    except ValueError:
        model_echo = None
    return {
        "name": resolved.get("name"),
        "key_present": key_present,
        "reachable": True,
        "latency_ms": latency_ms,
        "model_echo": model_echo,
        "model": resolved.get("model"),
    }


def _failure(
    resolved: dict[str, Any],
    key_present: bool,
    kind: str,
    message: str,
    hint: str,
    *,
    detail: str | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"kind": kind, "message": message, "hint": hint}
    if detail:
        error["detail"] = detail
    return {
        "name": resolved.get("name"),
        "key_present": key_present,
        "reachable": False,
        "error": error,
    }


def env_reference_names(ctx: ProjectContext) -> list[str]:
    """Names of environment variables referenced by the provider list."""
    names: list[str] = []
    for provider in ctx.providers():
        for key in ("base_url", "model"):
            value = provider.get(key)
            if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
                names.append(value[2:-1])
        env_name = provider.get("api_key_env")
        if isinstance(env_name, str):
            names.append(env_name)
    return names


__all__ = ["check_provider", "env_reference_names", "provider_list"]
