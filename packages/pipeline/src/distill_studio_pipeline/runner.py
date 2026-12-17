"""Run orchestration: create a run, execute stages, record lineage.

Every stage completion is one transaction: the stage row, its artifacts and the
append-only seals are committed together. A failed stage keeps everything the
earlier stages produced and records the structured error on both the stage and
the run; the CLI maps it to an exit code (1 execution, 2 configuration, 3 gate
not passed).
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import lineage, seals
from .config.models import STAGE_IDS, Config
from .errors import PipelineError
from .plugins import pack_root_for
from .stages import STAGES, resolve_stage_runner
from .stages.base import StageContext, StageResult
from .util import (
    canonical_json,
    read_jsonl,
    relative_to,
    resolve_under,
    sha256_text,
    utc_now,
    write_json_atomic,
)

RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
CREATED_BY = ("cli", "ui", "agent")
SYNTHESIZE_SKIPPED = (
    "The {stage} stage is not implemented in this build; "
    "the run continues with the current data version."
)


def generate_run_id(
    now: datetime | None = None, *, work_root: Path | None = None
) -> str:
    """Return a sortable, neutral run id such as ``run-20260101-000000``.

    The timestamp is UTC. When ``work_root`` is given and the id is already
    taken in that project, a ``-2``, ``-3``, ... suffix keeps the new run from
    colliding with an existing one.
    """
    moment = (now or datetime.now(timezone.utc)).strftime("%Y%m%d-%H%M%S")
    base = f"run-{moment}"
    candidate = base
    attempt = 2
    while work_root is not None and _run_exists(work_root, candidate):
        candidate = f"{base}-{attempt}"
        attempt += 1
    return candidate


def config_sha(config: Config) -> str:
    return sha256_text(canonical_json(config.model_dump(mode="json")))


def work_root_of(config: Config, config_dir: Path) -> Path:
    return resolve_under(config_dir, config.paths.work_root, field="paths.work_root")


def plan_stages(
    config: Config, from_stage: str | None, to_stage: str | None
) -> list[str]:
    """Return the configured stages between ``--from`` and ``--to`` inclusive."""
    for name, value in (("--from", from_stage), ("--to", to_stage)):
        if value is not None and value not in STAGE_IDS:
            raise PipelineError(
                "invalid_value",
                f"{name} '{value}' is not a stage id.",
                hint="Valid stage ids: " + ", ".join(STAGE_IDS) + ".",
                exit_code=2,
                field_path="stages",
                data={"available": list(STAGE_IDS)},
            )
    start = STAGE_IDS.index(from_stage) if from_stage else 0
    end = STAGE_IDS.index(to_stage) if to_stage else len(STAGE_IDS) - 1
    if start > end:
        raise PipelineError(
            "invalid_value",
            f"--from '{from_stage}' comes after --to '{to_stage}'.",
            hint="Choose a --from stage earlier than --to in the canonical order.",
            exit_code=2,
            field_path="stages",
        )
    configured = [stage.id for stage in config.stages]
    if from_stage is not None and from_stage not in configured:
        raise PipelineError(
            "invalid_value",
            f"The configuration has no '{from_stage}' stage.",
            hint="Configured stages: " + ", ".join(configured) + ".",
            exit_code=2,
            field_path="stages",
        )
    selected = [stage_id for stage_id in configured if start <= STAGE_IDS.index(stage_id) <= end]
    if (
        from_stage == "synthesize"
        and "ingest" in configured
        and "ingest" not in selected
        and "synthesize" in selected
    ):
        # A synthesize run produces a new Data Version; ingest verifies and
        # adopts it before render/mix/train consume it.
        selected.insert(selected.index("synthesize") + 1, "ingest")
    if not selected:
        raise PipelineError(
            "invalid_value",
            "No configured stage falls inside the requested --from/--to range.",
            hint="Configured stages: " + ", ".join(configured) + ".",
            exit_code=2,
            field_path="stages",
        )
    return selected


@dataclass
class RunOutcome:
    """What one orchestrated run (or one re-run stage) produced."""

    run_id: str
    status: str
    verdict: str | None = None
    exit_code: int = 0
    stages: list[dict[str, Any]] = field(default_factory=list)
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    gate: dict[str, Any] | None = None
    report: dict[str, Any] | None = None
    stage: str | None = None
    result: dict[str, Any] = field(default_factory=dict)

    def artifact_paths(self) -> list[str]:
        return [artifact["path"] for artifact in self.artifacts]

    def summary(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "run_id": self.run_id,
            "status": self.status,
            "verdict": self.verdict,
            "stages": self.stages,
            "artifacts": self.artifact_paths(),
            "gate": self.gate,
            "report": self.report,
        }
        if self.stage is not None:
            data["stage"] = self.stage
            data["result"] = self.result
        return data


def _stage_error(exc: PipelineError) -> dict[str, Any]:
    return exc.as_error()


def _stage_row(conn: Any, run_id: str) -> list[dict[str, Any]]:
    rows = lineage.list_stages(conn, run_id)
    return [
        {
            "id": row["stage_id"],
            "status": row["status"],
            "duration_s": row["duration_s"],
            "logs_path": row["logs_path"],
        }
        for row in rows
    ]


class RunSession:
    """One run: a context, the lineage database and the stage transcript."""

    def __init__(
        self,
        config: Config,
        config_path: Path,
        *,
        run_id: str,
        data_version: str | None = None,
        adapter: str | None = None,
        preset: str | None = None,
        created_by: str | None = None,
    ) -> None:
        self.config = config
        self.config_path = config_path
        self.config_dir = config_path.parent
        self.work_root = work_root_of(config, self.config_dir)
        self.config_sha = config_sha(config)
        self.run_id = run_id
        # Resolved once: a plugin file dropped into the pack between two stages
        # of the same run is not picked up mid-run, so a run is reproducible.
        self.pack_root = pack_root_for(config, self.config_dir)
        self.context = StageContext(
            config=config,
            config_dir=self.config_dir,
            work_root=self.work_root,
            run_id=run_id,
            adapter=adapter or None,
            preset=preset or None,
            data_version=data_version or None,
        )
        self.context.state["config_sha"] = self.config_sha
        self.created_by = created_by
        self._started = time.perf_counter()

    # -- persistence ----------------------------------------------------
    def snapshot(self, name: str, value: dict[str, Any]) -> None:
        """Persist a small resume snapshot next to the run artifacts.

        Snapshots are best effort: they never fail a run. Only JSON-serialisable
        state is kept; anything else is dropped.
        """
        state: dict[str, Any] = {}
        for key, item in self.context.state.items():
            if not isinstance(key, str) or key.startswith("_"):
                continue
            try:
                json_text = json.dumps(item, ensure_ascii=False, sort_keys=True)
            except (TypeError, ValueError):
                continue
            state[key] = json.loads(json_text)
        try:
            write_json_atomic(
                self.work_root / "runs" / self.run_id / "state.json",
                {
                    "run_id": self.run_id,
                    "data_version": self.context.data_version,
                    "updated_at": utc_now(),
                    "state": state,
                    "last_stage": name,
                },
            )
        except OSError:
            return

    def artifact_records(self) -> list[dict[str, Any]]:
        with lineage.connect(self.work_root) as conn:
            rows = lineage.list_artifacts(conn, self.run_id)
        return [
            {
                "name": row["name"],
                "path": row["path"],
                "sha256": row["sha256"],
                "bytes": row["bytes"],
                "kind": row["kind"],
                "stage": row["stage_id"],
            }
            for row in rows
        ]

    # -- lifecycle ------------------------------------------------------
    def begin(self, *, existing_run: bool) -> None:
        now = utc_now()
        with lineage.connect(self.work_root) as conn:
            if self.context.data_version is None:
                latest = lineage.latest_data_version(conn)
                if latest is not None:
                    self.context.data_version = latest["id"]
                    self.context.state["data_version"] = latest["id"]
            lineage.upsert_project(
                conn,
                self.config.project,
                relative_to(self.work_root, self.config_path),
                self.config_sha,
            )
            adapter_name, preset_name, base_model = self._effective_training()
            if existing_run:
                lineage.update_run(
                    conn,
                    self.run_id,
                    status="running",
                    started_at=now,
                    finished_at=None,
                    duration_s=None,
                    error_json=None,
                    adapter=adapter_name,
                    preset=preset_name,
                    base_model=base_model,
                )
            else:
                # The contract records the row as queued first and then flips it
                # to running once execution actually starts.
                lineage.create_run(
                    conn,
                    run_id=self.run_id,
                    project_id=self.config.project,
                    status="queued",
                    data_version_id=self.context.data_version,
                    adapter=adapter_name,
                    preset=preset_name,
                    base_model=base_model,
                    params=self.config.training.params.model_dump(exclude_none=True)
                    if self.config.training.params
                    else {},
                    config_sha=self.config_sha,
                    created_by=self.created_by,
                )
                lineage.update_run(
                    conn, self.run_id, status="running", started_at=now
                )
            conn.commit()
        self._started = time.perf_counter()

    def _effective_training(self) -> tuple[str, str | None, str]:
        """The adapter, preset and base model this run actually uses.

        The train stage computes the same values from the same inputs, so the
        ``runs`` row matches the manifest and the report even when a
        single-stage command passes ``--adapter`` or ``--preset``.
        """
        from .stages.train import effective_training

        return effective_training(self.config, self.context.adapter, self.context.preset)

    def _record_running(self, stage_id: str, seq: int, logs_path: str) -> None:
        with lineage.connect(self.work_root) as conn:
            lineage.upsert_stage(
                conn,
                self.run_id,
                stage_id,
                seq=seq,
                status="running",
                started_at=utc_now(),
                logs_path=logs_path,
            )
            conn.commit()

    def _record_success(
        self, stage_id: str, seq: int, result: StageResult, duration_s: float, logs_path: str
    ) -> None:
        with lineage.connect(self.work_root) as conn:
            existing = lineage.get_stage(conn, self.run_id, stage_id)
            lineage.upsert_stage(
                conn,
                self.run_id,
                stage_id,
                seq=seq,
                status="succeeded",
                started_at=existing["started_at"] if existing is not None else None,
                finished_at=utc_now(),
                duration_s=round(duration_s, 4),
                artifacts=result.artifacts,
                logs_path=logs_path,
            )
            lineage.replace_stage_artifacts(conn, self.run_id, stage_id, result.artifacts)
            seals.seal_artifacts(conn, self.run_id, stage_id, result.artifacts)
            if self.context.data_version:
                lineage.update_run(conn, self.run_id, data_version_id=self.context.data_version)
            conn.commit()

    def _record_skipped(self, stage_id: str, seq: int, logs_path: str, message: str) -> None:
        with lineage.connect(self.work_root) as conn:
            lineage.upsert_stage(
                conn,
                self.run_id,
                stage_id,
                seq=seq,
                status="skipped",
                started_at=utc_now(),
                finished_at=utc_now(),
                duration_s=0.0,
                error={"code": "not_implemented", "message": message},
                artifacts=[],
                logs_path=logs_path,
            )
            conn.commit()
        self.context.log(stage_id, f"skipped: {message}")
        self.snapshot(stage_id, {"skipped": True, "message": message})

    def _record_failure(
        self, stage_id: str, seq: int, exc: PipelineError, duration_s: float, logs_path: str
    ) -> None:
        error = _stage_error(exc)
        now = utc_now()
        with lineage.connect(self.work_root) as conn:
            lineage.upsert_stage(
                conn,
                self.run_id,
                stage_id,
                seq=seq,
                status="failed",
                finished_at=now,
                duration_s=round(duration_s, 4),
                error=error,
                logs_path=logs_path,
            )
            lineage.update_run(
                conn,
                self.run_id,
                status="failed",
                finished_at=now,
                duration_s=round(time.perf_counter() - self._started, 4),
                error_json=json.dumps(
                    _compact_error(error), sort_keys=True, ensure_ascii=False
                ),
            )
            conn.commit()
        self.snapshot(stage_id, {"error": error})

    def execute(self, stage_ids: list[str]) -> StageResult | None:
        """Run each stage in order, returning the last stage's result."""
        last: StageResult | None = None
        # Normally seq mirrors the canonical stage order so a resumed range
        # keeps earlier rows in place. When synthesis is planned before the
        # ingest that adopts its Data Version, record execution order instead.
        reordered = "ingest" in stage_ids and stage_ids.index("ingest") != 0
        for stage_id in stage_ids:
            seq = (
                stage_ids.index(stage_id) + 1
                if reordered
                else STAGE_IDS.index(stage_id) + 1
            )
            logs_path = relative_to(self.work_root, self.context.log_path(stage_id))
            if stage_id not in STAGES:
                self._record_skipped(
                    stage_id, seq, logs_path, SYNTHESIZE_SKIPPED.format(stage=stage_id)
                )
                continue
            self._record_running(stage_id, seq, logs_path)
            started = time.perf_counter()
            self.context.log(stage_id, f"started: run={self.run_id}")
            try:
                module = resolve_stage_runner(stage_id, pack_root=self.pack_root)
                result = module.run(self.context)
                if not isinstance(result, StageResult):
                    raise PipelineError(
                        "stage_runner_invalid",
                        (
                            f"The {stage_id} stage runner returned "
                            f"{type(result).__name__}, not StageResult."
                        ),
                        hint=(
                            "A stage runner must return "
                            "distill_studio_pipeline.stages.base.StageResult."
                        ),
                        exit_code=2,
                        field_path="stages",
                        data={"stage": stage_id},
                    )
            except PipelineError as exc:
                duration = time.perf_counter() - started
                self.context.log(stage_id, f"failed [{exc.code}] {exc.message}")
                self._record_failure(stage_id, seq, exc, duration, logs_path)
                raise
            except Exception as exc:  # noqa: BLE001 - convert to a structured failure
                wrapped = PipelineError(
                    "internal_error",
                    f"The {stage_id} stage failed: {exc}",
                    hint="Re-run with a smaller input set and report the error if it persists.",
                    exit_code=1,
                    field_path="stages",
                )
                duration = time.perf_counter() - started
                self.context.log(stage_id, f"failed [internal_error] {exc}")
                self._record_failure(stage_id, seq, wrapped, duration, logs_path)
                raise wrapped from exc
            duration = time.perf_counter() - started
            self.context.log(stage_id, f"finished in {duration:.3f}s")
            self._record_success(stage_id, seq, result, duration, logs_path)
            self.snapshot(stage_id, {"stage": stage_id})
            last = result
        return last

    def finish(self) -> tuple[str, str | None]:
        """Settle the run status and verdict; return ``(status, verdict)``."""
        gate_result = self.context.state.get("gate_result")
        summary = self.context.state.get("eval_summary")
        verdict = None
        if isinstance(gate_result, dict):
            verdict = gate_result.get("verdict")
        elif isinstance(summary, dict):
            verdict = summary.get("verdict")
        duration = round(time.perf_counter() - self._started, 4)
        run_sha = sha256_text(
            canonical_json(
                {
                    "config_sha": self.config_sha,
                    "data_version": self.context.data_version,
                    "artifacts": sorted(
                        f"{artifact['path']}:{artifact['sha256']}"
                        for artifact in self.artifact_records()
                    ),
                }
            )
        )
        with lineage.connect(self.work_root) as conn:
            lineage.update_run(
                conn,
                self.run_id,
                status="succeeded",
                verdict=verdict,
                finished_at=utc_now(),
                duration_s=duration,
                run_sha=run_sha,
            )
            conn.commit()
        return "succeeded", verdict


