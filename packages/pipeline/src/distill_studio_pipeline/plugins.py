"""Validator and stage-runner plugins.

Two extension points let a project customise the pipeline without editing this
package:

- **Validators** — ``validators/<name>.py`` in the domain pack, or an entry
  point in ``distill_studio.validator``, exposing
  ``validate(candidate: dict) -> tuple[bool, str]``. Built-in validators
  (``schema``, ``dedupe``, ``leak_check``, ``no_new_facts``) are never
  replaceable.
- **Stage runners** — ``runners/<stage_id>.py`` in the domain pack, or an entry
  point in ``distill_studio.stage_runner``, exposing
  ``run(context: StageContext) -> StageResult``. A plugin only replaces the
  implementation of one of the eight canonical stage ids; it cannot add a stage.

Discovery order is always: built-in (validators only), then domain pack file,
then entry point. Every failure is a :class:`~distill_studio_pipeline.errors.
PipelineError` with a stable code so the CLI prints one envelope instead of a
traceback.
"""

from __future__ import annotations

import difflib
import importlib.util
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, Protocol

from .config.models import STAGE_IDS, VALIDATOR_NAMES
from .errors import PipelineError

VALIDATOR_GROUP = "distill_studio.validator"
STAGE_RUNNER_GROUP = "distill_studio.stage_runner"
BUILTIN_VALIDATORS: tuple[str, ...] = VALIDATOR_NAMES
BUILTIN_SOURCE = "builtin"

_PACK_MODULES: dict[tuple[str, int, int], Any] = {}
_ENTRY_POINTS: dict[str, dict[str, Any]] = {}
_LOADED_ENTRIES: dict[tuple[str, str], Any] = {}


class SupportsValidate(Protocol):  # pragma: no cover - typing only
    def __call__(self, candidate: dict[str, Any]) -> Any: ...


class SupportsRun(Protocol):  # pragma: no cover - typing only
    def __call__(self, context: Any) -> Any: ...


@dataclass(frozen=True)
class Validator:
    """One resolved validator: a built-in name or a loaded plugin callable."""

    name: str
    source: str
    path: str | None = None
    check: SupportsValidate | None = None

    @property
    def builtin(self) -> bool:
        return self.source == BUILTIN_SOURCE

    def run(self, candidate: dict[str, Any]) -> tuple[bool, str]:
        """Call a plugin validator and normalise its return value."""
        assert self.check is not None  # guarded by the loader
        try:
            result = self.check(candidate)
        except Exception as exc:  # noqa: BLE001 - a plugin must not crash the run
            raise _validator_error(
                self.name,
                f"Validator plugin '{self.name}' raised {type(exc).__name__}: {exc}",
                self.path,
            ) from exc
        if not isinstance(result, (tuple, list)) or len(result) != 2:
            raise _validator_error(
                self.name,
                (
                    f"Validator plugin '{self.name}' must return a two-item tuple "
                    "(passed, reason)."
                ),
                self.path,
            )
        passed, reason = result
        if not isinstance(passed, bool):
            raise _validator_error(
                self.name,
                f"Validator plugin '{self.name}' must return a boolean as the first item.",
                self.path,
            )
        if not isinstance(reason, str):
            raise _validator_error(
                self.name,
                f"Validator plugin '{self.name}' must return a string reason.",
                self.path,
            )
        if not passed and not reason.strip():
            reason = f"rejected by validator '{self.name}'"
        return passed, reason


def reset_cache() -> None:
    """Forget loaded plugin modules and entry-point listings (tests only)."""
    _PACK_MODULES.clear()
    _ENTRY_POINTS.clear()
    _LOADED_ENTRIES.clear()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def pack_root_for(config: Any, config_dir: Path) -> Path | None:
    """Return the domain-pack directory without loading or validating the pack."""
    from .util import resolve_under

    value = getattr(config.paths, "domain_pack", "")
    if not value or "${" in value:
        return None
    try:
        root = resolve_under(config_dir, value, field="paths.domain_pack")
    except PipelineError:
        return None
    return root if root.is_dir() else None


def _entry_point_names(group: str) -> dict[str, Any]:
    """List one entry-point group once per process, without importing targets.

    Name resolution (``config check``, warnings, error hints) needs only the
    names, so it never executes third-party code. The target is loaded on
    demand by :func:`_load_entry`.
    """
    cached = _ENTRY_POINTS.get(group)
    if cached is not None:
        return cached
    from importlib.metadata import entry_points

    try:
        candidates = list(entry_points(group=group))
    except TypeError:  # pragma: no cover - older importlib.metadata
        candidates = list(entry_points().get(group, []))  # type: ignore[attr-defined]
    _ENTRY_POINTS[group] = {entry.name: entry for entry in candidates}
    return _ENTRY_POINTS[group]


