"""Deterministic JSON Schema export for the ``distill.yaml`` v1 contract."""

from __future__ import annotations

import json
from typing import Any

from .models import Config

SCHEMA_URI = "https://json-schema.org/draft/2020-12/schema"


def _sorted(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _sorted(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_sorted(item) for item in value]
    return value


def export_json_schema() -> dict[str, Any]:
    """Return the JSON Schema as a plain, key-sorted dictionary."""
    schema = Config.model_json_schema()
    schema["$schema"] = SCHEMA_URI
    schema["$id"] = "https://distill-studio.local/schema/distill.schema.json"

    # pydantic emits bare ``$ref`` entries for nested models; mirror the field
    # description onto the property so editors show it without following the ref.
    properties = schema.get("properties", {})
    for name, field in Config.model_fields.items():
        if field.description and name in properties:
            properties[name].setdefault("description", field.description)
    return _sorted(schema)


def export_json_schema_text() -> str:
    """Return the schema serialised deterministically (two-space JSON, newline)."""
    return json.dumps(export_json_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def write_json_schema(path: str) -> str:
    """Write the schema to *path* and return the path."""
    from pathlib import Path

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(export_json_schema_text(), encoding="utf-8")
    return str(target)
