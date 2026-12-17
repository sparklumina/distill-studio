"""Data validation and freezing through the pipeline engine.

The server performs no dataset writes of its own beyond staging an uploaded
file under ``work_root/tmp/uploads``; validation and freezing are engine calls.
"""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

from . import engine_bridge
from .catalog import TEMPLATE_CATALOG
from .errors import ApiError
from .settings import ProjectContext
from .util import SAFE_COMPONENT, UnsafePath, safe_join

TEMPLATE_IDS = {entry["id"] for entry in TEMPLATE_CATALOG}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def engine_error(result: engine_bridge.EngineResult, *, default_status: int = 503) -> ApiError:
    """Translate an engine result into the public HTTP error envelope."""
    error = result.error or {}
    code = str(error.get("code") or "engine_failed")
    message = str(error.get("message") or "The pipeline engine failed.")
    hint = error.get("hint") if isinstance(error.get("hint"), str) else None
    status = default_status
    if code in {
        "data_invalid",
        "invalid_value",
        "missing_key",
        "unknown_key",
        "invalid_reference",
        "yaml_syntax_error",
        "yaml_alias_not_allowed",
        "usage_error",
        "path_out_of_bounds",
        "secret_literal",
        "duplicate_key",
    }:
        status = 400
    elif code in {"file_exists", "config_changed", "run_in_progress"}:
        status = 409
    elif code == "not_found":
        status = 404
    elif code == "config_not_found":
        status = 404
    extra: dict[str, Any] = {}
    data = result.data
    if code == "data_invalid" and data:
        if isinstance(data.get("summary"), dict):
            extra["summary"] = data["summary"]
        if isinstance(data.get("issues"), list):
            extra["issues"] = data["issues"]
    if result.log_tail():
        extra.setdefault("detail", result.log_tail(10))
    return ApiError(status, code, message, hint=hint, extra=extra or None)


def _source_spec(
    ctx: ProjectContext, source: Any, *, allow_upload_write: bool
) -> tuple[str, str | None]:
    """Resolve a request ``source`` object to an engine ``--source`` spec."""
    if not isinstance(source, dict):
        raise ApiError(
            400,
            "invalid_value",
            "`source` must be an object.",
            field_path="source",
            hint="Send {type: 'template'|'upload'|'dir', ...}.",
        )
    source_type = source.get("type")
    if source_type == "template":
        template_id = source.get("template_id")
        if not isinstance(template_id, str) or template_id not in TEMPLATE_IDS:
            raise ApiError(
                400,
                "invalid_value",
                "Unknown template id.",
                field_path="source.template_id",
                hint="Known templates: " + ", ".join(sorted(TEMPLATE_IDS)) + ".",
            )
        return f"template:{template_id}", None
    if source_type == "dir":
        raw = source.get("dir")
        if not isinstance(raw, str) or not raw.strip():
            raise ApiError(
                400,
                "invalid_value",
                "`source.dir` must be a non-empty path.",
                field_path="source.dir",
            )
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            try:
                candidate = safe_join(ctx.config_dir, raw)
            except UnsafePath as exc:
                raise ApiError(
                    400,
                    "invalid_value",
                    "The source directory escapes the project directory.",
                    field_path="source.dir",
                ) from exc
        resolved = candidate.resolve()
        if not resolved.is_dir():
            raise ApiError(
                404,
                "not_found",
                f"Source directory not found: {resolved}",
                field_path="source.dir",
            )
        return f"dir:{resolved}", None
    if source_type == "upload":
        if not allow_upload_write:
            raise ApiError(
                400,
                "invalid_value",
                "Uploads are only accepted by the data endpoints.",
                field_path="source.type",
            )
        upload_id = source.get("upload_id")
        if isinstance(upload_id, str) and upload_id:
            if not SAFE_COMPONENT.match(upload_id):
                raise ApiError(
                    400,
                    "invalid_value",
                    "Invalid upload id.",
                    field_path="source.upload_id",
                )
            path = ctx.uploads_dir / f"{upload_id}.jsonl"
            if not path.is_file():
                raise ApiError(
                    404,
                    "not_found",
                    f"Upload {upload_id!r} does not exist.",
                    hint="Validate the content again to create a new upload id.",
                )
            return f"file:{path}", upload_id
        content = source.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ApiError(
                400,
                "invalid_value",
                "`source.content` must contain JSONL text.",
                field_path="source.content",
            )
        if len(content.encode("utf-8")) > MAX_UPLOAD_BYTES:
            raise ApiError(
                413,
                "payload_too_large",
                "The uploaded content is larger than the 50 MB limit.",
            )
        new_id = secrets.token_hex(8)
        directory = ctx.uploads_dir
        try:
            directory.mkdir(parents=True, exist_ok=True)
            (directory / f"{new_id}.jsonl").write_text(content, encoding="utf-8")
        except OSError as exc:
            raise ApiError(
                500,
                "internal_error",
                f"Cannot stage the upload: {exc}",
                hint="Check that the work root is writable.",
            ) from exc
        return f"file:{directory / f'{new_id}.jsonl'}", new_id
    raise ApiError(
        400,
        "invalid_value",
        "Unsupported source type.",
        field_path="source.type",
        hint="Use template, upload or dir.",
    )


