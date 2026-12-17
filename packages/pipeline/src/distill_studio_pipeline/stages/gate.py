"""The gate stage: write ``gate/<run>/result.json`` and settle the verdict.

Semantics (documented in the package README):

- every configured gate is evaluated against the eval metrics;
- a blocking gate whose metric was not measured fails with ``measured: false``
  and a reason that says it was not measured;
- the run verdict is ``pass`` when every blocking gate passes, ``fail`` when any
  measured blocking gate fails, and ``partial`` when nothing measured can decide;
- the stage itself is recorded as ``succeeded`` even when the gate fails: the
  run completed and the report is still produced; the CLI exits 3.
"""

from __future__ import annotations

from typing import Any

from .. import lineage
from ..errors import PipelineError
from ..gates import evaluate_gates, summarise_verdict
from ..util import file_artifacts, utc_now, write_json_atomic
from .base import StageContext, StageResult

STAGE = "gate"


def selected_gates(context: StageContext) -> dict[str, Any]:
    """Gates named by the gate stage (all configured gates when absent)."""
    gate_stage = next((stage for stage in context.config.stages if stage.id == "gate"), None)
    names = list(gate_stage.gates) if gate_stage is not None else list(context.config.gates)
    return {name: context.config.gates[name] for name in names if name in context.config.gates}


def evaluate_from_summary(context: StageContext, summary: dict[str, Any]) -> dict[str, Any]:
    """Build the gate result document from one eval summary."""
    suite = summary["suites"][0] if summary.get("suites") else {}
    metrics = {
        "pass_rate": summary.get("pass_rate", 0.0),
        "samples": suite.get("total", 0),
        "passed": suite.get("passed", 0),
        "failed": suite.get("failed", 0),
    }
    gates = evaluate_gates(
        selected_gates(context),
        metrics,
        suite=str(suite.get("id", "heldout")),
        totals={"passed": metrics["passed"], "total": metrics["samples"]},
        failure_counts={name: int(metrics["failed"]) for name in selected_gates(context)},
        comparable=bool(summary.get("comparable", True)),
    )
    verdict, verdict_reason = summarise_verdict(gates)
    return {
        "run_id": context.run_id,
        "verdict": verdict,
        "verdict_reason": verdict_reason,
        "status": "pass" if verdict == "pass" else "fail" if verdict == "fail" else "partial",
        "suite": suite.get("id", "heldout"),
        "evaluated_at": utc_now(),
        "gates": gates,
        "summary": {
            "total": len(gates),
            "passed": sum(1 for gate in gates if gate["status"] == "pass"),
            "failed": sum(1 for gate in gates if gate["status"] == "fail" and gate["measured"]),
            "unmeasured": sum(1 for gate in gates if not gate["measured"]),
        },
    }


def run(context: StageContext) -> StageResult:
    summary = context.state.get("eval_summary")
    if not isinstance(summary, dict):
        raise PipelineError(
            "stage_not_ready",
            "gate needs an eval summary; run the eval stage first.",
            hint="Run `distill-studio run` to execute eval and gate together.",
            exit_code=2,
            field_path="stages",
        )

    result = evaluate_from_summary(context, summary)
    out_dir = context.work_root / "gate" / context.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    result_path = out_dir / "result.json"
    write_json_atomic(result_path, result)

    with lineage.connect(context.work_root) as conn:
        lineage.update_run(conn, context.run_id, verdict=result["verdict"])
        conn.commit()

    context.state["gate_result"] = result
    context.log(STAGE, f"gate: verdict={result['verdict']} {result['verdict_reason']}")
    return StageResult(
        data={
            "run_id": context.run_id,
            "verdict": result["verdict"],
            "verdict_reason": result["verdict_reason"],
            "gates": result["gates"],
            "result": result,
        },
        artifacts=file_artifacts([result_path], base=context.work_root, kind="gate"),
    )
