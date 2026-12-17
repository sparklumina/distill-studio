"""Python engine CLI for the Distill Studio pipeline.

The Node CLI dispatches engine commands here and passes the JSON envelope and
exit code through unchanged; humans can also run it directly:

    python -m distill_studio_pipeline.cli validate ./distill.yaml --json
    python -m distill_studio_pipeline.cli data freeze --name toy-v1 --json
    python -m distill_studio_pipeline.cli run --json

Every command prints exactly one JSON envelope with ``--json`` and uses the
documented exit codes: 0 ok, 1 execution failure, 2 configuration or usage
error, 3 gate not passed, 4 environment gap.
"""

from __future__ import annotations

import json
import posixpath
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import __version__
from .config.models import Config
from .config.schema import export_json_schema_text, write_json_schema
from .config.validate import ValidationResult, make_error, validate_path
from .dataset import freeze_data, validate_source
from .errors import PipelineError
from .providers import ProviderError, check_providers, list_providers
from .runner import (
    dry_run_plan,
    run_pipeline,
    run_single,
    work_root_of,
)
from .synth import run_synthesis
from .util import relative_to

DEFAULT_SCHEMA_PATH = "./presets/distill.schema.json"

ENVELOPE_ERROR_KEYS = ("code", "message", "hint", "field_path", "did_you_mean")

STAGE_COMMANDS = {"train", "eval", "gate", "report"}


def _envelope_error(error: dict[str, Any] | None) -> dict[str, Any] | None:
    """Project an internal error onto the five public envelope keys.

    ``data.errors[]`` keeps the full diagnostics (including ``line`` and
    ``column``); the envelope ``error`` stays exactly the documented shape so
    Node and Python callers can rely on it.
    """
    if error is None:
        return None
    return {key: error.get(key) for key in ENVELOPE_ERROR_KEYS}


HELP = f"""\
distill-studio engine {__version__} — pipeline commands (Python engine)

Usage:
  python -m distill_studio_pipeline.cli <command> [options]

Commands:
  validate [path] [--json]
      Validate a distill.yaml file or a project directory containing one.
  config check [path] [--json] [--export-schema [<path>]]
      Validate a configuration and optionally write the JSON Schema
      (default target: {DEFAULT_SCHEMA_PATH}).
  data validate [--source <source>] [--schema <json-or-path>] [--merge <template>]
      Validate a data source without writing anything.
  data freeze --name <name> [--source <source>] [--merge <template>]
      [--include-warnings] [--ignore-errors]
      Freeze one content-addressed data version.
  synthesize [--dry-run] [--sample N] [--run-id <id>] [--yes] [--resume]
      Generate teacher candidates; --dry-run estimates calls without calling.
  providers list [--name <provider>]
      List configured cloud providers; keys are only reported as present/absent.
  providers check [--name <provider>] [--timeout <seconds>]
      Send one lightweight request per provider (exit 1 if any is unreachable).
  run [--from <stage>] [--to <stage>] [--run-id <id>] [--data-version <id>]
      [--adapter <name>] [--preset <id>] [--created-by cli|ui|agent]
      Execute the configured pipeline stages and write lineage.
  train [--adapter <name>] [--preset <id>] [--data-version <id>] [--dry-run]
      Run the training stage (a fresh run unless --run is given).
  eval [--run <id>] [--target <target>]
  gate [--run <id>]
  report [--run <id>]
      Re-run one stage against the latest (or named) run.

Sources:
  template:<id>   seeded template (e.g. toy-nlu)
  dir:<path>      every *.jsonl file in a directory
  file:<path>     one .jsonl file
  synth:<run>     accepted samples from data/synth/<run> (alias: teacher:<run>)
  Relative paths resolve against the directory holding distill.yaml.

Global options:
  -c, --config <path>   configuration file (default: <cwd>/distill.yaml)
  --json                print exactly one JSON envelope on stdout
  -h, --help            print this help and exit
  -v, --version         print the engine version and exit

Exit codes: 0 ok, 1 execution failure, 2 config/usage error, 3 gate failed,
4 environment gap.
"""


