"""Bundled model preset catalogue (single source of truth: presets/models.yaml)."""

from __future__ import annotations

from importlib import resources
from typing import Any

import yaml


def load_presets() -> list[dict[str, Any]]:
    """Return every preset in catalogue order."""
    text = resources.files("distill_studio_pipeline").joinpath("data/models.yaml").read_text(
        encoding="utf-8"
    )
    document = yaml.safe_load(text)
    return list(document["presets"])


def preset_ids() -> list[str]:
    """Return the preset ids in catalogue order."""
    return [preset["id"] for preset in load_presets()]


def find_preset(preset_id: str) -> dict[str, Any] | None:
    """Return one preset by id, or None."""
    for preset in load_presets():
        if preset["id"] == preset_id:
            return preset
    return None
