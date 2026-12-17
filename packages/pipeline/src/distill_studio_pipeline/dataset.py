"""Data validation and content-addressed freezing.

``data validate`` never writes; ``data freeze`` copies one corpus, train and
heldout split into ``work_root/data/versions/<id>`` through a temporary
directory and an atomic rename. The version id is derived from the canonical
content hash, so the same input always produces the same id.
"""

from __future__ import annotations

import os
import shutil
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import lineage
from .config.models import Config
from .domain_pack import DomainPack, load_domain_pack
from .errors import DatasetError, PipelineError
from .util import (
    canonical_json,
    jsonl_text,
    read_jsonl,
    relative_to,
    resolve_under,
    sha256_file,
    sha256_text,
    utc_now,
    write_json_atomic,
)

SOURCE_KINDS = ("template", "dir", "file", "synth", "teacher")
PREVIEW_LIMIT = 5
SCHEMA_TYPES = ("string", "integer", "number", "boolean", "object", "array")
SCHEMA_HINT = (
    'Example: --schema \'{"fields": {"intent": {"type": "string", "required": true}}}\' '
    "or --schema schema.json"
)


def _pack(config: Config, config_dir: Path) -> DomainPack:
    root = resolve_under(config_dir, config.paths.domain_pack, field="paths.domain_pack")
    return load_domain_pack(root)


def _repo_examples() -> Path:
    """Best-effort repository ``examples/`` directory (editable installs)."""
    return Path(__file__).resolve().parents[4] / "examples"


def _parse_source(source: str | None, pack: DomainPack) -> tuple[str, str]:
    if source is None or not source.strip():
        return "template", pack.pack_id
    if ":" not in source:
        raise DatasetError(
            "invalid_value",
            f"Invalid --source '{source}'; expected template:<id>, dir:<path>, "
            "file:<path> or synth:<run>.",
            hint="Example: --source synth:synth-20260101-000000",
            exit_code=2,
            field_path="source",
        )
    kind, _, value = source.partition(":")
    kind = kind.strip()
    value = value.strip()
    if kind not in SOURCE_KINDS or not value:
        raise DatasetError(
            "invalid_value",
            f"Invalid --source '{source}'; expected template:<id>, dir:<path>, "
            "file:<path> or synth:<run>.",
            hint="Example: --source synth:synth-20260101-000000",
            exit_code=2,
            field_path="source",
        )
    return kind, value


def _available_templates(pack: DomainPack) -> list[str]:
    available = [pack.pack_id]
    examples = _repo_examples()
    if examples.is_dir():
        for candidate in sorted(examples.iterdir()):
            if candidate.is_dir() and (candidate / "domain.yaml").is_file():
                if candidate.name not in available:
                    available.append(candidate.name)
    return available


def _template_rows(pack: DomainPack, template_id: str) -> tuple[list[dict], list[dict], dict]:
    candidates = [pack.root, _repo_examples() / template_id]
    selected: Path | None = None
    for candidate in candidates:
        if candidate.is_dir() and (candidate / "seeds" / "seed.jsonl").is_file():
            name_matches = candidate.name == template_id
            id_matches = candidate == pack.root and pack.pack_id == template_id
            if name_matches or id_matches:
                selected = candidate
                break
    if selected is None:
        available = _available_templates(pack)
        raise DatasetError(
            "invalid_value",
            f"Unknown template '{template_id}'. Available templates: {', '.join(available)}.",
            hint="Use --source template:<id> with one of the listed templates.",
            exit_code=2,
            field_path="source",
            data={"available": available},
        )
    seeds = selected / "seeds" / "seed.jsonl"
    gold = selected / "gold" / "heldout.jsonl"
    train = read_jsonl(seeds)
    heldout = read_jsonl(gold) if gold.is_file() else []
    source = {"type": "template", "template_id": template_id, "label": f"template:{template_id}"}
    return train, heldout, source


