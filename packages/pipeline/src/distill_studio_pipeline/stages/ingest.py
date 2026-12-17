"""The ingest stage: verify and adopt one frozen data version.

Ingest never rewrites a version directory. It checks that the files named in
``manifest.json`` exist and still match their recorded hashes, re-checks the
domain schema, and exposes the version to the following stages.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .. import lineage
from ..dataset import load_version
from ..errors import DatasetError
from ..util import file_artifacts, read_jsonl, relative_to, sha256_file
from .base import StageContext, StageResult

STAGE = "ingest"


def _verify_files(version: dict[str, Any], work_root: Path) -> dict[str, Any]:
    manifest = version["manifest"]
    version_dir: Path = version["path"]
    files = manifest.get("files") or {}
    problems: list[str] = []
    for split in ("corpus", "train", "heldout"):
        entry = files.get(split) or {}
        path = version_dir / f"{split}.jsonl"
        if not path.is_file():
            problems.append(f"{split}.jsonl is missing")
            continue
        actual = sha256_file(path)
        expected = entry.get("sha256")
        if expected and actual != expected:
            problems.append(f"{split}.jsonl sha256 changed")
        rows = read_jsonl(path)
        if entry.get("lines") is not None and len(rows) != entry["lines"]:
            problems.append(f"{split}.jsonl line count changed")
    for name in ("manifest.json", "checks.json"):
        if not (version_dir / name).is_file():
            problems.append(f"{name} is missing")
    if problems:
        raise DatasetError(
            "data_invalid",
            "The frozen data version failed verification: " + "; ".join(problems) + ".",
            hint="Re-run `distill-studio data freeze` to rebuild the version.",
            exit_code=2,
            field_path="data_version",
            data={"problems": problems},
        )
    return {
        "version_id": version["id"],
        "path": relative_to(work_root, version_dir),
        "sha": manifest.get("sha256"),
        "counts": manifest.get("counts", {}),
    }


def run(context: StageContext) -> StageResult:
    version_id = context.data_version or context.state.get("data_version")
    if not version_id:
        with lineage.connect(context.work_root) as conn:
            latest = lineage.latest_data_version(conn)
        if latest is None:
            raise DatasetError(
                "invalid_value",
                "No data version is frozen yet.",
                hint=(
                    "Run `distill-studio data freeze --name <name> "
                    "--source template:toy-nlu` first."
                ),
                exit_code=2,
                field_path="data_version",
            )
        version_id = latest["id"]
    context.data_version = version_id
    context.state["data_version"] = version_id

    version = load_version(context.work_root, version_id)
    summary = _verify_files(version, context.work_root)
    context.state["version"] = version

    context.log(
        STAGE,
        f"ingest: version={version_id} train={summary['counts'].get('train')} "
        f"heldout={summary['counts'].get('heldout')}",
    )
    version_dir = version["path"]
    artifacts = file_artifacts(
        [
            version_dir / "corpus.jsonl",
            version_dir / "train.jsonl",
            version_dir / "heldout.jsonl",
            version_dir / "manifest.json",
            version_dir / "checks.json",
        ],
        base=context.work_root,
        kind="data",
    )
    return StageResult(data={"data_version": summary}, artifacts=artifacts)
