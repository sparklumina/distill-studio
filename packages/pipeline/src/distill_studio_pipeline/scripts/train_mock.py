"""No-GPU demo training script built on the mock adapter.

The training logic is not duplicated here: the script builds the same
:class:`TrainContext` the pipeline builds and calls ``adapters/train/mock.py``.
It then writes ``train_result.json`` (the adapter's own result) next to the
checkpoint files, which is what the standalone acceptance check expects.

Usage and exit codes match ``train_sft.sh``; the only difference is that no
model weights, GPU or optional dependency is required.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import common

HELP = """\
train_mock.sh — deterministic no-GPU demo training

Usage:
  train_mock.sh [DATASET [MANIFEST [BASE_MODEL [OUT [PARAMS]]]]] [options]
  train_mock.sh --dry-run --dataset DATASET --out DIR

Options:
  --dataset PATH          rendered JSONL dataset
  --manifest PATH         dataset manifest JSON (optional)
  --base-model ID|PATH    recorded base model id (default: mock)
  --out DIR               checkpoint directory (required for a real run)
  --params FILE|JSON      resolved training recipe (JSON file or inline object)
  --metrics PATH          metrics.json location (default: OUT/metrics.json)
  --config PATH, -c PATH  distill.yaml used for preset and recipe defaults
  --preset ID             preset whose default_recipe seeds the recipe
  --epochs/--lr/--min-lr/--warmup-steps/--global-batch/--micro-batch/
  --max-len/--seed        individual recipe overrides
  --dry-run               validate inputs and print estimates; write nothing
  --print-schema          print the TrainContext/TrainResult JSON Schema
  --json                  print one JSON object instead of a summary
  -h, --help              print this help and exit

Environment:
  DISTILL_STUDIO_PYTHON   interpreter the shell wrapper should use
  DISTILL_RUN_ID          set by the command adapter; adds a metrics copy in CWD
  DISTILL_METRICS_PATH    explicit metrics location

Exit codes:
  0  success (including --dry-run and --print-schema)
  1  unexpected write failure
  2  usage or configuration error

Output:
  OUT/config.json, OUT/mock_weights.json, OUT/metrics.json, OUT/train_result.json
  and, under the command adapter, <run_dir>/metrics.json.
  This checkpoint is a placeholder; it is not a trained model.
