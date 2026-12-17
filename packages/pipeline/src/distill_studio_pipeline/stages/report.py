"""The report stage: ``reports/<run>/REPORT.md`` plus ``report.json``.

Numbers are formatted here, as strings, so the server and the UI never recompute
them. The Markdown is plain CommonMark with no raw HTML.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .. import lineage
from ..errors import PipelineError
from ..util import file_artifacts, utc_now, write_json_atomic, write_text_atomic
from .base import StageContext, StageResult

STAGE = "report"
RAW_HTML = re.compile(r"<\s*/?\s*[a-zA-Z][^>]*>", re.MULTILINE)


def _elapsed(context: StageContext) -> float | None:
    """Seconds since the run started (from the lineage row), if known."""
    try:
        with lineage.connect(context.work_root) as conn:
            run = lineage.get_run(conn, context.run_id)
    except Exception:  # noqa: BLE001 - duration is cosmetic
        return None
    started = run["started_at"] if run is not None else None
    if not started:
        return None
    try:
        moment = datetime.strptime(str(started), "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None
    return round((datetime.now(timezone.utc) - moment).total_seconds(), 2)


def _percent(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "—"
    return f"{float(value) * 100:.1f}%"


def _numbers(
    summary: dict[str, Any], gate_result: dict[str, Any], metrics: dict[str, Any]
) -> list[dict[str, Any]]:
    suite = summary["suites"][0] if summary.get("suites") else {}
    return [
        {
            "id": "pass_rate",
            "label": "Pass rate",
            "value": _percent(summary.get("pass_rate")),
            "delta": (
                {
                    "text": f"{summary['delta_pp']:+.1f}pp",
                    "tone": "pass" if (summary.get("delta_pp") or 0) >= 0 else "fail",
                }
                if summary.get("delta_pp") is not None
                else None
            ),
        },
        {
            "id": "gates_passed",
            "label": "Gates passed",
            "value": f"{gate_result['summary']['passed']}/{gate_result['summary']['total']}",
        },
        {"id": "eval_samples", "label": "Evaluation samples", "value": str(suite.get("total", 0))},
        {
            "id": "train_steps",
            "label": "Training steps",
            "value": str(metrics.get("steps", metrics.get("total_steps", 0))),
        },
        {
            "id": "final_loss",
            "label": "Final loss",
            "value": f"{metrics.get('final_loss', 0):.4f}" if metrics else "—",
        },
    ]


def _judge_numbers(summary: dict[str, Any]) -> list[dict[str, Any]]:
    judge = summary.get("judge")
    if not isinstance(judge, dict):
        return []
    tokens = int(judge.get("prompt_tokens") or 0) + int(judge.get("completion_tokens") or 0)
    return [
        {
            "id": "judge_tokens",
            "label": "Judge tokens",
            "value": f"{tokens} ({int(judge.get('calls') or 0)} calls)",
        }
    ]


def _markdown(
    context: StageContext,
    *,
    title: str,
    verdict: str,
    summary: dict[str, Any],
    gate_result: dict[str, Any],
    numbers: list[dict[str, Any]],
    duration_s: float | None,
) -> str:
    lines: list[str] = [f"# {title}", ""]
    passed = verdict == "pass"
    lines.append(f"**Verdict:** {'PASSED' if passed else 'NOT PASSED'} ({verdict})")
    lines.append("")
    lines.append(f"- Run: {context.run_id}")
    lines.append(f"- Project: {context.config.project}")
    lines.append(f"- Data version: {context.data_version or 'unknown'}")
    lines.append(f"- Preset: {context.preset or context.config.training.preset or 'none'}")
    lines.append(f"- Adapter: {context.adapter or context.config.training.adapter}")
    if duration_s is not None:
        lines.append(f"- Duration: {duration_s:.2f}s")
    lines.append("")
    lines.append("## Numbers")
    lines.append("")
    for number in numbers:
        suffix = f" ({number['delta']['text']})" if number.get("delta") else ""
        lines.append(f"- {number['label']}: {number['value']}{suffix}")
    judge = summary.get("judge")
    if isinstance(judge, dict):
        cost = judge.get("cost_estimate")
        if isinstance(cost, (int, float)):
            lines.append(f"- Judge cost estimate: {float(cost):.6f}")
        else:
            lines.append("- Judge cost estimate: n/a (no pricing configured)")
    lines.append("")
    lines.append("## Gates")
    lines.append("")
    lines.append("| Gate | Status | Threshold | Measured | Reason |")
    lines.append("| --- | --- | --- | --- | --- |")
    for gate in gate_result.get("gates", []):
        measured = gate.get("rate")
        shown = _percent(measured) if gate.get("unit") == "ratio" else (
            f"{measured:g}" if isinstance(measured, (int, float)) else "not measured"
        )
        lines.append(
            f"| {gate['id']} | {gate['status']} | {gate['op']} {gate['value']:g} | "
            f"{shown} | {gate['reason']} |"
        )
    lines.append("")
    failures = summary.get("failure_count")
    if failures:
        total = summary.get("suites", [{}])[0].get("total", 0)
        lines.append("## Failures")
        lines.append("")
        lines.append(
            f"{failures} of {total} samples failed; see the eval predictions."
        )
        lines.append("")
    lines.append("## How to reproduce")
    lines.append("")
    lines.append("```sh")
    lines.append(f"distill-studio run --run-id {context.run_id}")
    lines.append(f"distill-studio report --run {context.run_id}")
    lines.append("```")
    lines.append("")
    text = "\n".join(lines)
    return RAW_HTML.sub("", text)


def run(context: StageContext) -> StageResult:
    summary = context.state.get("eval_summary")
    gate_result = context.state.get("gate_result")
    if not isinstance(summary, dict) or not isinstance(gate_result, dict):
        raise PipelineError(
            "stage_not_ready",
            "report needs the eval and gate results; run those stages first.",
            hint="Run `distill-studio run` to execute eval, gate and report together.",
            exit_code=2,
            field_path="stages",
        )
    metrics = context.state.get("metrics") or {}
    verdict = gate_result.get("verdict", summary.get("verdict", "partial"))
    title = f"{context.config.project} distillation report · {context.run_id}"
    numbers = _numbers(summary, gate_result, metrics) + _judge_numbers(summary)
    duration_s = context.state.get("duration_s")
    if not isinstance(duration_s, (int, float)):
        duration_s = _elapsed(context)

    markdown = _markdown(
        context,
        title=title,
        verdict=verdict,
        summary=summary,
        gate_result=gate_result,
        numbers=numbers,
        duration_s=duration_s,
    )
    created_at = utc_now()
    judge = summary.get("judge") if isinstance(summary.get("judge"), dict) else {}
    judge_tokens = int(judge.get("prompt_tokens") or 0) + int(judge.get("completion_tokens") or 0)
    report = {
        "id": context.run_id,
        "run_id": context.run_id,
        "title": title,
        "verdict": verdict,
        "status": "ready",
        "created_at": created_at,
        "run": {
            "preset": context.preset or context.config.training.preset,
            "adapter": context.adapter or context.config.training.adapter,
            "data_version": context.data_version,
            "config_sha": context.state.get("config_sha"),
            "duration_s": duration_s,
        },
        "numbers": numbers,
        "links": [
            {"label": "Evaluation and gates", "href": f"/eval?run={context.run_id}"},
            {"label": "Run overview", "href": f"/runs/{context.run_id}"},
        ],
        "markdown": markdown,
        "train": {
            "steps": metrics.get("steps", metrics.get("total_steps")),
            "epochs": metrics.get("epochs"),
            "final_loss": metrics.get("final_loss"),
            "train_tokens": metrics.get("train_tokens"),
            "duration_s": metrics.get("duration_s"),
            "device": metrics.get("device"),
        },
        "gates": gate_result.get("gates", []),
        "judge_calls": int(judge.get("calls") or 0),
        "judge_tokens": judge_tokens,
        "judge_cost_estimate": judge.get("cost_estimate"),
        "judge_parse_errors": int(judge.get("parse_errors") or 0),
        "failures_summary": {
            "total": summary.get("failure_count", 0),
            "by_suite": [
                {"suite": suite["id"], "failed": suite["failed"]}
                for suite in summary.get("suites", [])
            ],
        },
    }

    out_dir = context.work_root / "reports" / context.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    markdown_path = out_dir / "REPORT.md"
    write_text_atomic(markdown_path, markdown)
    report_path = out_dir / "report.json"
    write_json_atomic(report_path, report)

    with lineage.connect(context.work_root) as conn:
        lineage.insert_report(
            conn,
            report_id=context.run_id,
            run_id=context.run_id,
            title=title,
            verdict=verdict,
            status="ready",
            created_at=created_at,
            markdown_path=f"reports/{context.run_id}/REPORT.md",
            report=report,
        )
        conn.commit()

    context.state["report"] = report
    context.log(STAGE, f"report: verdict={verdict} path=reports/{context.run_id}/REPORT.md")
    return StageResult(
        data={
            "run_id": context.run_id,
            "verdict": verdict,
            "status": "ready",
            "markdown": markdown,
            "numbers": numbers,
            "report": report,
        },
        artifacts=file_artifacts(
            [markdown_path, report_path], base=context.work_root, kind="report"
        ),
    )