def _compact_error(error: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": error.get("code"),
        "message": error.get("message"),
        "field_path": error.get("field_path"),
        "data": error.get("data") or {},
    }


def _validate_run_id(run_id: str) -> str:
    if not RUN_ID_RE.match(run_id):
        raise PipelineError(
            "invalid_value",
            f"Invalid run id '{run_id}'.",
            hint="Use letters, digits, dots, dashes and underscores (64 characters at most).",
            exit_code=2,
            field_path="run_id",
        )
    return run_id


def _run_exists(work_root: Path, run_id: str) -> bool:
    state = work_root / "state.sqlite"
    if state.is_file():
        with lineage.connect(work_root) as conn:
            if lineage.get_run(conn, run_id) is not None:
                return True
    return (work_root / "runs" / run_id).exists()


def _run_row_exists(work_root: Path, run_id: str) -> bool:
    """True when the lineage database already records this run."""
    if not (work_root / "state.sqlite").is_file():
        return False
    with lineage.connect(work_root) as conn:
        return lineage.get_run(conn, run_id) is not None


def create_session(
    config: Config,
    config_path: Path,
    *,
    run_id: str | None = None,
    data_version: str | None = None,
    adapter: str | None = None,
    preset: str | None = None,
    created_by: str = "cli",
) -> RunSession:
    """Create a fresh run (``--run-id`` must not already exist).

    An explicitly requested id is honoured and refused when taken; a generated
    id skips forward to a free ``-2``/``-3`` suffix instead.
    """
    work_root = work_root_of(config, config_path.parent)
    resolved_id = (
        _validate_run_id(run_id)
        if run_id
        else generate_run_id(work_root=work_root)
    )
    session = RunSession(
        config,
        config_path,
        run_id=resolved_id,
        data_version=data_version,
        adapter=adapter,
        preset=preset,
        created_by=created_by,
    )
    if _run_exists(session.work_root, resolved_id):
        raise PipelineError(
            "file_exists",
            f"Run '{resolved_id}' already exists.",
            hint=(
                "Choose a new --run-id; existing run artifacts are never overwritten "
                "by a fresh run."
            ),
            exit_code=2,
            field_path="run_id",
            data={"run_id": resolved_id},
        )
    return session