def envelope(
    *,
    ok: bool,
    exit_code: int,
    command: str,
    error: dict[str, Any] | None = None,
    artifacts: list[str] | None = None,
    next_steps: list[str] | None = None,
    data: dict[str, Any] | None = None,
    stage: str | None = None,
) -> dict[str, Any]:
    """Build the shared JSON envelope (identical shape on the Node side)."""
    return {
        "ok": ok,
        "exit_code": exit_code,
        "command": command,
        "stage": stage,
        "error": _envelope_error(error),
        "artifacts": list(artifacts or []),
        "next": list(next_steps or []),
        "data": dict(data or {}),
    }


def _emit(payload: dict[str, Any], as_json: bool, printer: Any | None = None) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    elif printer is not None:
        printer(payload)
    return int(payload["exit_code"])


def _fail(command: str, exc: PipelineError, as_json: bool, stage: str | None = None) -> int:
    payload = envelope(
        ok=False,
        exit_code=exc.exit_code,
        command=command,
        error=exc.as_error(),
        next_steps=[exc.hint] if exc.hint else [],
        data=exc.data,
        stage=stage,
    )
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        if exc.field_path:
            print(f"  field: {exc.field_path}", file=sys.stderr)
        if exc.hint:
            print(f"  hint: {exc.hint}", file=sys.stderr)
    return exc.exit_code


def _usage(message: str, hint: str) -> PipelineError:
    return PipelineError("usage_error", message, hint=hint, exit_code=2)


def _config_target(
    positional: str | None, config_option: str | None, *, command: str
) -> str:
    """Resolve the config path for ``validate`` and ``config check``.

    A positional path wins, then the global ``-c/--config`` value, then the
    current directory (where ``distill.yaml`` is looked up). Passing both is
    only ambiguous when they disagree, which is a usage error rather than a
    silent pick.
    """
    if positional is not None and config_option is not None:
        if _resolve_target(positional) != _resolve_target(config_option):
            raise _usage(
                "Both a positional path and -c/--config were given with different values.",
                f"Pass the configuration once: `distill-studio {command} [path]` "
                "or `-c <path>`.",
            )
    return positional if positional is not None else config_option or "."


def _resolve_target(path: str) -> str:
    """Compare config targets by their absolute, normalised form."""
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = Path.cwd() / candidate
    return posixpath.normpath(str(candidate))


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------


def _result_data(result: ValidationResult) -> dict[str, Any]:
    data: dict[str, Any] = {
        "config_path": result.config_path,
        "errors": result.errors,
        "warnings": result.warnings,
    }
    if result.config is not None:
        data["config"] = result.config
    return data


def _next_steps(result: ValidationResult) -> list[str]:
    if result.ok:
        return ["Run `distill-studio doctor` to check the local environment."]
    return ["Fix the reported configuration error(s), then re-run `distill-studio validate`."]


def _print_validation(result: ValidationResult) -> None:
    if result.ok:
        print(f"Configuration is valid: {result.config_path}")
        for warning in result.warnings:
            print(f"warning [{warning['code']}] {warning['message']}")
            if warning.get("hint"):
                print(f"  hint: {warning['hint']}")
        return
    print(f"Configuration is invalid: {result.config_path}", file=sys.stderr)
    for error in result.errors:
        location = f" (line {error['line']})" if error.get("line") else ""
        print(f"error [{error['code']}]{location} {error['message']}", file=sys.stderr)
        if error.get("field_path"):
            print(f"  field: {error['field_path']}", file=sys.stderr)
        if error.get("hint"):
            print(f"  hint: {error['hint']}", file=sys.stderr)


def _run_validate(path: str, *, as_json: bool, command: str) -> int:
    result = validate_path(path)
    exit_code = 0 if result.ok else 2
    payload = envelope(
        ok=result.ok,
        exit_code=exit_code,
        command=command,
        error=result.error,
        next_steps=_next_steps(result),
        data=_result_data(result),
    )
    return _emit(payload, as_json, lambda _payload: _print_validation(result))


