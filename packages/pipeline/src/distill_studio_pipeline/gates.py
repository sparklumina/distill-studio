"""Gate evaluation shared by the eval and gate stages.

A gate compares one measured metric with its threshold. A blocking gate whose
metric was never measured fails with ``measured: false`` and a reason saying so;
the run verdict then becomes ``partial`` rather than ``fail``. The full
semantics are documented in ``packages/pipeline/README.md``.
"""

from __future__ import annotations

import operator
from typing import Any

OPS = {
    ">=": operator.ge,
    "<=": operator.le,
    ">": operator.gt,
    "<": operator.lt,
    "==": operator.eq,
    "!=": operator.ne,
}

OP_TEXT = {">=": "≥", "<=": "≤", ">": ">", "<": "<", "==": "=", "!=": "≠"}


def _format_rate(value: float, unit: str) -> str:
    return f"{value * 100:.1f}%" if unit == "ratio" else f"{value:g}"


def _unit_for(metric: str, value: float) -> str:
    if metric.endswith("_rate"):
        return "ratio"
    if 0 <= value <= 1 and metric.endswith("score"):
        return "ratio"
    return "number"


def evaluate_gates(
    gates: dict[str, Any],
    metrics: dict[str, Any],
    *,
    suite: str,
    totals: dict[str, Any],
    failure_counts: dict[str, int] | None = None,
    baseline: dict[str, Any] | None = None,
    comparable: bool = True,
) -> list[dict[str, Any]]:
    """Build ``GateResult`` records (API-FIELDS §3.5) from configured gates."""
    results: list[dict[str, Any]] = []
    failure_counts = failure_counts or {}
    for gate_id, gate in gates.items():
        metric = gate.metric or gate_id
        threshold = float(gate.value)
        op = gate.op
        unit = _unit_for(metric, threshold)
        measured_value = metrics.get(metric)
        measured = isinstance(measured_value, (int, float))
        result: dict[str, Any] = {
            "id": gate_id,
            "label": gate_id.replace("_", " ").title(),
            "group": "blocking",
            "metric": metric,
            "op": op,
            "value": threshold,
            "unit": unit,
            "passed": totals.get("passed") if metric == "pass_rate" else None,
            "total": totals.get("total") if metric == "pass_rate" else None,
            "rate": measured_value if measured else None,
            "status": "fail",
            "missing": 0 if measured else totals.get("total", 0),
            "measured": measured,
            "delta_pp": None,
            "comparable": comparable,
            "reason": "",
            "suite": suite,
            "failure_count": failure_counts.get(metric, 0),
        }
        if not measured:
            result["reason"] = (
                f"The metric '{metric}' was not measured; a blocking gate cannot pass unmeasured."
            )
        else:
            ok = OPS[op](float(measured_value), threshold)
            result["status"] = "pass" if ok else "fail"
            actual = _format_rate(float(measured_value), unit)
            wanted = _format_rate(threshold, unit)
            if ok:
                result["reason"] = f"{actual} meets the threshold {OP_TEXT[op]} {wanted}"
            else:
                result["reason"] = f"{actual} does not meet the threshold {OP_TEXT[op]} {wanted}"
            if baseline is not None:
                base_value = baseline.get(metric)
                if isinstance(base_value, (int, float)):
                    result["delta_pp"] = round((float(measured_value) - float(base_value)) * 100, 2)
        results.append(result)
    return results


def summarise_verdict(gates: list[dict[str, Any]]) -> tuple[str, str]:
    """Return ``(verdict, verdict_reason)`` for the gate list."""
    if not gates:
        return "partial", "No gates are configured, so the result cannot be judged."
    failed = [gate for gate in gates if gate["status"] == "fail" and gate["measured"]]
    unmeasured = [gate for gate in gates if gate["status"] == "fail" and not gate["measured"]]
    if failed:
        reasons = [gate["reason"] for gate in failed]
        return "fail", "; ".join(reasons)
    if unmeasured:
        reasons = [gate["reason"] for gate in unmeasured]
        return "partial", "; ".join(reasons)
    passed = [gate for gate in gates if gate["status"] == "pass"]
    return "pass", f"{len(passed)}/{len(gates)} gate(s) passed."