def _split_of(row: dict, default: str = "train") -> str:
    split = row.get("split")
    return "heldout" if str(split).lower() in {"heldout", "test", "eval", "gold"} else default


def _read_file_rows(
    path: Path, *, source_kind: str, display: str
) -> tuple[list[dict], list[dict], dict]:
    if path.suffix != ".jsonl":
        raise DatasetError(
            "invalid_value",
            f"The {source_kind} source must be a .jsonl file: {path}",
            hint="Pass a JSONL file with one object per line.",
            exit_code=2,
            field_path="source",
        )
    try:
        rows = read_jsonl(path)
    except (OSError, ValueError) as exc:
        raise DatasetError(
            "invalid_value",
            f"Cannot read the {source_kind} source: {exc}",
            hint="Check the path and that every line is a JSON object.",
            exit_code=2,
            field_path="source",
        ) from exc
    train: list[dict] = []
    heldout: list[dict] = []
    for row in rows:
        (heldout if _split_of(row) == "heldout" else train).append(row)
    source = {"type": source_kind, "label": display}
    return train, heldout, source


def _read_dir_rows(path: Path) -> tuple[list[dict], list[dict], dict]:
    if not path.is_dir():
        raise DatasetError(
            "invalid_value",
            f"The dir source is not a directory: {path}",
            hint="Point --source dir:<path> at a directory of .jsonl files.",
            exit_code=2,
            field_path="source",
        )
    files = sorted(path.glob("*.jsonl"))
    if not files:
        raise DatasetError(
            "invalid_value",
            f"No .jsonl files found in {path}.",
            hint="Add at least one .jsonl file, or use file:<path>.",
            exit_code=2,
            field_path="source",
        )
    train: list[dict] = []
    heldout: list[dict] = []
    for file in files:
        file_train, file_heldout, _ = _read_file_rows(
            file, source_kind="dir", display=str(path)
        )
        train.extend(file_train)
        heldout.extend(file_heldout)
    return train, heldout, {"type": "dir", "label": str(path)}


def _resolve_source_path(config_dir: Path, value: str) -> Path:
    """Resolve a ``dir:``/``file:`` path, reporting escapes as data errors."""
    try:
        return resolve_under(config_dir, value, field="source")
    except PipelineError as exc:
        raise DatasetError(
            exc.code, exc.message, hint=exc.hint, exit_code=2, field_path=exc.field_path
        ) from exc


def resolve_source(
    config: Config,
    config_dir: Path,
    source: str | None,
    *,
    merge: str | None = None,
) -> tuple[DomainPack, list[dict], list[dict], dict]:
    """Resolve ``--source`` into train/heldout rows plus source metadata.

    ``synth:<run>`` reads the accepted.jsonl of one synthesis run as train and
    the domain pack's gold heldout split; ``teacher:<run>`` is an alias.
    ``merge`` optionally adds a ``template:<id>`` seed split to that source.
    """
    pack = _pack(config, config_dir)
    kind, value = _parse_source(source, pack)
    if kind == "template":
        train, heldout, info = _template_rows(pack, value)
    elif kind in {"synth", "teacher"}:
        train, heldout, info = _synth_rows(config, config_dir, pack, value)
    elif kind == "dir":
        path = _resolve_source_path(config_dir, value)
        train, heldout, info = _read_dir_rows(path)
    else:
        path = _resolve_source_path(config_dir, value)
        if not path.is_file():
            raise DatasetError(
                "invalid_value",
                f"The file source does not exist: {path}",
                hint="Check the path passed to --source file:<path>.",
                exit_code=2,
                field_path="source",
            )
        train, heldout, info = _read_file_rows(path, source_kind="file", display=str(path))
    if merge:
        train, heldout = _merge_template(pack, merge, train, heldout)
        info = {**info, "merged_with": merge}
    return pack, train, heldout, info


def _work_root(config: Config, config_dir: Path) -> Path:
    return resolve_under(config_dir, config.paths.work_root, field="paths.work_root")