def validate_data(ctx: ProjectContext, body: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_value", "The request body must be an object.")
    spec, upload_id = _source_spec(ctx, body.get("source"), allow_upload_write=True)
    schema = body.get("schema")
    args = ["data", "validate", "--source", spec, "--json"]
    if isinstance(schema, str) and schema:
        args.extend(["--schema", schema])
    result = engine_bridge.invoke(
        args,
        config_path=ctx.config_path,
        cwd=ctx.config_dir,
        timeout=120.0,
        environ=ctx.environ,
    )
    if not result.envelope_seen:
        raise engine_error(result)
    data = result.data
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    payload: dict[str, Any] = {
        "valid": int(summary.get("errors", 0) or 0) == 0,
        "summary": summary,
        "issues": data.get("issues") if isinstance(data.get("issues"), list) else [],
        "preview": data.get("preview") if isinstance(data.get("preview"), list) else [],
        "schema_fields": (
            data.get("schema_fields") if isinstance(data.get("schema_fields"), list) else []
        ),
    }
    if upload_id:
        payload["upload_id"] = upload_id
    if result.error and not result.ok and int(summary.get("errors", 0) or 0) == 0:
        # The engine failed for a reason other than dataset content.
        raise engine_error(result)
    return payload


def freeze_version(ctx: ProjectContext, body: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_value", "The request body must be an object.")
    name = body.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise ApiError(
            400,
            "invalid_value",
            "`name` must be a non-empty string of at most 120 characters.",
            field_path="name",
        )
    if any(ord(char) < 32 for char in name):
        raise ApiError(
            400, "invalid_value", "`name` must not contain control characters.", field_path="name"
        )
    spec, _upload_id = _source_spec(ctx, body.get("source"), allow_upload_write=True)
    include_warnings = body.get("include_warnings") is True
    ignore_errors = body.get("ignore_errors") is True
    if ignore_errors and body.get("ignore_errors_ack") is not True:
        raise ApiError(
            400,
            "invalid_value",
            "`ignore_errors` requires `ignore_errors_ack: true`.",
            field_path="ignore_errors_ack",
            hint="Freezing with error rows drops them; confirm deliberately.",
        )
    args = ["data", "freeze", "--name", name, "--source", spec, "--json"]
    if include_warnings:
        args.append("--include-warnings")
    if ignore_errors:
        args.append("--ignore-errors")
    result = engine_bridge.invoke(
        args,
        config_path=ctx.config_path,
        cwd=ctx.config_dir,
        timeout=600.0,
        environ=ctx.environ,
    )
    if not result.ok:
        raise engine_error(result, default_status=503)
    data = result.data
    if not isinstance(data, dict) or not data.get("id"):
        raise ApiError(
            502,
            "engine_failed",
            "The engine did not return a data version.",
            hint="Inspect the engine output in the server log.",
        )
    return data


__all__ = ["MAX_UPLOAD_BYTES", "engine_error", "freeze_version", "validate_data"]