def resume_session(
    config: Config,
    config_path: Path,
    *,
    run_id: str | None = None,
    data_version: str | None = None,
    adapter: str | None = None,
    preset: str | None = None,
) -> RunSession:
    """Reopen the latest (or named) run for a single-stage command."""
    work_root = work_root_of(config, config_path.parent)
    with lineage.connect(work_root) as conn:
        row = (
            lineage.get_run(conn, _validate_run_id(run_id))
            if run_id
            else lineage.latest_run(conn)
        )
    if row is None:
        raise PipelineError(
            "invalid_value",
            f"Run '{run_id}' was not found." if run_id else "No run exists yet.",
            hint="Start one with `distill-studio run`, or pass an existing --run id.",
            exit_code=2,
            field_path="run_id",
        )
    session = RunSession(
        config,
        config_path,
        run_id=row["id"],
        data_version=data_version or row["data_version_id"],
        adapter=adapter or row["adapter"],
        preset=preset or row["preset"],
    )
    # Hydrate state from the artifacts earlier stages left on disk.
    run_dir = session.work_root / "runs" / session.run_id
    metrics = run_dir / "metrics.json"
    if metrics.is_file():
        import json

        session.context.state["metrics"] = json.loads(metrics.read_text(encoding="utf-8"))
    summary_path = session.work_root / "eval" / session.run_id / "summary.json"
    if summary_path.is_file():
        import json

        session.context.state["eval_summary"] = json.loads(
            summary_path.read_text(encoding="utf-8")
        )
    gate_path = session.work_root / "gate" / session.run_id / "result.json"
    if gate_path.is_file():
        import json

        session.context.state["gate_result"] = json.loads(
            gate_path.read_text(encoding="utf-8")
        )
    return session