def _run_config_check(
    path: str, *, as_json: bool, command: str, export_schema: str | None
) -> int:
    result = validate_path(path)
    artifacts: list[str] = []
    if result.ok and export_schema is not None:
        try:
            artifacts.append(write_json_schema(export_schema))
        except OSError as exc:
            error = make_error(
                "schema_write_failed",
                f"Cannot write the JSON Schema to {export_schema}: {exc.strerror or exc}",
                hint="Choose a writable path and re-run the command.",
            )
            payload = envelope(
                ok=False,
                exit_code=1,
                command=command,
                error=error,
                data=_result_data(result),
            )
            if as_json:
                return _emit(payload, True)
            print(f"error [{error['code']}] {error['message']}", file=sys.stderr)
            return 1

    exit_code = 0 if result.ok else 2
    payload = envelope(
        ok=result.ok,
        exit_code=exit_code,
        command=command,
        error=result.error,
        artifacts=artifacts,
        next_steps=_next_steps(result),
        data=_result_data(result),
    )

    def printer(_payload: dict[str, Any]) -> None:
        _print_validation(result)
        for artifact in artifacts:
            print(f"wrote {artifact}")

    return _emit(payload, as_json, printer)


def _load_config(config_option: str | None) -> tuple[Config, Path]:
    """Validate and load the project configuration for an execution command."""
    candidate = Path(config_option) if config_option else Path.cwd() / "distill.yaml"
    result = validate_path(str(candidate))
    if not result.ok:
        first = result.errors[0]
        raise PipelineError(
            str(first.get("code", "invalid_value")),
            str(first.get("message", "The configuration is invalid.")),
            hint=str(first.get("hint") or ""),
            exit_code=2,
            field_path=first.get("field_path"),
            did_you_mean=first.get("did_you_mean"),
            data={
                "errors": result.errors,
                "warnings": result.warnings,
                "config_path": result.config_path,
            },
        )
    assert result.config is not None
    return Config.model_validate(result.config), Path(result.config_path)


# ---------------------------------------------------------------------------
# Option parsing
# ---------------------------------------------------------------------------


def _parse_options(
    tokens: list[str],
    *,
    flags: set[str] | None = None,
    values: set[str] | None = None,
    allow_positional: bool = False,
    command: str = "",
) -> tuple[dict[str, Any], list[str]]:
    flags = flags or set()
    values = values or set()
    options: dict[str, Any] = {}
    positional: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token in flags:
            options[token] = True
        elif token in values:
            if index + 1 >= len(tokens):
                raise _usage(
                    f"{token} needs a value.",
                    f"Usage: distill-studio {command} --help",
                )
            options[token] = tokens[index + 1]
            index += 1
        elif token.startswith("-"):
            raise _usage(
                f"Unknown option: {token}",
                "Run `distill-studio --help` to see the supported commands and options.",
            )
        elif allow_positional:
            positional.append(token)
        else:
            raise _usage(
                f"Unexpected argument: {token}",
                "Run `distill-studio --help` to see the supported commands and options.",
            )
        index += 1
    return options, positional


# ---------------------------------------------------------------------------
# Data commands
# ---------------------------------------------------------------------------


def _run_data_validate(
    as_json: bool,
    config_option: str | None,
    source: str | None,
    schema: str | None = None,
    merge: str | None = None,
) -> int:
    command = "data validate"
    config, config_path = _load_config(config_option)
    work_root = work_root_of(config, config_path.parent)
    data = validate_source(config, config_path.parent, source, schema=schema, merge=merge)
    exit_code = 0 if data["summary"]["errors"] == 0 else 2
    ok = exit_code == 0
    payload = envelope(
        ok=ok,
        exit_code=exit_code,
        command=command,
        next_steps=(
            ["Run `distill-studio data freeze --name <name>` to freeze this source."]
            if ok
            else ["Fix the reported data errors, then re-run `distill-studio data validate`."]
        ),
        data={
            **data,
            "work_root": relative_to(work_root.parent, work_root),
            "source_option": source,
        },
    )
    return _emit(payload, as_json, _print_data_validate)