def _load_entry(group: str, name: str) -> Any:
    """Import one entry-point target, remembering failures for this process."""
    key = (group, name)
    if key in _LOADED_ENTRIES:
        return _LOADED_ENTRIES[key]
    entry = _entry_point_names(group)[name]
    try:
        loaded: Any = entry.load()
    except Exception as exc:  # noqa: BLE001 - surfaced when the name is requested
        loaded = _BrokenEntry(name, group, f"{type(exc).__name__}: {exc}")
    _LOADED_ENTRIES[key] = loaded
    return loaded


@dataclass(frozen=True)
class _BrokenEntry:
    name: str
    group: str
    error: str = ""

    def detail(self) -> str:
        return f": {self.error}" if self.error else "."


def _pack_file(pack_root: Path, directory: str, name: str) -> Path | None:
    """Resolve ``<pack>/<directory>/<name>.py``, staying inside that directory."""
    base = pack_root / directory
    candidate = base / f"{name}.py"
    if not candidate.is_file():
        return None
    try:
        resolved = candidate.resolve()
        return resolved if resolved.parent == base.resolve() else None
    except OSError:
        return None


def _pack_module(path: Path, *, code: str, label: str) -> ModuleType:
    """Import one pack file, caching it by path, mtime and size."""
    try:
        stat = path.stat()
    except OSError as exc:
        raise _error(
            code,
            f"{label} '{path.name}' cannot be read: {exc.strerror or exc}",
            path,
        ) from exc
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _PACK_MODULES.get(key)
    if cached is not None:
        return cached
    module_name = f"distill_studio_plugin_{code}_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise _error(code, f"{label} '{path.name}' cannot be loaded.", path)
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - surface any import-time failure
        raise _error(
            code, f"{label} '{path.name}' failed to import: {exc}", path
        ) from exc
    _PACK_MODULES[key] = module
    return module


def _error(code: str, message: str, path: Path | None) -> PipelineError:
    if code == "validator_invalid":
        field_path, hint = (
            "synthesize.validators",
            "Fix the validator plugin; see docs/EXTENDING.md for the contract.",
        )
    else:
        field_path, hint = (
            "stages",
            "Fix the stage runner plugin; see docs/EXTENDING.md for the contract.",
        )
    return PipelineError(
        code,
        message,
        hint=hint,
        exit_code=2,
        field_path=field_path,
        data={"path": str(path)} if path is not None else None,
    )


def _with_path(message: str, path: str | None) -> str:
    return message if path is None else f"{message} (from {path})"


def _validator_error(name: str, message: str, path: str | None) -> PipelineError:
    return PipelineError(
        "validator_invalid",
        _with_path(message, path),
        hint=(
            f"Fix validators/{name}.py (or the '{name}' entry point); see "
            "docs/EXTENDING.md for the contract."
        ),
        exit_code=2,
        field_path="synthesize.validators",
        data={"validator": name, "path": path},
    )


def _runner_error(stage_id: str, message: str, path: str | None) -> PipelineError:
    return PipelineError(
        "stage_runner_invalid",
        _with_path(message, path),
        hint=(
            f"Fix runners/{stage_id}.py (or the '{stage_id}' entry point); see "
            "docs/EXTENDING.md for the contract."
        ),
        exit_code=2,
        field_path="stages",
        data={"stage": stage_id, "path": path},
    )


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------


def validator_names(pack_root: Path | None = None) -> list[str]:
    """Every validator name that resolves in this project."""
    names = list(BUILTIN_VALIDATORS)
    if pack_root is not None:
        names.extend(_pack_validator_names(pack_root))
    names.extend(_entry_point_names(VALIDATOR_GROUP))
    return sorted(dict.fromkeys(names))


def _pack_validator_names(pack_root: Path) -> list[str]:
    directory = pack_root / "validators"
    if not directory.is_dir():
        return []
    return [path.stem for path in sorted(directory.glob("*.py")) if path.name != "__init__.py"]


def validator_source(name: str, *, pack_root: Path | None = None) -> str | None:
    """Where a validator name comes from, without importing it."""
    if name in BUILTIN_VALIDATORS:
        return BUILTIN_SOURCE
    if pack_root is not None and _pack_file(pack_root, "validators", name) is not None:
        return "domain_pack"
    if name in _entry_point_names(VALIDATOR_GROUP):
        return "entry_point"
    return None