def _outcome(session: RunSession, exit_code: int) -> RunOutcome:
    with lineage.connect(session.work_root) as conn:
        run = lineage.get_run(conn, session.run_id)
        stages = _stage_row(conn, session.run_id)
    state = session.context.state
    return RunOutcome(
        run_id=session.run_id,
        status=str(run["status"]) if run is not None else "unknown",
        verdict=run["verdict"] if run is not None else None,
        exit_code=exit_code,
        stages=stages,
        artifacts=session.artifact_records(),
        gate=state.get("gate_result") if isinstance(state.get("gate_result"), dict) else None,
        report=state.get("report") if isinstance(state.get("report"), dict) else None,
    )


def gate_exit_code(gate_result: dict[str, Any] | None) -> int:
    """Exit 3 unless every blocking gate passed."""
    if isinstance(gate_result, dict) and gate_result.get("verdict") != "pass":
        return 3
    return 0


def run_pipeline(
    config: Config,
    config_path: Path,
    *,
    from_stage: str | None = None,
    to_stage: str | None = None,
    run_id: str | None = None,
    data_version: str | None = None,
    adapter: str | None = None,
    preset: str | None = None,
    created_by: str = "cli",
) -> RunOutcome:
    """Create a run and execute the configured stages in the requested range."""
    if created_by not in CREATED_BY:
        raise PipelineError(
            "invalid_value",
            f"Unknown --created-by value '{created_by}'.",
            hint="Use one of: " + ", ".join(CREATED_BY) + ".",
            exit_code=2,
            field_path="created_by",
        )
    stage_ids = plan_stages(config, from_stage, to_stage)
    work_root = work_root_of(config, config_path.parent)
    resume_existing = bool(
        run_id
        and from_stage is not None
        and to_stage is not None
        and _run_row_exists(work_root, _validate_run_id(run_id))
    )
    if resume_existing:
        # An explicit range over an existing run replays just those stages and
        # leaves every other stage row and artifact in place.
        session = resume_session(
            config,
            config_path,
            run_id=run_id,
            data_version=data_version,
            adapter=adapter,
            preset=preset,
        )
        session.begin(existing_run=True)
    else:
        session = create_session(
            config,
            config_path,
            run_id=run_id,
            data_version=data_version,
            adapter=adapter,
            preset=preset,
            created_by=created_by,
        )
        session.begin(existing_run=False)
    try:
        session.execute(stage_ids)
    except PipelineError as exc:
        outcome = _outcome(session, exc.exit_code)
        outcome.result = {"errors": [exc.as_error()]}
        outcome.stage = next(
            (stage["id"] for stage in outcome.stages if stage["status"] == "failed"), None
        )
        return outcome
    session.finish()
    outcome = _outcome(session, gate_exit_code(session.context.state.get("gate_result")))
    return outcome