def _print_data_validate(payload: dict[str, Any]) -> None:
    data = payload["data"]
    summary = data["summary"]
    if payload["ok"]:
        print(
            f"Data source looks valid: {summary['total']} sample(s), "
            f"{summary['warnings']} warning(s)."
        )
    else:
        print(
            f"Data source has {summary['errors']} error(s) and "
            f"{summary['warnings']} warning(s).",
            file=sys.stderr,
        )
    counts = data["split_counts"]
    print(f"split: train={counts['train']} heldout={counts['heldout']} corpus={counts['corpus']}")
    for issue in data["issues"]:
        stream = sys.stderr if issue["level"] == "error" else sys.stdout
        location = f" row {issue['row']}" if issue.get("row") else ""
        print(f"{issue['level']} [{issue['code']}]{location}: {issue['message']}", file=stream)


def _run_data_freeze(
    as_json: bool,
    config_option: str | None,
    *,
    name: str | None,
    source: str | None,
    include_warnings: bool,
    ignore_errors: bool,
    merge: str | None = None,
) -> int:
    command = "data freeze"
    if not name:
        raise _usage(
            "data freeze needs --name <name>.",
            "Usage: distill-studio data freeze --name toy-v1 [--source template:toy-nlu].",
        )
    config, config_path = _load_config(config_option)
    work_root = work_root_of(config, config_path.parent)
    data = freeze_data(
        config,
        config_path.parent,
        work_root,
        source,
        name,
        include_warnings=include_warnings,
        ignore_errors=ignore_errors,
        merge=merge,
    )
    version_dir = work_root / "data" / "versions" / data["id"]
    artifacts = [
        relative_to(work_root, version_dir / f"{split}.jsonl")
        for split in ("corpus", "train", "heldout")
    ] + [
        relative_to(work_root, version_dir / "manifest.json"),
        relative_to(work_root, version_dir / "checks.json"),
    ]
    payload = envelope(
        ok=True,
        exit_code=0,
        command=command,
        artifacts=artifacts,
        next_steps=[
            f"Run `distill-studio run --data-version {data['id']}` to execute the pipeline."
        ],
        data=data,
    )
    return _emit(payload, as_json, _print_data_freeze)


def _print_data_freeze(payload: dict[str, Any]) -> None:
    data = payload["data"]
    counts = data["counts"]
    guards = data.get("guards_summary") or {}
    print(f"Froze data version {data['id']} ({data['name']})")
    print(f"sha256: {data['sha']}")
    print(
        f"counts: corpus={counts.get('corpus')} train={counts.get('train')} "
        f"heldout={counts.get('heldout')}"
    )
    print(
        f"guards: pass={guards.get('pass', 0)} warn={guards.get('warn', 0)} "
        f"fail={guards.get('fail', 0)}"
    )
    print(f"path: {data['path']}")


# ---------------------------------------------------------------------------
# Provider commands
# ---------------------------------------------------------------------------


def _provider_list_rows(config: Config, name: str | None) -> list[dict[str, Any]]:
    rows = list_providers(config)
    if name is None:
        return rows
    selected = [row for row in rows if row["name"] == name]
    if not selected:
        available = ", ".join(row["name"] for row in rows) or "none"
        raise ProviderError(
            "invalid_reference",
            f"Unknown provider '{name}'.",
            hint=f"Defined providers: {available}.",
            exit_code=2,
        )
    return selected


def _print_providers_list(payload: dict[str, Any]) -> None:
    rows = payload["data"]["providers"]
    if not rows:
        print("No providers configured.")
        return
    for row in rows:
        if row["mock"]:
            state = "not needed"
        else:
            state = "present" if row["key_present"] else "missing"
        key = row["api_key_env"] or "none"
        print(f"{row['name']}: model={row['model']} key={key} ({state})")
        print(f"  roles: {', '.join(row['roles'])}")
        print(f"  base_url: {row['base_url']}")


def _print_providers_check(payload: dict[str, Any]) -> None:
    for row in payload["data"]["results"]:
        if row["reachable"]:
            print(f"{row['name']}: reachable ({row.get('latency_ms', 0)} ms)")
        else:
            error = row.get("error") or {}
            print(f"{row['name']}: unreachable [{error.get('kind')}]", file=sys.stderr)
            if error.get("message"):
                print(f"  {error['message']}", file=sys.stderr)
            if error.get("hint"):
                print(f"  hint: {error['hint']}", file=sys.stderr)


