"""Studio-side proxy for the inference gateway HTTP contract.

The browser never holds an admin key: this module reads it from ``keys.json``
and calls the gateway's admin endpoints. Every response is normalised so the
configured lines are always present, with ``reachable: false`` and
``status: "unknown"`` when the gateway is down.

It also forwards the two public generation endpoints behind the Studio origin
(``/api/inference/proxy/v1/...``) so the Playground works without CORS. Only the
allowlisted paths are forwarded, the target is always the configured gateway,
and the caller's bearer key is passed through untouched: the Studio process
never parses, logs or stores it.
"""

from __future__ import annotations

import hashlib
import logging
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from .checkpoints import (
    candidate_dir,
    checkpoint_fingerprint,
    is_available_ckpt,
    looks_temporary,
)
from .configgen import load_keys
from .errors import ApiError
from .settings import ProjectContext
from .util import SAFE_COMPONENT

logger = logging.getLogger("distill_studio_server")

HEALTH_TIMEOUT = 1.0
ADMIN_TIMEOUT = 15.0
CANDIDATE_MARKERS = ("ckpt", "config.json", "ckpt.json")

# ------------------------------------------------------------- browser proxy

PROXY_PREFIX = "/api/inference/proxy"
PROXY_PATHS = ("/v1/infer", "/v1/chat/completions")
DEFAULT_PROXY_TIMEOUT_S = 120.0
PROXY_TIMEOUT_ENV = "DISTILL_STUDIO_PROXY_TIMEOUT_S"
# Only the credential headers plus the content negotiation the gateway
# understands are forwarded. Everything else (cookies, Studio token headers,
# forwarding headers) stays at the Studio boundary.
FORWARDED_REQUEST_HEADERS = ("authorization", "x-api-key", "content-type", "accept", "x-request-id")
PASSED_RESPONSE_HEADERS = ("x-request-id", "content-type")
PROXY_MAX_BODY_BYTES = 8 * 1024 * 1024


def _line_state(ctx: ProjectContext) -> dict[str, Any]:
    lines = ctx.line_payloads()
    return {
        "gateway_base": ctx.gateway_base,
        "reachable": False,
        "lines": [
            {
                "name": line["name"],
                "mode": line["mode"],
                "status": "unknown",
                "model_name": line["model_name"],
                "model": line.get("model") or line["model_name"],
                "sha": None,
                "ckpt_path": None,
                "pointer_source": "initial",
                "defaults": line["defaults"],
                "gpu": line.get("gpu"),
                "port": line.get("vllm_port"),
                "base_url": line.get("base_url"),
                "detail": None,
                "last_error": None,
                "last_switch_at": None,
                "auto_update": False,
                "candidates_count": _candidates_count(ctx, line),
                "active": line["is_default"],
            }
            for line in lines
        ],
    }


def _candidate_dirs(ctx: ProjectContext, line: dict[str, Any]) -> list[Path]:
    """Run directories under ``ckpt_root`` that may hold a checkpoint.

    The rules match the gateway scanner: immediate subdirectories only, names
    starting with ``.`` or looking temporary are skipped, symlinks that resolve
    outside the root are rejected, and an entry qualifies when it has a nested
    ``ckpt`` directory or a checkpoint marker file. Completeness (config plus
    weights) is reported per item through ``available``/``note``.
    """
    root = candidates_root(ctx, line)
    if root is None or not root.is_dir():
        return []
    try:
        resolved_root = root.resolve()
        entries = sorted(root.iterdir(), key=lambda entry: entry.name)
    except OSError:
        return []
    found: list[Path] = []
    for entry in entries:
        if not entry.is_dir() or looks_temporary(entry.name):
            continue
        try:
            resolved_entry = entry.resolve()
        except OSError:
            continue
        if resolved_root not in resolved_entry.parents:
            continue
        if _is_candidate(entry):
            found.append(entry)
    return found


