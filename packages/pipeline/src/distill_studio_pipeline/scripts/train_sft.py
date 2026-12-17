"""Default full-parameter supervised fine-tuning reference.

This module is both the body of ``presets/scripts/train_sft.sh`` and the
implementation behind the ``sft`` training adapter: the adapter calls
:func:`run_from_context` with the same request it passes to any adapter, so a
checkpoint produced by the CLI and one produced by the script are identical.

Without the ``train`` extra the script is still useful: ``--dry-run`` validates
the inputs and prints sample/step/token/VRAM estimates and exits 0 without
touching the filesystem.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from typing import Any

from ..errors import PipelineError
from . import common

REQUIRED = ("torch", "transformers", "accelerate")
OPTIONAL = ("peft", "trl")
INSTALL_HINT = (
    "Install the training extra with `pip install 'distill-studio-pipeline[train]'`, "
    "or use training.adapter: mock (demos and CI) or training.adapter: command "
    "(your own script)."
)

HELP = """\
train_sft.sh — default full-parameter supervised fine-tuning reference

Usage:
  train_sft.sh [DATASET [MANIFEST [BASE_MODEL [OUT [PARAMS]]]]] [options]
  train_sft.sh --dry-run --dataset DATASET --base-model MODEL [--params FILE]
  train_sft.sh --print-schema

Positional arguments (named form is equivalent and wins when both are given):
  DATASET     rendered JSONL dataset (one object per line)
  MANIFEST    dataset manifest JSON written by the run
  BASE_MODEL  local checkpoint directory or model id
  OUT         checkpoint directory to write
  PARAMS      resolved params JSON (the train stage writes jobs/<run>/params.json)

Options:
  --dataset PATH          rendered JSONL dataset
  --manifest PATH         dataset manifest JSON (optional)
  --base-model ID|PATH    base model path or id
  --out DIR               checkpoint directory (required for a real run)
  --params FILE|JSON      resolved training recipe (JSON file or inline object)
  --metrics PATH          metrics.json location (default: OUT/metrics.json)
  --config PATH, -c PATH  distill.yaml used for preset and recipe defaults
  --preset ID             preset whose default_recipe seeds the recipe
  --epochs N              override recipe epochs
  --lr FLOAT              override peak learning rate
  --min-lr FLOAT          override minimum learning rate
  --warmup-steps N        override warmup steps
  --global-batch N        override global batch size
  --micro-batch N         override per-device micro batch size
  --max-len N             override maximum sequence length
  --seed N                override random seed
  --lora                  train a LoRA adapter instead of full parameters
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
  1  training or adapter failure
  2  usage or configuration error
  4  required training dependencies are not installed

Output:
  OUT/model.safetensors (or pytorch_model.bin / LoRA adapter), OUT/config.json,
  OUT/metrics.json and, under the command adapter, <run_dir>/metrics.json.
  Metrics: status, steps, epochs, loss[], train_tokens, duration_s, peak_mem_gb
  plus step/total_steps/eta_s/lr/tokens_per_s/loss_curve/final_loss/device.