"""

MOCK_HELP_NOTE = "mock training is deterministic and needs no GPU or model weights"


def main(argv: Sequence[str] | None = None) -> int:
    return common.execute(
        sys.argv[1:] if argv is None else argv, run=_run, help_text=HELP
    )


def _run(args: list[str]) -> int:
    values, flags = common.parse_training_argv(args)
    as_json = "--json" in flags
    if "--print-schema" in flags:
        print(common.contract_schema_text())
        return common.EXIT_OK

    dataset = values.get("--dataset")
    if not dataset:
        raise common.usage(
            "no dataset given",
            hint="pass --dataset PATH (or the first positional argument)",
        )
    rows = common.read_dataset(dataset)
    base_model = values.get("--base-model") or "mock"
    config, _ = common.load_config(values.get("--config"))
    preset = values.get("--preset") or (config.training.preset if config else None)
    params = common.resolve_training_params(
        params_path=values.get("--params"),
        config=config,
        preset=preset,
        overrides=common.training_overrides(values),
    )
    manifest = common.read_manifest(values.get("--manifest"))
    out = values.get("--out")

    if "--dry-run" in flags:
        estimate = common.estimate_training(
            samples=len(rows), params=params, base_model=base_model, lora=False
        )
        payload = {
            "dry_run": True,
            "exit_code": common.EXIT_OK,
            "adapter": "mock",
            "dataset": str(Path(dataset)),
            "manifest": str(Path(values["--manifest"])) if values.get("--manifest") else None,
            "base_model": base_model,
            "out": str(Path(out)) if out else None,
            "params": params,
            "estimate": estimate,
            "would_write": (
                [
                    str(Path(out) / name)
                    for name in ("config.json", "metrics.json", "train_result.json")
                ]
                if out
                else []
            ),
            "manifest_keys": sorted(manifest) if manifest else [],
            "note": MOCK_HELP_NOTE,
        }
        return common.emit(payload, as_json, _print_estimate)

    if not out:
        raise common.usage(
            "--out is required for a real training run",
            hint="pass --out DIR (or the fourth positional argument)",
        )

    from ..adapters.train import TrainContext
    from ..adapters.train import mock as mock_adapter

    out_path = Path(out).resolve()
    metrics_path = (
        values.get("--metrics")
        or os.environ.get("DISTILL_METRICS_PATH")
        or str(out_path / "metrics.json")
    )
    params_path = values.get("--params")
    if not params_path or params_path.lstrip().startswith("{"):
        params_path = str(common.write_json(out_path / "params.json", params))

    try:
        with _temporary_log() as log_path:
            context = TrainContext(
                run_id=os.environ.get("DISTILL_RUN_ID") or "script",
                dataset_path=str(Path(dataset).resolve()),
                manifest_path=(
                    str(Path(values["--manifest"]).resolve())
                    if values.get("--manifest")
                    else ""
                ),
                base_model=base_model,
                out_dir=str(out_path),
                metrics_path=metrics_path,
                log_path=str(log_path),
                params_path=str(params_path),
                params=params,
                sample_count=len(rows),
            )
            result = mock_adapter.run(context)
    except OSError as exc:
        raise common.ScriptError(
            f"could not write the mock checkpoint: {exc}", exit_code=common.EXIT_FAILURE
        ) from None

    metrics = result.metrics
    common.write_metrics(metrics, out_path)
    payload_result = result.model_dump(mode="json")
    payload_result["adapter"] = "mock"
    payload_result["note"] = "Placeholder checkpoint; this is not a trained model."
    common.write_json(out_path / "train_result.json", payload_result)

    payload = {
        "exit_code": common.EXIT_OK,
        "adapter": "mock",
        "status": result.status,
        "ckpt_dir": str(out_path),
        "metrics": metrics,
        "train_result": str(out_path / "train_result.json"),
    }
    print(
        common.summary_line(
            "train_mock:",
            f"status={result.status}",
            f"steps={metrics.get('steps')}",
            f"final_loss={metrics.get('final_loss')}",
            f"ckpt={out_path}",
        ),
        file=sys.stderr,
    )
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    return common.EXIT_OK


@contextmanager
def _temporary_log() -> Iterator[Path]:
    handle, name = tempfile.mkstemp(prefix="distill-mock-", suffix=".log")
    os.close(handle)
    path = Path(name)
    try:
        yield path
    finally:
        try:
            if path.is_file():
                print(path.read_text(encoding="utf-8").rstrip("\n"), file=sys.stderr)
        finally:
            path.unlink(missing_ok=True)


def _print_estimate(payload: dict[str, Any]) -> None:
    estimate = payload["estimate"]
    print("dry run: validated inputs; no files were written")
    print(common.summary_line("adapter: mock (deterministic, no GPU)"))
    print(common.summary_line("dataset:", payload["dataset"], f"({estimate['samples']} samples)"))
    print(
        common.summary_line(
            "steps:",
            estimate["steps"],
            f"({estimate['epochs']} epochs x {estimate['steps_per_epoch']} steps/epoch,",
            f"global batch {estimate['global_batch']})",
        )
    )
    print(common.summary_line("train tokens (est.):", estimate["train_tokens"]))
    print("VRAM (est.): 0.0 GB (mock adapter trains no weights)")
    if payload.get("out"):
        print(common.summary_line("would write:", payload["out"]))


if __name__ == "__main__":  # pragma: no cover - exercised through the wrapper
    raise SystemExit(main())
