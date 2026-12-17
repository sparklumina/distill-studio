"""Example stage runner plugin: replace the built-in ``report`` stage.

A stage runner receives the same :class:`StageContext` the built-in stage gets
and returns a :class:`StageResult`. Here the built-in implementation runs
first, then the plugin adds one extra artifact and field. Because the runner
owns orchestration, the stage row, artifacts and seals are still recorded in
the lineage database as usual.

Register it with the entry point ``distill_studio.stage_runner`` under the name
``report`` (see ``pyproject.toml``), or copy it to
``<domain_pack>/runners/report.py``. A stage runner can only replace one of the
eight canonical stage ids; it cannot add a stage.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from distill_studio_pipeline.stages import report as builtin_report
from distill_studio_pipeline.stages.base import StageContext, StageResult
from distill_studio_pipeline.util import file_artifacts, write_json_atomic

PLUGIN_NAME = "distill-studio-plugin-example"
FILE_NAME = "plugin-summary.json"


def run(context: StageContext) -> StageResult:
    """Run the built-in report, then add a plugin summary artifact."""
    result = builtin_report.run(context)
    report = result.data.get("report") or {}
    summary: dict[str, Any] = {
        "plugin": PLUGIN_NAME,
        "run_id": context.run_id,
        "verdict": report.get("verdict"),
        "gates": len(report.get("gates") or []),
    }
    path: Path = context.work_root / "reports" / context.run_id / FILE_NAME
    write_json_atomic(path, summary)
    data = dict(result.data)
    data["plugin"] = PLUGIN_NAME
    return StageResult(
        data=data,
        artifacts=[
            *result.artifacts,
            *file_artifacts([path], base=context.work_root, kind="report"),
        ],
    )