"""


def missing_dependencies() -> list[str]:
    """Required imports absent from the current interpreter."""
    import importlib.util

    return [name for name in REQUIRED if importlib.util.find_spec(name) is None]


def missing_optional() -> list[str]:
    """Optional imports (peft for LoRA, trl for its trainer integration)."""
    import importlib.util

    return [name for name in OPTIONAL if importlib.util.find_spec(name) is None]


def _unavailable(missing: list[str]) -> PipelineError:
    return PipelineError(
        "adapter_unavailable",
        "The sft adapter needs dependencies that are not installed: "
        + ", ".join(missing)
        + ".",
        hint=INSTALL_HINT,
        exit_code=1,
        field_path="training.adapter",
        data={
            "missing": missing,
            "install": "pip install 'distill-studio-pipeline[train]'",
        },
    )


def estimate(context: Any) -> dict[str, Any]:
    """Dry-run estimate for a loaded :class:`TrainContext`."""
    params = dict(context.params or {})
    return common.estimate_training(
        samples=int(context.sample_count),
        params=params,
        base_model=context.base_model,
        lora=bool(params.get("lora", False)),
    )


# ------------------------------------------------------------------ adapter --


def run_from_context(context: Any) -> Any:
    """Train from a :class:`TrainContext`; the sft adapter's entry point."""
    from ..adapters.train import TrainResult

    params = dict(context.params or {})
    lora = bool(params.get("lora", False))
    missing = missing_dependencies()
    if missing:
        raise _unavailable(missing)
    if lora and "peft" in missing_optional():
        raise _unavailable(["peft"])

    started = time.perf_counter()
    log_lines: list[str] = []
    rows = _load_rows(Path(context.dataset_path))
    # transformers writes its per-step metrics through print/tqdm, and
    # ``print_trainable_parameters`` prints too. The CLI reserves stdout for its
    # JSON envelope, so the whole training body reports on stderr instead.
    with redirect_stdout(sys.stderr):
        metrics = _train(
            rows=rows,
            params=params,
            base_model=context.base_model,
            out_dir=Path(context.out_dir),
            lora=lora,
            log=log_lines.append,
        )
    duration = round(time.perf_counter() - started, 4)
    metrics["duration_s"] = duration
    metrics["tokens_per_s"] = (
        round(int(metrics["train_tokens"]) / duration, 2) if duration > 0 else 0.0
    )
    metrics["adapter"] = "sft"
    metrics["status"] = "ok"
    _append_log(Path(context.log_path), log_lines)
    # The adapter contract reads metrics from ``context.metrics_path`` (the run
    # directory); the checkpoint keeps its own copy for standalone runs.
    common.write_metrics(metrics, context.out_dir, extra=str(context.metrics_path))
    return TrainResult(
        status="ok",
        metrics=metrics,
        ckpt_dir=str(context.out_dir),
        log_path=str(context.log_path),
        duration_s=duration,
    )


def _load_rows(dataset_path: Path) -> list[dict[str, Any]]:
    if not dataset_path.is_file():
        raise PipelineError(
            "data_invalid",
            f"training dataset not found: {dataset_path}",
            hint="run the render stage first or pass --dataset",
            exit_code=2,
        )
    rows = common.read_dataset(str(dataset_path))
    return rows


def _training_device(torch: Any) -> str:
    """The device the trainer actually uses: cuda, then Apple MPS, then cpu."""
    if torch.cuda.is_available():
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps"
    return "cpu"


def _peak_memory_gb(torch: Any, device: str) -> float:
    """Peak device memory in GB; best effort, never raises."""
    try:
        if device == "cuda" and torch.cuda.is_initialized():
            return round(torch.cuda.max_memory_allocated() / 1e9, 3)
        if device == "mps" and hasattr(torch, "mps"):
            current = getattr(torch.mps, "current_allocated_memory", None)
            if callable(current):
                return round(current() / 1e9, 3)
    except Exception:  # pragma: no cover - platform dependent
        return 0.0
    return 0.0


