"""Stage modules.

Each module exposes ``run(context: StageContext) -> StageResult``. The runner
imports them lazily through :data:`STAGES` so importing the package stays cheap.
A domain pack's ``runners/<stage_id>.py`` or an installed plugin on the
``distill_studio.stage_runner`` entry point replaces the built-in module; the
mapping keeps resolving the built-in when no plugin is present.
"""

from __future__ import annotations

from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

__all__ = [
    "STAGES",
    "STAGE_IDS",
    "implemented_stages",
    "resolve_stage_runner",
    "stage_module",
]

IMPLEMENTED: tuple[str, ...] = (
    "ingest",
    "synthesize",
    "render",
    "mix",
    "train",
    "eval",
    "gate",
    "report",
)
STAGE_IDS: tuple[str, ...] = IMPLEMENTED


def stage_module(stage_id: str) -> ModuleType:
    """Import and return one built-in stage module."""
    return import_module(f"{__name__}.{stage_id}")


def implemented_stages() -> tuple[str, ...]:
    return IMPLEMENTED


def resolve_stage_runner(stage_id: str, *, pack_root: Path | None = None) -> Any:
    """Return the module (built-in or plugin) that implements *stage_id*.

    Plugins win over the built-in implementation; an unknown stage id raises
    :class:`KeyError` because a plugin can never add a stage.
    """
    if stage_id not in IMPLEMENTED:
        raise KeyError(stage_id)
    from ..plugins import resolve_stage_runner as resolve_plugin

    plugin = resolve_plugin(stage_id, pack_root=pack_root)
    return plugin if plugin is not None else stage_module(stage_id)


class _LazyStages(dict):
    """A mapping that resolves ``STAGES[id]`` on first access.

    The mapping resolves the built-in implementation without a domain pack;
    the runner passes its pack root through :func:`resolve_stage_runner`
    instead, so a plugin is honoured for full and single-stage runs alike.
    """

    def __init__(self) -> None:
        super().__init__()

    def __contains__(self, key: object) -> bool:
        return key in IMPLEMENTED

    def __getitem__(self, key: str) -> ModuleType:
        if key not in IMPLEMENTED:
            raise KeyError(key)
        return stage_module(key)

    def get(self, key: str, default: object = None) -> ModuleType | object:
        return self[key] if key in IMPLEMENTED else default

    def keys(self):  # type: ignore[override]
        return list(IMPLEMENTED)


STAGES = _LazyStages()