def _synth_rows(
    config: Config, config_dir: Path, pack: DomainPack, run_id: str
) -> tuple[list[dict], list[dict], dict]:
    synth_dir = _work_root(config, config_dir) / "data" / "synth" / run_id
    accepted = synth_dir / "accepted.jsonl"
    if not accepted.is_file():
        raise DatasetError(
            "invalid_value",
            f"No accepted samples for synthesis run '{run_id}': {accepted}",
            hint=(
                "Run `distill-studio synthesize --yes` first, or check the run id "
                "(data/synth/<run>/accepted.jsonl)."
            ),
            exit_code=2,
            field_path="source",
        )
    try:
        train = read_jsonl(accepted)
    except (OSError, ValueError) as exc:
        raise DatasetError(
            "invalid_value",
            f"Cannot read {accepted}: {exc}",
            hint="Re-run the synthesis run, or repair the JSONL file.",
            exit_code=2,
            field_path="source",
        ) from exc
    gold = pack.root / "gold" / "heldout.jsonl"
    heldout = read_jsonl(gold) if gold.is_file() else []
    info = {
        "type": "teacher",
        "label": f"synth:{run_id}",
        "run_id": run_id,
    }
    return train, heldout, info


def _merge_template(
    pack: DomainPack,
    merge: str,
    train: list[dict],
    heldout: list[dict],
) -> tuple[list[dict], list[dict]]:
    kind, _, value = merge.partition(":")
    if kind.strip() != "template" or not value.strip():
        raise DatasetError(
            "invalid_value",
            f"Invalid --merge '{merge}'; only template:<id> is supported.",
            hint="Example: --merge template:toy-nlu",
            exit_code=2,
            field_path="merge",
        )
    template_train, template_heldout, _info = _template_rows(pack, value.strip())
    return train + template_train, heldout + template_heldout


def _dedupe(rows: list[dict], split: str) -> tuple[list[dict], int]:
    seen: set[str] = set()
    kept: list[dict] = []
    removed = 0
    for row in rows:
        text = str(row.get("text", "")).strip().lower()
        if text and text in seen:
            removed += 1
            continue
        if text:
            seen.add(text)
        kept.append(row)
    return kept, removed


def _validate_row(pack: DomainPack, row: dict, number: int, split: str) -> list[dict]:
    issues: list[dict] = []
    required = pack.required_fields()
    for name in required:
        if name not in row:
            issues.append(
                {
                    "row": number,
                    "split": split,
                    "level": "error",
                    "code": "schema",
                    "field": name,
                    "message": f"Missing required field '{name}'.",
                    "hint": f"Add '{name}' to the sample.",
                }
            )
    text = row.get("text")
    if "text" in required and (not isinstance(text, str) or not text.strip()):
        issues.append(
            {
                "row": number,
                "split": split,
                "level": "error",
                "code": "schema",
                "field": "text",
                "message": "'text' must be a non-empty string.",
                "hint": "Provide the natural-language request.",
            }
        )
    intent = row.get("intent")
    if "intent" in required:
        if not isinstance(intent, str) or not intent.strip():
            issues.append(
                {
                    "row": number,
                    "split": split,
                    "level": "error",
                    "code": "schema",
                    "field": "intent",
                    "message": "'intent' must be a non-empty string.",
                    "hint": "Use one of the domain pack intents.",
                }
            )
        elif pack.intents and intent not in pack.intents:
            issues.append(
                {
                    "row": number,
                    "split": split,
                    "level": "error",
                    "code": "unknown_intent",
                    "field": "intent",
                    "message": f"Unknown intent '{intent}'.",
                    "hint": "Allowed intents: " + ", ".join(sorted(pack.intents)) + ".",
                }
            )
    slots = row.get("slots")
    if "slots" in required:
        if not isinstance(slots, dict):
            issues.append(
                {
                    "row": number,
                    "split": split,
                    "level": "error",
                    "code": "slot_shape",
                    "field": "slots",
                    "message": "'slots' must be an object.",
                    "hint": 'Use an object, for example {"time": "07:00"}.',
                }
            )
        elif isinstance(intent, str) and intent in pack.intents:
            allowed = pack.allowed_slots(intent)
            if allowed is not None:
                unknown = sorted(set(slots) - allowed)
                if unknown:
                    issues.append(
                        {
                            "row": number,
                            "split": split,
                            "level": "warning",
                            "code": "unknown_slot",
                            "field": "slots",
                            "message": (
                                f"Unknown slot(s) for intent '{intent}': "
                                f"{', '.join(unknown)}."
                            ),
                            "hint": "Allowed slots: " + ", ".join(sorted(allowed)) + ".",
                        }
                    )
    return issues


