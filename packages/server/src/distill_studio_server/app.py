"""FastAPI application factory and the Studio HTTP API.

Everything under ``/api`` returns the documented payloads or the unified error
envelope. Static hosting serves the built web app from ``service.static_dir``
and never shadows ``/api`` routes.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

from . import __version__, catalog, configgen, data_ops, doctor, inference_proxy, providers
from .authorization import Authorizer, Deny, LocalAuthorizer
from .command_check import command_check
from .errors import ApiError, error_response, install_error_handlers
from .logging_setup import configure_logging, ring_buffer
from .runner import RunManager
from .settings import ProjectContext
from .store import LineageStore, UiStateStore
from .util import (
    SAFE_COMPONENT,
    UnsafePath,
    check_component,
    parse_log_line,
    read_lines_tail,
    safe_join,
    utc_now,
)
from .wizard import update_wizard, wizard_payload

logger = logging.getLogger("distill_studio_server")

MAX_BODY_BYTES = 10 * 1024 * 1024
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
UPLOAD_PATHS = ("/api/data/validate", "/api/data/versions")
TAIL_LIMIT = 2000


class _PayloadTooLarge(Exception):
    pass


class BodySizeLimitMiddleware:
    """Reject oversized request bodies for API routes, including chunked ones."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if not path.startswith("/api"):
            await self.app(scope, receive, send)
            return
        limit = MAX_UPLOAD_BYTES if path.startswith(UPLOAD_PATHS) else MAX_BODY_BYTES
        headers = Headers(scope=scope)
        declared = headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > limit:
                    await _send_too_large(send)
                    return
            except ValueError:
                pass
        received = 0
        started = False

        async def limited_receive() -> Any:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _PayloadTooLarge
            return message

        async def tracking_send(message: Any) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _PayloadTooLarge:
            if not started:
                await _send_too_large(send)


async def _send_too_large(send: Any) -> None:
    body = json.dumps(
        {
            "error": {
                "code": "payload_too_large",
                "message": "The request body is too large.",
                "hint": "Reduce the payload size; uploads are capped at 50 MB.",
            }
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [(b"content-type", b"application/json")],
        }
    )
    await send({"type": "http.response.body", "body": body})