def _run_providers(
    as_json: bool,
    config_option: str | None,
    subcommand: str,
    options: dict[str, Any],
) -> int:
    command = f"providers {subcommand}"
    config, _config_path = _load_config(config_option)
    name = options.get("--name")

    if subcommand == "list":
        rows = _provider_list_rows(config, name)
        payload = envelope(
            ok=True,
            exit_code=0,
            command=command,
            next_steps=(
                ["Run `distill-studio providers check` to send one test request per provider."]
                if rows
                else ["Add endpoints under models.providers in distill.yaml."]
            ),
            data={"providers": rows},
        )
        return _emit(payload, as_json, _print_providers_list)

    timeout = 10.0
    raw_timeout = options.get("--timeout")
    if raw_timeout is not None:
        try:
            timeout = float(raw_timeout)
        except (TypeError, ValueError):
            raise _usage(
                f"--timeout must be a number, got '{raw_timeout}'.",
                "Usage: distill-studio providers check [--name <provider>] [--timeout 10].",
            ) from None
        if timeout <= 0:
            raise _usage(
                "--timeout must be greater than zero.",
                "Usage: distill-studio providers check [--timeout 10].",
            )

    result = check_providers(config, name=name, timeout=timeout)
    if result["reachable"]:
        payload = envelope(
            ok=True,
            exit_code=0,
            command=command,
            next_steps=["Run `distill-studio synthesize --dry-run` to estimate teacher cost."],
            data=result,
        )
        return _emit(payload, as_json, _print_providers_check)

    failed = [row["name"] for row in result["results"] if not row["reachable"]]
    error = make_error(
        "provider_unreachable",
        f"{len(failed)} of {len(result['results'])} provider(s) unreachable: "
        + ", ".join(failed)
        + ".",
        hint=(
            "Inspect data.results for each provider's error kind and hint, fix "
            "base_url/api_key_env/timeout, then re-run `distill-studio providers check`."
        ),
    )
    payload = envelope(
        ok=False,
        exit_code=1,
        command=command,
        error=error,
        next_steps=[error["hint"]],
        data=result,
    )
    return _emit(payload, as_json, _print_providers_check)


# ---------------------------------------------------------------------------
# Synthesis command
# ---------------------------------------------------------------------------


def _print_synthesize(payload: dict[str, Any]) -> None:
    data = payload["data"]
    if data.get("dry_run"):
        print(
            f"synthesize dry run: {data['estimated_calls']} call(s), "
            f"~{data['estimated_tokens']} token(s), teacher={data['teacher']}"
        )
        print(
            f"budget: calls<={data['budget']['max_calls']} "
            f"tokens<={data['budget']['max_tokens']} "
            f"concurrency={data['budget']['concurrency']} "
            f"fits={data['fits_budget']}"
        )
        return
    print(
        f"synthesize {data['run_id']}: calls={data['calls']} "
        f"accepted={data['accepted']} rejected={data['rejected']} "
        f"stopped={data['stopped_reason']}"
    )
    print(
        f"tokens: prompt={data['prompt_tokens']} "
        f"completion={data['completion_tokens']} total={data['total_tokens']}"
    )
    for path in payload.get("artifacts", []):
        print(f"wrote {path}")
    for step in payload.get("next", []):
        print(f"next: {step}")