def _analyse(
    pack: DomainPack,
    train_rows: list[dict],
    heldout_rows: list[dict],
    *,
    source: dict,
) -> dict[str, Any]:
    train, removed_train = _dedupe(train_rows, "train")
    heldout, removed_heldout = _dedupe(heldout_rows, "heldout")
    removed = removed_train + removed_heldout

    issues: list[dict] = []
    bad_rows = 0
    for split, rows in (("train", train), ("heldout", heldout)):
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                issues.append(
                    {
                        "row": index + 1,
                        "split": split,
                        "level": "error",
                        "code": "schema",
                        "message": "Each JSONL line must be an object.",
                    }
                )
                bad_rows += 1
                continue
            row_issues = _validate_row(pack, row, index + 1, split)
            if any(issue["level"] == "error" for issue in row_issues):
                bad_rows += 1
            issues.extend(row_issues)
        if removed_train or removed_heldout:
            issues.append(
                {
                    "row": 0,
                    "split": split,
                    "level": "warning",
                    "code": "duplicate_text",
                    "message": (
                        "Removed "
                        f"{removed_train if split == 'train' else removed_heldout} "
                        "duplicate row(s)."
                    ),
                }
            )

    train_text = {
        str(row.get("text", "")).strip().lower() for row in train if isinstance(row, dict)
    }
    heldout_text = {
        str(row.get("text", "")).strip().lower() for row in heldout if isinstance(row, dict)
    }
    leaked = sorted(text for text in train_text & heldout_text if text)
    for text in leaked:
        issues.append(
            {
                "row": 0,
                "split": "heldout",
                "level": "error",
                "code": "leak",
                "field": "text",
                "message": f"Heldout text also appears in train: {text}",
                "hint": "Heldout samples must not leak into training data.",
            }
        )

    missing_intents: list[str] = []
    if pack.intents:
        missing_intents = sorted(set(pack.intents) - {str(row.get("intent")) for row in heldout})
        if missing_intents and heldout:
            issues.append(
                {
                    "row": 0,
                    "split": "heldout",
                    "level": "warning",
                    "code": "intent_coverage",
                    "message": "Heldout does not cover: " + ", ".join(missing_intents) + ".",
                    "hint": "Add at least one heldout sample per intent for a meaningful gate.",
                }
            )

    error_count = sum(1 for issue in issues if issue["level"] == "error")
    warning_count = sum(1 for issue in issues if issue["level"] == "warning")
    total = len(train) + len(heldout)
    corpus = list(train) + list(heldout)

    def guard(
        guard_id: str,
        label: str,
        status: str,
        value: str,
        threshold: dict[str, Any],
        message: str,
        details: list[str] | None = None,
    ) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": guard_id,
            "label": label,
            "status": status,
            "value": value,
            "threshold": threshold,
            "message": message,
        }
        if details:
            item["details"] = details
        return item

    schema_codes = {"schema", "unknown_intent", "slot_shape"}
    schema_errors = sum(
        1 for issue in issues if issue["level"] == "error" and issue["code"] in schema_codes
    )
    items = [
        guard(
            "schema_valid",
            "Samples match the domain schema",
            "pass" if schema_errors == 0 else "fail",
            f"{total - bad_rows}/{total}",
            {"op": ">=", "value": "100%"},
            "All samples match the domain pack schema."
            if schema_errors == 0
            else f"{bad_rows} sample(s) violate the domain pack schema.",
        ),
        guard(
            "no_duplicate_text",
            "No duplicate text",
            "pass" if removed == 0 else "warn",
            str(removed),
            {"op": "==", "value": "0"},
            "No duplicate text found." if removed == 0 else f"{removed} duplicate row(s) removed.",
        ),
        guard(
            "no_leak",
            "No heldout leakage",
            "pass" if not leaked else "fail",
            str(len(leaked)),
            {"op": "==", "value": "0"},
            "Train and heldout text do not overlap."
            if not leaked
            else f"{len(leaked)} heldout text(s) also appear in train.",
            leaked[:5] or None,
        ),
        guard(
            "train_present",
            "Training split is present",
            "pass" if train else "fail",
            str(len(train)),
            {"op": ">=", "value": "1"},
            f"{len(train)} training sample(s)." if train else "The training split is empty.",
        ),
        guard(
            "heldout_present",
            "Heldout split is present",
            "pass" if heldout else "fail",
            str(len(heldout)),
            {"op": ">=", "value": "1"},
            f"{len(heldout)} heldout sample(s)." if heldout else "The heldout split is empty.",
        ),
    ]
    if pack.intents:
        items.append(
            guard(
                "intent_coverage",
                "Heldout covers every intent",
                "pass" if not missing_intents else "warn",
                f"{len(pack.intents) - len(missing_intents)}/{len(pack.intents)}",
                {"op": ">=", "value": "100%"},
                "Every intent has at least one heldout sample."
                if not missing_intents
                else "Heldout is missing: " + ", ".join(missing_intents) + ".",
                missing_intents or None,
            )
        )

    summary = {"pass": 0, "warn": 0, "fail": 0, "skip": 0}
    for item in items:
        summary[item["status"]] = summary.get(item["status"], 0) + 1

    return {
        "pack": pack,
        "train": train,
        "heldout": heldout,
        "corpus": corpus,
        "removed": removed,
        "issues": issues,
        "guards": {"items": items, "summary": summary},
        "summary": {
            "total": total,
            "valid": total - bad_rows,
            "warnings": warning_count,
            "errors": error_count,
            "duplicates": removed,
        },
        "source": source,
    }