def run_single(
    stage_id: str,
    config: Config,
    config_path: Path,
    *,
    run_id: str | None = None,
    data_version: str | None = None,
    adapter: str | None = None,
    preset: str | None = None,
    target: str | None = None,
) -> RunOutcome:
    """Re-run one stage against the latest (or named) run."""
    if stage_id not in STAGES:
        raise PipelineError(
            "invalid_value",
            f"'{stage_id}' cannot be run on its own.",
            hint="Single-stage commands: " + ", ".join(sorted(STAGES.keys())) + ".",
            exit_code=2,
            field_path="stage",
        )
    if stage_id == "train":
        # A train-only invocation starts a fresh run unless one was named.
        if run_id is None:
            return run_pipeline(
                config,
                config_path,
                from_stage="train",
                to_stage="train",
                data_version=data_version,
                adapter=adapter,
                preset=preset,
            )
    if target is not None and stage_id == "eval":
        config = config.model_copy(
            update={"eval": config.eval.model_copy(update={"target": target})}
        )
    session = resume_session(
        config,
        config_path,
        run_id=run_id,
        data_version=data_version,
        adapter=adapter,
        preset=preset,
    )
    session.begin(existing_run=True)
    try:
        result = session.execute([stage_id])
    except PipelineError as exc:
        outcome = _outcome(session, exc.exit_code)
        outcome.stage = stage_id
        outcome.result = {"error": exc.as_error()}
        return outcome
    if stage_id in {"eval", "gate"}:
        session.finish()
    else:
        with lineage.connect(session.work_root) as conn:
            lineage.update_run(
                conn,
                session.run_id,
                status="succeeded",
                finished_at=utc_now(),
                duration_s=round(time.perf_counter() - session._started, 4),
            )
            conn.commit()
    outcome = _outcome(session, 0)
    outcome.stage = stage_id
    if isinstance(result, StageResult):
        outcome.result = result.data
    if stage_id == "gate":
        outcome.exit_code = gate_exit_code(session.context.state.get("gate_result"))
    return outcome