class AuthMiddleware:
    """Apply the pluggable authorizer to ``/api/*`` except ``/api/health``."""

    def __init__(self, app: Any, authorizer: Authorizer) -> None:
        self.app = app
        self.authorizer = authorizer

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return
        if not path.startswith("/api") or path == "/api/health":
            await self.app(scope, receive, send)
            return
        from starlette.requests import Request as StarletteRequest

        request = StarletteRequest(scope, receive)
        decision = self.authorizer.authorize(request)
        if isinstance(decision, Deny):
            response = error_response(
                401,
                "unauthorized",
                "A valid API token is required.",
                hint="Send Authorization: Bearer <DISTILL_API_TOKEN> or X-API-Token.",
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def _ctx(request: Request) -> ProjectContext:
    return request.app.state.ctx


def _store(request: Request) -> LineageStore:
    return request.app.state.store


def _ui(request: Request) -> UiStateStore:
    return request.app.state.ui


def _runner(request: Request) -> RunManager:
    return request.app.state.runner


def _display_path(ctx: ProjectContext, path: Path) -> str:
    try:
        return path.resolve().relative_to(ctx.config_dir.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


def _config_sha(text: str) -> str:
    return configgen.config_sha(text)


# ---------------------------------------------------------------------- meta


def build_meta(
    ctx: ProjectContext, state: UiStateStore, manager: RunManager | None = None
) -> dict[str, Any]:
    wizard = wizard_payload(ctx, state)
    lines = [
        {
            "name": line["name"],
            "mode": line["mode"],
            "model_name": line["model_name"],
            "is_default": line["is_default"],
            "defaults": line["defaults"],
        }
        for line in ctx.line_payloads()
    ]
    synthesize = ctx.synthesize_enabled()
    commands = {
        "serve": f"distill-studio serve -c {ctx.config_path.name}",
        "gateway": "distill-studio gateway -c " + ctx.config_path.name,
        "doctor": f"distill-studio doctor -c {ctx.config_path.name}",
    }
    embed: dict[str, Any] = {"mode": False}
    if ctx.domain_pack.is_dir():
        embed["domain_label"] = ctx.domain_pack.name
    active = _active_run_payload(ctx, manager)
    return {
        "project": {
            "name": ctx.project_name,
            "config_path": str(ctx.config_path),
            "version": ctx.schema_version,
        },
        "version": ctx.schema_version,
        "stages": ctx.stages(),
        "model_lines": lines,
        "wizard": {
            "status": wizard["status"],
            "current_step": wizard.get("current_step"),
            "completed_steps": wizard["completed_steps"],
            "skipped_steps": wizard["skipped_steps"],
            "has_service_config": wizard["has_service_config"],
            "has_keys": wizard["has_keys"],
        },
        "gateway_base": ctx.gateway_base,
        "api_base": "/api",
        "web": ctx.resolve_static_dir().payload(),
        "templates": catalog.templates(ctx),
        "presets": [
            {
                "id": preset["id"],
                "display_name": preset.get("display_name", preset["id"]),
                "family": preset.get("family"),
                "params_b": preset.get("params_b"),
                "license": preset.get("license"),
                "license_verified": bool(preset.get("license_verified", False)),
                "license_display": preset.get("license_display"),
                **(
                    {"license_name": preset["license_name"]}
                    if preset.get("license_name")
                    else {}
                ),
                "recommended_for": preset.get("recommended_for", ""),
                "default_recipe": preset.get("default_recipe", {}),
                "present": preset["present"],
                "present_partial": preset["present_partial"],
                "target_dir": preset["target_dir"],
            }
            for preset in catalog.presets(ctx)
        ],
        "gates": ctx.gates(),
        "capabilities": {
            "synthesize": synthesize,
            "cloud_providers": bool(ctx.providers()),
            "embed": False,
            "theme": False,
            "api_token_required": ctx.api_token_required,
        },
        "commands": commands,
        "active_run": active,
        "embed": embed,
        "generated_at": utc_now(),
    }


def _active_run_payload(
    ctx: ProjectContext, manager: RunManager | None = None
) -> dict[str, Any] | None:
    if manager is not None:
        active = manager.active_run()
        if active is not None:
            return active
    return LineageStore(ctx).active_run()


def _wizard_status(ctx: ProjectContext) -> str:
    return wizard_payload(ctx, UiStateStore(ctx))["status"]


def _next_action(
    ctx: ProjectContext,
    *,
    versions: list[dict[str, Any]],
    runs: list[dict[str, Any]],
    latest_eval: dict[str, Any] | None,
) -> dict[str, str]:
    wizard_status = _wizard_status(ctx)
    if not versions:
        if wizard_status != "done":
            return {
                "id": "resume_wizard",
                "title": "Finish the setup wizard",
                "reason": "No data version exists yet.",
                "target": "/wizard",
                "label": "Open the wizard",
            }
        return {
            "id": "import_data",
            "title": "Import your data",
            "reason": "The project has no frozen data version yet.",
            "target": "/data",
            "label": "Import data",
        }
    if not runs:
        return {
            "id": "start_run",
            "title": "Start the first run",
            "reason": "Data is ready but no pipeline run has started.",
            "target": "/train",
            "label": "Start a run",
        }
    latest = runs[0]
    if latest.get("status") == "failed":
        if wizard_status != "done":
            return {
                "id": "resume_wizard",
                "title": "Resume the setup wizard",
                "reason": "The latest run failed while the wizard was unfinished.",
                "target": "/wizard",
                "label": "Resume the wizard",
            }
        return {
            "id": "view_failures",
            "title": "Inspect the failed run",
            "reason": "The latest run did not finish successfully.",
            "target": f"/train?run={latest['id']}",
            "label": "View the run",
        }
    verdict = (latest_eval or {}).get("verdict")
    if verdict == "fail":
        return {
            "id": "view_failures",
            "title": "Review failing samples",
            "reason": "The latest evaluation did not pass its gates.",
            "target": f"/eval?run={latest['id']}",
            "label": "View failures",
        }
    if verdict == "pass":
        return {
            "id": "open_playground",
            "title": "Try the served model",
            "reason": "The latest evaluation passed its gates.",
            "target": "/playground",
            "label": "Open Playground",
        }
    return {
        "id": "view_report",
        "title": "Read the run report",
        "reason": "The latest run finished; its report is available.",
        "target": f"/reports?id={latest['id']}",
        "label": "Open the report",
    }


def build_overview(
    ctx: ProjectContext, store: LineageStore, manager: RunManager | None = None
) -> dict[str, Any]:
    versions = store.list_versions()
    runs = store.list_runs()
    evals = store.list_evals()
    latest_eval = evals[0] if evals else None
    latest_run: dict[str, Any] | None = None
    if runs:
        latest = runs[0]
        pending = manager.pending(latest["id"]) if manager is not None else None
        detail = store.run_detail(latest["id"], pending=pending)
        if detail is not None:
            report_id = None
            for report in store.list_reports():
                if report["run_id"] == latest["id"]:
                    report_id = report["id"]
                    break
            latest_run = {
                **latest,
                "stages": detail["stages"],
                "artifacts_tail": [
                    {"name": item["name"], "sha": item["sha"], "path": item["path"]}
                    for item in detail["artifacts"][-3:]
                ],
                "report_id": report_id,
            }
    conclusion: dict[str, Any] = {}
    if latest_eval is not None:
        detail = store.eval_detail(latest_eval["run_id"]) or {}
        conclusion = {
            "headline": _conclusion_headline(detail),
            "verdict": detail.get("verdict"),
            "baseline_run_id": detail.get("baseline_run_id"),
            "delta_pp": detail.get("delta_pp"),
            "comparable": detail.get("comparable"),
            "summary": detail.get("verdict_reason"),
        }
    gateway = inference_proxy.health_probe(ctx)
    health: dict[str, Any] = {
        "api": "ok",
        "config_valid": ctx.valid,
        "providers_count": len(ctx.providers()),
        "disk_free_bytes": _disk_free(ctx.work_root),
        "device": _device(ctx),
    }
    if gateway is not None:
        health["gateway"] = gateway
    return {
        "project": {
            "name": ctx.project_name,
            "template": _raw_project_field(ctx, "template"),
            "description": _raw_project_field(ctx, "description"),
        },
        "latest_data_version": store.version_lite(versions[0]) if versions else None,
        "data_versions_count": len(versions),
        "latest_run": latest_run,
        "next_action": _next_action(
            ctx, versions=versions, runs=runs, latest_eval=latest_eval
        ),
        "recent_runs": runs[:5],
        "recent_versions": [store.version_lite(item) for item in versions[:3]],
        "conclusion": conclusion,
        "synthesize": {"enabled": ctx.synthesize_enabled()},
        "health": health,
        "generated_at": utc_now(),
    }


def _raw_project_field(ctx: ProjectContext, field: str) -> str | None:
    raw = ctx.raw.get("project")
    if isinstance(raw, dict):
        value = raw.get(field)
        return value if isinstance(value, str) else None
    return None


def _conclusion_headline(detail: dict[str, Any]) -> str:
    verdict = detail.get("verdict")
    if verdict == "pass":
        return "All gates passed"
    if verdict == "fail":
        return "Some gates did not pass"
    if verdict == "partial":
        return "Results are incomplete"
    return "No verdict recorded"


def _disk_free(path: Path) -> int | None:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:  # pragma: no cover - defensive
        return None


def _device(ctx: ProjectContext) -> str:
    adapter = None
    if ctx.config is not None:
        adapter = ctx.config.training.adapter
    elif isinstance(ctx.raw.get("training"), dict):
        adapter = ctx.raw["training"].get("adapter")
    if adapter == "mock":
        return "mock"
    lines = ctx.line_payloads()
    if any(line.get("gpu") is not None for line in lines):
        return "gpu"
    return "cpu"


# ----------------------------------------------------------------------- app


def create_app(
    config_path: str | os.PathLike[str],
    *,
    authorizer: Authorizer | None = None,
    apply: bool = False,
    environ: dict[str, str] | None = None,
    runner: RunManager | None = None,
    static_dir: str | os.PathLike[str] | None = None,
) -> FastAPI:
    """Build the Studio app for one project configuration.

    ``static_dir`` is the explicit ``--static-dir`` override; when omitted the
    server falls back to the environment, the configuration and auto-detect
    (see :meth:`ProjectContext.resolve_static_dir`).
    """
    configure_logging()
    ctx = ProjectContext(config_path, apply=apply, environ=environ, static_dir=static_dir)
    store = LineageStore(ctx)
    state = UiStateStore(ctx)
    manager = runner or RunManager(ctx)
    logger.info(
        "Studio API initialised for project %r (config_valid=%s, apply=%s)",
        ctx.project_name,
        ctx.valid,
        apply,
    )
    app = FastAPI(
        title="Distill Studio API",
        version=__version__,
        description="Local API for the Distill Studio workbench.",
    )
    app.state.ctx = ctx
    app.state.store = store
    app.state.ui = state
    app.state.runner = manager
    app.state.apply = apply
    app.state.authorizer = authorizer or LocalAuthorizer(
        token=ctx.environ.get("DISTILL_API_TOKEN")
    )

    install_error_handlers(app)
    app.add_middleware(BodySizeLimitMiddleware)
    app.add_middleware(AuthMiddleware, authorizer=app.state.authorizer)

    origins = _cors_origins(ctx)
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-API-Token"],
        )

    _register_api(app, ctx, store, state, manager)
    _register_static(app, ctx)
    return app


def _cors_origins(ctx: ProjectContext) -> list[str]:
    value = None
    if ctx.config is not None:
        value = ctx.config.inference.cors_origins
    elif isinstance(ctx.raw.get("inference"), dict):
        value = ctx.raw["inference"].get("cors_origins")
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


def _register_api(
    app: FastAPI,
    ctx: ProjectContext,
    store: LineageStore,
    state: UiStateStore,
    manager: RunManager,
) -> None:
    @app.get("/api/health")
    def health(request: Request) -> dict[str, Any]:
        work_root = ctx.work_root
        writable = _is_writable(work_root)
        payload: dict[str, Any] = {
            "status": "ok",
            "version": __version__,
            "config_valid": ctx.valid,
            "config_path": str(ctx.config_path),
            "api_token_required": ctx.api_token_required,
            "work_root": {"path": str(work_root), "writable": writable},
            "state_store": state.state_status(),
        }
        gateway = inference_proxy.health_probe(ctx)
        if gateway is not None:
            payload["gateway"] = gateway
        else:
            payload["gateway"] = {"reachable": False}
        return payload

    @app.get("/api/meta")
    def meta(request: Request) -> dict[str, Any]:
        return build_meta(ctx, state, manager)

    @app.get("/api/overview")
    def overview(request: Request) -> dict[str, Any]:
        return build_overview(ctx, store, manager)

    # ---------------------------------------------------------------- data

    @app.get("/api/data/versions")
    def data_versions(request: Request) -> dict[str, Any]:
        return {"versions": store.list_versions()}

    @app.get("/api/data/versions/{version_id}")
    def data_version(version_id: str, request: Request) -> dict[str, Any]:
        check_component(version_id, field="version_id")
        payload = store.get_version(version_id)
        if payload is None:
            raise ApiError(
                404,
                "not_found",
                f"Data version {version_id!r} does not exist.",
                hint="List versions with GET /api/data/versions.",
            )
        return payload

    @app.get("/api/data/versions/{version_id}/guards")
    def data_guards(version_id: str, request: Request) -> dict[str, Any]:
        check_component(version_id, field="version_id")
        if store.get_version(version_id) is None:
            raise _not_found(f"Data version {version_id!r} does not exist.")
        guards, summary = store.guards(version_id)
        return {"items": guards, "summary": summary}

    @app.get("/api/data/versions/{version_id}/samples")
    def data_samples(
        version_id: str,
        request: Request,
        split: str = "train",
        offset: int = 0,
        limit: int = 20,
        q: str | None = None,
    ) -> dict[str, Any]:
        check_component(version_id, field="version_id")
        if split not in ("train", "heldout", "corpus"):
            raise ApiError(
                400,
                "invalid_value",
                "Invalid split.",
                field_path="split",
                hint="Use train, heldout or corpus.",
            )
        if offset < 0 or limit < 0 or limit > 500:
            raise ApiError(
                400,
                "invalid_value",
                "offset and limit must be within range.",
                field_path="limit",
            )
        payload = store.samples(version_id, split, offset, limit, q)
        if payload is None:
            raise _not_found(f"Data version {version_id!r} does not exist.")
        return payload

    @app.get("/api/data/versions/{version_id}/diff")
    def data_diff(version_id: str, request: Request, against: str) -> dict[str, Any]:
        check_component(version_id, field="version_id")
        check_component(against, field="against")
        payload = store.diff(version_id, against)
        if payload is None:
            raise _not_found("One of the compared data versions does not exist.")
        return payload

    @app.post("/api/data/validate")
    def data_validate(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return data_ops.validate_data(ctx, body or {})

    @app.post("/api/data/versions")
    def data_freeze(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = data_ops.freeze_version(ctx, body or {})
        return payload

    # ---------------------------------------------------------------- runs

    @app.get("/api/runs")
    def runs_list(request: Request) -> dict[str, Any]:
        runs = store.list_runs()
        known = {run["id"] for run in runs}
        for run_id in manager.recent():
            if run_id in known or store.run_exists(run_id):
                continue
            lite = manager.pending_lite(run_id)
            if lite is not None:
                runs.insert(0, lite)
        return {"runs": runs}

    @app.post("/api/runs")
    def runs_create(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return manager.start_run(body or {})

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: str, request: Request) -> dict[str, Any]:
        check_component(run_id, field="run_id")
        payload = store.run_detail(run_id, pending=manager.pending(run_id))
        if payload is None:
            raise _not_found(f"Run {run_id!r} does not exist.")
        return payload

    @app.get("/api/runs/{run_id}/stages/{stage}")
    def run_stage(run_id: str, stage: str, request: Request) -> dict[str, Any]:
        check_component(run_id, field="run_id")
        check_component(stage, field="stage")
        if store.run_detail(run_id, pending=manager.pending(run_id)) is None:
            raise _not_found(f"Run {run_id!r} does not exist.")
        payload = store.stage(run_id, stage)
        if payload is None:
            raise _not_found(f"Stage {stage!r} has no record for run {run_id!r}.")
        logs = store.run_logs(run_id, stage, 20)
        if logs and logs.get("available"):
            payload["logs_tail"] = [line["text"] for line in logs["lines"]]
        return payload

    @app.get("/api/runs/{run_id}/artifacts")
    def run_artifacts(run_id: str, request: Request) -> dict[str, Any]:
        check_component(run_id, field="run_id")
        if store.run_detail(run_id, pending=manager.pending(run_id)) is None:
            raise _not_found(f"Run {run_id!r} does not exist.")
        return {"artifacts": store.artifacts(run_id)}

    @app.get("/api/runs/{run_id}/logs")
    def run_logs(
        run_id: str, request: Request, stage: str | None = None, tail: int = 200
    ) -> dict[str, Any]:
        check_component(run_id, field="run_id")
        if stage is not None:
            check_component(stage, field="stage")
        tail = max(0, min(tail, TAIL_LIMIT))
        payload = store.run_logs(run_id, stage, tail)
        if payload is None:
            raise _not_found(f"Run {run_id!r} does not exist.")
        return payload

    @app.post("/api/runs/{run_id}/stages/{stage}/run")
    def run_stage_again(run_id: str, stage: str, request: Request) -> dict[str, Any]:
        check_component(run_id, field="run_id")
        return manager.run_stage(run_id, stage)

    @app.post("/api/runs/{run_id}/cancel")
    def run_cancel(run_id: str, request: Request) -> dict[str, Any]:
        check_component(run_id, field="run_id")
        return manager.cancel(run_id)

    # ---------------------------------------------------------------- evals

    @app.get("/api/eval/runs")
    def eval_runs(request: Request) -> dict[str, Any]:
        return {"runs": store.list_evals()}

    @app.get("/api/eval/runs/{run_id}")
    def eval_detail(run_id: str, request: Request) -> dict[str, Any]:
        check_component(run_id, field="run_id")
        payload = store.eval_detail(run_id)
        if payload is None:
            raise _not_found(f"Evaluation record for run {run_id!r} does not exist.")
        return payload

    @app.get("/api/eval/runs/{run_id}/failures")
    def eval_failures(
        run_id: str,
        request: Request,
        suite: str | None = None,
        only_fail: bool = True,
        offset: int = 0,
        limit: int = 20,
        q: str | None = None,
    ) -> dict[str, Any]:
        check_component(run_id, field="run_id")
        detail = store.eval_detail(run_id)
        if detail is None:
            raise _not_found(f"Evaluation record for run {run_id!r} does not exist.")
        items = store.failure_items(run_id)
        if suite:
            items = [item for item in items if item.get("suite") == suite]
        if only_fail:
            items = [item for item in items if item.get("status") == "fail"]
        if q:
            needle = q.lower()
            items = [
                item
                for item in items
                if needle in json.dumps(item.get("input", {}), ensure_ascii=False).lower()
            ]
        limit = max(0, min(limit, 200))
        offset = max(0, offset)
        return {
            "total": len(items),
            "offset": offset,
            "limit": limit,
            "items": items[offset : offset + limit],
        }

    @app.get("/api/board")
    def board(request: Request) -> dict[str, Any]:
        return store.board()

    # -------------------------------------------------------------- reports

    @app.get("/api/reports")
    def reports_list(request: Request) -> dict[str, Any]:
        return {"reports": store.list_reports()}

    @app.get("/api/reports/{report_id}")
    def report_detail(report_id: str, request: Request) -> dict[str, Any]:
        check_component(report_id, field="report_id")
        payload = store.report_detail(report_id)
        if payload is None:
            raise _not_found(f"Report {report_id!r} does not exist.")
        return payload

    @app.get("/api/reports/{report_id}/export")
    def report_export(report_id: str, request: Request, format: str = "md") -> Response:
        check_component(report_id, field="report_id")
        if format != "md":
            raise ApiError(
                400,
                "invalid_value",
                "Unsupported export format.",
                field_path="format",
                hint="Only format=md is supported.",
            )
        payload = store.report_detail(report_id)
        if payload is None or not payload.get("markdown"):
            raise _not_found(f"Report {report_id!r} has no Markdown export.")
        filename = f"{payload['run_id']}-report.md"
        return PlainTextResponse(
            payload["markdown"],
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    # ---------------------------------------------------------------- wizard

    @app.get("/api/wizard")
    def wizard_get(request: Request) -> dict[str, Any]:
        return wizard_payload(ctx, state)

    @app.put("/api/wizard")
    def wizard_put(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return update_wizard(ctx, state, body or {})

    @app.post("/api/wizard/command-check")
    def wizard_command_check(
        request: Request, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return command_check(ctx, body or {})

    # ---------------------------------------------------------------- models

    @app.get("/api/models/templates")
    def model_templates(request: Request) -> dict[str, Any]:
        return {"templates": catalog.templates(ctx)}

    @app.get("/api/models/presets")
    def model_presets(request: Request) -> dict[str, Any]:
        return {"presets": catalog.presets(ctx)}

    @app.get("/api/models/presets/{preset_id}/download-guide")
    def preset_guide(preset_id: str, request: Request) -> dict[str, Any]:
        check_component(preset_id, field="preset_id")
        payload = catalog.download_guide(ctx, preset_id)
        if payload is None:
            raise _not_found(f"Unknown preset {preset_id!r}.")
        return payload

    # ---------------------------------------------------------------- doctor

    @app.get("/api/doctor")
    def doctor_get(request: Request) -> dict[str, Any]:
        return doctor.run_doctor(ctx, ctx.environ)

    # ---------------------------------------------------------------- config

    @app.get("/api/config")
    def config_get(request: Request) -> dict[str, Any]:
        raw = ctx.raw_text if ctx.exists else ""
        return {
            "path": _display_path(ctx, ctx.config_path),
            "sha": _config_sha(raw),
            "exists": ctx.exists,
            "valid": ctx.valid,
            "errors": ctx.errors,
            "warnings": ctx.warnings,
            "raw": raw,
            "parsed": ctx.raw,
            "fields": configgen.config_fields(ctx),
        }

    @app.post("/api/config/validate")
    def config_validate(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body or {}
        raw = payload.get("raw")
        if not isinstance(raw, str):
            raise ApiError(
                400,
                "invalid_value",
                "`raw` must be a string containing the configuration text.",
                field_path="raw",
            )
        result = configgen.validate_text(ctx, raw)
        return {
            "valid": result.ok,
            "errors": result.errors,
            "warnings": result.warnings,
        }

    @app.post("/api/config/raw")
    def config_raw(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = body or {}
        raw = payload.get("raw")
        expected = payload.get("expected_sha")
        if not isinstance(raw, str):
            raise ApiError(
                400,
                "invalid_value",
                "`raw` must be a string containing the configuration text.",
                field_path="raw",
            )
        if not isinstance(expected, str):
            raise ApiError(
                400,
                "invalid_value",
                "`expected_sha` is required for an optimistic write.",
                field_path="expected_sha",
                hint="Read GET /api/config first and send its `sha` value.",
            )
        current = ctx.raw_text if ctx.exists else ""
        current_sha = _config_sha(current)
        if expected != current_sha:
            raise ApiError(
                409,
                "config_changed",
                "The configuration changed on disk since it was read.",
                hint="Reload GET /api/config, merge your change, then retry.",
                extra={"data": {"sha": current_sha}},
            )
        result = configgen.validate_text(ctx, raw)
        if not result.ok:
            raise ApiError(
                400,
                "invalid_value",
                "The configuration is invalid; nothing was written.",
                hint="Fix the reported errors and retry.",
                extra={"errors": result.errors},
            )
        backup = None
        try:
            if ctx.exists:
                stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
                backup_path = ctx.config_path.with_name(f"{ctx.config_path.name}.bak.{stamp}")
                backup_path.write_text(current, encoding="utf-8")
                backup = backup_path.name
            ctx.config_path.write_text(raw, encoding="utf-8")
        except OSError as exc:
            raise ApiError(
                500,
                "internal_error",
                f"Cannot write the configuration: {exc}",
                hint="Check file permissions.",
            ) from exc
        ctx.reload()
        return {
            "ok": True,
            "sha": _config_sha(ctx.raw_text),
            "valid": ctx.valid,
            "reload_required": True,
            "message": "Configuration saved. Restart the server to apply service settings.",
            "backup": backup,
        }

    @app.get("/api/config/generate-preview")
    def config_generate_preview(request: Request) -> dict[str, Any]:
        return configgen.generate_preview(ctx)

    @app.post("/api/config/generate-service")
    def config_generate_service(
        request: Request, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return configgen.generate_service(ctx, body or {}, apply=request.app.state.apply)

    # ------------------------------------------------------------- providers

    @app.get("/api/providers")
    def provider_list(request: Request) -> dict[str, Any]:
        return providers.provider_list(ctx)

    @app.post("/api/providers/check")
    def provider_check(request: Request, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return providers.check_provider(ctx, body or {})

    # ---------------------------------------------------------- service logs

    @app.get("/api/service/logs")
    def service_logs(request: Request, target: str = "studio", tail: int = 200) -> dict[str, Any]:
        tail = max(0, min(tail, TAIL_LIMIT))
        lines, truncated, available = _service_lines(ctx, target, tail)
        return {
            "target": target,
            "lines": lines,
            "truncated": truncated,
            "available_targets": _available_targets(ctx),
            "available": available,
        }

    # ------------------------------------------------------------- inference

    @app.get("/api/inference/lines")
    def inference_lines(request: Request) -> dict[str, Any]:
        return inference_proxy.combined_lines(ctx)

    @app.get("/api/inference/lines/{name}/candidates")
    def inference_candidates(name: str, request: Request) -> dict[str, Any]:
        return inference_proxy.line_candidates(ctx, name)

    @app.post("/api/inference/lines/{name}/switch")
    def inference_switch(
        name: str, request: Request, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return inference_proxy.switch_line(ctx, name, body or {})

    @app.post("/api/inference/lines/{name}/reload")
    def inference_reload(
        name: str, request: Request, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return inference_proxy.reload_line(ctx, name)

    @app.post("/api/inference/lines/{name}/auto-update")
    def inference_auto_update(
        name: str, request: Request, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return inference_proxy.auto_update_line(ctx, name, body or {})

    # Same-origin passthrough for the Playground. Only the two generation
    # paths exist; every other suffix (including /v1/admin/*) stops at the
    # generic 404 so the gateway admin API is never reachable from the browser.
    @app.post("/api/inference/proxy/v1/infer")
    async def inference_proxy_infer(request: Request) -> Response:
        return await _proxy_generation(request)

    @app.post("/api/inference/proxy/v1/chat/completions")
    async def inference_proxy_chat(request: Request) -> Response:
        return await _proxy_generation(request)

    async def _proxy_generation(request: Request) -> Response:
        body = await request.body()
        if len(body) > inference_proxy.PROXY_MAX_BODY_BYTES:
            raise ApiError(413, "payload_too_large", "The request body is too large.")
        status, content, headers = await run_in_threadpool(
            inference_proxy.forward_generation,
            ctx,
            request.url.path,
            body=body,
            headers=request.headers,
        )
        return Response(content=content, status_code=status, headers=headers)


def _not_found(message: str) -> ApiError:
    return ApiError(404, "not_found", message, hint="Check the id against the list endpoint.")


def _is_writable(path: Path) -> bool:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return os.access(probe, os.W_OK)


def _service_lines(
    ctx: ProjectContext, target: str, tail: int
) -> tuple[list[dict[str, Any]], bool, bool]:
    if target == "studio":
        buffer = ring_buffer()
        lines, truncated = buffer.snapshot(tail)
        if lines:
            return lines, truncated, True
        path = ctx.logs_dir / "studio.log"
        raw, truncated = read_lines_tail(path, tail)
        return [parse_log_line(line) for line in raw], truncated, path.is_file()
    if target in ("gateway", "supervisor"):
        candidates = [
            ctx.logs_dir / f"{target}.log",
            ctx.work_root / "inference" / "logs" / f"{target}.log",
        ]
        path = next((item for item in candidates if item.is_file()), None)
        if path is None:
            return [], False, False
        raw, truncated = read_lines_tail(path, tail)
        return [parse_log_line(line) for line in raw], truncated, True
    if target.startswith("run:"):
        run_id = target[4:]
        if not run_id or not SAFE_COMPONENT.match(run_id):
            raise ApiError(400, "invalid_value", "Invalid run id in the log target.")
        try:
            base = safe_join(ctx.work_root, "runs", run_id)
        except UnsafePath as exc:
            raise ApiError(400, "invalid_value", "Invalid run id in the log target.") from exc
        log_dir = base / "logs"
        files: list[Path] = []
        if log_dir.is_dir():
            files = sorted(log_dir.glob("*.log"))
        if not files and (base / "train.log").is_file():
            files = [base / "train.log"]
        combined: list[str] = []
        for path in files:
            raw, _ = read_lines_tail(path, TAIL_LIMIT)
            combined.extend(raw)
        truncated = len(combined) > tail
        selected = combined[-tail:] if tail > 0 else []
        return [parse_log_line(line) for line in selected], truncated, bool(files)
    raise ApiError(
        400,
        "invalid_value",
        "Unknown log target.",
        field_path="target",
        hint="Use studio, gateway, supervisor or run:<id>.",
    )


def _available_targets(ctx: ProjectContext) -> list[str]:
    targets = ["studio", "gateway", "supervisor"]
    targets.extend(f"run:{run['id']}" for run in LineageStore(ctx).list_runs()[:20])
    return targets


# --------------------------------------------------------------------- static


def _register_static(app: FastAPI, ctx: ProjectContext) -> None:
    @app.get("/{full_path:path}", include_in_schema=False)
    def static_or_hint(full_path: str, request: Request) -> Response:
        if full_path == "api" or full_path.startswith("api/"):
            # Never echo the requested path back: it may carry traversal attempts.
            raise _not_found("No API route matches this path.")
        static_dir = ctx.static_dir
        index = static_dir / "index.html"
        if not index.is_file():
            return JSONResponse(
                status_code=200,
                content={
                    "status": "ok",
                    "message": (
                        "The Studio web app is not available. Install "
                        "`@sparklumina/distill-studio`, pass `--static-dir <dir>`, or run "
                        "`npm run build` in a repository checkout; the JSON API stays "
                        "under /api."
                    ),
                    "static_dir": str(static_dir),
                    "api": "/api/meta",
                    "docs": "/docs",
                },
            )
        if full_path:
            try:
                candidate = safe_join(static_dir, full_path)
            except UnsafePath:
                raise _not_found("Unknown static path.") from None
            if candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(index)


__all__ = [
    "MAX_BODY_BYTES",
    "MAX_UPLOAD_BYTES",
    "build_meta",
    "build_overview",
    "create_app",
]
