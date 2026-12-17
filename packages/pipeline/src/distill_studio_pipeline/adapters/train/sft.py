"""Supervised fine-tuning adapter.

Contract: :class:`TrainContext` in, :class:`TrainResult` out. Shared with the
``train_sft.sh`` script — both call :func:`scripts.train_sft.run_from_context`,
so the adapter and the standalone script cannot drift.

``torch``, ``transformers`` and ``accelerate`` are required. ``peft`` is needed only for LoRA
and ``trl`` is optional (this reference uses ``transformers.Trainer``). Without
the required packages the adapter raises one readable ``adapter_unavailable``
error that points at the extra, the mock adapter and the command adapter.
"""

from __future__ import annotations

from typing import Any

from ...errors import PipelineError
from . import TrainContext, TrainResult

REQUIRED = ("torch", "transformers", "accelerate")
OPTIONAL = ("trl", "peft")
INSTALL_HINT = (
    "Install the training extra with `pip install 'distill-studio-pipeline[train]'`, "
    "or use training.adapter: mock (docs and CI) or training.adapter: command "
    "(your own script)."
)


def missing_dependencies() -> list[str]:
    """Required imports absent from the current interpreter."""
    import importlib.util

    return [name for name in REQUIRED if importlib.util.find_spec(name) is None]


def missing_optional() -> list[str]:
    """Optional imports: ``peft`` enables ``--lora``; ``trl`` is unused by default."""
    import importlib.util

    return [name for name in OPTIONAL if importlib.util.find_spec(name) is None]


def estimate(context: TrainContext) -> dict[str, Any]:
    """Dry-run estimates for a context (no imports beyond the pipeline package)."""
    from ...scripts.train_sft import estimate as script_estimate

    return script_estimate(context)


def run(context: TrainContext) -> TrainResult:
    missing = missing_dependencies()
    if missing:
        raise PipelineError(
            "adapter_unavailable",
            "The sft adapter needs dependencies that are not installed: "
            + ", ".join(missing)
            + ".",
            hint=INSTALL_HINT,
            exit_code=1,
            field_path="training.adapter",
            data={"missing": missing, "install": "pip install 'distill-studio-pipeline[train]'"},
        )
    from ...scripts.train_sft import run_from_context

    return run_from_context(context)