def require_validator(name: str, *, pack_root: Path | None = None) -> Validator:
    """Resolve one validator name or raise ``validator_invalid``."""
    source = validator_source(name, pack_root=pack_root)
    if source == BUILTIN_SOURCE:
        return Validator(name=name, source=BUILTIN_SOURCE)
    path = _pack_file(pack_root, "validators", name) if pack_root is not None else None
    if source == "domain_pack" and path is not None:
        module = _pack_module(path, code="validator_invalid", label="Validator plugin")
        check = getattr(module, "validate", None)
        if not callable(check):
            raise _validator_error(
                name,
                (
                    f"Validator plugin '{name}' does not define "
                    "validate(candidate) -> (bool, str)."
                ),
                str(path),
            )
        return Validator(name=name, source=source, path=str(path), check=check)
    if source == "entry_point":
        loaded = _load_entry(VALIDATOR_GROUP, name)
        if isinstance(loaded, _BrokenEntry):
            raise _validator_error(
                name,
                f"Validator plugin '{name}' failed to import{loaded.detail()}",
                None,
            )
        check = loaded if callable(loaded) and not isinstance(loaded, ModuleType) else None
        if check is None:
            candidate = getattr(loaded, "validate", None)
            check = candidate if callable(candidate) else None
        if check is None:
            raise _validator_error(
                name,
                (
                    f"Validator plugin '{name}' does not define "
                    "validate(candidate) -> (bool, str)."
                ),
                None,
            )
        return Validator(name=name, source=source, check=check)
    available = validator_names(pack_root)
    suggestion = difflib.get_close_matches(name, available, n=1, cutoff=0.6)
    raise PipelineError(
        "validator_invalid",
        f"Unknown validator '{name}'. Available: {', '.join(available) or 'none'}.",
        hint=(
            "Use a built-in validator, add validators/<name>.py to the domain pack, "
            "or install a plugin that declares the distill_studio.validator entry point."
        ),
        exit_code=2,
        field_path="synthesize.validators",
        did_you_mean=suggestion[0] if suggestion else None,
        data={"available": available},
    )


def run_validator(validator: Validator, candidate: dict[str, Any]) -> tuple[bool, str]:
    """Run one resolved validator; built-ins are handled by ``synth``."""
    if validator.builtin:  # pragma: no cover - the synth chain branches first
        raise ValueError(f"'{validator.name}' is a built-in validator")
    return validator.run(candidate)


def resolve_validators(names: list[str], *, pack_root: Path | None = None) -> list[Validator]:
    """Resolve a configured validator chain once, before any teacher call.

    Resolving up front means a missing or broken plugin fails the run with one
    structured error instead of after the budget has been spent.
    """
    return [require_validator(name, pack_root=pack_root) for name in names]


# ---------------------------------------------------------------------------
# Stage runners
# ---------------------------------------------------------------------------


def stage_runner_source(stage_id: str, *, pack_root: Path | None = None) -> str | None:
    """Where a stage implementation comes from, without importing a plugin."""
    if stage_id not in STAGE_IDS:
        return None
    if pack_root is not None and _pack_file(pack_root, "runners", stage_id) is not None:
        return "domain_pack"
    if stage_id in _entry_point_names(STAGE_RUNNER_GROUP):
        return "entry_point"
    return BUILTIN_SOURCE


def resolve_stage_runner(stage_id: str, *, pack_root: Path | None = None) -> Any | None:
    """Return the plugin that implements *stage_id*, or ``None`` for the built-in.

    The returned object exposes ``run(context) -> StageResult``. A plugin cannot
    add a stage id, so a non-canonical id raises :class:`KeyError`.
    """
    if stage_id not in STAGE_IDS:
        raise KeyError(stage_id)
    source = stage_runner_source(stage_id, pack_root=pack_root)
    path = _pack_file(pack_root, "runners", stage_id) if pack_root is not None else None
    if source == "domain_pack" and path is not None:
        module = _pack_module(path, code="stage_runner_invalid", label="Stage runner plugin")
        if not callable(getattr(module, "run", None)):
            raise _runner_error(
                stage_id,
                f"Stage runner plugin '{stage_id}' does not define run(context).",
                str(path),
            )
        return module
    if source == "entry_point":
        loaded = _load_entry(STAGE_RUNNER_GROUP, stage_id)
        if isinstance(loaded, _BrokenEntry):
            raise _runner_error(
                stage_id,
                f"Stage runner plugin '{stage_id}' failed to import{loaded.detail()}",
                None,
            )
        if callable(getattr(loaded, "run", None)):
            return loaded
        if callable(loaded) and not isinstance(loaded, ModuleType):
            return _FunctionRunner(loaded)
        raise _runner_error(
            stage_id,
            f"Stage runner plugin '{stage_id}' does not define run(context).",
            None,
        )
    return None


@dataclass(frozen=True)
class _FunctionRunner:
    """Wrap a bare entry-point callable so it matches the ``run`` contract."""

    run: SupportsRun