def _schema_source(value: str, config_dir: Path) -> str:
    """Return the JSON text for ``--schema``; a non-JSON value is a file path."""
    text = value.strip()
    if not text:
        raise DatasetError(
            "invalid_value",
            "--schema needs a JSON object or a path to a JSON file.",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path="schema",
        )
    if text.startswith(("{", "[", '"')) or text in {"true", "false", "null"}:
        return text
    try:
        float(text)
    except ValueError:
        pass
    else:
        return text
    path = Path(text).expanduser()
    candidates = [path] if path.is_absolute() else [config_dir / path, Path.cwd() / path]
    file = next((candidate for candidate in candidates if candidate.is_file()), None)
    if file is None:
        raise DatasetError(
            "invalid_value",
            f"The schema file was not found: {text}",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path="schema",
        )
    try:
        return file.read_text(encoding="utf-8")
    except OSError as exc:
        raise DatasetError(
            "invalid_value",
            f"Cannot read the schema file {file}: {exc}",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path="schema",
        ) from exc


def _schema_field(name: Any, spec: Any, required_names: set[str]) -> dict[str, Any]:
    if isinstance(spec, str):
        spec = {"type": spec}
    if not isinstance(name, str) or not name.strip():
        raise DatasetError(
            "invalid_value",
            "Every --schema field needs a non-empty name.",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path="schema",
        )
    if not isinstance(spec, dict):
        raise DatasetError(
            "invalid_value",
            f"The --schema entry for '{name}' must be an object.",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path=f"schema.{name}",
        )
    type_name = spec.get("type")
    if type_name is not None and (
        not isinstance(type_name, str) or type_name not in SCHEMA_TYPES
    ):
        raise DatasetError(
            "invalid_value",
            f"Unknown type '{type_name}' for --schema field '{name}'.",
            hint="Supported types: " + ", ".join(SCHEMA_TYPES) + ". " + SCHEMA_HINT,
            exit_code=2,
            field_path=f"schema.{name}.type",
        )
    required = spec.get("required")
    if required is not None and not isinstance(required, bool):
        raise DatasetError(
            "invalid_value",
            f"'required' for --schema field '{name}' must be true or false.",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path=f"schema.{name}.required",
        )
    description = spec.get("description")
    if description is not None and not isinstance(description, str):
        raise DatasetError(
            "invalid_value",
            f"'description' for --schema field '{name}' must be a string.",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path=f"schema.{name}.description",
        )
    if required is None:
        required = True if name in required_names else None
    return {
        "type": type_name,
        "required": required,
        "description": description,
    }