def dry_run_plan(
    config: Config,
    config_path: Path,
    *,
    adapter: str | None,
    preset: str | None,
    data_version: str | None,
) -> dict[str, Any]:
    """Describe what ``train --dry-run`` would do without writing anything."""
    from .adapters.train import available
    from .stages.train import resolve_params

    work_root = work_root_of(config, config_path.parent)
    version = data_version
    if (work_root / "state.sqlite").is_file():
        with lineage.connect(work_root) as conn:
            if version is None:
                latest = lineage.latest_data_version(conn)
                version = latest["id"] if latest is not None else None
    adapter_name = adapter or config.training.adapter
    preset_name = preset or config.training.preset
    dataset = work_root / "mix" / str(version) / "dataset.jsonl"
    samples = len(read_jsonl(dataset)) if dataset.is_file() else 0
    return {
        "dry_run": True,
        "adapter": adapter_name,
        "available_adapters": available(),
        "preset": preset_name,
        "data_version": version,
        "dataset": relative_to(work_root, dataset),
        "dataset_present": dataset.is_file(),
        "samples": samples,
        "params": resolve_params(config, preset_name),
        "would_write": [
            "runs/<run>/ckpt/",
            "runs/<run>/metrics.json",
            "runs/<run>/train.log",
        ],
    }
