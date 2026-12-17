"""Run orchestration: at most one active run, engine subprocesses in background.

The server never writes lineage rows. A run is created by spawning the pipeline
engine (``run --run-id ...``); the active-run lock is held in process memory and
persisted in ``server_meta`` for diagnostics. Run status is always read back
from the engine-owned ``runs`` table.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from . import engine_bridge
from .errors import ApiError
from .settings import ProjectContext
from .store import LineageStore, UiStateStore
from .util import SAFE_COMPONENT, as_float, utc_now

logger = logging.getLogger("distill_studio_server")

ACTIVE_STATUSES = ("queued", "running")
META_ACTIVE_RUN = "active_run"
META_RECENT_RUNS = "recent_runs"


def new_run_id(existing: set[str]) -> str:
    """``run-YYYYMMDD-HHMMSS`` with a numeric suffix when the second collides."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    candidate = f"run-{stamp}"
    if candidate not in existing:
        return candidate
    suffix = 2
    while f"{candidate}-{suffix}" in existing:
        suffix += 1
    return f"{candidate}-{suffix}"


@dataclass
class ProcessHandle:
    run_id: str
    argv: list[str]
    started_at: str
    finished_at: str | None = None
    exit_code: int | None = None
    stage: str | None = None
    error: dict[str, Any] | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def as_meta(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "argv": self.argv,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "exit_code": self.exit_code,
            "stage": self.stage,
            "error": self.error,
        }


