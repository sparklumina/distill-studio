"""The eval stage: score the heldout split and write predictions plus summary.

Targets:

- ``mock`` returns the reference answer for most rows so the gate path stays
  exercisable offline;
- ``openai_proxy`` calls the configured ``eval_target`` provider with the same
  domain prompt template and ``eval.params`` as every other target, records
  latency, and treats per-question provider failures as failed predictions. A
  configurable number of consecutive failures stops the run but keeps the
  predictions written so far.

The judge is selected in this order: ``stages[eval].judge`` (``rule``, ``llm``
or a domain-pack judge name), then ``models.judge.kind``, then the pack's
default rule judge.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .. import lineage
from ..errors import PipelineError
from ..gates import evaluate_gates, summarise_verdict
from ..judges import load_judge, load_named_judge
from ..judges.llm import build_llm_judge
from ..providers import ProviderClient, ProviderError, resolve_env_reference, resolve_provider
from ..util import (
    canonical_json,
    file_artifacts,
    jsonl_text,
    read_jsonl,
    relative_to,
    utc_now,
    write_json_atomic,
)
from .base import StageContext, StageResult

STAGE = "eval"
MOCK_PASS_RATE = 15 / 16


def _mock_predict(sample: dict[str, Any], index: int) -> str:
    """Deterministic mock: correct unless ``index % 16 == 0`` (≈94% pass)."""
    if index % 16 == 0:
        intents = sorted(set(sample.get("all_intents") or [])) or []
        alt = "unsupported" if sample.get("intent") != "unsupported" else "chitchat"
        if intents and alt not in intents:
            alt = intents[0]
        return canonical_json({"intent": alt, "slots": sample.get("slots", {})})
    return canonical_json(
        {"intent": sample.get("intent", ""), "slots": sample.get("slots", {})}
    )


@dataclass
class Predictor:
    """One eval target plus the counters the summary reports.

    ``served_model`` is a one-element mutable box: a target that learns the real
    model name from its first response (``line``) writes it here so the summary
    reports what actually answered without mutating the dataclass.
    """

    target: str
    target_kind: str
    predict: Callable[[dict[str, Any], int], str]
    provider: str | None = None
    model: str | None = None
    latencies: list[float] = field(default_factory=list)
    served_model: dict[str, str] | None = None

    def label(self) -> str | None:
        if self.served_model is not None:
            return self.served_model.get("model") or self.model
        return self.model


def _cloud_predictor(context: StageContext, pack: Any) -> Predictor:
    spec = resolve_provider(context.config, "eval_target")
    client = ProviderClient(spec)
    model = (
        "mock"
        if spec.mock
        else resolve_env_reference(spec.model, field="model", provider=spec.name)
    )
    params = context.config.eval.params

    def predict(sample: dict[str, Any], _index: int) -> str:
        response = client.chat(
            pack.chat_messages(sample, include_answer=False),
            temperature=params.temperature,
            max_tokens=params.max_tokens,
        )
        latency = response.get("latency_ms")
        if isinstance(latency, (int, float)):
            predictor.latencies.append(float(latency))
        return str(response["text"])

    predictor = Predictor(
        target="openai_proxy",
        target_kind="cloud",
        predict=predict,
        provider=spec.name,
        model=model,
    )
    return predictor


def _line_predictor(context: StageContext, pack: Any) -> Predictor:
    from ..adapters.eval import line as line_target

    config = context.config
    line_name, line_model = line_target.resolve_line(config)
    key_path = line_target.keys_path(context.config_dir, config)
    key = line_target.load_infer_key(key_path)
    client = line_target.LineClient(
        base_url=line_target.gateway_base_url(config),
        line=line_name,
        model=line_model,
        key=key,
    )
    params = config.eval.params
    latencies: list[float] = []
    served: dict[str, str] = {"model": line_model}

    def predict(sample: dict[str, Any], _index: int) -> str:
        completion = client.chat(
            pack.chat_messages(sample, include_answer=False),
            temperature=params.temperature,
            max_tokens=params.max_tokens,
        )
        latencies.append(completion.latency_ms)
        served["model"] = completion.model or served["model"]
        return completion.text

    return Predictor(
        target="line",
        target_kind="line",
        predict=predict,
        provider=line_name,
        model=line_model,
        latencies=latencies,
        served_model=served,
    )


def _local_predictor(context: StageContext, pack: Any) -> Predictor:
    from ..adapters.eval import local as local_target
    from .train import effective_training

    _adapter, _preset, base_model = effective_training(
        context.config, context.adapter, context.preset
    )
    selected = local_target.resolve_local_model(base_model, context.work_root, context.run_id)
    missing = local_target.missing_dependencies()
    if missing:
        raise PipelineError(
            "target_unavailable",
            "eval.target: local needs " + ", ".join(missing) + ".",
            hint=local_target.INSTALL_HINT,
            exit_code=4,
            field_path="eval.target",
        )
    try:
        generator = local_target.load_generator(selected.model_dir, selected.tokenizer_dir)
    except PipelineError:
        raise
    except Exception as exc:
        raise local_target.load_error(exc, selected.model_dir, selected.tokenizer_dir) from exc
    params = context.config.eval.params

    def predict(sample: dict[str, Any], _index: int) -> str:
        try:
            return generator.generate(
                pack.chat_messages(sample, include_answer=False),
                temperature=params.temperature,
                max_tokens=params.max_tokens,
            )
        except ProviderError:
            raise
        except Exception as exc:
            raise local_target.generation_error(exc) from exc

    return Predictor(
        target="local",
        target_kind="local",
        predict=predict,
        provider="local",
        model=selected.label,
    )


def _predictor(context: StageContext, pack: Any) -> Predictor:
    target = context.config.eval.target
    if target == "mock":
        return Predictor(target="mock", target_kind="mock", predict=_mock_predict)
    if target == "line":
        return _line_predictor(context, pack)
    if target == "local":
        return _local_predictor(context, pack)
    if target == "openai_proxy":
        return _cloud_predictor(context, pack)
    raise PipelineError(
        "invalid_value",
        f"Unknown eval target '{target}'.",
        hint="Use mock, local, line or openai_proxy.",
        exit_code=2,
        field_path="eval.target",
    )


def _judge_selector(context: StageContext) -> str | None:
    stage = next(
        (entry for entry in context.config.stages if entry.id == "eval"), None
    )
    return stage.judge if stage is not None else None


def _build_judge(context: StageContext, pack: Any) -> Any:
    selector = _judge_selector(context)
    if selector is not None and selector not in {"rule", "llm"}:
        return load_named_judge(pack, selector)
    kind = selector or (
        "llm" if context.config.models.judge.kind == "llm" else "rule"
    )
    if kind == "llm":
        return build_llm_judge(context.config, pack, context.work_root)
    return load_judge(pack)


def _failure_prediction(
    *,
    version_id: str,
    index: int,
    pack: Any,
    row: dict[str, Any],
    judge_name: str,
    target: str,
    error: ProviderError,
) -> dict[str, Any]:
    return {
        "id": f"{version_id}-{index + 1}",
        "row": index + 1,
        "input": {"query": pack.prompt(row), "raw": row},
        "predicted": None,
        "reference": pack.answer(row),
        "reason": f"{error.kind}: {error.message}",
        "status": "fail",
        "score": 0.0,
        "suite": pack.eval_suite,
        "meta": {
            "judge": judge_name,
            "target": target,
            "error": {
                "kind": error.kind,
                "hint": error.hint,
                "provider": error.data.get("provider"),
            },
        },
    }


def run(context: StageContext) -> StageResult:
    version_id = context.data_version or context.state.get("data_version")
    version_dir = context.work_root / "data" / "versions" / str(version_id)
    heldout_path = version_dir / "heldout.jsonl"
    if not heldout_path.is_file():
        raise PipelineError(
            "stage_not_ready",
            f"The data version '{version_id}' has no heldout.jsonl.",
            hint="Freeze data with a heldout split first.",
            exit_code=2,
            field_path="data_version",
        )

    pack = context.pack()
    judge = _build_judge(context, pack)
    try:
        predictor = _predictor(context, pack)
    except PipelineError as exc:
        # Exit code 4 (environment) has no automatic envelope hint, so the
        # stage log carries the reason and the fix for the operator.
        detail = f"eval: {exc.code}: {exc.message}"
        if exc.hint:
            detail += f" (hint: {exc.hint})"
        context.log(STAGE, detail)
        raise

    rows = read_jsonl(heldout_path)
    all_intents = sorted(pack.intents) if pack.intents else []
    predictions: list[dict[str, Any]] = []
    consecutive_errors = 0
    limit = int(context.config.eval.max_consecutive_errors)
    stop_error: ProviderError | None = None
    for index, row in enumerate(rows):
        sample = dict(row)
        sample["all_intents"] = all_intents
        try:
            predicted = predictor.predict(sample, index)
        except ProviderError as exc:
            consecutive_errors += 1
            predictions.append(
                _failure_prediction(
                    version_id=str(version_id),
                    index=index,
                    pack=pack,
                    row=row,
                    judge_name=getattr(judge, "name", "judge"),
                    target=predictor.target,
                    error=exc,
                )
            )
            if consecutive_errors >= limit:
                stop_error = exc
                break
            continue
        consecutive_errors = 0
        scored = judge.score(row, predicted)
        predictions.append(
            {
                "id": f"{version_id}-{index + 1}",
                "row": index + 1,
                "input": {"query": pack.prompt(row), "raw": row},
                "predicted": predicted,
                "reference": pack.answer(row),
                "reason": scored["reason"],
                "status": "pass" if scored["passed"] else "fail",
                "score": scored["score"],
                "suite": pack.eval_suite,
                "meta": {"judge": judge.name, "target": predictor.target},
            }
        )

    out_dir = context.work_root / "eval" / context.run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    predictions_path = out_dir / "predictions.jsonl"
    predictions_path.write_text(jsonl_text(predictions), encoding="utf-8")

    if stop_error is not None:
        raise PipelineError(
            "provider_consecutive_errors",
            (
                f"Evaluation stopped after {limit} consecutive provider errors "
                f"({stop_error.kind}); {len(predictions)} of {len(rows)} question(s) "
                "were attempted."
            ),
            hint=stop_error.hint
            or "Check the eval_target provider, then re-run the eval stage.",
            exit_code=1,
            field_path="eval.max_consecutive_errors",
            data={
                "kind": stop_error.kind,
                "provider": stop_error.data.get("provider"),
                "predictions": relative_to(context.work_root, predictions_path),
                "attempted": len(predictions),
                "total": len(rows),
            },
        )

    total = len(predictions)
    passed = sum(1 for row in predictions if row["status"] == "pass")
    failed = total - passed
    pass_rate = (passed / total) if total else 0.0

    gate_stage = next((stage for stage in context.config.stages if stage.id == "gate"), None)
    gate_names = list(gate_stage.gates) if gate_stage is not None else list(context.config.gates)
    selected = {
        name: context.config.gates[name]
        for name in gate_names
        if name in context.config.gates
    }

    metrics = {
        "pass_rate": pass_rate,
        "samples": total,
        "passed": passed,
        "failed": failed,
    }
    for gate_id, gate in selected.items():
        metric = gate.metric or gate_id
        if metric in metrics:
            continue
        if metric == "format_rate":
            metrics["format_rate"] = passed / total if total else 0.0
    gates = evaluate_gates(
        selected,
        metrics,
        suite=pack.eval_suite,
        totals={"passed": passed, "total": total},
        failure_counts={name: failed for name in selected},
    )
    verdict, verdict_reason = summarise_verdict(gates)

    baseline_run_id: str | None = None
    delta_pp: float | None = None
    comparable = True
    with lineage.connect(context.work_root) as conn:
        previous = conn.execute(
            "SELECT run_id, summary_json FROM evals WHERE run_id != ? "
            "ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (context.run_id,),
        ).fetchone()
    if previous is not None:
        baseline_run_id = previous["run_id"]
        try:
            previous_summary = json.loads(previous["summary_json"])
        except ValueError:
            previous_summary = {}
        previous_rate = previous_summary.get("pass_rate")
        if isinstance(previous_rate, (int, float)):
            delta_pp = round((pass_rate - float(previous_rate)) * 100, 2)
        comparable = bool(previous_summary.get("comparable", True))

    judge_summary = judge.summary() if hasattr(judge, "summary") else None
    summary = {
        "run_id": context.run_id,
        "status": "completed",
        "verdict": verdict,
        "verdict_reason": verdict_reason,
        "target": predictor.target,
        "target_kind": predictor.target_kind,
        "model": predictor.label() or _model_label(context),
        "provider": predictor.provider,
        "suites": [
            {
                "id": pack.eval_suite,
                "name": f"{pack.pack_id} heldout",
                "total": total,
                "passed": passed,
                "failed": failed,
                "metrics": [
                    {
                        "id": "pass_rate",
                        "label": "Pass rate",
                        "value": round(pass_rate, 4),
                        "percent": True,
                    }
                ],
            }
        ],
        "gates": gates,
        "delta_pp": delta_pp,
        "comparable": comparable,
        "baseline_run_id": baseline_run_id,
        "completed_at": utc_now(),
        # Extra context for the report stage and the server (additive).
        "pass_rate": pass_rate,
        "failure_count": failed,
    }
    if predictor.target_kind in {"cloud", "line"}:
        latency_total = sum(predictor.latencies)
        summary["latency_ms"] = {
            "mean": round(latency_total / len(predictor.latencies), 2)
            if predictor.latencies
            else 0.0,
            "total": round(latency_total, 2),
        }
    if judge_summary is not None:
        summary["judge"] = judge_summary

    summary_path = out_dir / "summary.json"
    write_json_atomic(summary_path, summary)

    with lineage.connect(context.work_root) as conn:
        lineage.insert_eval(
            conn,
            run_id=context.run_id,
            status="completed",
            verdict=verdict,
            verdict_reason=verdict_reason,
            target_kind=predictor.target_kind,
            suites=summary["suites"],
            gates=gates,
            summary=summary,
            summary_path=f"eval/{context.run_id}/summary.json",
            predictions_path=f"eval/{context.run_id}/predictions.jsonl",
            baseline_run_id=baseline_run_id,
            comparable=comparable,
            delta_pp=delta_pp,
            completed_at=summary["completed_at"],
        )
        conn.commit()
        lineage.update_run(conn, context.run_id, verdict=verdict)

    context.state["eval_summary"] = summary
    context.state["gates"] = gates
    context.log(
        STAGE,
        f"eval: suite={pack.eval_suite} total={total} passed={passed} "
        f"rate={pass_rate:.4f} verdict={verdict}",
    )

    return StageResult(
        data={
            "run_id": context.run_id,
            "verdict": verdict,
            "verdict_reason": verdict_reason,
            "pass_rate": round(pass_rate, 4),
            "total": total,
            "passed": passed,
            "failed": failed,
            "gates": gates,
            "summary": summary,
        },
        artifacts=file_artifacts(
            [predictions_path, summary_path], base=context.work_root, kind="eval"
        ),
    )


def _model_label(context: StageContext) -> str:
    preset = context.preset or context.config.training.preset
    adapter = context.adapter or context.config.training.adapter
    device = context.state.get("metrics", {}).get("device", "mock")
    return f"{preset or 'base'}:{adapter}:{device}"
