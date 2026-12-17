"""Wizard state derivation over the persisted Studio draft."""

from __future__ import annotations

from typing import Any

from .errors import ApiError
from .settings import ProjectContext
from .store import UiStateStore

STEPS = (1, 2, 3, 4, 5, 6, 7)


def keys_generated(ctx: ProjectContext) -> bool:
    return ctx.keys_path.is_file()


def derive_status(draft: dict[str, Any], completed: list[int]) -> str:
    if not draft and not completed:
        return "not_started"
    if set(STEPS).issubset(set(completed)) or draft.get("done") is True:
        return "done"
    return "in_progress"


def _completed(value: Any) -> list[int]:
    if not isinstance(value, list):
        return []
    steps: list[int] = []
    for item in value:
        if isinstance(item, bool):
            continue
        if isinstance(item, int) and item in STEPS and item not in steps:
            steps.append(item)
    return sorted(steps)


def _skipped(value: Any) -> list[int]:
    return _completed(value)


def wizard_payload(ctx: ProjectContext, state: UiStateStore) -> dict[str, Any]:
    stored = state.get_wizard()
    draft = stored.get("draft") if isinstance(stored.get("draft"), dict) else {}
    completed = _completed(stored.get("completed_steps"))
    skipped = _skipped(stored.get("skipped_steps"))
    current_step = stored.get("current_step")
    if not isinstance(current_step, int) or current_step not in STEPS:
        current_step = None
    status = derive_status(draft, completed)
    if stored.get("done") is True or draft.get("done") is True:
        status = "done"
    generated_files = stored.get("generated_files")
    return {
        "status": status,
        "current_step": current_step,
        "draft": draft,
        "completed_steps": completed,
        "skipped_steps": skipped,
        "generated_files": generated_files if isinstance(generated_files, list) else [],
        "keys_generated": keys_generated(ctx),
        "has_service_config": ctx.has_service_config(),
        "has_keys": keys_generated(ctx),
    }


def update_wizard(
    ctx: ProjectContext, state: UiStateStore, body: dict[str, Any]
) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_value", "The request body must be an object.")
    step = body.get("step")
    if step is not None and (isinstance(step, bool) or not isinstance(step, int)):
        raise ApiError(400, "invalid_value", "`step` must be a number.", field_path="step")
    if isinstance(step, int) and step not in STEPS:
        raise ApiError(
            400,
            "invalid_value",
            "`step` must be between 1 and 7.",
            field_path="step",
            hint="The wizard has seven steps.",
        )
    draft = body.get("draft")
    if draft is not None and not isinstance(draft, dict):
        raise ApiError(400, "invalid_value", "`draft` must be an object.", field_path="draft")

    stored = state.get_wizard()
    patch: dict[str, Any] = {}
    if isinstance(draft, dict):
        patch["draft"] = draft
    if isinstance(step, int):
        patch["current_step"] = step
        completed = _completed(stored.get("completed_steps"))
        previous = step - 1
        if previous in STEPS and previous not in completed:
            completed = sorted({*completed, previous})
        patch["completed_steps"] = completed
        skipped = _skipped(stored.get("skipped_steps"))
        patch["skipped_steps"] = [value for value in skipped if value != previous]
    for key in ("completed_steps", "skipped_steps"):
        if key in body:
            patch[key] = _completed(body.get(key))
    if "done" in body:
        if not isinstance(body["done"], bool):
            raise ApiError(400, "invalid_value", "`done` must be a boolean.", field_path="done")
        patch["done"] = body["done"]
        merged_draft = {**(stored.get("draft") or {}), "done": body["done"]}
        patch["draft"] = merged_draft
    if "skip_step" in body:
        skip = body["skip_step"]
        if isinstance(skip, bool) or not isinstance(skip, int) or skip not in STEPS:
            raise ApiError(
                400, "invalid_value", "`skip_step` must be a step number.", field_path="skip_step"
            )
        skipped = sorted({*_skipped(stored.get("skipped_steps")), skip})
        completed = [value for value in _completed(stored.get("completed_steps")) if value != skip]
        patch["skipped_steps"] = skipped
        patch["completed_steps"] = completed
    if not patch:
        raise ApiError(
            400,
            "invalid_value",
            "Nothing to update.",
            hint="Send {step, draft} or {completed_steps}.",
        )
    state.put_wizard(patch)
    return wizard_payload(ctx, state)


__all__ = [
    "STEPS",
    "derive_status",
    "keys_generated",
    "update_wizard",
    "wizard_payload",
]
