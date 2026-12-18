"""Distill Studio pipeline package.

The ingest, synthesize, render, mix, train, eval, gate and report stages, the
lineage store, the training/inference/judge adapters and the validator and
stage-runner plugin loaders. This module exposes the package version and the
canonical stage order.
"""

from __future__ import annotations

__all__ = ["STAGE_IDS", "__version__", "stage_ids"]

__version__ = "0.1.1"

STAGE_IDS: tuple[str, ...] = (
    "ingest",
    "synthesize",
    "render",
    "mix",
    "train",
    "eval",
    "gate",
    "report",
)


def stage_ids() -> tuple[str, ...]:
    """Return the canonical pipeline stage ids in execution order."""
    return STAGE_IDS
