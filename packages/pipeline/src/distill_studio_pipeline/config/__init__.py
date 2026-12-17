"""The ``distill.yaml`` v1 contract: models, strict loading, validation, schema.

This package is the single source of truth for the configuration contract. The
Node CLI dispatches configuration commands to the engine in this package; it
never re-implements validation.
"""

from __future__ import annotations

from .loader import StrictYamlError, load_yaml_file, load_yaml_text
from .models import STAGE_IDS, Config
from .presets import find_preset, load_presets, preset_ids
from .schema import (
    SCHEMA_URI,
    export_json_schema,
    export_json_schema_text,
    write_json_schema,
)
from .validate import ValidationResult, make_error, validate_path

__all__ = [
    "SCHEMA_URI",
    "STAGE_IDS",
    "Config",
    "StrictYamlError",
    "ValidationResult",
    "export_json_schema",
    "export_json_schema_text",
    "find_preset",
    "load_presets",
    "load_yaml_file",
    "load_yaml_text",
    "make_error",
    "preset_ids",
    "validate_path",
    "write_json_schema",
]
