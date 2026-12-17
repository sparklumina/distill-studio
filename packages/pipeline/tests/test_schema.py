"""JSON Schema export is deterministic and committed without drift."""

from __future__ import annotations

import json
from pathlib import Path

from distill_studio_pipeline.config import export_json_schema, export_json_schema_text

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_schema_is_draft_2020_12_with_defs_and_descriptions() -> None:
    schema = export_json_schema()

    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert "$defs" in schema
    for key in (
        "project",
        "version",
        "paths",
        "models",
        "stages",
        "gates",
        "data",
        "synthesize",
        "training",
        "eval",
        "inference",
        "service",
    ):
        assert key in schema["properties"], key
        assert schema["properties"][key]["description"], key
    assert "Paths" in schema["$defs"]
    assert "Training" in schema["$defs"]


def test_export_is_byte_identical_on_repeated_calls() -> None:
    assert export_json_schema_text() == export_json_schema_text()


def test_committed_schema_is_not_drifted() -> None:
    committed = (REPO_ROOT / "presets" / "distill.schema.json").read_text(encoding="utf-8")

    assert committed == export_json_schema_text()
    assert json.loads(committed)["$schema"].endswith("2020-12/schema")
