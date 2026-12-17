"""Configuration generation: service sections, API keys and helper scripts.

``generate-preview`` describes what would be written; ``generate-service``
applies it. Writes are validated with the pipeline's public validator before
they land, backups use ``.bak.<timestamp>`` and ``config/keys.json`` is written
atomically with mode 0600. Plaintext keys appear only in the generating
response; every read endpoint reports fingerprints or existence only.
"""

from __future__ import annotations

import copy
import hashlib
import os
import secrets
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml
from distill_studio_pipeline.config import validate_path

from .errors import ApiError
from .settings import ProjectContext
from .util import SAFE_COMPONENT, looks_like_secret, utc_now

SCRIPT_MODE = 0o755
KEYS_MODE = 0o600


class _NoAliasDumper(yaml.SafeDumper):
    """Dump mappings without anchors; the strict loader rejects aliases."""

    def ignore_aliases(self, data: Any) -> bool:  # noqa: ARG002 - signature is fixed
        return True


@dataclass
class TextValidation:
    ok: bool
    errors: list[dict[str, Any]]
    warnings: list[dict[str, Any]]


# ------------------------------------------------------------------- validation


def validate_text(ctx: ProjectContext, text: str) -> TextValidation:
    """Validate YAML *text* against the single-source config contract.

    The public validator works on a path, so the text is written to a hidden
    temporary file next to the real config (same directory context) and removed
    immediately afterwards. Nothing is written when validation fails.
    """
    try:
        ctx.config_dir.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", suffix=".yaml", prefix=".distill-validate-",
            dir=ctx.config_dir, delete=False
        )
        try:
            handle.write(text)
            handle.flush()
            temporary = Path(handle.name)
        finally:
            handle.close()
    except OSError as exc:
        return TextValidation(
            ok=False,
            errors=[
                {
                    "code": "config_unreadable",
                    "message": f"Cannot prepare validation: {exc}",
                    "hint": "Check that the configuration directory is writable.",
                    "field_path": None,
                    "line": None,
                    "column": None,
                }
            ],
            warnings=[],
        )
    try:
        result = validate_path(temporary)
    finally:
        try:
            temporary.unlink()
        except OSError:  # pragma: no cover - defensive
            pass
    return TextValidation(ok=result.ok, errors=list(result.errors), warnings=list(result.warnings))


def dump_yaml(document: dict[str, Any]) -> str:
    """Serialize a configuration document deterministically without aliases."""
    text = yaml.dump(
        document,
        Dumper=_NoAliasDumper,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=100,
    )
    if not text.endswith("\n"):
        text += "\n"
    return text


def config_sha(raw_text: str) -> str:
    return hashlib.sha256(raw_text.encode("utf-8")).hexdigest()


# ----------------------------------------------------------------------- keys


def key_fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def generate_key_records() -> list[dict[str, Any]]:
    return [
        {"name": "infer", "key": secrets.token_urlsafe(32), "scopes": ["infer"]},
        {"name": "admin", "key": secrets.token_urlsafe(32), "scopes": ["infer", "admin"]},
    ]


def load_keys(path: Path) -> dict[str, dict[str, Any]]:
    """Read ``keys.json`` tolerantly and return records keyed by name."""
    try:
        import json

        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    records: dict[str, dict[str, Any]] = {}
    if isinstance(document, dict) and isinstance(document.get("keys"), list):
        for item in document["keys"]:
            if isinstance(item, dict) and isinstance(item.get("name"), str) and item.get("key"):
                records[item["name"]] = item
    return records


def write_keys(path: Path, records: list[dict[str, Any]]) -> None:
    """Atomically write ``keys.json`` with 0600 permissions."""
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    document = {"version": 1, "keys": records}
    _atomic_write(path, json.dumps(document, indent=2) + "\n", KEYS_MODE)


def keys_fingerprints(records: dict[str, dict[str, Any]]) -> dict[str, dict[str, str]]:
    return {
        name: {"fingerprint": key_fingerprint(str(record.get("key", "")))}
        for name, record in records.items()
    }


