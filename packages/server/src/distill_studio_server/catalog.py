"""Model templates and preset catalogues.

Presets come from the pipeline package (single source of truth:
``presets/models.yaml``). Local weight directories are checked without network
access: a directory is *present* when it holds a recognisable config, tokenizer
or weight file, and *partial* when it exists but lacks them.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from distill_studio_pipeline.config import find_preset, load_presets

from .settings import ProjectContext, find_repo_root
from .util import SAFE_COMPONENT

TEMPLATE_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "id": "toy-nlu",
        "name": "Intent recognition example (toy-nlu)",
        "description": "A small synthetic intent-recognition dataset with slots.",
        "summary": {"intents": 12, "seed": 60, "heldout": 30, "has_slots": True, "judge": "rule"},
        "default_preset": "qwen3.5-0.8b",
        "has_seed": True,
        "recommended": True,
        "path": "examples/toy-nlu",
    },
    {
        "id": "structured-extract",
        "name": "Structured extraction",
        "description": "Extract a fixed set of fields from short documents.",
        "summary": {"fields": 6, "judge": "rule"},
        "default_preset": "qwen3.5-0.8b",
        "has_seed": True,
        "recommended": False,
        "path": "templates/structured-extract",
    },
    {
        "id": "chat-assistant",
        "name": "Chat assistant",
        "description": "A small conversational assistant tuned on your own transcripts.",
        "summary": {"turns": 2, "judge": "rule"},
        "default_preset": "qwen3.5-2b",
        "has_seed": False,
        "recommended": False,
        "path": "templates/chat-assistant",
    },
    {
        "id": "minimal",
        "name": "Minimal project",
        "description": "An empty project scaffold with a mock pipeline you can fill in.",
        "summary": {"judge": "rule"},
        "default_preset": "qwen3.5-0.8b",
        "has_seed": False,
        "recommended": False,
        "path": "templates/minimal",
    },
)

WEIGHT_MARKERS = (
    "config.json",
    "tokenizer.json",
    "tokenizer.model",
    "model.safetensors",
    "model.safetensors.index.json",
    "pytorch_model.bin",
)


def _templates_root() -> Path | None:
    root = find_repo_root()
    return (root / "templates") if root else None


def templates(ctx: ProjectContext) -> list[dict[str, Any]]:
    """The four built-in templates, with existence flags for their directories."""
    root = find_repo_root()
    result: list[dict[str, Any]] = []
    for entry in TEMPLATE_CATALOG:
        item = dict(entry)
        relative = item["path"]
        exists = False
        if root is not None:
            exists = (root / relative).is_dir()
        if item["id"] == "minimal":
            exists = exists or (_templates_root() is not None and _templates_root().is_dir())
        item["available"] = bool(exists)
        result.append(item)
    domain_pack = ctx.domain_pack
    if domain_pack.is_dir():
        for item in result:
            if item["id"] == "toy-nlu":
                item["available"] = True
    return result


def _weights_state(directory: Path) -> tuple[bool, bool]:
    """Return ``(present, partial)`` for one weight directory."""
    if not directory.is_dir():
        return False, False
    names = {entry.name for entry in directory.iterdir()}
    has_marker = any(marker in names for marker in WEIGHT_MARKERS)
    has_weight_file = any(
        name.endswith((".safetensors", ".bin", ".gguf", ".pt", ".pth")) for name in names
    )
    if has_marker and has_weight_file:
        return True, False
    if has_marker or has_weight_file:
        return False, True
    return False, True


def _target_dir(ctx: ProjectContext, preset_id: str) -> Path:
    return ctx.models_dir / preset_id


def _disk_free_bytes(path: Path) -> int | None:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:  # pragma: no cover - defensive
        return None


def preset_payload(ctx: ProjectContext, preset: dict[str, Any]) -> dict[str, Any]:
    preset_id = str(preset.get("id", ""))
    target = _target_dir(ctx, preset_id)
    present, partial = _weights_state(target)
    item = dict(preset)
    item["present"] = present
    item["present_partial"] = partial
    item["target_dir"] = str(target)
    item["download"] = _download_commands(ctx, preset)
    return item


def _download_commands(ctx: ProjectContext, preset: dict[str, Any]) -> dict[str, str]:
    templates = preset.get("download") or {}
    models_dir = str(ctx.models_dir)
    preset_id = str(preset.get("id", ""))
    commands: dict[str, str] = {}
    for key in ("hf_cli", "modelscope_cli", "mirror"):
        template = templates.get(key) if isinstance(templates, dict) else None
        if not isinstance(template, str):
            commands[key] = ""
            continue
        commands[key] = template.replace("{models_dir}", models_dir).replace(
            "{preset_id}", preset_id
        )
    return commands


def presets(ctx: ProjectContext) -> list[dict[str, Any]]:
    return [preset_payload(ctx, preset) for preset in load_presets()]


def download_guide(ctx: ProjectContext, preset_id: str) -> dict[str, Any] | None:
    if not SAFE_COMPONENT.match(preset_id):
        return None
    preset = find_preset(preset_id)
    if preset is None:
        return None
    item = preset_payload(ctx, preset)
    target = _target_dir(ctx, preset_id)
    _, partial = _weights_state(target)
    guide = {
        "id": preset_id,
        "display_name": preset.get("display_name", preset_id),
        "present": item["present"],
        "partial": partial if target.is_dir() else None,
        "target_dir": str(target),
        "files_expected": list(WEIGHT_MARKERS),
        "disk_free_bytes": _disk_free_bytes(target),
        "license": preset.get("license"),
        "license_verified": bool(preset.get("license_verified", False)),
        "license_display": preset.get("license_display"),
        "commands": item["download"],
    }
    if preset.get("license_name"):
        guide["license_name"] = preset["license_name"]
    return guide


__all__ = [
    "TEMPLATE_CATALOG",
    "download_guide",
    "preset_payload",
    "presets",
    "templates",
]