def _is_candidate(directory: Path) -> bool:
    if (directory / "ckpt").is_dir():
        return True
    return any((directory / marker).exists() for marker in CANDIDATE_MARKERS)


def _candidates_count(ctx: ProjectContext, line: dict[str, Any]) -> int:
    try:
        return len(_candidate_dirs(ctx, line))
    except OSError:  # pragma: no cover - defensive
        return 0


def candidates_root(ctx: ProjectContext, line: dict[str, Any]) -> Path | None:
    root = line.get("ckpt_root")
    if not root:
        return None
    path = Path(root)
    return path if path.is_absolute() else (ctx.config_dir / path).resolve()


def directory_sha(directory: Path) -> str:
    """The gateway's checkpoint identity for ``directory``.

    Delegates to the shared :func:`checkpoint_fingerprint` so a candidate's
    ``sha`` is directly comparable with the ``sha`` in ``/health``. A
    ``sha.txt`` shipped next to the weights is informational only; timestamps
    are not part of the identity.
    """
    return checkpoint_fingerprint(directory)


def _directory_bytes(directory: Path) -> int:
    total = 0
    try:
        for entry in directory.rglob("*"):
            if entry.is_file():
                try:
                    total += entry.stat().st_size
                except OSError:
                    continue
    except OSError:  # pragma: no cover - defensive
        return total
    return total


def _gateway_health(ctx: ProjectContext) -> dict[str, Any] | None:
    try:
        response = httpx.get(f"{ctx.gateway_base}/health", timeout=HEALTH_TIMEOUT)
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def _gateway_models(ctx: ProjectContext) -> list[dict[str, Any]]:
    try:
        response = httpx.get(f"{ctx.gateway_base}/v1/models", timeout=HEALTH_TIMEOUT)
    except httpx.HTTPError:
        return []
    if response.status_code != 200:
        return []
    try:
        payload = response.json()
    except ValueError:
        return []
    data = payload.get("data") if isinstance(payload, dict) else None
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []


def _health_lines(health: dict[str, Any]) -> dict[str, dict[str, Any]]:
    items = health.get("lines")
    if not isinstance(items, list):
        return {}
    return {
        str(item.get("name")): item
        for item in items
        if isinstance(item, dict) and item.get("name")
    }


def combined_lines(ctx: ProjectContext) -> dict[str, Any]:
    """Aggregate gateway ``/health`` and ``/v1/models`` over configured lines."""
    payload = _line_state(ctx)
    health = _gateway_health(ctx)
    models = _gateway_models(ctx)
    if health is None:
        return payload
    remote = _health_lines(health)
    models_by_line = {}
    for item in models:
        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
        line_name = meta.get("line") or item.get("id")
        if line_name:
            models_by_line[str(line_name)] = item
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in payload["lines"]:
        name = line["name"]
        seen.add(name)
        remote_line = remote.get(name) or {}
        model_entry = models_by_line.get(name) or {}
        model_meta = model_entry.get("meta") if isinstance(model_entry.get("meta"), dict) else {}
        merged.append(
            {
                **line,
                "status": remote_line.get("status", "unknown"),
                "mode": remote_line.get("mode", line["mode"]),
                "model_name": remote_line.get("model_name", line["model_name"]),
                "model": remote_line.get("model") or model_entry.get("id") or line["model"],
                "sha": remote_line.get("sha") or model_meta.get("sha"),
                "ckpt_path": remote_line.get("ckpt_path") or model_meta.get("ckpt_path"),
                "pointer_source": remote_line.get("pointer_source")
                or model_meta.get("pointer_source")
                or line["pointer_source"],
                "defaults": remote_line.get("defaults") or line["defaults"],
                "gpu": remote_line.get("gpu", line.get("gpu")),
                "port": remote_line.get("port", line.get("port")),
                "base_url": remote_line.get("base_url", line.get("base_url")),
                "detail": remote_line.get("detail"),
                "last_error": remote_line.get("last_error"),
                "last_switch_at": remote_line.get("last_switch_at"),
                "auto_update": bool(remote_line.get("auto_update", line["auto_update"])),
            }
        )
    for name, remote_line in remote.items():
        if name in seen:
            continue
        merged.append(
            {
                "name": name,
                "mode": remote_line.get("mode", "unknown"),
                "status": remote_line.get("status", "unknown"),
                "model_name": remote_line.get("model_name"),
                "model": remote_line.get("model"),
                "sha": remote_line.get("sha"),
                "ckpt_path": remote_line.get("ckpt_path"),
                "pointer_source": remote_line.get("pointer_source"),
                "defaults": remote_line.get("defaults") or {},
                "gpu": remote_line.get("gpu"),
                "port": remote_line.get("port"),
                "base_url": remote_line.get("base_url"),
                "detail": remote_line.get("detail"),
                "last_error": remote_line.get("last_error"),
                "last_switch_at": remote_line.get("last_switch_at"),
                "auto_update": bool(remote_line.get("auto_update")),
                "candidates_count": 0,
                "active": False,
            }
        )
    payload["reachable"] = True
    payload["lines"] = merged
    return payload


