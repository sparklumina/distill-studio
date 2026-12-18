"""Distill Studio server package.

The local Studio HTTP API, the read-only lineage view, the engine bridge that
runs pipeline commands, and the inference gateway with its vLLM supervisor.
This module exposes the package version and a health descriptor.
"""

from __future__ import annotations

__all__ = ["__version__", "health"]

__version__ = "0.1.2"


def health() -> dict[str, str]:
    """Return the liveness descriptor: status and package version."""
    return {"status": "ok", "version": __version__}