def parse_schema_override(value: str, config_dir: Path) -> dict[str, dict[str, Any]]:
    """Parse ``--schema`` into ``{field: {type, required, description}}``.

    Two shapes are accepted: ``{"fields": {name: {...}}}`` and a JSON Schema
    subset ``{"type": "object", "properties": {...}, "required": [...]}``.
    Kind values are validated up front so a typo fails with a readable error.
    """
    import json

    text = _schema_source(value, config_dir)
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise DatasetError(
            "invalid_value",
            f"The --schema value is not valid JSON: {exc}.",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path="schema",
        ) from exc
    if not isinstance(parsed, dict):
        raise DatasetError(
            "invalid_value",
            f"The --schema value must be a JSON object, not {type(parsed).__name__}.",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path="schema",
        )
    required_names: set[str] = set()
    raw_required = parsed.get("required")
    if isinstance(raw_required, list):
        required_names = {str(name) for name in raw_required if isinstance(name, str)}
    raw_fields = parsed.get("fields")
    if raw_fields is None and isinstance(parsed.get("properties"), dict):
        raw_fields = parsed["properties"]
    if not isinstance(raw_fields, dict):
        raise DatasetError(
            "invalid_value",
            "The --schema object must define `fields` or `properties`.",
            hint=SCHEMA_HINT,
            exit_code=2,
            field_path="schema",
        )
    return {
        str(name): _schema_field(name, spec, required_names)
        for name, spec in raw_fields.items()
    }


def _overlay_pack(pack: DomainPack, fields: dict[str, dict[str, Any]]) -> DomainPack:
    """Overlay ``--schema`` fields onto the domain pack schema, keeping the rest."""
    merged: dict[str, dict[str, Any]] = {}
    for item in pack.schema_fields():
        merged[item["name"]] = {
            "type": item["type"],
            "required": bool(item["required"]),
            "description": str(item.get("description") or ""),
        }
    for name, spec in fields.items():
        base = merged.get(name, {"type": "string", "required": False, "description": ""})
        merged[name] = {
            "type": spec["type"] if spec["type"] is not None else base["type"],
            "required": spec["required"] if spec["required"] is not None else base["required"],
            "description": (
                spec["description"]
                if spec["description"] is not None
                else base["description"]
            ),
        }
    schema = {
        "required": [name for name, spec in merged.items() if spec["required"]],
        "fields": merged,
    }
    return replace(pack, domain={**pack.domain, "schema": schema})


def validate_source(
    config: Config,
    config_dir: Path,
    source: str | None,
    *,
    schema: str | None = None,
    merge: str | None = None,
) -> dict[str, Any]:
    """Validate a data source without writing anything."""
    schema_fields = parse_schema_override(schema, config_dir) if schema is not None else None
    pack, train, heldout, info = resolve_source(config, config_dir, source, merge=merge)
    if schema_fields is not None:
        pack = _overlay_pack(pack, schema_fields)
    analysis = _analyse(pack, train, heldout, source=info)
    preview = []
    for index, row in enumerate(analysis["corpus"][:PREVIEW_LIMIT]):
        preview.append({"row": index + 1, "fields": row})
    return {
        "summary": analysis["summary"],
        "issues": analysis["issues"],
        "preview": preview,
        "schema_fields": pack.schema_fields(),
        "source": info,
        "split_counts": {
            "train": len(analysis["train"]),
            "heldout": len(analysis["heldout"]),
            "corpus": len(analysis["corpus"]),
        },
    }


