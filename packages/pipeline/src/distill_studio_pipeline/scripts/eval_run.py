"""Offline evaluation wrapper.

``distill_studio_pipeline.cli eval`` re-runs the eval stage against an existing
run. Its ``--target`` option selects the *prediction target* (``mock``,
``openai_proxy``, ...), while the judge is config-only. This wrapper adds the
convenience axis people expect (``rule`` vs ``llm``) on top of the same engine
call, and documents the difference instead of pretending it is one flag.

Mapping:

  --target rule          eval.target=mock         stages[eval].judge=rule
  --target llm           eval.target=mock         stages[eval].judge=llm
  --target openai_proxy  eval.target=openai_proxy judge unchanged
  --target mock|local|line                        judge unchanged (pass-through)

``--judge`` and ``--eval-target`` override either axis explicitly. The wrapper
drives ``runner.run_single`` so the override applies to the in-memory config;
the result envelope and exit codes are identical to the CLI.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..errors import PipelineError
from . import common

HELP = """\
eval_run.sh — offline evaluation wrapper over `distill-studio eval`

Usage:
  eval_run.sh [--run-id ID] [--target rule|llm|mock|local|line|openai_proxy] [options]

Options:
  --config PATH, -c PATH    distill.yaml (default: ./distill.yaml)
  --run-id ID, --run ID     lineage run to evaluate (default: the latest run)
  --data-version ID         data version to evaluate
  --target NAME             rule (default), llm, openai_proxy, mock, local, line
  --judge NAME              judge selector override (rule, llm, or a pack judge)
  --eval-target NAME        prediction target override (mock, local, openai_proxy, line)
  --endpoint URL            evaluate a served model; implies openai_proxy and
                            needs --model
  --model ID                upstream model id used with --endpoint
  --api-key-env NAME        environment variable holding the endpoint key
  --ckpt PATH               checkpoint whose provenance is recorded (the mock and
                            openai_proxy targets do not load local weights; use
                            --target local for an in-process checkpoint)
  --dry-run                 print the resolved plan; write and call nothing
  --json                    print the engine JSON envelope
  -h, --help                print this help and exit

Exit codes:
  0  the eval stage ran (the data may still report a non-passing verdict)
  1  evaluation execution failure
  2  usage, configuration or unavailable target error

Notes:
  The engine CLI's --target names a prediction target; rule and llm are judge
  selectors. This wrapper maps rule/llm onto the offline mock target so both
  axes can be exercised without a model server. Use --endpoint to evaluate a
  checkpoint that a gateway line serves. The local and line targets run without
  an endpoint: local loads the checkpoint in-process, line calls the local
  inference gateway.
