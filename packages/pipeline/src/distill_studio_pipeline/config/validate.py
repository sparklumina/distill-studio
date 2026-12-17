"""Semantic validation for ``distill.yaml`` v1.

The loader handles YAML-level strictness and pydantic handles shape, types,
enums and numeric ranges. Everything that needs cross-field context lives here:
references, ordering, path bounds, secrets, adapter requirements and warnings.
"""

from __future__ import annotations

import difflib
import os
import posixpath
import re
import typing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from .loader import StrictYamlError, load_yaml_text
from .models import (
    PRESET_IDS,
    STAGE_IDS,
    VALIDATOR_NAMES,
    Config,
    TeacherInline,
)

API_KEY_ENV_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_SECRET_PATTERNS = (
    re.compile(r"sk-" + r"[A-Za-z0-9]{16,}"),
    re.compile(r"(?i)" + "bear" + r"er" + r"\s+[A-Za-z0-9._-]{20,}"),
)


@dataclass
class ValidationResult:
    """Outcome of validating one configuration file."""

    ok: bool
    config_path: str
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    config: dict[str, Any] | None = None

    @property
    def error(self) -> dict[str, Any] | None:
        return self.errors[0] if self.errors else None


def make_error(
    code: str,
    message: str,
    *,
    hint: str = "",
    field_path: str | None = None,
    did_you_mean: str | None = None,
    line: int | None = None,
    column: int | None = None,
) -> dict[str, Any]:
    """Build one structured error or warning."""
    return {
        "code": code,
        "message": message,
        "hint": hint,
        "field_path": field_path,
        "did_you_mean": did_you_mean,
        "line": line,
        "column": column,
    }


def _model_from_annotation(annotation: Any) -> type[BaseModel] | None:
    origin = typing.get_origin(annotation)
    if origin is typing.Union or origin is typing.Annotated:
        for argument in typing.get_args(annotation):
            if argument is type(None):
                continue
            resolved = _model_from_annotation(argument)
            if resolved is not None:
                return resolved
        return None
    if origin in (list, tuple):
        arguments = typing.get_args(annotation)
        return _model_from_annotation(arguments[0]) if arguments else None
    if origin is dict:
        arguments = typing.get_args(annotation)
        return _model_from_annotation(arguments[1]) if len(arguments) == 2 else None
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    return None


def _resolve_model(root: type[BaseModel], parts: tuple[Any, ...]) -> type[BaseModel] | None:
    current: type[BaseModel] | None = root
    for part in parts:
        if current is None:
            return None
        if isinstance(part, int):
            continue
        model_field = current.model_fields.get(str(part))
        if model_field is None:
            return None
        current = _model_from_annotation(model_field.annotation)
    return current


def _did_you_mean(root: type[BaseModel], loc: tuple[Any, ...]) -> str | None:
    parent = loc[:-1]
    key = str(loc[-1])
    model = _resolve_model(root, parent)
    if model is None:
        return None
    suggestion = difflib.get_close_matches(key, list(model.model_fields), n=1, cutoff=0.6)
    if not suggestion:
        return None
    prefix = ".".join(str(part) for part in parent)
    return f"{prefix}.{suggestion[0]}" if prefix else suggestion[0]


def _map_pydantic_errors(exc: ValidationError) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    for item in exc.errors():
        loc = tuple(item.get("loc", ()))
        field_path = ".".join(str(part) for part in loc) if loc else None
        kind = item.get("type", "")
        if kind == "missing":
            errors.append(
                make_error(
                    "missing_key",
                    f"Missing required key '{field_path}'.",
                    hint=f"Add the required key `{field_path}` with a valid value.",
                    field_path=field_path,
                )
            )
        elif kind == "extra_forbidden":
            suggestion = _did_you_mean(Config, loc) if loc else None
            hint = (
                f"Did you mean `{suggestion}`? Remove or rename the unknown key."
                if suggestion
                else "Remove or rename the unknown key; unknown keys are rejected."
            )
            errors.append(
                make_error(
                    "unknown_key",
                    f"Unknown key '{field_path}'.",
                    hint=hint,
                    field_path=field_path,
                    did_you_mean=suggestion,
                )
            )
        else:
            message = item.get("msg", "invalid value")
            context = item.get("ctx") or {}
            expected = context.get("expected")
            if expected is not None:
                message = f"{message} (expected {expected})"
            errors.append(
                make_error(
                    "invalid_value",
                    f"Invalid value for '{field_path}': {message}.",
                    hint="Use a value allowed by the documented schema.",
                    field_path=field_path,
                )
            )
    return _resolve_typo_pairs(errors)


