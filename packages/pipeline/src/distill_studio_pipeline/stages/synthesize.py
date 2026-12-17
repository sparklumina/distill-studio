"""The synthesize stage: teacher-generated candidates become a data version.

The stage runs the same synthesis engine as the standalone command, then
freezes the accepted rows as a teacher-sourced Data Version so the following
ingest stage consumes it unchanged. A ``teacher`` on the stage overrides
``synthesize.teacher`` for that run.
"""

from __future__ import annotations

from typing import Any

from ..dataset import freeze_data
from ..errors import PipelineError
from ..synth import run_synthesis
from ..util import file_artifacts
from .base import StageContext, StageResult

STAGE = "synthesize"


def run(context: StageContext) -> StageResult:
    if not context.config.synthesize.enabled:
        raise PipelineError(
            "invalid_value",
            "The synthesize stage is configured but synthesize.enabled is false.",
            hint=(
                "Set `synthesize.enabled: true`, configure `synthesize.teacher`, "
                "or remove the synthesize stage from stages."
            ),
            exit_code=2,
            field_path="synthesize.enabled",
        )
    version = context.state.get("version") or {}
    manifest = version.get("manifest") if isinstance(version, dict) else None
    source = manifest.get("source") if isinstance(manifest, dict) else None
    if isinstance(source, dict) and source.get("type") == "teacher":
        # Ingest already adopted a teacher-sourced version (for example one
        # frozen from `data freeze --source synth:<run>`). Re-spending teacher
        # calls is surprising; `run --from synthesize` still regenerates.
        context.log(
            STAGE,
            f"synthesize: skipped; data version {context.data_version} is already teacher-sourced",
        )
        return StageResult(
            data={
                "skipped": True,
                "reason": "The selected data version already came from teacher synthesis.",
                "data_version": context.data_version,
            }
        )
    # The sample size comes from config.synthesize.sample (or a resumed run's
    # state); StageContext.params is not populated by the runner.
    stage = next((entry for entry in context.config.stages if entry.id == STAGE), None)
    state_file = (
        context.work_root / "data" / "synth" / context.run_id / "state.json"
    )
    synth = run_synthesis(
        context.config,
        context.config_dir,
        context.work_root,
        run_id=context.run_id,
        teacher=stage.teacher if stage is not None else None,
        resume=state_file.is_file(),
    )
    report: dict[str, Any] = synth["report"]
    paths = synth["paths"]
    context.state["synth_run"] = report["run_id"]
    context.state["synth_report"] = report

    accepted_path = paths["accepted"]
    frozen = freeze_data(
        context.config,
        context.config_dir,
        context.work_root,
        f"synth:{report['run_id']}",
        f"synth-{report['run_id']}",
    )
    context.data_version = frozen["id"]
    context.state["data_version"] = frozen["id"]

    context.log(
        STAGE,
        f"synthesize: run={report['run_id']} calls={report['calls']} "
        f"accepted={report['accepted']} rejected={report['rejected']} "
        f"stopped={report['stopped_reason']} data_version={frozen['id']}",
    )
    artifacts = file_artifacts(
        [
            paths["candidates"],
            accepted_path,
            paths["rejected"],
            paths["report"],
            paths["state"],
        ],
        base=context.work_root,
        kind="synth",
    )
    return StageResult(
        data={
            "synth_run": report["run_id"],
            "report": report,
            "data_version": frozen["id"],
        },
        artifacts=artifacts,
    )