"""

JUDGE_TARGETS = {"rule": ("mock", "rule"), "llm": ("mock", "llm")}
PASS_THROUGH_TARGETS = {"mock", "local", "line", "openai_proxy"}
ALL_TARGETS = set(JUDGE_TARGETS) | PASS_THROUGH_TARGETS

VALUE_OPTIONS = {
    "--config",
    "--run-id",
    "--run",
    "--data-version",
    "--target",
    "--judge",
    "--eval-target",
    "--endpoint",
    "--model",
    "--api-key-env",
    "--ckpt",
}
FLAG_OPTIONS = {"--dry-run", "--json"}


def main(argv: Sequence[str] | None = None) -> int:
    return common.execute(
        sys.argv[1:] if argv is None else argv, run=_run, help_text=HELP
    )


def _run(args: list[str]) -> int:
    values, flags, positionals = common.parse_options(
        args, value_options=VALUE_OPTIONS, flag_options=FLAG_OPTIONS
    )
    if positionals:
        raise common.usage(f"unexpected argument: {positionals[0]}")
    as_json = "--json" in flags
    dry_run = "--dry-run" in flags

    plan = _resolve_plan(values)
    if dry_run:
        payload = {
            "dry_run": True,
            "exit_code": common.EXIT_OK,
            "run_id": plan["run_id"] or "latest",
            "data_version": plan["data_version"],
            "target": plan["requested_target"],
            "judge": plan["judge"],
            "eval_target": plan["eval_target"],
            "endpoint": plan["endpoint"],
            "ckpt": plan["ckpt"],
            "notes": plan["notes"],
            "would_run": (
                "distill_studio_pipeline.runner.run_single('eval', <config>, "
                "<config_path>, run_id=..., data_version=...)"
            ),
        }
        if as_json:
            print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        else:
            print(
                common.summary_line(
                    "eval_run:", f"run={payload['run_id']}", f"target={payload['target']}"
                )
            )
            print(common.summary_line("judge:", plan["judge"] or "from config"))
            print(common.summary_line("eval target:", plan["eval_target"]))
            if plan["endpoint"]:
                print(common.summary_line("endpoint:", plan["endpoint"]))
            if plan["ckpt"]:
                print(common.summary_line("ckpt (provenance):", plan["ckpt"]))
            for note in plan["notes"]:
                print(f"note: {note}")
            print("dry run: nothing was executed")
        return common.EXIT_OK

    config, config_path = common.load_config(values.get("--config"), required=True)
    assert config is not None and config_path is not None
    config = _apply_plan(config, plan)

    from .. import runner
    from ..cli import envelope

    if plan["ckpt"]:
        print(
            "eval_run: note: --ckpt is recorded for provenance only; the mock, "
            "local and openai_proxy targets pick their weights from the config "
            "(use --target local for an in-process checkpoint, or --endpoint for "
            "a served one).",
            file=sys.stderr,
        )
    try:
        outcome = runner.run_single(
            "eval",
            config,
            config_path,
            run_id=plan["run_id"],
            data_version=plan["data_version"],
        )
    except PipelineError as exc:
        payload = envelope(
            ok=False,
            exit_code=exc.exit_code,
            command="eval",
            error=exc.as_error(),
            next_steps=[exc.hint] if exc.hint else [],
            stage="eval",
        )
        if as_json:
            print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        else:
            print(f"error: {exc.message}", file=sys.stderr)
            if exc.hint:
                print(f"hint: {exc.hint}", file=sys.stderr)
        return exc.exit_code
    payload = _outcome_payload(envelope, outcome)
    if plan["ckpt"]:
        payload["data"]["ckpt"] = plan["ckpt"]
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        _print_outcome(payload)
    return int(payload["exit_code"])


def _resolve_plan(values: dict[str, str]) -> dict[str, Any]:
    requested = (values.get("--target") or "rule").strip()
    if requested not in ALL_TARGETS:
        raise common.usage(
            f"unknown target: {requested}",
            hint="rule, llm, openai_proxy, mock, local or line",
        )

    endpoint = values.get("--endpoint")
    model = values.get("--model")
    judge = values.get("--judge")
    eval_target = values.get("--eval-target")

    mapped_target = "mock"
    mapped_judge: str | None = None
    if requested in JUDGE_TARGETS:
        mapped_target, mapped_judge = JUDGE_TARGETS[requested]
    else:
        mapped_target = requested

    if eval_target:
        if eval_target not in PASS_THROUGH_TARGETS:
            raise common.usage(
                f"unknown eval target: {eval_target}",
                hint="mock, local, openai_proxy or line",
            )
        mapped_target = eval_target
    if judge:
        mapped_judge = judge

    if endpoint:
        if not endpoint.startswith(("http://", "https://")):
            raise common.usage(
                f"--endpoint must be an absolute URL: {endpoint}",
                hint="for example --endpoint http://127.0.0.1:8440",
            )
        if not model:
            raise common.usage(
                "--endpoint needs --model",
                hint="pass the model id the endpoint serves",
            )
        mapped_target = "openai_proxy"
        mapped_judge = judge or mapped_judge

    ckpt = values.get("--ckpt")
    if ckpt:
        ckpt_path = Path(ckpt)
        if not ckpt_path.exists():
            raise common.usage(
                f"checkpoint not found: {ckpt}",
                hint="pass a checkpoint directory produced by the train stage",
            )
        ckpt = str(ckpt_path.resolve())

    notes: list[str] = []
    if requested in JUDGE_TARGETS:
        notes.append(
            f"--target {requested} maps to eval target mock plus the {requested} judge; "
            "the engine CLI's --target names the prediction target only"
        )
    if ckpt:
        notes.append(
            "--ckpt is recorded for provenance only; the eval targets pick their "
            "weights from the config"
        )
    if mapped_target in {"local", "line"}:
        notes.append(
            f"eval target {mapped_target} loads the checkpoint in-process (local) "
            "or calls the inference gateway line (line); see docs/CONFIG.md"
        )

    return {
        "requested_target": requested,
        "eval_target": mapped_target,
        "judge": mapped_judge,
        "endpoint": endpoint,
        "model": model,
        "api_key_env": values.get("--api-key-env"),
        "ckpt": ckpt,
        "run_id": values.get("--run-id") or values.get("--run"),
        "data_version": values.get("--data-version"),
        "notes": notes,
    }


def _apply_plan(config: Any, plan: dict[str, Any]) -> Any:
    update: dict[str, Any] = {"target": plan["eval_target"]}
    config = config.model_copy(update={"eval": config.eval.model_copy(update=update)})

    if plan["judge"]:
        stages = list(config.stages)
        index = next((i for i, stage in enumerate(stages) if stage.id == "eval"), None)
        if index is None:
            raise common.usage(
                "the configuration has no eval stage",
                hint="add { id: eval, kind: builtin } to stages",
            )
        stages[index] = stages[index].model_copy(update={"judge": plan["judge"]})
        config = config.model_copy(update={"stages": stages})

    if plan["endpoint"]:
        from ..config.models import Provider

        provider = Provider(
            name="cli_eval_target",
            base_url=plan["endpoint"],
            api_key_env=plan["api_key_env"],
            model=plan["model"],
            roles=["eval_target"],
        )
        providers = [entry for entry in config.models.providers if entry.name != provider.name]
        providers.append(provider)
        config = config.model_copy(
            update={"models": config.models.model_copy(update={"providers": providers})}
        )
    return config


def _outcome_payload(envelope: Any, outcome: Any) -> dict[str, Any]:
    exit_code = outcome.exit_code
    error = None
    steps: list[str] = []
    if exit_code != 0:
        # Exit 2 and 4 (configuration, missing keys or an unavailable target) are
        # raised before any question is scored; exit 1 covers execution failures
        # and the consecutive-provider-error stop. All of them carry one
        # structured error that belongs in the envelope.
        errors = outcome.result.get("errors") or [outcome.result.get("error") or {}]
        error = errors[0] if errors and errors[0] else None
        if error and error.get("hint"):
            steps.append(error["hint"])
    if exit_code == 3:
        steps.append(
            "Inspect the gate result and the evaluation failures; adjust data or "
            "thresholds and re-run."
        )
    return envelope(
        ok=exit_code == 0,
        exit_code=exit_code,
        command="eval",
        error=error,
        artifacts=outcome.artifact_paths(),
        next_steps=steps,
        data=outcome.summary(),
        stage="eval",
    )


def _print_outcome(payload: dict[str, Any]) -> None:
    data = payload.get("data") or {}
    print(
        common.summary_line(
            "eval_run:",
            f"run={data.get('run_id')}",
            f"status={data.get('status')}",
            f"exit={payload['exit_code']}",
        )
    )
    result = data.get("result") or {}
    if isinstance(result, dict) and "pass_rate" in result:
        print(
            common.summary_line(
                "result:",
                f"pass_rate={result.get('pass_rate')}",
                f"passed={result.get('passed')}/{result.get('total')}",
                f"verdict={result.get('verdict')}",
            )
        )
    for path in payload.get("artifacts", []):
        print(f"artifact: {path}")
    error = payload.get("error")
    if error:
        print(f"error: {error.get('message')}", file=sys.stderr)
        if error.get("hint"):
            print(f"hint: {error['hint']}", file=sys.stderr)


if __name__ == "__main__":  # pragma: no cover - exercised through the wrapper
    raise SystemExit(main())