class RunManager:
    """Spawns engine runs and keeps the single-active-run invariant."""

    def __init__(self, ctx: ProjectContext, *, timeout: float = 3600.0) -> None:
        self.ctx = ctx
        self.timeout = timeout
        self.store = LineageStore(ctx)
        self.state = UiStateStore(ctx)
        self._lock = threading.Lock()
        self._active: ProcessHandle | None = None
        self._recent: dict[str, ProcessHandle] = {}

    # ------------------------------------------------------------------ guard

    def active_run(self) -> dict[str, Any] | None:
        with self._lock:
            handle = self._active
            if handle is not None and handle.finished_at is not None:
                self._active = None
                handle = None
        if handle is not None:
            return {
                "id": handle.run_id,
                "status": "running",
                "stage": handle.stage,
            }
        lineage_active = self.store.active_run()
        if lineage_active is not None:
            return lineage_active
        return None

    def _assert_idle(self) -> None:
        current = self.active_run()
        if current is not None:
            raise ApiError(
                409,
                "run_in_progress",
                f"Run {current['id']} is still active; wait for it to finish.",
                hint="Cancel it or wait for completion before starting another run.",
                extra={"data": {"run_id": current["id"]}},
            )

    # ------------------------------------------------------------------ start

    def start_run(self, request: dict[str, Any]) -> dict[str, Any]:
        """Create the run id and spawn ``run``; respond before it completes."""
        self._assert_idle()
        data_version = request.get("data_version")
        if data_version is not None and (
            not isinstance(data_version, str) or not SAFE_COMPONENT.match(data_version)
        ):
            raise ApiError(
                400,
                "invalid_value",
                "Invalid data_version id.",
                field_path="data_version",
                hint="Use letters, digits, dot, underscore or hyphen.",
            )
        adapter = request.get("adapter")
        if adapter is not None and adapter not in ("mock", "sft", "command"):
            raise ApiError(
                400,
                "invalid_value",
                "Invalid adapter.",
                field_path="adapter",
                hint="Use mock, sft or command.",
            )
        preset = request.get("preset")
        if preset is not None and (not isinstance(preset, str) or not SAFE_COMPONENT.match(preset)):
            raise ApiError(
                400, "invalid_value", "Invalid preset id.", field_path="preset"
            )
        stages = request.get("stages")
        if stages is not None and (
            not isinstance(stages, list) or not all(isinstance(item, str) for item in stages)
        ):
            raise ApiError(
                400, "invalid_value", "`stages` must be a list of stage ids.", field_path="stages"
            )
        stage_from = request.get("from")
        stage_to = request.get("to")
        for field_name, value in (("from", stage_from), ("to", stage_to)):
            if value is not None and (
                not isinstance(value, str) or not SAFE_COMPONENT.match(value)
            ):
                raise ApiError(
                    400,
                    "invalid_value",
                    f"Invalid stage id for `{field_name}`.",
                    field_path=field_name,
                )
        if stages:
            stage_from, stage_to = self._resolve_stages(stages, stage_from, stage_to)
        if data_version and self.store.get_version(data_version) is None:
            raise ApiError(
                404,
                "not_found",
                f"Data version {data_version!r} does not exist.",
                hint="List versions with GET /api/data/versions.",
            )

        existing = {run["id"] for run in self.store.list_runs()}
        run_id = new_run_id(existing)
        args = ["run", "--run-id", run_id, "--created-by", "ui", "--json"]
        if data_version:
            args.extend(["--data-version", data_version])
        if adapter:
            args.extend(["--adapter", adapter])
        if preset:
            args.extend(["--preset", preset])
        if stage_from:
            args.extend(["--from", stage_from])
        if stage_to:
            args.extend(["--to", stage_to])
        handle = self._spawn(
            run_id,
            args,
            meta={
                "created_at": utc_now(),
                "status": "running",
                "data_version": data_version,
                "adapter": adapter or "",
                "preset": preset or "",
            },
        )
        return {
            "id": run_id,
            "status": "running",
            "stages": [],
            "created_at": handle.started_at,
            "data_version": data_version,
            "adapter": adapter,
            "preset": preset,
        }

    def _resolve_stages(
        self, stages: list[str], stage_from: str | None, stage_to: str | None
    ) -> tuple[str, str]:
        """Map ``stages`` to the ``--from``/``--to`` window the engine takes.

        The list must name configured stages in pipeline order. An explicit
        ``from``/``to`` that disagrees with the list is a conflict rather than
        a silent override.
        """
        configured = self.ctx.stage_ids()
        if not configured:
            raise ApiError(
                400,
                "invalid_value",
                "This project has no configured stages to select.",
                field_path="stages",
                hint="Add a `stages:` list to distill.yaml first.",
            )
        positions: list[int] = []
        for stage in stages:
            if not isinstance(stage, str) or stage not in configured:
                raise ApiError(
                    400,
                    "invalid_value",
                    f"Stage {stage!r} is not part of this pipeline.",
                    field_path="stages",
                    hint="Configured stages: " + ", ".join(configured) + ".",
                )
            positions.append(configured.index(stage))
        ordered = all(
            earlier < later for earlier, later in zip(positions, positions[1:], strict=False)
        )
        if not ordered:
            raise ApiError(
                400,
                "invalid_value",
                "`stages` must list pipeline stages in order, without duplicates.",
                field_path="stages",
                hint="Configured order: " + ", ".join(configured) + ".",
            )
        resolved_from = stages[0]
        resolved_to = stages[-1]
        for field_name, given, resolved in (
            ("from", stage_from, resolved_from),
            ("to", stage_to, resolved_to),
        ):
            if given is not None and given != resolved:
                raise ApiError(
                    400,
                    "invalid_value",
                    f"`{field_name}` conflicts with the `stages` list.",
                    field_path="stages",
                    hint=(
                        f"`stages` maps to --from {resolved_from} --to {resolved_to}; "
                        f"drop `{field_name}` or send a matching value."
                    ),
                )
        return resolved_from, resolved_to

    def run_stage(self, run_id: str, stage: str) -> dict[str, Any]:
        """Re-run one stage with ``run --from <stage> --to <stage>``."""
        if not SAFE_COMPONENT.match(stage):
            raise ApiError(400, "invalid_value", "Invalid stage id.", field_path="stage")
        run = self.store.run_detail(run_id, pending=self.pending(run_id))
        if run is None:
            raise ApiError(404, "not_found", f"Run {run_id!r} does not exist.")
        stage_ids = self.ctx.stage_ids()
        if stage not in stage_ids:
            raise ApiError(
                404,
                "not_found",
                f"Stage {stage!r} is not part of this pipeline.",
                hint="Configured stages: " + ", ".join(stage_ids) + ".",
            )
        self._assert_idle()
        ordered = [item for item in run["stages"] if item["id"] in stage_ids]
        statuses = {item["id"]: item["status"] for item in ordered}
        position = stage_ids.index(stage)
        for prerequisite in stage_ids[:position]:
            status = statuses.get(prerequisite)
            if status in ("succeeded", "skipped"):
                continue
            if status is None:
                raise ApiError(
                    409,
                    "stage_not_ready",
                    f"Stage {stage!r} needs {prerequisite!r}, which has not run yet.",
                    hint=f"Run the pipeline from {prerequisite!r} first.",
                    extra={"data": {"run_id": run_id, "stage": prerequisite}},
                )
            raise ApiError(
                409,
                "stage_not_ready",
                f"Stage {stage!r} needs {prerequisite!r} to succeed (it is {status}).",
                hint="Fix the earlier stage, then re-run it.",
                extra={"data": {"run_id": run_id, "stage": prerequisite}},
            )
        args = [
            "run",
            "--run-id",
            run_id,
            "--from",
            stage,
            "--to",
            stage,
            "--created-by",
            "ui",
            "--json",
        ]
        self._spawn(
            run_id,
            args,
            meta={"created_at": utc_now(), "status": "running", "stage": stage},
        )
        updated = self.store.run_detail(run_id, pending=self.pending(run_id))
        return updated or run

    def cancel(self, run_id: str) -> dict[str, Any]:
        """Best-effort cancellation.

        The lineage table belongs to the engine, so the server can only report
        that a cancellation was requested and stop tracking the run. The engine
        owns the final ``cancelled`` status; until it writes one, readers still
        see the last status it committed.
        """
        with self._lock:
            handle = self._active
        if handle is None or handle.run_id != run_id:
            run = self.store.run_detail(run_id)
            if run is None:
                raise ApiError(404, "not_found", f"Run {run_id!r} does not exist.")
            if run["status"] not in ACTIVE_STATUSES:
                raise ApiError(
                    409,
                    "run_not_running",
                    f"Run {run_id!r} is not running (status {run['status']}).",
                    hint="Only an active run can be cancelled.",
                )
            raise ApiError(
                501,
                "not_implemented",
                "Cancellation is unavailable for runs started by another process.",
                hint=(
                    "The pipeline engine owns run state; stop its process directly, or "
                    "cancel a run started from this Studio."
                ),
            )
        handle.error = {
            "code": "cancelled",
            "message": "Cancellation requested from the Studio.",
        }
        return {
            "ok": True,
            "run_id": run_id,
            "status": "running",
            "cancel_requested": True,
            "note": (
                "The engine owns run status. The subprocess keeps running until it exits; "
                "refresh the run to see the status it records."
            ),
        }

    def pending(self, run_id: str) -> dict[str, Any] | None:
        """Return in-memory state for a run the engine has not yet inserted."""
        with self._lock:
            handle = self._recent.get(run_id) or (
                self._active if self._active and self._active.run_id == run_id else None
            )
        if handle is None:
            stored = self.state.get_meta(META_RECENT_RUNS) or {}
            entry = stored.get(run_id)
            return entry if isinstance(entry, dict) else None
        status = "running" if handle.finished_at is None else (
            "succeeded" if handle.exit_code == 0 else "failed"
        )
        payload = {
            "created_at": handle.started_at,
            "status": status,
            "started_at": handle.started_at,
            "finished_at": handle.finished_at,
            "error": handle.error,
            "stage": handle.stage,
        }
        entry = (self.state.get_meta(META_RECENT_RUNS) or {}).get(run_id)
        if isinstance(entry, dict):
            payload = {**entry, **{key: value for key, value in payload.items() if value}}
            payload["status"] = status if status != "succeeded" else entry.get("status", status)
        return payload

    def pending_lite(self, run_id: str) -> dict[str, Any] | None:
        """A ``RunLite`` view for a run the engine has not committed yet."""
        pending = self.pending(run_id)
        if pending is None:
            return None
        return {
            "id": run_id,
            "status": pending.get("status", "queued"),
            "verdict": None,
            "started_at": pending.get("started_at") or pending.get("created_at"),
            "finished_at": pending.get("finished_at"),
            "duration_s": pending.get("duration_s"),
            "adapter": pending.get("adapter") or "",
            "preset": pending.get("preset") or "",
            "data_version": pending.get("data_version"),
            "current_stage": pending.get("stage"),
            "created_by": "ui",
            "error": pending.get("error"),
        }

    def recent(self) -> list[str]:
        """Run ids this manager has spawned, newest first."""
        with self._lock:
            handles = list(self._recent.values())
        return [
            handle.run_id
            for handle in sorted(handles, key=lambda item: item.started_at, reverse=True)
        ]

    # ---------------------------------------------------------------- internals

    def _spawn(self, run_id: str, args: list[str], *, meta: dict[str, Any]) -> ProcessHandle:
        prefix = engine_bridge.engine_prefix(self.ctx.environ)
        argv = list(prefix) + ["-c", str(self.ctx.config_path)] + args
        handle = ProcessHandle(run_id=run_id, argv=argv, started_at=utc_now())
        with self._lock:
            self._active = handle
            self._recent[run_id] = handle
            if len(self._recent) > 20:
                oldest = sorted(self._recent, key=lambda key: self._recent[key].started_at)
                for key in oldest[: len(self._recent) - 20]:
                    self._recent.pop(key, None)
        recent = self.state.get_meta(META_RECENT_RUNS) or {}
        recent[run_id] = {**meta, "argv": argv, "status": "running"}
        self.state.set_meta(META_RECENT_RUNS, recent)
        self.state.set_meta(META_ACTIVE_RUN, {"run_id": run_id, "started_at": handle.started_at})
        thread = threading.Thread(
            target=self._execute, args=(handle, args, meta), name=f"run-{run_id}", daemon=True
        )
        thread.start()
        return handle

    def _execute(self, handle: ProcessHandle, args: list[str], meta: dict[str, Any]) -> None:
        started = time.monotonic()
        result = engine_bridge.invoke(
            args,
            config_path=self.ctx.config_path,
            cwd=self.ctx.config_dir,
            timeout=self.timeout,
            environ=self.ctx.environ,
            extra_env={"DISTILL_STUDIO_SERVER": "1"},
        )
        duration = round(time.monotonic() - started, 3)
        lineage_run = self.store.run_detail(handle.run_id)
        status = "succeeded"
        if not result.ok:
            status = "failed" if result.exit_code not in (3,) else "succeeded"
        if lineage_run is not None and lineage_run.get("status") in (
            "succeeded",
            "failed",
            "cancelled",
        ):
            status = str(lineage_run["status"])
        error = result.error
        with handle._lock:
            handle.finished_at = utc_now()
            handle.exit_code = result.exit_code
            handle.error = error
        with self._lock:
            if self._active is handle:
                self._active = None
        recent = self.state.get_meta(META_RECENT_RUNS) or {}
        entry = dict(recent.get(handle.run_id) or {})
        entry.update(
            {
                "status": status,
                "finished_at": handle.finished_at,
                "exit_code": result.exit_code,
                "duration_s": duration,
                "error": error,
                "command": result.command,
            }
        )
        recent[handle.run_id] = entry
        self.state.set_meta(META_RECENT_RUNS, recent)
        active = self.state.get_meta(META_ACTIVE_RUN)
        if active and active.get("run_id") == handle.run_id:
            self.state.set_meta(META_ACTIVE_RUN, {})
        if error:
            logger.warning(
                "Engine run %s exited %s: %s",
                handle.run_id,
                result.exit_code,
                error.get("message", ""),
            )

    def shutdown(self, timeout: float = 5.0) -> None:
        """Wait briefly for the active thread so tests can join cleanly."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if self._active is None:
                    return
            time.sleep(0.02)


__all__ = [
    "ACTIVE_STATUSES",
    "META_ACTIVE_RUN",
    "META_RECENT_RUNS",
    "ProcessHandle",
    "RunManager",
    "as_float",
    "new_run_id",
]