def _train(
    *,
    rows: list[dict[str, Any]],
    params: dict[str, Any],
    base_model: str,
    out_dir: Path,
    lora: bool,
    log: Any,
) -> dict[str, Any]:
    """The reference training loop (imports torch and transformers lazily)."""
    import torch
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        DataCollatorForLanguageModeling,
        Trainer,
        TrainingArguments,
    )

    seed = int(params.get("seed", 0))
    epochs = int(params.get("epochs", 3))
    lr = float(params.get("lr", 2.0e-5))
    max_len = int(params.get("max_len", 1024))
    global_batch = max(1, int(params.get("global_batch", 32)))
    micro_batch = max(1, int(params.get("micro_batch", 8)))
    warmup = int(params.get("warmup_steps", 20))
    accumulation = max(1, global_batch // micro_batch)

    torch.manual_seed(seed)
    tokenizer = AutoTokenizer.from_pretrained(base_model, use_fast=True)
    model = AutoModelForCausalLM.from_pretrained(base_model)
    if tokenizer.pad_token is None:
        if tokenizer.eos_token is None:
            tokenizer.add_special_tokens({"pad_token": "<pad>"})
            model.resize_token_embeddings(len(tokenizer))
        else:
            tokenizer.pad_token = tokenizer.eos_token

    if lora:
        from peft import LoraConfig, get_peft_model

        targets = params.get("lora_target_modules") or "all-linear"
        model = get_peft_model(
            model,
            LoraConfig(
                r=int(params.get("lora_r", 16)),
                lora_alpha=int(params.get("lora_alpha", 32)),
                lora_dropout=float(params.get("lora_dropout", 0.05)),
                task_type="CAUSAL_LM",
                target_modules=targets,
            ),
        )
        model.print_trainable_parameters()
        log(f"[sft] lora=True targets={targets}")

    encoded = [ids for ids in (_encode(tokenizer, row, max_len) for row in rows) if ids]
    if not encoded:
        raise PipelineError(
            "data_invalid",
            "the training dataset has no text to train on",
            hint="check that rendered rows contain messages, text or answer fields",
            exit_code=2,
            field_path="dataset",
        )
    train_tokens = sum(len(ids) for ids in encoded)

    class _TokenDataset(torch.utils.data.Dataset):
        def __len__(self) -> int:
            return len(encoded)

        def __getitem__(self, index: int) -> dict[str, Any]:
            return {"input_ids": encoded[index]}

    args = TrainingArguments(
        output_dir=str(out_dir),
        per_device_train_batch_size=micro_batch,
        gradient_accumulation_steps=accumulation,
        learning_rate=lr,
        num_train_epochs=float(epochs),
        warmup_steps=warmup,
        logging_steps=1,
        save_strategy="no",
        report_to=[],
        seed=seed,
        max_grad_norm=1.0,
        lr_scheduler_type="cosine" if params.get("min_lr") else "linear",
    )
    trainer = Trainer(
        model=model,
        args=args,
        train_dataset=_TokenDataset(),
        data_collator=DataCollatorForLanguageModeling(tokenizer=tokenizer, mlm=False),
    )
    log(
        f"[sft] adapter=sft base={base_model} samples={len(encoded)} epochs={epochs} "
        f"micro_batch={micro_batch} accumulation={accumulation} max_len={max_len}"
    )
    start = time.perf_counter()
    trainer.train()
    elapsed = round(time.perf_counter() - start, 4)

    history = [
        float(row["loss"])
        for row in trainer.state.log_history
        if isinstance(row, dict) and "loss" in row and isinstance(row["loss"], (int, float))
    ]
    loss_curve = [
        {"step": index + 1, "loss": round(value, 4)} for index, value in enumerate(history)
    ]
    steps = int(trainer.state.global_step)
    final_loss = round(history[-1], 4) if history else 0.0
    device = _training_device(torch)
    peak_mem = _peak_memory_gb(torch, device)

    out_dir.mkdir(parents=True, exist_ok=True)
    trainer.save_model(str(out_dir))
    tokenizer.save_pretrained(str(out_dir))

    log(
        f"[sft] steps={steps} train_tokens={train_tokens} final_loss={final_loss} "
        f"duration_s={elapsed}"
    )
    return {
        "status": "ok",
        "steps": steps,
        "epochs": epochs,
        "loss": [round(value, 4) for value in history],
        "train_tokens": train_tokens,
        "duration_s": elapsed,
        "peak_mem_gb": peak_mem,
        "step": steps,
        "total_steps": steps,
        "eta_s": 0,
        "lr": lr,
        "loss_curve": loss_curve,
        "final_loss": final_loss,
        "device": device,
        "lora": lora,
        "base_model": base_model,
    }


def _encode(tokenizer: Any, row: dict[str, Any], max_len: int) -> list[int]:
    messages = row.get("messages")
    if isinstance(messages, list) and messages:
        if hasattr(tokenizer, "apply_chat_template"):
            try:
                text = tokenizer.apply_chat_template(messages, tokenize=False)
            except Exception:
                text = _messages_text(messages)
        else:  # pragma: no cover - very old tokenizers
            text = _messages_text(messages)
    else:
        text = _row_text(row)
    if not text:
        return []
    encoded = tokenizer(text, truncation=True, max_length=max_len, add_special_tokens=True)
    return list(encoded["input_ids"])


def _messages_text(messages: list[Any]) -> str:
    parts = []
    for message in messages:
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str) and content:
                parts.append(content)
    return "\n".join(parts)