def health_probe(ctx: ProjectContext, timeout: float = 0.5) -> dict[str, Any] | None:
    """Short gateway probe used by ``/api/health``."""
    try:
        response = httpx.get(f"{ctx.gateway_base}/health", timeout=timeout)
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    lines = payload.get("lines") if isinstance(payload.get("lines"), list) else []
    online = sum(1 for item in lines if isinstance(item, dict) and item.get("status") == "online")
    return {"reachable": True, "lines_online": online, "lines_total": len(lines)}


def _candidate_note(ckpt: Path, available: bool) -> str | None:
    if not (ckpt / "config.json").is_file():
        return "no config.json"
    if not available:
        return "no weights"
    return None


def _is_current(ckpt: Path, sha: str, current_sha: Any, current_path: Any) -> bool:
    if current_sha and sha == str(current_sha):
        return True
    if isinstance(current_path, str) and current_path:
        try:
            return os.path.realpath(ckpt) == os.path.realpath(current_path)
        except OSError:  # pragma: no cover - defensive
            return False
    return False


def line_candidates(ctx: ProjectContext, name: str) -> dict[str, Any]:
    if not SAFE_COMPONENT.match(name):
        raise ApiError(400, "invalid_value", "Invalid line name.", field_path="name")
    line = ctx.line(name)
    if line is None:
        raise ApiError(
            404, "not_found", f"Unknown inference line {name!r}."
        )
    root = candidates_root(ctx, line)
    current = _health_lines(_gateway_health(ctx) or {}).get(name, {})
    current_sha = current.get("sha")
    current_path = current.get("ckpt_path")
    items: list[dict[str, Any]] = []
    if root is not None and root.is_dir():
        for directory in _candidate_dirs(ctx, line):
            ckpt = candidate_dir(directory)
            sha = checkpoint_fingerprint(ckpt)
            available = is_available_ckpt(ckpt)
            items.append(
                {
                    "name": directory.name,
                    "path": str(ckpt),
                    "sha": sha,
                    "created_at": _mtime_iso(directory),
                    "run_id": directory.name if directory.name.startswith("run-") else None,
                    "bytes": _directory_bytes(ckpt),
                    "is_current": _is_current(ckpt, sha, current_sha, current_path),
                    "available": available,
                    "note": _candidate_note(ckpt, available),
                }
            )
    return {"ckpt_root": str(root) if root is not None else line.get("ckpt_root"), "items": items}


