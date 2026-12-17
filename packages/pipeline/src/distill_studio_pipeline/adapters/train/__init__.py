"""Training adapter contract.

An adapter receives a :class:`TrainContext` and returns a
:class:`TrainResult`. Built-in adapters are ``mock``, ``command`` and ``sft``;
third parties register through ``register(name, fn)`` or an entry point in the
``distill_studio.train_adapter`` group. Both pydantic models export JSON Schema
so the server can describe the contract.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ...errors import PipelineError

ADAPTER_GROUP = "distill_studio.train_adapter"


class TrainContext(BaseModel):
    """Everything an adapter needs to train one model."""

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(description="Lineage run id.")
    dataset_path: str = Field(description="Absolute path to the mixed training dataset (JSONL).")
    manifest_path: str = Field(description="Absolute path to the dataset manifest.")
    base_model: str = Field(description="Base model path or preset id.")
    out_dir: str = Field(description="Directory the adapter writes checkpoints into.")
    metrics_path: str = Field(description="Where the adapter must write metrics.json.")
    log_path: str = Field(description="Log file receiving the adapter's stdout and stderr.")
    params_path: str = Field(description="JSON file holding the resolved training parameters.")
    params: dict[str, Any] = Field(default_factory=dict, description="Resolved training recipe.")
    sample_count: int = Field(default=0, description="Number of training samples.")
    env: dict[str, str] = Field(default_factory=dict, description="Extra environment variables.")


class TrainResult(BaseModel):
    """What an adapter reports after a successful run."""

    model_config = ConfigDict(extra="forbid")

    status: str = Field(default="ok", description="Adapter status; 'ok' on success.")
    metrics: dict[str, Any] = Field(default_factory=dict, description="metrics.json contents.")
    ckpt_dir: str = Field(description="Directory holding the checkpoint.")
    log_path: str = Field(description="Log file written by the adapter.")
    duration_s: float = Field(default=0.0, description="Wall-clock training duration.")


AdapterFn = Callable[[TrainContext], TrainResult]

_REGISTRY: dict[str, AdapterFn] = {}


def register(name: str, fn: AdapterFn) -> None:
    """Register (or replace) a training adapter by name."""
    if not name or not callable(fn):
        raise ValueError("register() needs a name and a callable adapter")
    _REGISTRY[name] = fn


def available() -> list[str]:
    return sorted(_REGISTRY)


def get(name: str) -> AdapterFn:
    """Look up an adapter, loading built-ins and entry points on demand."""
    _load_builtins()
    _load_entry_points()
    try:
        return _REGISTRY[name]
    except KeyError as exc:
        raise PipelineError(
            "unknown_adapter",
            f"Unknown training adapter '{name}'. Available: {', '.join(available())}.",
            hint="Use mock, command or sft, or register an adapter entry point.",
            exit_code=2,
            field_path="training.adapter",
            data={"available": available()},
        ) from exc


_loaded_builtins = False
_loaded_entry_points = False


def _load_builtins() -> None:
    global _loaded_builtins
    if _loaded_builtins:
        return
    from . import command, mock, sft

    register("mock", mock.run)
    register("command", command.run)
    register("sft", sft.run)
    _loaded_builtins = True


def _load_entry_points() -> None:
    global _loaded_entry_points
    if _loaded_entry_points:
        return
    _loaded_entry_points = True
    from importlib.metadata import entry_points

    try:
        candidates = entry_points(group=ADAPTER_GROUP)
    except TypeError:  # pragma: no cover - older importlib.metadata
        candidates = entry_points().get(ADAPTER_GROUP, [])  # type: ignore[attr-defined]
    for entry in candidates:
        try:
            loaded = entry.load()
        except Exception:  # noqa: BLE001 - a broken third-party adapter must not break imports
            continue
        target = loaded
        if isinstance(loaded, str):
            module_name, _, attribute = loaded.partition(":")
            target = getattr(importlib.import_module(module_name), attribute)
        if callable(target):
            _REGISTRY.setdefault(entry.name, target)


def reset() -> None:
    """Clear the registry (tests only)."""
    global _loaded_builtins, _loaded_entry_points
    _REGISTRY.clear()
    _loaded_builtins = False
    _loaded_entry_points = False