def _run_synthesize(
    as_json: bool, config_option: str | None, options: dict[str, Any]
) -> int:
    command = "synthesize"
    config, config_path = _load_config(config_option)
    dry_run = bool(options.get("--dry-run"))
    if not config.synthesize.enabled:
        raise PipelineError(
            "invalid_value",
            "synthesize is disabled in this project.",
            hint=(
                "Set `synthesize.enabled: true` in distill.yaml, configure "
                "`synthesize.teacher` (a provider name or 'mock'), then re-run."
            ),
            exit_code=2,
            field_path="synthesize.enabled",
        )
    if not dry_run and not options.get("--yes"):
        raise PipelineError(
            "confirmation_required",
            "synthesize spends teacher calls; re-run with --yes to confirm.",
            hint=(
                "Use `distill-studio synthesize --dry-run` to estimate cost first, "
                "then `distill-studio synthesize --yes`."
            ),
            exit_code=2,
            field_path="synthesize.enabled",
        )
    sample: int | None = None
    if options.get("--sample") is not None:
        try:
            sample = int(options["--sample"])
        except (TypeError, ValueError):
            raise _usage(
                f"--sample must be an integer, got '{options['--sample']}'.",
                "Usage: distill-studio synthesize --sample 2 --yes.",
            ) from None
        if sample < 1:
            raise _usage(
                "--sample must be at least 1.",
                "Usage: distill-studio synthesize --sample 2 --yes.",
            )
    resume = bool(options.get("--resume"))
    if resume and not options.get("--run-id"):
        raise _usage(
            "--resume needs --run-id <id>.",
            "Usage: distill-studio synthesize --resume --run-id <id> --yes.",
        )

    work_root = work_root_of(config, config_path.parent)
    result = run_synthesis(
        config,
        config_path.parent,
        work_root,
        run_id=options.get("--run-id"),
        sample=sample,
        dry_run=dry_run,
        resume=resume,
    )
    if dry_run:
        report = result["report"]
        payload = envelope(
            ok=True,
            exit_code=0,
            command=command,
            next_steps=["Re-run with --yes to spend the estimated teacher calls."],
            data=report,
        )
        return _emit(payload, as_json, _print_synthesize)

    report = result["report"]
    artifacts = [
        relative_to(work_root, Path(path))
        for path in result["paths"].values()
        if Path(path).is_file()
    ]
    payload = envelope(
        ok=True,
        exit_code=0,
        command=command,
        stage="synthesize",
        artifacts=artifacts,
        next_steps=[
            f"Run `distill-studio data freeze --name {report['run_id']} "
            f"--source synth:{report['run_id']}` to freeze the accepted samples."
        ],
        data=report,
    )
    return _emit(payload, as_json, _print_synthesize)


# ---------------------------------------------------------------------------
# Pipeline commands
# ---------------------------------------------------------------------------


def _print_run(payload: dict[str, Any]) -> None:
    data = payload["data"]
    print(f"run: {data.get('run_id')}")
    print(f"status: {data.get('status')} verdict: {data.get('verdict')}")
    for stage in data.get("stages", []):
        duration = stage.get("duration_s")
        suffix = f" ({duration:.2f}s)" if isinstance(duration, (int, float)) else ""
        print(f"  [{stage['status']}] {stage['id']}{suffix}")
    gate = data.get("gate")
    if isinstance(gate, dict):
        print("gates:")
        for item in gate.get("gates", []):
            rate = item.get("rate")
            measured = "not measured" if item.get("rate") is None else f"{rate}"
            print(
                f"  [{item['status']}] {item['id']} {item['op']} {item['value']:g} "
                f"(measured {measured})"
            )
    report = data.get("report")
    if isinstance(report, dict):
        print(f"report: reports/{data['run_id']}/REPORT.md")
    for path in payload.get("artifacts", []):
        print(f"wrote {path}")
    for step in payload.get("next", []):
        print(f"next: {step}")


def _print_stage(payload: dict[str, Any]) -> None:
    data = payload["data"]
    principal = data.get("result", data)
    print(f"stage: {data.get('stage')} (run {data.get('run_id')})")
    for key in ("adapter", "preset", "verdict", "pass_rate", "total", "passed", "failed", "status"):
        if key in principal and principal[key] is not None:
            print(f"{key}: {principal[key]}")
    if isinstance(principal.get("gates"), list):
        for item in principal["gates"]:
            print(f"  [{item['status']}] {item['id']} {item['reason']}")
    for path in payload.get("artifacts", []):
        print(f"wrote {path}")
    for step in payload.get("next", []):
        print(f"next: {step}")


