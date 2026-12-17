"""The mix stage: one weighted training dataset plus its spec.

The default profile trains on every positive training row at weight 1.0 and
excludes heldout entirely. A pack may add ``profiles/<name>.yaml`` with its own
weights; ``data.weight_profile`` selects the name.
"""

from __future__ import annotations

from typing import Any

from ..util import (
    file_artifacts,
    jsonl_text,
    read_jsonl,
    sha256_file,
    utc_now,
    write_json_atomic,
)
from .base import StageContext, StageResult

STAGE = "mix"


def _mix_rows(
    rows: list[dict[str, Any]], weights: dict[str, float]
) -> tuple[list[dict[str, Any]], int]:
    mixed: list[dict[str, Any]] = []
    excluded = 0
    for row in rows:
        label = None
        meta = row.get("meta")
        if isinstance(meta, dict):
            label = meta.get("label") or meta.get("split")
        weight = float(weights.get(str(label), 1.0)) if label else 1.0
        if weight <= 0:
            excluded += 1
            continue
        entry = dict(row)
        entry["weight"] = weight
        mixed.append(entry)
    return mixed, excluded


def run(context: StageContext) -> StageResult:
    version_id = context.data_version or context.state.get("data_version")
    if not version_id:
        from ..errors import PipelineError

        raise PipelineError(
            "stage_not_ready",
            "mix needs a data version; run ingest and render first.",
            hint="Use `distill-studio run` to execute the full stage sequence.",
            exit_code=2,
            field_path="data_version",
        )
    rendered_dir = context.state.get("rendered_dir") or context.work_root / "rendered" / version_id
    rendered_path = rendered_dir / "train.jsonl"
    if not rendered_path.is_file():
        from ..errors import PipelineError

        raise PipelineError(
            "stage_not_ready",
            f"Rendered training data is missing: {rendered_path}",
            hint="Run the render stage first.",
            exit_code=2,
            field_path="stages",
        )

    pack = context.pack()
    profile_name = context.config.data.weight_profile or "default"
    profile = pack.profile(profile_name)
    if profile is None:
        from ..errors import PipelineError

        raise PipelineError(
            "invalid_value",
            f"Unknown weight profile '{profile_name}'.",
            hint="Add profiles/<name>.yaml to the domain pack or use 'default'.",
            exit_code=2,
            field_path="data.weight_profile",
        )
    weights = {str(key): float(value) for key, value in (profile.get("weights") or {}).items()}
    weights.setdefault("train", 1.0)

    input_rows = read_jsonl(rendered_path)
    mixed, excluded = _mix_rows(input_rows, weights)

    out_dir = context.work_root / "mix" / version_id
    out_dir.mkdir(parents=True, exist_ok=True)
    dataset_path = out_dir / "dataset.jsonl"
    dataset_path.write_text(jsonl_text(mixed), encoding="utf-8")
    output_sha = sha256_file(dataset_path)

    spec = {
        "version_id": version_id,
        "profile": profile_name,
        "weights": weights,
        "include_heldout": bool(profile.get("include_heldout", False)),
        "input_sha256": sha256_file(rendered_path),
        "output_sha256": output_sha,
        "samples": len(mixed),
        "excluded": excluded,
        "format": "jsonl",
        "created_at": utc_now(),
    }
    write_json_atomic(out_dir / "spec.json", spec)

    context.state["mix_dir"] = out_dir
    context.state["sample_count"] = len(mixed)
    context.log(STAGE, f"mix: profile={profile_name} samples={len(mixed)} sha={output_sha[:12]}")

    return StageResult(
        data={
            "version_id": version_id,
            "profile": profile_name,
            "samples": len(mixed),
            "excluded": excluded,
            "output_sha256": output_sha,
            "input_sha256": spec["input_sha256"],
        },
        artifacts=file_artifacts(
            [dataset_path, out_dir / "spec.json"], base=context.work_root, kind="mix"
        ),
    )