def _mtime_iso(path: Path) -> str | None:
    import datetime as _dt

    try:
        stamp = path.stat().st_mtime
    except OSError:
        return None
    return (
        _dt.datetime.fromtimestamp(stamp, _dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _admin_key(ctx: ProjectContext) -> str:
    records = load_keys(ctx.keys_path)
    record = records.get("admin")
    if record is None or not isinstance(record.get("key"), str):
        raise ApiError(
            409,
            "keys_missing",
            "No admin key is configured, so the gateway admin API cannot be called.",
            hint="Generate the service configuration (POST /api/config/generate-service) first.",
        )
    return str(record["key"])


def _admin_call(ctx: ProjectContext, path: str, body: dict[str, Any]) -> dict[str, Any]:
    key = _admin_key(ctx)
    try:
        response = httpx.post(
            f"{ctx.gateway_base}{path}",
            json=body,
            headers={"Authorization": f"Bearer {key}"},
            timeout=ADMIN_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise ApiError(
            503,
            "engine_failed",
            "The inference gateway is unreachable.",
            hint="Start the gateway (distill-studio gateway) and retry.",
            extra={"detail": type(exc).__name__},
        ) from exc
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if response.status_code >= 400:
        error = payload.get("error") if isinstance(payload, dict) else None
        if isinstance(error, dict) and error.get("message"):
            raise ApiError(
                response.status_code if response.status_code >= 400 else 502,
                error.get("code", "engine_failed"),
                str(error["message"]),
                hint=error.get("hint"),
                extra=(
                    {"previous": payload.get("previous"), "rolled_back": True}
                    if payload.get("rolled_back")
                    else None
                ),
            )
        raise ApiError(
            503,
            "engine_failed",
            f"The gateway rejected the request (HTTP {response.status_code}).",
            hint="Check the gateway log and retry.",
        )
    if not isinstance(payload, dict):
        raise ApiError(503, "engine_failed", "The gateway returned an unexpected response.")
    return payload


def switch_line(ctx: ProjectContext, name: str, body: dict[str, Any]) -> dict[str, Any]:
    if not SAFE_COMPONENT.match(name):
        raise ApiError(400, "invalid_value", "Invalid line name.", field_path="name")
    candidate = body.get("candidate")
    path = body.get("path")
    if candidate is None and path is None:
        raise ApiError(
            400,
            "invalid_value",
            "Provide `candidate` or `path`.",
            hint="List candidates with GET /api/inference/lines/{name}/candidates.",
        )
    payload: dict[str, Any] = {"line": name}
    if isinstance(candidate, str) and candidate:
        if not SAFE_COMPONENT.match(candidate):
            raise ApiError(400, "invalid_value", "Invalid candidate name.", field_path="candidate")
        payload["candidate"] = candidate
    if isinstance(path, str) and path:
        root = candidates_root(ctx, ctx.line(name) or {})
        resolved = Path(path)
        if not resolved.is_absolute():
            # Relative paths are relative to the checkpoint root, exactly like
            # the gateway's supervisor; resolving them against the config
            # directory would reject ``run-123/ckpt`` even though it is inside
            # the root.
            base = root.resolve() if root is not None else ctx.config_dir
            resolved = (base / path).resolve()
        else:
            resolved = resolved.resolve()
        if root is not None:
            try:
                resolved.relative_to(root.resolve())
            except ValueError as exc:
                raise ApiError(
                    400,
                    "invalid_value",
                    "The checkpoint path escapes ckpt_root.",
                    field_path="path",
                ) from exc
        payload["path"] = str(resolved)
    return _admin_call(ctx, "/v1/admin/switch", payload)


def reload_line(ctx: ProjectContext, name: str) -> dict[str, Any]:
    if not SAFE_COMPONENT.match(name):
        raise ApiError(400, "invalid_value", "Invalid line name.", field_path="name")
    return _admin_call(ctx, "/v1/admin/reload", {"line": name})


def auto_update_line(ctx: ProjectContext, name: str, body: dict[str, Any]) -> dict[str, Any]:
    if not SAFE_COMPONENT.match(name):
        raise ApiError(400, "invalid_value", "Invalid line name.", field_path="name")
    enabled = body.get("enabled")
    if not isinstance(enabled, bool):
        raise ApiError(
            400, "invalid_value", "`enabled` must be a boolean.", field_path="enabled"
        )
    return _admin_call(ctx, "/v1/admin/auto-update", {"line": name, "enabled": enabled})


def read_keys_summary(ctx: ProjectContext) -> dict[str, Any]:
    """Keys existence and fingerprints only; never the plaintext."""
    if not ctx.keys_path.is_file():
        return {"exists": False, "keys": {}}
    records = load_keys(ctx.keys_path)
    return {
        "exists": True,
        "keys": {
            name: {
                "scopes": record.get("scopes", []),
                "fingerprint": hashlib.sha256(str(record.get("key", "")).encode()).hexdigest()[:12],
            }
            for name, record in records.items()
        },
    }


# ------------------------------------------------------------ browser proxy


def proxy_path(path: str) -> str | None:
    """The gateway path for a Studio proxy request, or ``None`` when refused.

    Only the two generation endpoints are accepted. Any admin path, traversal
    segment, duplicated slash or suffix falls through to ``None`` so the route
    can answer 404 instead of forwarding it.
    """
    if not path.startswith(PROXY_PREFIX):
        return None
    suffix = path[len(PROXY_PREFIX) :]
    if suffix in PROXY_PATHS:
        return suffix
    return None


def proxy_target(ctx: ProjectContext, path: str) -> str | None:
    """Absolute gateway URL for an allowlisted proxy path."""
    gateway_path = proxy_path(path)
    if gateway_path is None:
        return None
    return f"{ctx.gateway_base}{gateway_path}"


def proxy_timeout(environ: Mapping[str, str] | None = None) -> float:
    """Generous generation timeout, optionally overridden by environment."""
    source = os.environ if environ is None else environ
    raw = source.get(PROXY_TIMEOUT_ENV, "").strip()
    if raw:
        try:
            value = float(raw)
        except ValueError:
            value = 0.0
        if value > 0:
            return value
    return DEFAULT_PROXY_TIMEOUT_S


def _forward_headers(headers: Mapping[str, str]) -> dict[str, str]:
    """Request headers copied to the gateway; nothing else leaves Studio."""
    forwarded: dict[str, str] = {}
    for name in FORWARDED_REQUEST_HEADERS:
        value = headers.get(name)
        if value:
            forwarded[name] = value
    return forwarded


def forward_generation(
    ctx: ProjectContext,
    path: str,
    *,
    body: bytes,
    headers: Mapping[str, str],
    environ: Mapping[str, str] | None = None,
) -> tuple[int, bytes, dict[str, str]]:
    """POST the browser body to the gateway and return its raw answer.

    ``body`` is forwarded byte for byte so the gateway sees exactly what the
    browser composed. The bearer key travels in ``headers`` only; it is never
    logged, echoed or persisted here. A transport failure becomes a readable
    ``502 gateway_unreachable`` envelope.
    """
    target = proxy_target(ctx, path)
    if target is None:
        raise ApiError(404, "not_found", "No proxy route matches this path.")
    timeout = proxy_timeout(environ if environ is not None else ctx.environ)
    try:
        response = httpx.post(
            target,
            content=body,
            headers=_forward_headers(headers),
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        logger.warning(
            "inference proxy could not reach the gateway for %s (%s)",
            path,
            type(exc).__name__,
        )
        raise ApiError(
            502,
            "gateway_unreachable",
            "The inference gateway is not reachable from the Studio server.",
            hint="Start the gateway (distill-studio gateway) and retry.",
            extra={"gateway_base": ctx.gateway_base},
        ) from None
    passed = {
        name: value
        for name, value in ((name, response.headers.get(name)) for name in PASSED_RESPONSE_HEADERS)
        if value
    }
    return response.status_code, response.content, passed


__all__ = [
    "auto_update_line",
    "candidates_root",
    "combined_lines",
    "directory_sha",
    "forward_generation",
    "health_probe",
    "line_candidates",
    "proxy_target",
    "read_keys_summary",
    "reload_line",
    "switch_line",
]