def _atomic_write(path: Path, text: str, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _backup(path: Path) -> Path | None:
    if not path.is_file():
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = path.with_name(f"{path.name}.bak.{stamp}")
    try:
        target.write_bytes(path.read_bytes())
    except OSError:  # pragma: no cover - defensive
        return None
    return target


# -------------------------------------------------------------------- preview


def _display_path(ctx: ProjectContext, path: Path) -> str:
    try:
        return path.resolve().relative_to(ctx.config_dir.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


def _relative_keys() -> list[str]:
    return ["distill.yaml", "config/keys.json", "scripts/serve.sh", "scripts/start_vllm.sh"]


def _targets(ctx: ProjectContext) -> list[dict[str, Any]]:
    config_path = ctx.config_path
    return [
        {
            "path": _display_path(ctx, config_path),
            "kind": "yaml",
            "file": config_path,
            "sections": ["inference", "service"],
        },
        {
            "path": _display_path(ctx, ctx.keys_path),
            "kind": "keys",
            "file": ctx.keys_path,
        },
        {
            "path": "scripts/serve.sh",
            "kind": "script",
            "file": ctx.config_dir / "scripts" / "serve.sh",
        },
        {
            "path": "scripts/start_vllm.sh",
            "kind": "script",
            "file": ctx.config_dir / "scripts" / "start_vllm.sh",
        },
    ]


def generate_preview(ctx: ProjectContext) -> dict[str, Any]:
    files: list[dict[str, Any]] = []
    for target in _targets(ctx):
        exists = target["file"].is_file()
        entry: dict[str, Any] = {
            "path": target["path"],
            "kind": target["kind"],
            "exists": exists,
            "conflict": exists,
        }
        if target["kind"] == "yaml":
            entry["sections"] = target["sections"]
        if exists:
            entry["backup_hint"] = (
                "Overwriting keeps a copy at <name>.bak.<timestamp> before writing."
            )
        files.append(entry)
    lines = ctx.line_payloads()
    first = lines[0] if lines else {"name": "default", "mode": "mock"}
    return {
        "files": files,
        "summary": {
            "line_name": first.get("name", "default"),
            "mode": first.get("mode", "mock"),
            "studio_port": ctx.service_port,
            "gateway_port": ctx.inference_port,
        },
    }


# ------------------------------------------------------------------- generate


def _normalise_decisions(ctx: ProjectContext, decisions: Any) -> dict[str, str]:
    normalised: dict[str, str] = {}
    if not isinstance(decisions, dict):
        return normalised
    for key, value in decisions.items():
        if not isinstance(key, str) or not isinstance(value, str):
            continue
        if value not in ("keep", "overwrite_backup", "skip"):
            continue
        path = Path(key)
        if path.is_absolute():
            relative = _display_path(ctx, path)
        else:
            relative = path.as_posix().removeprefix("./")
        normalised[relative] = value
    return normalised


def _decision_for(decisions: dict[str, str], path: str, exists: bool) -> str:
    if path in decisions:
        return decisions[path]
    return "keep" if exists else "create"


def _validate_line(ctx: ProjectContext, line: Any) -> dict[str, Any]:
    if not isinstance(line, dict):
        raise ApiError(
            400,
            "invalid_value",
            "`line` must be an object.",
            field_path="line",
            hint="Send {name, mode, model_name, defaults}.",
        )
    name = line.get("name", "default")
    if not isinstance(name, str) or not SAFE_COMPONENT.match(name) or name in (".", ".."):
        raise ApiError(
            400,
            "invalid_value",
            "Invalid inference line name.",
            field_path="line.name",
            hint="Use letters, digits, dot, underscore or hyphen.",
        )
    mode = line.get("mode", "mock")
    if mode not in ("mock", "vllm", "openai_proxy"):
        raise ApiError(
            400,
            "invalid_value",
            "Invalid inference line mode.",
            field_path="line.mode",
            hint="Use mock, vllm or openai_proxy.",
        )
    model_name = line.get("model_name", ctx.project_name)
    if not isinstance(model_name, str) or not model_name.strip():
        raise ApiError(
            400,
            "invalid_value",
            "`line.model_name` must be a non-empty string.",
            field_path="line.model_name",
        )
    defaults = line.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise ApiError(
            400, "invalid_value", "`line.defaults` must be an object.", field_path="line.defaults"
        )
    payload: dict[str, Any] = {
        "name": name,
        "mode": mode,
        "model_name": model_name,
        "defaults": {
            "temperature": defaults.get("temperature", 0.0),
            "top_p": defaults.get("top_p", 1.0),
            "max_tokens": defaults.get("max_tokens", 256),
            "system_prompt": defaults.get("system_prompt", ""),
        },
    }
    for key in ("prompt_template", "base_url", "api_key_env", "model", "ckpt_root"):
        value = line.get(key)
        if value is None:
            continue
        if not isinstance(value, str):
            raise ApiError(
                400,
                "invalid_value",
                f"`line.{key}` must be a string.",
                field_path=f"line.{key}",
            )
        payload[key] = value
    if "gpu" in line and line["gpu"] is not None:
        if not isinstance(line["gpu"], int) or isinstance(line["gpu"], bool) or line["gpu"] < 0:
            raise ApiError(
                400,
                "invalid_value",
                "`line.gpu` must be a non-negative integer.",
                field_path="line.gpu",
            )
        payload["gpu"] = line["gpu"]
    if "vllm_port" in line and line["vllm_port"] is not None:
        port = line["vllm_port"]
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise ApiError(
                400,
                "invalid_value",
                "`line.vllm_port` must be a valid port.",
                field_path="line.vllm_port",
            )
        payload["vllm_port"] = port
    if "vllm_args" in line and isinstance(line["vllm_args"], dict):
        payload["vllm_args"] = line["vllm_args"]
    return payload


def _merge_service_document(ctx: ProjectContext, line: dict[str, Any]) -> dict[str, Any]:
    document = copy.deepcopy(ctx.raw) if isinstance(ctx.raw, dict) and ctx.raw else {}
    if not document:
        document = _minimal_document(ctx)
    service = document.setdefault("service", {})
    if not isinstance(service, dict):
        service = document["service"] = {}
    service.setdefault("host", ctx.service_host)
    service.setdefault("port", ctx.service_port)
    service.setdefault("static_dir", "web/dist")

    inference = document.setdefault("inference", {})
    if not isinstance(inference, dict):
        inference = document["inference"] = {}
    inference.setdefault("port", ctx.inference_port)
    inference.setdefault("control_port", 8443)
    inference.setdefault("keys_path", "./config/keys.json")
    studio_port = service.get("port", 8427)
    inference.setdefault(
        "cors_origins",
        [f"http://127.0.0.1:{studio_port}", f"http://localhost:{studio_port}"],
    )
    lines = inference.get("lines")
    if not isinstance(lines, list):
        lines = []
    updated = False
    for index, existing in enumerate(lines):
        if isinstance(existing, dict) and existing.get("name") == line["name"]:
            merged = dict(existing)
            merged.update(line)
            lines[index] = merged
            updated = True
            break
    if not updated:
        lines.append(line)
    inference["lines"] = lines
    return document


def _minimal_document(ctx: ProjectContext) -> dict[str, Any]:
    stages = [
        {"id": "ingest", "kind": "builtin"},
        {"id": "render", "kind": "builtin"},
        {"id": "mix", "kind": "builtin"},
        {"id": "train", "kind": "adapter", "adapter": "mock"},
        {"id": "eval", "kind": "builtin"},
        {"id": "gate", "kind": "builtin", "gates": ["pass_rate"]},
        {"id": "report", "kind": "builtin"},
    ]
    return {
        "project": ctx.project_name,
        "version": 1,
        "paths": {
            "work_root": "./work",
            "domain_pack": "./domain",
            "models_dir": "./work/models",
        },
        "stages": stages,
        "gates": {"pass_rate": {"metric": "pass_rate", "op": ">=", "value": 0.85}},
        "data": {"format": "jsonl"},
        "training": {"adapter": "mock", "preset": "qwen3.5-0.8b"},
        "eval": {"target": "mock"},
        "inference": {
            "port": ctx.inference_port,
            "lines": [],
        },
        "service": {
            "host": ctx.service_host,
            "port": ctx.service_port,
            "static_dir": "web/dist",
        },
    }


def _shell_double_quoted(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$").replace("`", "\\`")


def serve_script(ctx: ProjectContext) -> str:
    config_name = _shell_double_quoted(ctx.config_path.name)
    return (
        "#!/usr/bin/env sh\n"
        "# Start the Distill Studio server for this project.\n"
        "set -eu\n"
        'SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
        f'exec python -m distill_studio_server.cli serve -c "$SCRIPT_DIR/../{config_name}" '
        "--apply\n"
    )


def vllm_script(ctx: ProjectContext, line: dict[str, Any]) -> str:
    ckpt_root = line.get("ckpt_root")
    model_path = (
        f"{ctx.models_dir}/{ctx.project_name}"
        if not ckpt_root
        else str((ctx.config_dir / str(ckpt_root)).resolve())
    )
    # The path gets its own quoted assignment rather than sitting inside
    # ``${1:-...}``: a ``}`` in the path would close that expansion early and
    # turn the remainder into shell syntax. Assigning first and expanding the
    # variable afterwards keeps ``$1`` as the override and the path inert.
    default_line = 'MODEL_DEFAULT="' + _shell_double_quoted(model_path) + '"'
    raw_port = line.get("vllm_port")
    port = raw_port if isinstance(raw_port, int) and not isinstance(raw_port, bool) else 8441
    gpu = line.get("gpu")
    gpu_argument = (
        f'  --device "cuda:{int(gpu)}" \\\n'
        if isinstance(gpu, int) and not isinstance(gpu, bool)
        else ""
    )
    model_name = _shell_double_quoted(str(line.get("model_name") or ctx.project_name))
    return (
        "#!/usr/bin/env sh\n"
        "# Start a vLLM OpenAI-compatible server for a local checkpoint.\n"
        "# Usage: scripts/start_vllm.sh [model_dir] [port]\n"
        "set -eu\n"
        f"{default_line}\n"
        'MODEL="${1:-$MODEL_DEFAULT}"\n'
        f'PORT="${{2:-{port}}}"\n'
        "exec python -m vllm.entrypoints.openai.api_server \\\n"
        '  --model "$MODEL" \\\n'
        f'  --served-model-name "{model_name}" \\\n'
        '  --host 127.0.0.1 \\\n'
        '  --port "$PORT" \\\n'
        f"{gpu_argument}"
        '  "$@"\n'
    )


def _write_targets(
    targets: list[dict[str, Any]], decisions: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    actions: list[dict[str, Any]] = []
    resolved: dict[str, str] = {}
    for target in targets:
        path = target["path"]
        file = target["file"]
        exists = file.is_file()
        decision = _decision_for(decisions, path, exists)
        resolved[path] = decision
        actions.append({"path": path, "action": _action_for(decision, exists)})
    return actions, resolved


def _action_for(decision: str, exists: bool) -> str:
    if decision == "skip":
        return "skipped"
    if decision == "keep":
        return "kept" if exists else "created"
    return "overwritten" if exists else "created"


def generate_service(
    ctx: ProjectContext, body: dict[str, Any], *, apply: bool = True
) -> dict[str, Any]:
    """Write the inference/service sections, keys and helper scripts."""
    if not apply:
        raise ApiError(
            403,
            "read_only",
            "The server is running without --apply; configuration writes are disabled.",
            hint="Restart with `--apply` to enable generation.",
        )
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_value", "The request body must be an object.")
    line = _validate_line(ctx, body.get("line") or {})
    decisions = _normalise_decisions(ctx, body.get("decide"))

    document = _merge_service_document(ctx, line)
    text = dump_yaml(document)
    validation = validate_text(ctx, text)
    if not validation.ok:
        raise ApiError(
            400,
            "invalid_value",
            "The generated distill.yaml did not validate; nothing was written.",
            hint="Fix the line settings or the existing configuration, then retry.",
            extra={"errors": validation.errors},
        )

    targets = _targets(ctx)
    yaml_target = targets[0]
    keys_target = targets[1]
    script_targets = targets[2:]

    files: list[dict[str, Any]] = []
    yaml_existed = yaml_target["file"].is_file()
    yaml_decision = _decision_for(decisions, yaml_target["path"], yaml_existed)
    files.append(
        {
            "path": yaml_target["path"],
            "action": _action_for(yaml_decision, yaml_existed),
        }
    )
    try:
        if yaml_decision == "overwrite_backup" and yaml_existed:
            _backup(yaml_target["file"])
        if yaml_decision in ("create", "overwrite_backup") or not yaml_existed:
            _atomic_write(yaml_target["file"], text, 0o644)
    except OSError as exc:
        files[-1]["action"] = "failed"
        files[-1]["error"] = f"Cannot write {yaml_target['path']}: {exc}"

    keys_payload: dict[str, Any] | None = None
    keys_existed = keys_target["file"].is_file()
    keys_decision = _decision_for(decisions, keys_target["path"], keys_existed)
    if keys_decision == "skip":
        files.append({"path": keys_target["path"], "action": "skipped"})
    elif keys_decision == "keep" and keys_existed:
        existing = load_keys(keys_target["file"])
        files.append({"path": keys_target["path"], "action": "kept"})
        if existing:
            keys_payload = keys_fingerprints(existing)
    else:
        try:
            if keys_existed:
                _backup(keys_target["file"])
            records = generate_key_records()
            write_keys(keys_target["file"], records)
            files.append(
                {
                    "path": keys_target["path"],
                    "action": "overwritten" if keys_existed else "created",
                }
            )
            keys_payload = {
                record["name"]: {
                    "value": record["key"],
                    "fingerprint": key_fingerprint(record["key"]),
                }
                for record in records
            }
        except OSError as exc:
            files.append(
                {
                    "path": keys_target["path"],
                    "action": "failed",
                    "error": f"Cannot write keys: {exc}",
                }
            )

    script_contents = {
        "scripts/serve.sh": serve_script(ctx),
        "scripts/start_vllm.sh": vllm_script(ctx, line),
    }
    for target in script_targets:
        path = target["path"]
        file = target["file"]
        exists = file.is_file()
        decision = _decision_for(decisions, path, exists)
        entry: dict[str, Any] = {"path": path, "action": _action_for(decision, exists)}
        try:
            if decision == "overwrite_backup" and exists:
                _backup(file)
            if decision in ("create", "overwrite_backup") or not exists:
                _atomic_write(file, script_contents[path], SCRIPT_MODE)
        except OSError as exc:
            entry["action"] = "failed"
            entry["error"] = f"Cannot write {path}: {exc}"
        files.append(entry)

    # Re-read the on-disk configuration so config_valid reflects what landed.
    from .settings import ProjectContext as _ProjectContext

    refreshed = _ProjectContext(ctx.config_path, apply=ctx.apply, environ=ctx.environ)
    result: dict[str, Any] = {
        "files": files,
        "keys_shown_once": True,
        "config_valid": refreshed.valid,
        "errors": refreshed.errors,
    }
    if keys_payload is not None:
        result["keys"] = keys_payload
    return result


# --------------------------------------------------------------- config fields


@dataclass(frozen=True)
class FieldSpec:
    path: str
    key: str
    type: str
    description: str
    default: Any = None
    options: tuple[str, ...] | None = None
    secret: bool = False
    env_var: str | None = None


FIELD_SPECS: tuple[FieldSpec, ...] = (
    FieldSpec("project", "project", "string", "Project name shown across the Studio."),
    FieldSpec("version", "version", "number", "Configuration schema version.", 1),
    FieldSpec("paths.work_root", "work_root", "path", "Project work directory.", "./work"),
    FieldSpec("paths.domain_pack", "domain_pack", "path", "Domain pack directory.", "./domain"),
    FieldSpec(
        "paths.models_dir", "models_dir", "path", "Model weights directory.", "./work/models"
    ),
    FieldSpec(
        "training.adapter",
        "adapter",
        "enum",
        "Training adapter: mock demo, supervised tuning or a custom command.",
        "mock",
        ("mock", "sft", "command"),
    ),
    FieldSpec("training.preset", "preset", "string", "Model preset used for the recipe."),
    FieldSpec("training.base_model", "base_model", "path", "Base model path or id."),
    FieldSpec("training.command", "command", "list", "Command argv for the command adapter."),
    FieldSpec(
        "eval.target",
        "target",
        "enum",
        "Evaluation target.",
        "mock",
        ("mock", "local", "openai_proxy", "line"),
    ),
    FieldSpec("inference.port", "port", "number", "Gateway listen port.", 8440),
    FieldSpec(
        "inference.control_port", "control_port", "number", "Supervisor control port.", 8443
    ),
    FieldSpec(
        "inference.keys_path", "keys_path", "path", "Inference API keys file.", "./config/keys.json"
    ),
    FieldSpec(
        "inference.cors_origins",
        "cors_origins",
        "list",
        "Allowed CORS origins for the gateway.",
        ["http://127.0.0.1:8427", "http://localhost:8427"],
    ),
    FieldSpec("service.host", "host", "string", "Studio bind host.", "127.0.0.1"),
    FieldSpec("service.port", "port", "number", "Studio listen port.", 8427),
    FieldSpec("service.static_dir", "static_dir", "path", "Built web app directory.", "web/dist"),
)

_LINE_FIELD_SPECS: tuple[FieldSpec, ...] = (
    FieldSpec("name", "name", "string", "Inference line name."),
    FieldSpec(
        "mode",
        "mode",
        "enum",
        "Line mode: mock demo, local vLLM or an OpenAI-compatible proxy.",
        "mock",
        ("mock", "vllm", "openai_proxy"),
    ),
    FieldSpec("model_name", "model_name", "string", "Model name exposed to clients."),
    FieldSpec("base_url", "base_url", "string", "Upstream base URL (proxy lines)."),
    FieldSpec("api_key_env", "api_key_env", "env_ref", "Environment variable holding a key."),
    FieldSpec("ckpt_root", "ckpt_root", "path", "Checkpoint root scanned for candidates."),
)


def _lookup(document: Any, path: str) -> tuple[bool, Any]:
    current = document
    for token in path.split("."):
        index: int | None = None
        if token.endswith("]") and "[" in token:
            token, _, raw_index = token.partition("[")
            index = int(raw_index.rstrip("]"))
        if not isinstance(current, dict) or token not in current:
            return False, None
        current = current[token]
        if index is not None:
            if not isinstance(current, list) or index >= len(current):
                return False, None
            current = current[index]
    return True, current


def _value_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return "string"


def _field_payload(
    ctx: ProjectContext, spec: FieldSpec, *, path: str | None = None
) -> dict[str, Any]:
    present, value = _lookup(ctx.raw, spec.path)
    source = "file" if present else "default"
    display_value = value if present else spec.default
    secret = spec.secret
    env_var = spec.env_var
    if isinstance(display_value, str):
        if looks_like_secret(display_value):
            display_value = "••••••"
            secret = True
        elif display_value.startswith("${") and display_value.endswith("}"):
            source = "env_ref"
            env_var = env_var or display_value[2:-1]
    payload: dict[str, Any] = {
        "path": path or spec.path,
        "key": spec.key,
        "value": display_value,
        "type": spec.type,
        "description": spec.description,
        "source": source,
        "default": spec.default,
        "secret": secret,
        "env_var": env_var,
    }
    if spec.options:
        payload["options"] = list(spec.options)
    return payload


def config_fields(ctx: ProjectContext) -> list[dict[str, Any]]:
    """Describe the key ``distill.yaml`` fields for the operations view."""
    fields = [_field_payload(ctx, spec) for spec in FIELD_SPECS]
    for index in range(len(ctx.line_payloads())):
        for spec in _LINE_FIELD_SPECS:
            fields.append(
                _field_payload(
                    ctx, spec, path=f"inference.lines[{index}].{spec.path}"
                )
            )
    for index, provider in enumerate(ctx.providers()):
        for key in ("name", "base_url", "api_key_env", "model", "timeout_s", "concurrency"):
            value = provider.get(key)
            source = "file"
            secret = False
            env_var: str | None = None
            if isinstance(value, str):
                if looks_like_secret(value):
                    value = "••••••"
                    secret = True
                elif value.startswith("${") and value.endswith("}"):
                    source = "env_ref"
                    env_var = value[2:-1]
                elif key == "api_key_env":
                    env_var = value
            fields.append(
                {
                    "path": f"models.providers[{index}].{key}",
                    "key": key,
                    "value": value,
                    "type": _value_type(value),
                    "description": f"Cloud provider field `{key}`.",
                    "source": source,
                    "default": None,
                    "secret": secret,
                    "env_var": env_var,
                }
            )
    return fields


__all__ = [
    "TextValidation",
    "config_fields",
    "config_sha",
    "dump_yaml",
    "generate_key_records",
    "generate_preview",
    "generate_service",
    "key_fingerprint",
    "keys_fingerprints",
    "load_keys",
    "serve_script",
    "utc_now",
    "validate_text",
    "vllm_script",
    "write_keys",
]
