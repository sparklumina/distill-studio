"""The train stage: build the adapter context, copy inputs, run the adapter.

The run directory receives the dataset copy, a manifest and the adapter's
metrics. The adapter itself decides how to train (deterministic mock, the
user's command, or real SFT when its dependencies are present).
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from ..adapters.train import TrainContext
from ..adapters.train import get as get_adapter
from ..config.models import Config
from ..errors import AdapterContractError, PipelineError
from ..util import file_artifacts, read_jsonl, sha256_file, utc_now, write_json_atomic
from .base import StageContext, StageResult

STAGE = "train"


def resolve_params(config: Config, preset: str | None) -> dict[str, Any]:
    """Merge the preset recipe with ``training.params`` overrides."""
    from ..config.presets import find_preset

    recipe: dict[str, Any] = {}
    if preset:
        found = find_preset(preset)
        if found and isinstance(found.get("default_recipe"), dict):
            recipe.update(found["default_recipe"])
    overrides = config.training.params
    if overrides is not None:
        recipe.update(
            {
                key: value
                for key, value in overrides.model_dump(exclude_none=True).items()
                if value is not None
            }
        )
    return recipe


def effective_training(
    config: Config, adapter: str | None, preset: str | None
) -> tuple[str, str | None, str]:
    """Return the adapter, preset and base model this training run uses.

    One helper for the train stage and the runner so the lineage ``runs`` row
    records exactly what ran, including a ``--adapter``/``--preset`` override.
    """
    adapter_name = str(adapter or config.training.adapter)
    preset_name = preset or config.training.preset
    base_model = config.training.base_model or (
        f"{config.paths.models_dir}/{preset_name}" if preset_name else "mock-base"
    )
    return adapter_name, preset_name, base_model


def run(context: StageContext) -> StageResult:
    adapter_name, preset, base_model = effective_training(
        context.config, context.adapter, context.preset
    )
    # Resolve the adapter first so an unknown name is a configuration error even
    # before any data exists.
    adapter = get_adapter(str(adapter_name))
    version_id = context.data_version or context.state.get("data_version")
    mix_dir = context.state.get("mix_dir") or context.work_root / "mix" / str(version_id)
    dataset_path = Path(mix_dir) / "dataset.jsonl"
    spec_path = Path(mix_dir) / "spec.json"
    if not dataset_path.is_file():
        raise PipelineError(
            "stage_not_ready",
            f"Mixed training data is missing: {dataset_path}",
            hint="Run the mix stage first.",
            exit_code=2,
            field_path="stages",
        )

    run_dir = context.run_dir()
    ckpt_dir = run_dir / "ckpt"
    metrics_path = run_dir / "metrics.json"
    train_log = run_dir / "train.log"
    dataset_copy = run_dir / "dataset.jsonl"
    params_path = run_dir / "params.json"
    manifest_path = run_dir / "manifest.json"
    run_dir.mkdir(parents=True, exist_ok=True)
    ckpt_dir.mkdir(parents=True, exist_ok=True)

    params = resolve_params(context.config, preset)
    params["command"] = list(context.config.training.command or [])

    if not dataset_copy.exists() or dataset_copy.read_bytes() != dataset_path.read_bytes():
        shutil.copyfile(dataset_path, dataset_copy)
    sample_count = len(read_jsonl(dataset_copy))
    dataset_sha = sha256_file(dataset_copy)

    manifest = {
        "run_id": context.run_id,
        "data_version": version_id,
        "adapter": adapter_name,
        "preset": preset,
        "base_model": base_model,
        "dataset_sha256": dataset_sha,
        "samples": sample_count,
        "mix_spec": str(spec_path.name) if spec_path.is_file() else None,
        "created_at": utc_now(),
    }
    write_json_atomic(manifest_path, manifest)
    write_json_atomic(params_path, params)

    if train_log.exists():
        train_log.unlink()

    adapter = get_adapter(str(adapter_name))
    train_context = TrainContext(        run_id=context.run_id,
        dataset_path=str(dataset_copy),
        manifest_path=str(manifest_path),
        base_model=str(base_model),
        out_dir=str(ckpt_dir),
        metrics_path=str(metrics_path),
        log_path=str(train_log),
        params_path=str(params_path),
        params=params,
        sample_count=sample_count,
        env=dict(context.config.training.env or {}),
    )

    context.log(STAGE, f"train: adapter={adapter_name} preset={preset} samples={sample_count}")
    try:
        result = adapter(train_context)
    except PipelineError as exc:
        exc.data.setdefault("log_path", str(train_log))
        exc.data.setdefault("adapter", adapter_name)
        if "exit_code" not in exc.data:
            exc.data["exit_code"] = exc.exit_code
        if train_log.is_file() and "stderr_tail" not in exc.data:
            exc.data["stderr_tail"] = train_log.read_text(
                encoding="utf-8", errors="replace"
            )[-4096:]
        context.log(STAGE, f"train: failed [{exc.code}] {exc.message}")
        raise

    metrics = result.metrics
    if not metrics_path.is_file():
        raise AdapterContractError(
            "The adapter reported success but no metrics.json exists.",
            log_path=str(train_log),
        )

    # TrainMetrics live view for the server (best effort, written once by mock).
    live_path = run_dir / "train_live.json"
    write_json_atomic(
        live_path,
        {
            "step": metrics.get("step", metrics.get("steps", 0)),
            "total_steps": metrics.get("total_steps", metrics.get("steps", 0)),
            "eta_s": metrics.get("eta_s", 0),
            "progress": 1.0,
            "lr": metrics.get("lr"),
            "tokens_per_s": metrics.get("tokens_per_s"),
            "loss": metrics.get("loss_curve") or [
                {"step": index + 1, "loss": value}
                for index, value in enumerate(metrics.get("loss") or [])
            ],
            "final_loss": metrics.get("final_loss"),
            "device": metrics.get("device", "mock"),
        },
    )

    context.state["metrics"] = metrics
    context.state["ckpt_dir"] = ckpt_dir
    context.state["train_duration_s"] = result.duration_s
    context.state["train_log"] = train_log

    artifacts = file_artifacts(
        [
            metrics_path,
            train_log,
            dataset_copy,
            manifest_path,
            params_path,
            live_path,
            ckpt_dir / "config.json",
        ],
        base=context.work_root,
        kind="train",
    )
    context.log(STAGE, f"train: done steps={metrics.get('steps')} duration_s={result.duration_s}")
    return StageResult(
        data={
            "adapter": adapter_name,
            "preset": preset,
            "base_model": base_model,
            "samples": sample_count,
            "metrics": metrics,
            "ckpt_dir": "runs/" + context.run_id + "/ckpt",
            "duration_s": result.duration_s,
        },
        artifacts=artifacts,
    )