def _row_text(row: dict[str, Any]) -> str:
    for key in ("text", "answer", "completion", "output"):
        value = row.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _append_log(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        for line in lines:
            handle.write(line + "\n")


@contextmanager
def _temporary_log() -> Iterator[Path]:
    handle, name = tempfile.mkstemp(prefix="distill-sft-", suffix=".log")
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


# --------------------------------------------------------------------- CLI --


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
    base_model = common.check_base_model(values.get("--base-model"))
    out = values.get("--out")
    manifest = common.read_manifest(values.get("--manifest"))
    config, _ = common.load_config(values.get("--config"))
    preset = values.get("--preset") or (config.training.preset if config else None)
    params = common.resolve_training_params(
        params_path=values.get("--params"),
        config=config,
        preset=preset,
        overrides=common.training_overrides(values),
    )
    lora = "--lora" in flags or bool(params.get("lora"))
    rows = common.read_dataset(dataset)

    if "--dry-run" in flags:
        estimate = common.estimate_training(
            samples=len(rows),
            params=params,
            base_model=base_model,
            lora=lora,
        )
        payload = {
            "dry_run": True,
            "exit_code": common.EXIT_OK,
            "dataset": str(Path(dataset)),
            "manifest": str(Path(values["--manifest"])) if values.get("--manifest") else None,
            "base_model": base_model,
            "out": str(Path(out)) if out else None,
            "lora": lora,
            "would_write": (
                [str(Path(out) / name) for name in ("config.json", "metrics.json")]
                if out
                else []
            ),
            "params": params,
            "estimate": estimate,
            "manifest_keys": sorted(manifest) if manifest else [],
        }
        return common.emit(payload, as_json, _print_estimate)

    missing = missing_dependencies()
    if missing:
        raise common.environment_gap(
            "the sft script needs dependencies that are not installed: " + ", ".join(missing),
            hint=INSTALL_HINT,
        )
    if not out:
        raise common.usage(
            "--out is required for a real training run",
            hint="pass --out DIR (or the fourth positional argument)",
        )

    from ..adapters.train import TrainContext

    out_path = Path(out).resolve()
    log_path = None
    metrics_path = (
        values.get("--metrics")
        or os.environ.get("DISTILL_METRICS_PATH")
        or str(out_path / "metrics.json")
    )
    params_path = values.get("--params")
    if not params_path or params_path.lstrip().startswith("{"):
        params_path = str(common.write_json(out_path / "params.json", params))
    context = TrainContext(
        run_id=os.environ.get("DISTILL_RUN_ID") or "script",
        dataset_path=str(Path(dataset).resolve()),
        manifest_path=str(Path(values["--manifest"]).resolve()) if values.get("--manifest") else "",
        base_model=base_model,
        out_dir=str(out_path),
        metrics_path=metrics_path,
        log_path=log_path or str(out_path / "train.log"),
        params_path=str(params_path),
        params=params,
        sample_count=len(rows),
    )
    if log_path:
        result = run_from_context(context)
        return _emit_result(result, as_json)
    with _temporary_log() as temp_log:
        context = context.model_copy(update={"log_path": str(temp_log)})
        result = run_from_context(context)
    return _emit_result(result, as_json)


def _emit_result(result: Any, as_json: bool) -> int:
    payload = {
        "exit_code": common.EXIT_OK,
        "status": result.status,
        "ckpt_dir": result.ckpt_dir,
        "duration_s": result.duration_s,
        "metrics": result.metrics,
    }
    print(
        common.summary_line(
            "train_sft:",
            f"status={result.status}",
            f"steps={result.metrics.get('steps')}",
            f"final_loss={result.metrics.get('final_loss')}",
            f"ckpt={result.ckpt_dir}",
        ),
        file=sys.stderr,
    )
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
    return common.EXIT_OK


def _print_estimate(payload: dict[str, Any]) -> None:
    estimate = payload["estimate"]
    print("dry run: validated inputs; no files were written")
    print(common.summary_line("dataset:", payload["dataset"], f"({estimate['samples']} samples)"))
    print(common.summary_line("base model:", payload["base_model"]))
    print(common.summary_line("mode:", estimate["mode"]))
    print(
        common.summary_line(
            "steps:",
            estimate["steps"],
            f"({estimate['epochs']} epochs x {estimate['steps_per_epoch']} steps/epoch,",
            f"global batch {estimate['global_batch']})",
        )
    )
    print(common.summary_line("train tokens (est.):", estimate["train_tokens"]))
    print(
        common.summary_line(
            "VRAM (est.):",
            f"{estimate['est_vram_gb']} GB",
            f"({estimate['params_b']}B parameters, {estimate['params_basis']})",
        )
    )
    if payload.get("out"):
        print(common.summary_line("would write:", payload["out"]))


if __name__ == "__main__":  # pragma: no cover - exercised through the wrapper
    raise SystemExit(main())
