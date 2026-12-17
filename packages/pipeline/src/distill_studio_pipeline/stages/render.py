"""The render stage: chat-formatted training rows from the domain pack.

The chat template is the same one inference and evaluation use, so a prompt
cannot drift between training and serving.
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

STAGE = "render"


def run(context: StageContext) -> StageResult:
    version_id = context.data_version or context.state.get("data_version")
    if not version_id:
        from ..errors import PipelineError

        raise PipelineError(
            "stage_not_ready",
            "render needs a data version; run ingest first or pass --data-version.",
            hint="Use `distill-studio run --data-version <id>`.",
            exit_code=2,
            field_path="data_version",
        )
    version_dir = context.work_root / "data" / "versions" / version_id
    train_path = version_dir / "train.jsonl"
    if not train_path.is_file():
        from ..errors import PipelineError

        raise PipelineError(
            "stage_not_ready",
            f"The data version '{version_id}' has no train.jsonl.",
            hint="Re-run `distill-studio data freeze`.",
            exit_code=2,
            field_path="data_version",
        )

    pack = context.pack()
    rows = read_jsonl(train_path)
    rendered: list[dict[str, Any]] = []
    for row in rows:
        meta = {key: value for key, value in row.items() if key not in {"messages", "meta"}}
        source_meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
        meta["source"] = str(source_meta.get("source", "seed"))
        meta["split"] = "train"
        rendered.append(
            {
                "messages": pack.chat_messages(row),
                "meta": meta,
            }
        )

    out_dir = context.work_root / "rendered" / version_id
    out_dir.mkdir(parents=True, exist_ok=True)
    output_path = out_dir / "train.jsonl"
    output_path.write_text(jsonl_text(rendered), encoding="utf-8")
    output_sha = sha256_file(output_path)

    manifest = {
        "version_id": version_id,
        "created_at": utc_now(),
        "samples": len(rendered),
        "output_sha256": output_sha,
        "template_sha256": pack.template_sha,
        "domain_pack": pack.pack_id,
        "judge": pack.judge_name,
        "files": {"train": {"sha256": output_sha, "lines": len(rendered)}},
        "format": "jsonl",
    }
    write_json_atomic(out_dir / "manifest.json", manifest)

    context.state["rendered_dir"] = out_dir
    context.state["rendered_sha"] = output_sha
    context.log(
        STAGE,
        f"render: version={version_id} samples={len(rendered)} sha={output_sha[:12]}",
    )

    return StageResult(
        data={
            "version_id": version_id,
            "samples": len(rendered),
            "output_sha256": output_sha,
            "template_sha256": pack.template_sha,
        },
        artifacts=file_artifacts(
            [output_path, out_dir / "manifest.json"], base=context.work_root, kind="rendered"
        ),
    )