def _outcome_payload(
    command: str,
    outcome: Any,
    *,
    stage: str | None = None,
    next_steps: list[str] | None = None,
) -> dict[str, Any]:
    exit_code = outcome.exit_code
    error = None
    steps = list(next_steps or [])
    if exit_code == 1 or (exit_code == 2 and outcome.status == "failed"):
        errors = outcome.result.get("errors") or [outcome.result.get("error") or {}]
        error = errors[0] if errors else None
        if error and error.get("hint") and error["hint"] not in steps:
            steps.append(error["hint"])
    elif exit_code == 3:
        steps.append(
            "Inspect the gate result and the evaluation failures; adjust data or "
            "thresholds and re-run."
        )
    elif exit_code == 0 and not steps:
        steps.append("Run `distill-studio status` to see the project view.")
    return envelope(
        ok=exit_code == 0,
        exit_code=exit_code,
        command=command,
        error=error,
        artifacts=outcome.artifact_paths(),
        next_steps=steps,
        data=outcome.summary(),
        stage=stage or outcome.stage,
    )


def _run_pipeline_command(
    command: str,
    as_json: bool,
    config_option: str | None,
    options: dict[str, Any],
) -> int:
    config, config_path = _load_config(config_option)
    if command == "run":
        outcome = run_pipeline(
            config,
            config_path,
            from_stage=options.get("--from"),
            to_stage=options.get("--to"),
            run_id=options.get("--run-id"),
            data_version=options.get("--data-version"),
            adapter=options.get("--adapter"),
            preset=options.get("--preset"),
            created_by=options.get("--created-by", "cli"),
        )
        payload = _outcome_payload(command, outcome)
        return _emit(payload, as_json, _print_run)

    if command == "train" and options.get("--dry-run"):
        plan = dry_run_plan(
            config,
            config_path,
            adapter=options.get("--adapter"),
            preset=options.get("--preset"),
            data_version=options.get("--data-version"),
        )
        payload = envelope(
            ok=True,
            exit_code=0,
            command="train",
            next_steps=["Re-run without --dry-run to train for real."],
            data=plan,
        )
        if as_json:
            return _emit(payload, True)
        print(f"dry run: adapter={plan['adapter']} preset={plan['preset']}")
        print(f"dataset: {plan['dataset']} ({plan['samples']} sample(s))")
        print(f"params: {json.dumps(plan['params'], sort_keys=True)}")
        return 0

    outcome = run_single(
        command,
        config,
        config_path,
        run_id=options.get("--run"),
        data_version=options.get("--data-version"),
        adapter=options.get("--adapter"),
        preset=options.get("--preset"),
        target=options.get("--target"),
    )
    payload = _outcome_payload(command, outcome, stage=command)
    return _emit(payload, as_json, _print_stage)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _env_envelope(command: str, message: str) -> int:
    print(
        json.dumps(
            envelope(
                ok=False,
                exit_code=2,
                command=command,
                error=make_error(
                    "usage_error",
                    message,
                    hint="Run with --help to see the supported commands and options.",
                ),
            ),
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
        )
    )
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point: parse argv (without the program name) and run one command."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "-h" in args or "--help" in args:
        print(HELP, end="")
        return 0
    if "-v" in args or "--version" in args:
        print(__version__)
        return 0

    as_json = "--json" in args
    args = [arg for arg in args if arg != "--json"]

    config_option: str | None = None
    cleaned: list[str] = []
    index = 0
    while index < len(args):
        token = args[index]
        if token in {"-c", "--config"}:
            if index + 1 >= len(args):
                if as_json:
                    return _env_envelope("cli", f"{token} needs a configuration path.")
                print(f"error [usage_error] {token} needs a configuration path", file=sys.stderr)
                return 2
            config_option = args[index + 1]
            index += 2
            continue
        cleaned.append(token)
        index += 1
    args = cleaned

    export_schema: str | None = None
    if "--export-schema" in args:
        at = args.index("--export-schema")
        args.pop(at)
        if at < len(args) and not args[at].startswith("-"):
            export_schema = args.pop(at)
        else:
            export_schema = DEFAULT_SCHEMA_PATH

    if not args:
        if as_json:
            return _env_envelope("config", "No command given.")
        print(HELP, end="")
        return 0

    command = args[0]
    rest = args[1:]

    try:
        if command in {"--export-schema", "schema"}:
            print(export_json_schema_text(), end="")
            return 0

        if command == "validate":
            positional: list[str] = []
            if rest:
                _options, positional = _parse_options(
                    rest, allow_positional=True, command="validate"
                )
                if len(positional) > 1:
                    raise _usage(
                        "validate accepts at most one path.",
                        "Usage: distill-studio validate [path]",
                    )
            target = _config_target(
                positional[0] if positional else None,
                config_option,
                command="validate",
            )
            return _run_validate(target, as_json=as_json, command="validate")

        if command == "config":
            if not rest or rest[0] != "check":
                raise _usage(
                    f"Unknown config subcommand: {rest[0]}" if rest else
                    "The config command needs a subcommand: check.",
                    "Usage: distill-studio config check [path] [--export-schema [<path>]].",
                )
            options, positional = _parse_options(
                rest[1:], allow_positional=True, command="config check"
            )
            if len(positional) > 1:
                raise _usage(
                    "config check accepts at most one path.",
                    "Usage: distill-studio config check [path]",
                )
            target = _config_target(
                positional[0] if positional else None,
                config_option,
                command="config check",
            )
            return _run_config_check(
                target, as_json=as_json, command="config check", export_schema=export_schema
            )

        if command == "data":
            if not rest or rest[0] not in {"validate", "freeze"}:
                raise _usage(
                    f"Unknown data subcommand: {rest[0]}" if rest else
                    "The data command needs a subcommand: validate or freeze.",
                    "Usage: distill-studio data validate|freeze [options].",
                )
            subcommand = rest[0]
            if subcommand == "validate":
                options, _ = _parse_options(
                    rest[1:],
                    values={"--source", "--schema", "--merge"},
                    command="data validate",
                )
                return _run_data_validate(
                    as_json,
                    config_option,
                    options.get("--source"),
                    options.get("--schema"),
                    options.get("--merge"),
                )
            options, _ = _parse_options(
                rest[1:],
                flags={"--include-warnings", "--ignore-errors"},
                values={"--source", "--name", "--merge"},
                command="data freeze",
            )
            return _run_data_freeze(
                as_json,
                config_option,
                name=options.get("--name"),
                source=options.get("--source"),
                include_warnings=bool(options.get("--include-warnings")),
                ignore_errors=bool(options.get("--ignore-errors")),
                merge=options.get("--merge"),
            )

        if command == "synthesize":
            options, _ = _parse_options(
                rest,
                flags={"--dry-run", "--yes", "--resume"},
                values={"--sample", "--run-id"},
                command="synthesize",
            )
            return _run_synthesize(as_json, config_option, options)

        if command == "providers":
            if not rest or rest[0] not in {"list", "check"}:
                raise _usage(
                    f"Unknown providers subcommand: {rest[0]}" if rest else
                    "The providers command needs a subcommand: list or check.",
                    "Usage: distill-studio providers list|check "
                    "[--name <provider>] [--timeout 10].",
                )
            subcommand = rest[0]
            options, _ = _parse_options(
                rest[1:],
                values={"--name", "--timeout"},
                command=f"providers {subcommand}",
            )
            return _run_providers(as_json, config_option, subcommand, options)

        if command == "run":
            options, _ = _parse_options(
                rest,
                values={
                    "--from",
                    "--to",
                    "--run-id",
                    "--data-version",
                    "--adapter",
                    "--preset",
                    "--created-by",
                },
                command="run",
            )
            return _run_pipeline_command("run", as_json, config_option, options)

        if command in STAGE_COMMANDS:
            flags = {"--dry-run"} if command == "train" else set()
            values = {"--run", "--adapter", "--preset", "--data-version"}
            if command == "eval":
                values.add("--target")
            options, _ = _parse_options(
                rest, flags=flags, values=values, command=command
            )
            return _run_pipeline_command(command, as_json, config_option, options)

    except PipelineError as exc:
        return _fail(command, exc, as_json, stage=command if command in STAGE_COMMANDS else None)

    if as_json:
        return _env_envelope(command, f"Unknown command: {command}")
    print(f"error [usage_error] unknown command: {command}\n", file=sys.stderr)
    print(HELP, end="", file=sys.stderr)
    return 2


if __name__ == "__main__":  # pragma: no cover - process entry point
    sys.exit(main())
