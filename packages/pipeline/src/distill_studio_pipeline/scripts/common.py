"""Shared plumbing for the preset script modules.

Everything here is deliberately dependency-light: the modules import the
pipeline package lazily so ``--help`` and ``--dry-run`` work even when the
optional training extra is not installed.
"""

from __future__ import annotations

import json
import math
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NoReturn

from ..errors import PipelineError

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2
EXIT_GATE = 3
EXIT_ENVIRONMENT = 4

HELP_FLAGS = ("--help", "-h")
ALIASES = {"-c": "--config", "-o": "--out"}

DEFAULT_TRAINING_PARAMS: dict[str, Any] = {
    "epochs": 3,
    "lr": 2.0e-5,
    "min_lr": 2.0e-6,
    "warmup_steps": 20,
    "global_batch": 32,
    "micro_batch": 8,
    "max_len": 1024,
    "full_length_mode": False,
    "seed": 0,
}

INSTALL_PIPELINE_HINT = 'pip install -e "./packages/pipeline"'
INSTALL_TRAINING_HINT = 'pip install -e "./packages/pipeline[train]"'
INSTALL_SERVER_HINT = 'pip install -e "./packages/server"'


class ScriptError(Exception):
    """One user-readable script failure with an exit code and optional hint."""

    def __init__(
        self,
        message: str,
        *,
        hint: str = "",
        exit_code: int = EXIT_USAGE,
        data: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.exit_code = exit_code
        self.data = data or {}


def usage(message: str, *, hint: str = "") -> ScriptError:
    return ScriptError(message, hint=hint, exit_code=EXIT_USAGE)


def environment_gap(message: str, *, hint: str = "") -> ScriptError:
    return ScriptError(message, hint=hint, exit_code=EXIT_ENVIRONMENT)


def fail(message: str, *, hint: str = "", exit_code: int = EXIT_FAILURE) -> NoReturn:
    """Raise a :class:`ScriptError` (keeps ``raise`` sites short)."""
    raise ScriptError(message, hint=hint, exit_code=exit_code)


def execute(
    argv: Sequence[str],
    *,
    run: Callable[[list[str]], int],
    help_text: str,
) -> int:
    """Dispatch one script module: help first, then structured error mapping."""
    args = list(argv)
    if any(token in HELP_FLAGS for token in args):
        print(help_text)
        return EXIT_OK
    try:
        return run(args)
    except ScriptError as exc:
        _print_error(exc.message, exc.hint)
        return exc.exit_code
    except PipelineError as exc:
        _print_error(exc.message, exc.hint)
        return exc.exit_code


def _print_error(message: str, hint: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    if hint:
        print(f"hint: {hint}", file=sys.stderr)


# ------------------------------------------------------------------ parsing --


def parse_options(
    argv: Sequence[str],
    *,
    value_options: set[str],
    flag_options: set[str],
) -> tuple[dict[str, str], set[str], list[str]]:
    """Parse ``--key value``, ``--key=value``, flags and positionals.

    Repeated value options keep the last occurrence. The command adapter appends
    its five flags after any user template, so repetition is normal, not an
    error.
    """
    values: dict[str, str] = {}
    flags: set[str] = set()
    positionals: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        canonical = ALIASES.get(token, token) if token.startswith("-") else token
        if canonical in value_options:
            if index + 1 >= len(argv):
                raise usage(f"option {token} needs a value")
            values[canonical] = argv[index + 1]
            index += 2
            continue
        if canonical.startswith("--") and "=" in canonical:
            name, _, value = canonical.partition("=")
            if name not in value_options:
                raise usage(f"unknown option: {name}")
            values[name] = value
            index += 1
            continue
        if canonical in flag_options:
            flags.add(canonical)
            index += 1
            continue
        if canonical.startswith("-") and canonical != "-":
            raise usage(f"unknown option: {token}")
        positionals.append(token)
        index += 1
    return values, flags, positionals


TRAIN_VALUE_OPTIONS = {
    "--dataset",
    "--manifest",
    "--base-model",
    "--out",
    "--params",
    "--metrics",
    "--config",
    "--preset",
    "--epochs",
    "--lr",
    "--min-lr",
    "--warmup-steps",
    "--global-batch",
    "--micro-batch",
    "--max-len",
    "--seed",
    "--metrics-path",
}
TRAIN_FLAG_OPTIONS = {"--dry-run", "--lora", "--json", "--print-schema"}
TRAIN_POSITIONAL_ORDER = ("--dataset", "--manifest", "--base-model", "--out", "--params")


def parse_training_argv(argv: Sequence[str]) -> tuple[dict[str, str], set[str]]:
    """Parse the shared argv contract of the training scripts.

    Syntax: ``train_sft.sh [DATASET [MANIFEST [BASE_MODEL [OUT [PARAMS]]]]]``
    plus the named options. Both forms may be mixed; named options win.
    """
    values, flags, positionals = parse_options(
        argv, value_options=TRAIN_VALUE_OPTIONS, flag_options=TRAIN_FLAG_OPTIONS
    )
    if len(positionals) > len(TRAIN_POSITIONAL_ORDER):
        raise usage(
            "too many positional arguments",
            hint="usage: DATASET [MANIFEST [BASE_MODEL [OUT [PARAMS]]]]",
        )
    for name, value in zip(TRAIN_POSITIONAL_ORDER, positionals, strict=False):
        values.setdefault(name, value)
    return values, flags


def option_number(values: dict[str, str], name: str, caster: Callable[[str], Any]) -> Any:
    raw = values.get(name)
    if raw is None:
        return None
    try:
        return caster(raw)
    except (TypeError, ValueError):
        raise usage(f"invalid value for {name}: {raw!r}") from None


def training_overrides(values: dict[str, str]) -> dict[str, Any]:
    """Map the numeric CLI overrides onto recipe keys."""
    mapping = {
        "--epochs": ("epochs", int),
        "--lr": ("lr", float),
        "--min-lr": ("min_lr", float),
        "--warmup-steps": ("warmup_steps", int),
        "--global-batch": ("global_batch", int),
        "--micro-batch": ("micro_batch", int),
        "--max-len": ("max_len", int),
        "--seed": ("seed", int),
    }
    overrides: dict[str, Any] = {}
    for option, (key, caster) in mapping.items():
        value = option_number(values, option, caster)
        if value is not None:
            overrides[key] = value
    return overrides


# ------------------------------------------------------------------ config --


def load_config(option: str | None, *, required: bool = False):
    """Load and validate ``distill.yaml``; ``None`` when absent and optional."""
    from ..config import Config, validate_path

    candidate = Path(option) if option else Path.cwd() / "distill.yaml"
    if option is None and not candidate.is_file():
        if required:
            raise usage(
                "no configuration file found",
                hint="pass -c/--config <path> or run from a project directory",
            )
        return None, None
    result = validate_path(str(candidate))
    if not result.ok or result.config is None:
        error = result.error or {}
        raise usage(
            f"invalid configuration: {error.get('message', candidate)}",
            hint=str(error.get("hint") or ""),
        )
    return Config.model_validate(result.config), Path(result.config_path)


def resolve_training_params(
    *,
    params_path: str | None,
    config: Any | None,
    preset: str | None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recipe for a script run: preset defaults, config overrides, file, flags."""
    recipe = dict(DEFAULT_TRAINING_PARAMS)
    if config is not None:
        from ..stages.train import resolve_params

        recipe.update(resolve_params(config, preset))
    if params_path:
        recipe.update(read_params(params_path))
    if overrides:
        recipe.update(overrides)
    validate_recipe(recipe)
    return recipe


def read_params(params_path: str) -> dict[str, Any]:
    """Read a params JSON file (or an inline JSON object)."""
    if params_path.lstrip().startswith("{"):
        text = params_path
        label = "--params"
    else:
        target = Path(params_path)
        if not target.is_file():
            raise usage(f"params file not found: {target}")
        try:
            text = target.read_text(encoding="utf-8")
        except OSError as exc:
            raise usage(f"cannot read params file {target}: {exc}") from None
        label = str(target)
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise usage(f"invalid params JSON in {label}: {exc}") from None
    if not isinstance(value, dict):
        raise usage(f"params must be a JSON object in {label}")
    return value


def validate_recipe(recipe: dict[str, Any]) -> None:
    """Check the numeric recipe fields and normalise their types."""
    integer_fields = ("epochs", "warmup_steps", "global_batch", "micro_batch", "max_len", "seed")
    for key in integer_fields:
        if key in recipe and recipe[key] is not None:
            try:
                recipe[key] = int(recipe[key])
            except (TypeError, ValueError):
                raise usage(f"training param {key} must be an integer") from None
    for key in ("lr", "min_lr"):
        if key in recipe and recipe[key] is not None:
            try:
                recipe[key] = float(recipe[key])
            except (TypeError, ValueError):
                raise usage(f"training param {key} must be a number") from None
    if int(recipe.get("epochs", 0)) < 1:
        raise usage("training param epochs must be at least 1")
    if int(recipe.get("global_batch", 0)) < 1:
        raise usage("training param global_batch must be at least 1")
    if int(recipe.get("micro_batch", 0)) < 1:
        raise usage("training param micro_batch must be at least 1")
    if int(recipe.get("max_len", 0)) < 1:
        raise usage("training param max_len must be at least 1")
    if float(recipe.get("lr", 0.0)) <= 0:
        raise usage("training param lr must be greater than zero")


def check_base_model(base_model: str | None) -> str:
    """Require a model path or id; reject an obviously broken local path."""
    if not base_model or not str(base_model).strip():
        raise usage(
            "no base model given",
            hint="pass --base-model <path-or-id> or set training.base_model in distill.yaml",
        )
    text = str(base_model)
    if (text.startswith((".", "/")) or "/" in text) and not Path(text).exists():
        raise usage(
            f"base model path does not exist: {text}",
            hint="pass a local checkpoint directory or a model id such as a preset name",
        )
    return text


# ------------------------------------------------------------------- inputs --


def read_dataset(path: str) -> list[dict[str, Any]]:
    """Read the rendered JSONL dataset, failing with a usage error."""
    from ..util import read_jsonl

    target = Path(path)
    if not target.is_file():
        raise usage(f"dataset not found: {target}")
    try:
        rows = read_jsonl(target)
    except (ValueError, json.JSONDecodeError) as exc:
        raise usage(f"invalid dataset {target}: {exc}") from None
    if not rows:
        raise usage(f"dataset is empty: {target}", hint="run the render stage first")
    return rows


def read_manifest(path: str | None) -> dict[str, Any] | None:
    """Read an optional run manifest; missing manifests are allowed."""
    if not path:
        return None
    target = Path(path)
    if not target.is_file():
        raise usage(f"manifest not found: {target}")
    try:
        value = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise usage(f"invalid manifest {target}: {exc}") from None
    if not isinstance(value, dict):
        raise usage(f"manifest must be a JSON object: {target}")
    return value


# ----------------------------------------------------------------- estimate --


def estimate_params_b(base_model: str, params: dict[str, Any]) -> tuple[float, str]:
    """Best-effort parameter count for the VRAM estimate, with its basis."""
    explicit = params.get("params_b")
    if explicit is not None:
        try:
            return float(explicit), "training.params.params_b"
        except (TypeError, ValueError):
            raise usage("training param params_b must be a number") from None
    from ..config.presets import load_presets

    text = str(base_model)
    for preset in load_presets():
        preset_id = str(preset.get("id", ""))
        if preset_id and preset_id in text:
            return float(preset.get("params_b", 1.0)), f"preset {preset_id}"
    return 1.0, "default 1.0B assumption"


def estimate_training(
    *,
    samples: int,
    params: dict[str, Any],
    base_model: str,
    lora: bool,
) -> dict[str, Any]:
    """Rough, documented estimates for a dry run (never a promise)."""
    epochs = int(params.get("epochs", 3))
    global_batch = max(1, int(params.get("global_batch", 32)))
    micro_batch = max(1, int(params.get("micro_batch", 8)))
    max_len = max(1, int(params.get("max_len", 1024)))
    steps_per_epoch = max(1, math.ceil(samples / global_batch)) if samples else 0
    steps = steps_per_epoch * epochs
    train_tokens = samples * max_len
    params_b, basis = estimate_params_b(base_model, params)
    if lora:
        # Frozen base weights plus a small adapter and its optimizer state.
        vram_gb = round(params_b * 2.4 + 1.0, 2)
        mode = "lora"
    else:
        # Weights (2) + gradients (2) + Adam moments (8) + activations (~4).
        vram_gb = round(params_b * 16.0 + 2.0, 2)
        mode = "full"
    return {
        "samples": samples,
        "epochs": epochs,
        "steps_per_epoch": steps_per_epoch,
        "steps": steps,
        "global_batch": global_batch,
        "micro_batch": micro_batch,
        "gradient_accumulation": max(1, global_batch // micro_batch),
        "max_len": max_len,
        "train_tokens": train_tokens,
        "mode": mode,
        "params_b": params_b,
        "params_basis": basis,
        "est_vram_gb": vram_gb,
        "vram_note": (
            "rough planning figure: weights, gradients, optimizer state and a small "
            "activation budget; real usage depends on the model and the kernel"
        ),
    }


# ------------------------------------------------------------------ output --


def emit(payload: dict[str, Any], as_json: bool, printer: Callable[[dict[str, Any]], None]) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        printer(payload)
    return int(payload.get("exit_code", EXIT_OK))


def write_json(path: str | Path, value: Any) -> Path:
    from ..util import write_json_atomic

    return Path(write_json_atomic(path, value))


def metrics_targets(out_dir: str | Path) -> list[Path]:
    """Where a training script writes ``metrics.json``.

    The checkpoint directory is the contract for a standalone run. The pipeline
    command adapter reads ``<run_dir>/metrics.json`` and sets ``DISTILL_RUN_ID``
    with the working directory at the run directory, so a second copy lands
    there; ``DISTILL_METRICS_PATH`` (or ``--metrics``) can name one explicitly.
    """
    out = Path(out_dir)
    targets: list[Path] = [out / "metrics.json"]
    explicit = os.environ.get("DISTILL_METRICS_PATH")
    if explicit:
        targets.insert(0, Path(explicit))
    if os.environ.get("DISTILL_RUN_ID"):
        cwd_metrics = Path.cwd() / "metrics.json"
        if cwd_metrics not in targets:
            targets.append(cwd_metrics)
    return targets


def write_metrics(value: dict[str, Any], out_dir: str | Path, extra: str | None = None) -> None:
    targets = metrics_targets(out_dir)
    if extra:
        targets.insert(0, Path(extra))
    for target in targets:
        write_json(target, value)


def summary_line(*parts: Any) -> str:
    return " ".join(str(part) for part in parts if part not in (None, ""))


def contract_schema_text() -> str:
    """Stable JSON export of the training adapter input/output contract.

    The canonical location is ``adapters/train/__init__.py``; the training
    scripts expose it with ``--print-schema`` so external (non-Python)
    adapters can validate what they send and receive.
    """
    from ..adapters.train import TrainContext, TrainResult

    payload = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "TrainContext": TrainContext.model_json_schema(),
        "TrainResult": TrainResult.model_json_schema(),
    }
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