def _version_identity(
    corpus: list[dict], train: list[dict], heldout: list[dict]
) -> tuple[str, str]:
    payload = {
        "format": "jsonl",
        "corpus": sorted(canonical_json(row) for row in corpus),
        "train": sorted(canonical_json(row) for row in train),
        "heldout": sorted(canonical_json(row) for row in heldout),
    }
    sha = sha256_text(canonical_json(payload))
    return "v-" + sha[:14], sha


def _split_guards(raw: Any) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Normalise a stored guards value into ``(items, summary)``.

    ``checks.json`` and the lineage column keep the ``{items, summary}`` object
    shape; older rows stored a bare list, so both shapes are accepted.
    """
    items: list[dict[str, Any]] = []
    summary: dict[str, Any] | None = None
    if isinstance(raw, dict):
        if isinstance(raw.get("items"), list):
            items = [item for item in raw["items"] if isinstance(item, dict)]
        candidate = raw.get("summary")
        if isinstance(candidate, dict) and all(
            key in candidate for key in ("pass", "warn", "fail", "skip")
        ):
            summary = candidate
    elif isinstance(raw, list):
        items = [item for item in raw if isinstance(item, dict)]
    if summary is None:
        summary = {"pass": 0, "warn": 0, "fail": 0, "skip": 0}
        for item in items:
            status = item.get("status")
            if status in summary:
                summary[status] += 1
    return items, summary


def _version_payload(row: Any, work_root: Path) -> dict[str, Any]:
    import json

    items, summary = _split_guards(json.loads(row["guards_json"]))
    return {
        "id": row["id"],
        "name": row["name"],
        "sha": row["sha256"],
        "created_at": row["created_at"],
        "source": json.loads(row["source_json"]),
        "counts": json.loads(row["counts_json"]),
        "parent_id": row["parent_id"],
        "guards": items,
        "guards_summary": summary,
        "frozen": bool(row["frozen"]),
        "format": "jsonl",
        "path": relative_to(work_root, work_root / row["path"]),
    }


def freeze_data(
    config: Config,
    config_dir: Path,
    work_root: Path,
    source: str | None,
    name: str,
    *,
    include_warnings: bool = False,
    ignore_errors: bool = False,
    merge: str | None = None,
) -> dict[str, Any]:
    """Freeze one content-addressed data version and return its DataVersion."""
    if not name or not name.strip():
        raise DatasetError(
            "invalid_value",
            "data freeze needs a non-empty --name.",
            hint="Example: --name toy-v1",
            exit_code=2,
            field_path="name",
        )
    pack, train_rows, heldout_rows, info = resolve_source(
        config, config_dir, source, merge=merge
    )
    analysis = _analyse(pack, train_rows, heldout_rows, source=info)
    guards = analysis["guards"]
    guard_items, guard_summary = _split_guards(guards)
    blocking = guard_summary["fail"] > 0 or (
        include_warnings and guard_summary["warn"] > 0
    )
    if blocking and not ignore_errors:
        raise DatasetError(
            "data_invalid",
            f"Data guards blocked the freeze ({guard_summary['fail']} fail, "
            f"{guard_summary['warn']} warn).",
            hint="Fix the failing guards, or pass --ignore-errors to freeze anyway.",
            exit_code=2,
            field_path="data",
            data={
                "summary": analysis["summary"],
                "issues": analysis["issues"],
                "guards": guard_items,
                "guards_summary": guard_summary,
            },
        )

    version_id, sha = _version_identity(
        analysis["corpus"], analysis["train"], analysis["heldout"]
    )
    versions_dir = work_root / "data" / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    target = versions_dir / version_id
    created_at = utc_now()

    lineage.ensure_schema(work_root)
    with lineage.connect(work_root) as conn:
        existing = lineage.get_data_version(conn, version_id)
        if existing is not None:
            return _version_payload(existing, work_root)
        previous = lineage.latest_data_version(conn)
        parent_id = previous["id"] if previous is not None else None

        if target.is_dir():
            manifest = _load_manifest(target)
            if manifest is None or manifest.get("sha256") != sha:
                raise DatasetError(
                    "file_exists",
                    f"A data version directory already exists but does not match: {target}",
                    hint="Remove the stale directory or freeze a different source.",
                    exit_code=2,
                    field_path="data",
                )
            parent_id = manifest.get("parent_id")
        else:
            temp = versions_dir / f".tmp-{version_id}-{uuid.uuid4().hex}"
            try:
                temp.mkdir(parents=True)
                files: dict[str, Any] = {}
                for split, rows in (
                    ("corpus", analysis["corpus"]),
                    ("train", analysis["train"]),
                    ("heldout", analysis["heldout"]),
                ):
                    path = temp / f"{split}.jsonl"
                    path.write_text(jsonl_text(rows), encoding="utf-8")
                    files[split] = {"sha256": sha256_file(path), "lines": len(rows)}
                counts = {
                    "corpus": len(analysis["corpus"]),
                    "train": len(analysis["train"]),
                    "heldout": len(analysis["heldout"]),
                    "removed_duplicates": analysis["removed"],
                }
                manifest = {
                    "version_id": version_id,
                    "name": name,
                    "sha256": sha,
                    "counts": counts,
                    "source": info,
                    "parent_id": parent_id,
                    "created_at": created_at,
                    "files": files,
                    "format": "jsonl",
                }
                write_json_atomic(temp / "manifest.json", manifest)
                write_json_atomic(temp / "checks.json", guards)
                if target.exists():
                    shutil.rmtree(temp)
                else:
                    os.replace(temp, target)
            finally:
                if temp.exists():
                    shutil.rmtree(temp, ignore_errors=True)

        manifest = _load_manifest(target)
        if manifest is None:
            raise DatasetError(
                "data_invalid",
                f"Cannot read the frozen data version at {target}.",
                hint="Re-run data freeze.",
                exit_code=1,
            )
        counts = dict(manifest["counts"])
        lineage.insert_data_version(
            conn,
            version_id=version_id,
            name=str(manifest.get("name", name)),
            sha256=str(manifest["sha256"]),
            source_type=str(info["type"]),
            source=manifest.get("source", info),
            parent_id=manifest.get("parent_id"),
            counts=counts,
            guards=guards,
            path=f"data/versions/{version_id}",
            created_at=str(manifest.get("created_at", created_at)),
        )
        stored = lineage.get_data_version(conn, version_id)
        if stored is None:  # pragma: no cover - defensive
            raise DatasetError("data_invalid", "The data version row was not written.", exit_code=1)
        return _version_payload(stored, work_root)


def _load_manifest(target: Path) -> dict[str, Any] | None:
    import json

    path = target / "manifest.json"
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def load_version(work_root: Path, version_id: str) -> dict[str, Any]:
    """Load one frozen version from disk (used by the ingest stage)."""
    import json

    version_dir = work_root / "data" / "versions" / version_id
    manifest_path = version_dir / "manifest.json"
    if not manifest_path.is_file():
        raise DatasetError(
            "invalid_value",
            f"Unknown data version '{version_id}'.",
            hint="Run `distill-studio data freeze` first, or pass an existing version id.",
            exit_code=2,
            field_path="data_version",
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    checks_path = version_dir / "checks.json"
    checks = json.loads(checks_path.read_text(encoding="utf-8")) if checks_path.is_file() else {}
    return {
        "id": version_id,
        "path": version_dir,
        "manifest": manifest,
        "checks": checks,
    }