def _resolve_typo_pairs(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop a missing-key error that an unknown-key suggestion already explains.

    A typo like ``projct`` produces two pydantic errors: the unknown key and the
    missing key it shadowed. The suggestion is the root cause, so it is reported
    first and the redundant missing-key entry is removed.
    """
    unknown = [error for error in errors if error["code"] == "unknown_key"]
    explained = {
        error["did_you_mean"]: error for error in unknown if error.get("did_you_mean")
    }
    remaining = [
        error
        for error in errors
        if not (
            error["code"] == "missing_key" and error.get("field_path") in explained
        )
    ]
    ordered = [error for error in remaining if error["code"] == "unknown_key"]
    ordered.extend(error for error in remaining if error["code"] != "unknown_key")
    return ordered


def _walk_strings(value: Any, path: tuple[str, ...] = ()):
    if isinstance(value, str):
        yield ".".join(path), value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _walk_strings(child, (*path, str(key)))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_strings(child, (*path, str(index)))


def _scan_secret_literals(raw: Any) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    for field_path, value in _walk_strings(raw):
        if any(pattern.search(value) for pattern in _SECRET_PATTERNS):
            errors.append(
                make_error(
                    "secret_literal",
                    f"A literal secret appears at '{field_path}'.",
                    hint=(
                        "Never paste a secret. Reference an environment variable by name "
                        "(for example ${OPENAI_API_KEY}) or set api_key_env."
                    ),
                    field_path=field_path,
                )
            )
    return errors


def _is_env_placeholder(value: str) -> bool:
    return value.startswith("${") and value.endswith("}") and len(value) > 3


def _check_path(field_path: str, value: str) -> dict[str, Any] | None:
    if value == "" or "\x00" in value:
        return make_error(
            "path_out_of_bounds",
            f"Path '{field_path}' must be a non-empty string without NUL bytes.",
            hint="Use a relative path inside the configuration directory or an absolute path.",
            field_path=field_path,
        )
    if _is_env_placeholder(value):
        return None
    if posixpath.isabs(value):
        return None
    normalized = posixpath.normpath(value)
    if normalized == ".." or normalized.startswith("../"):
        return make_error(
            "path_out_of_bounds",
            f"Path '{field_path}' escapes the configuration directory after normalisation.",
            hint=(
                "Keep relative paths inside the project directory (absolute paths are "
                "allowed when intentional)."
            ),
            field_path=field_path,
        )
    return None


def _check_api_key_env(field_path: str, value: str | None) -> dict[str, Any] | None:
    if value is None:
        return None
    if API_KEY_ENV_PATTERN.match(value) is None:
        return make_error(
            "invalid_value",
            f"'{field_path}' must be an environment variable name, not a value.",
            hint=(
                "Use a name like PROVIDER_API_KEY (letters, digits and underscores, "
                "not starting with a digit)."
            ),
            field_path=field_path,
        )
    return None


def _semantic_checks(cfg: Config, config_dir: Path, raw: Any) -> tuple[list[dict], list[dict]]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    errors.extend(_scan_secret_literals(raw))

    # Stage order, uniqueness and per-stage requirements.
    seen: set[str] = set()
    last_index = -1
    for index, stage in enumerate(cfg.stages):
        if stage.id in seen:
            errors.append(
                make_error(
                    "duplicate_key",
                    f"Duplicate stage id '{stage.id}' at stages.{index}.id.",
                    hint="Each pipeline stage may appear at most once.",
                    field_path=f"stages.{index}.id",
                )
            )
            continue
        seen.add(stage.id)
        order = STAGE_IDS.index(stage.id)
        if order <= last_index:
            errors.append(
                make_error(
                    "invalid_value",
                    f"Stage '{stage.id}' is out of order at stages.{index}.id.",
                    hint=(
                        "Stages must be a subsequence of: "
                        + ", ".join(STAGE_IDS)
                        + "."
                    ),
                    field_path=f"stages.{index}.id",
                )
            )
        last_index = max(last_index, order)
        if stage.id == "train" and stage.kind == "adapter" and stage.adapter is None:
            errors.append(
                make_error(
                    "missing_key",
                    f"Stage 'train' at stages.{index}.id has kind adapter but no adapter.",
                    hint="Set stages[i].adapter to mock, sft or command.",
                    field_path=f"stages.{index}.adapter",
                )
            )
        for gate_index, gate in enumerate(stage.gates):
            if gate not in cfg.gates:
                errors.append(
                    make_error(
                        "invalid_reference",
                        f"Stage gate '{gate}' is not defined in gates.",
                        hint=f"Define gates.{gate} or remove it from stages.{index}.gates.",
                        field_path=f"stages.{index}.gates.{gate_index}",
                    )
                )

    # Unique names.
    provider_names: set[str] = set()
    for index, provider in enumerate(cfg.models.providers):
        if provider.name in provider_names:
            errors.append(
                make_error(
                    "duplicate_key",
                    f"Duplicate provider name '{provider.name}' at models.providers.{index}.name.",
                    hint="Provider names must be unique.",
                    field_path=f"models.providers.{index}.name",
                )
            )
        provider_names.add(provider.name)

    lines = cfg.inference.lines or []
    line_names: set[str] = set()
    for index, line in enumerate(lines):
        if line.name in line_names:
            errors.append(
                make_error(
                    "duplicate_key",
                    f"Duplicate inference line name '{line.name}' at inference.lines.{index}.name.",
                    hint="Line names must be unique.",
                    field_path=f"inference.lines.{index}.name",
                )
            )
        line_names.add(line.name)

    # References to providers.
    def check_provider_reference(value: str | None, field_path: str) -> None:
        if value is None or value == "mock":
            return
        if value not in provider_names:
            errors.append(
                make_error(
                    "invalid_reference",
                    f"'{field_path}' references undefined provider '{value}'.",
                    hint="Use a name defined under models.providers, or 'mock'.",
                    field_path=field_path,
                )
            )

    if isinstance(cfg.models.teacher, str):
        check_provider_reference(cfg.models.teacher, "models.teacher")
    elif isinstance(cfg.models.teacher, TeacherInline):
        if not cfg.models.teacher.base_url.strip() or not cfg.models.teacher.model.strip():
            errors.append(
                make_error(
                    "missing_key",
                    "Inline teacher requires non-empty base_url and model.",
                    hint="Set models.teacher.base_url and models.teacher.model.",
                    field_path="models.teacher",
                )
            )
    check_provider_reference(cfg.models.judge.provider, "models.judge.provider")
    check_provider_reference(cfg.synthesize.teacher, "synthesize.teacher")
    for index, stage in enumerate(cfg.stages):
        check_provider_reference(stage.teacher, f"stages.{index}.teacher")

    if cfg.training.preset is not None and cfg.training.preset not in PRESET_IDS:
        errors.append(
            make_error(
                "invalid_reference",
                f"Unknown training preset '{cfg.training.preset}'.",
                hint="Use one of: " + ", ".join(PRESET_IDS) + ".",
                field_path="training.preset",
            )
        )

    # Plugin validators and stage runners resolve against the domain pack and
    # the installed entry points; both checks stay read-only and never import a
    # plugin module (a config check must not execute third-party code).
    errors.extend(_validator_checks(cfg, config_dir))
    warnings.extend(_stage_runner_warnings(cfg, config_dir))

    # Adapter and cross-field requirements.
    if cfg.training.adapter == "command" and not any(
        part.strip() for part in cfg.training.command
    ):
        errors.append(
            make_error(
                "missing_key",
                "training.adapter is command but training.command is empty.",
                hint="Provide the command argv, for example ['bash', 'train.sh'].",
                field_path="training.command",
            )
        )
    if cfg.models.judge.kind == "llm" and not (
        cfg.models.judge.prompt_template and cfg.models.judge.prompt_template.strip()
    ):
        errors.append(
            make_error(
                "missing_key",
                "models.judge.kind is llm but models.judge.prompt_template is empty.",
                hint="Set models.judge.prompt_template to a prompt template path.",
                field_path="models.judge.prompt_template",
            )
        )
    for index, line in enumerate(lines):
        if line.mode == "openai_proxy":
            if not (line.base_url and line.base_url.strip()):
                errors.append(
                    make_error(
                        "missing_key",
                        f"Line '{line.name}' uses openai_proxy but base_url is empty.",
                        hint="Set inference.lines[i].base_url.",
                        field_path=f"inference.lines.{index}.base_url",
                    )
                )
            if not (line.model and line.model.strip()):
                errors.append(
                    make_error(
                        "missing_key",
                        f"Line '{line.name}' uses openai_proxy but model is empty.",
                        hint="Set inference.lines[i].model.",
                        field_path=f"inference.lines.{index}.model",
                    )
                )
        if line.mode == "vllm" and not (line.ckpt_root and line.ckpt_root.strip()):
            errors.append(
                make_error(
                    "missing_key",
                    f"Line '{line.name}' uses vllm but ckpt_root is empty.",
                    hint="Set inference.lines[i].ckpt_root.",
                    field_path=f"inference.lines.{index}.ckpt_root",
                )
            )

    # api_key_env must be a name, never a value.
    for index, provider in enumerate(cfg.models.providers):
        problem = _check_api_key_env(
            f"models.providers.{index}.api_key_env", provider.api_key_env
        )
        if problem:
            errors.append(problem)
    if isinstance(cfg.models.teacher, TeacherInline):
        problem = _check_api_key_env(
            "models.teacher.api_key_env", cfg.models.teacher.api_key_env
        )
        if problem:
            errors.append(problem)
    for index, line in enumerate(lines):
        problem = _check_api_key_env(f"inference.lines.{index}.api_key_env", line.api_key_env)
        if problem:
            errors.append(problem)

    # Relative path bounds.
    path_fields: list[tuple[str, str | None]] = [
        ("paths.work_root", cfg.paths.work_root),
        ("paths.domain_pack", cfg.paths.domain_pack),
        ("paths.models_dir", cfg.paths.models_dir),
        ("inference.keys_path", cfg.inference.keys_path),
        ("service.static_dir", cfg.service.static_dir),
        ("training.base_model", cfg.training.base_model),
    ]
    for index, line in enumerate(lines):
        path_fields.append((f"inference.lines.{index}.ckpt_root", line.ckpt_root))
    for field_path, value in path_fields:
        if value is None:
            continue
        problem = _check_path(field_path, value)
        if problem:
            errors.append(problem)

    # The domain pack is existence-checked here and deeply checked when present.
    domain_pack = cfg.paths.domain_pack
    if not _is_env_placeholder(domain_pack) and domain_pack:
        target = (
            Path(domain_pack)
            if posixpath.isabs(domain_pack)
            else config_dir / domain_pack
        )
        if not target.is_dir():
            warnings.append(
                make_error(
                    "domain_pack_missing",
                    f"Domain pack directory does not exist yet: {target}",
                    hint=(
                        "Create the directory or point paths.domain_pack at an existing "
                        "domain pack. Validation continues; contents are checked once the "
                        "directory exists."
                    ),
                    field_path="paths.domain_pack",
                )
            )
        else:
            from ..domain_pack import DomainPackError, load_domain_pack

            try:
                load_domain_pack(target)
            except DomainPackError as exc:
                errors.append(
                    make_error(
                        "domain_pack_invalid",
                        exc.message,
                        hint=exc.hint,
                        field_path="paths.domain_pack",
                    )
                )

    return errors, warnings


def _plugin_pack_root(cfg: Config, config_dir: Path) -> Path | None:
    """Resolve the domain-pack directory for plugin discovery (no deep load)."""
    value = cfg.paths.domain_pack
    if not value or _is_env_placeholder(value):
        return None
    target = Path(value) if posixpath.isabs(value) else config_dir / value
    return target if target.is_dir() else None


def _validator_checks(cfg: Config, config_dir: Path) -> list[dict[str, Any]]:
    """Every configured validator name must be built in or discoverable."""
    from ..plugins import validator_names, validator_source

    pack_root = _plugin_pack_root(cfg, config_dir)
    available = validator_names(pack_root)
    errors: list[dict[str, Any]] = []
    for index, name in enumerate(cfg.synthesize.validators):
        if name in VALIDATOR_NAMES:
            continue
        source = validator_source(name, pack_root=pack_root)
        if source is not None:
            continue
        suggestion = difflib.get_close_matches(name, available, n=1, cutoff=0.6)
        errors.append(
            make_error(
                "validator_invalid",
                f"Unknown validator '{name}' at synthesize.validators.{index}.",
                hint=(
                    "Use a built-in validator, add validators/<name>.py to the domain "
                    "pack, or install a plugin for the distill_studio.validator entry "
                    "point. Available: " + ", ".join(available) + "."
                ),
                field_path=f"synthesize.validators.{index}",
                did_you_mean=suggestion[0] if suggestion else None,
            )
        )
    return errors


def _stage_runner_warnings(cfg: Config, config_dir: Path) -> list[dict[str, Any]]:
    """Note which stages a plugin replaces; this is informational, never fatal."""
    from ..plugins import stage_runner_source

    pack_root = _plugin_pack_root(cfg, config_dir)
    labels = {"domain_pack": "domain pack", "entry_point": "entry point"}
    warnings: list[dict[str, Any]] = []
    for index, stage in enumerate(cfg.stages):
        source = stage_runner_source(stage.id, pack_root=pack_root)
        if source is None or source == "builtin":
            continue
        warnings.append(
            make_error(
                "stage_runner_plugin",
                (
                    f"Stage '{stage.id}' is implemented by a plugin from the "
                    f"{labels.get(source, source)}."
                ),
                hint="The plugin replaces the built-in stage implementation for this run.",
                field_path=f"stages.{index}.id",
            )
        )
    return warnings


def _raw_context_checks(raw: Any) -> list[dict[str, Any]]:
    """Checks that need no parsed model, so they still run after a shape error."""
    errors = _scan_secret_literals(raw)
    if not isinstance(raw, dict):
        return errors
    paths = raw.get("paths")
    if isinstance(paths, dict):
        for key in ("work_root", "domain_pack", "models_dir"):
            value = paths.get(key)
            if isinstance(value, str):
                problem = _check_path(f"paths.{key}", value)
                if problem:
                    errors.append(problem)
    inference = raw.get("inference")
    if isinstance(inference, dict) and isinstance(inference.get("keys_path"), str):
        problem = _check_path("inference.keys_path", inference["keys_path"])
        if problem:
            errors.append(problem)
    return errors


def validate_path(path: str | os.PathLike[str]) -> ValidationResult:
    """Validate a ``distill.yaml`` file or a project directory containing one."""
    candidate = Path(path)
    if candidate.is_dir():
        candidate = candidate / "distill.yaml"
    resolved = candidate if candidate.is_absolute() else Path.cwd() / candidate
    resolved = Path(posixpath.normpath(str(resolved)))
    config_path = str(resolved)

    if not resolved.is_file():
        return ValidationResult(
            ok=False,
            config_path=config_path,
            errors=[
                make_error(
                    "config_not_found",
                    f"Configuration file not found: {config_path}",
                    hint=(
                        "Create one with `distill-studio init` or pass an explicit path "
                        "with -c/--config."
                    ),
                )
            ],
        )

    try:
        text = resolved.read_text(encoding="utf-8")
    except OSError as exc:
        return ValidationResult(
            ok=False,
            config_path=config_path,
            errors=[
                make_error(
                    "config_unreadable",
                    f"Cannot read {config_path}: {exc.strerror or exc}",
                    hint="Check file permissions and that the path is a regular file.",
                )
            ],
        )

    try:
        raw = load_yaml_text(text)
    except StrictYamlError as exc:
        return ValidationResult(ok=False, config_path=config_path, errors=[exc.as_error()])

    try:
        cfg = Config.model_validate(raw)
    except ValidationError as exc:
        # Structural errors are reported together with the context-free checks
        # (secrets, path bounds) so one run surfaces as many problems as possible.
        errors = _map_pydantic_errors(exc)
        errors.extend(_raw_context_checks(raw))
        return ValidationResult(ok=False, config_path=config_path, errors=errors)

    errors, warnings = _semantic_checks(cfg, resolved.parent, raw)
    return ValidationResult(
        ok=not errors,
        config_path=config_path,
        errors=errors,
        warnings=warnings,
        config=cfg.model_dump(mode="json") if not errors else None,
    )
