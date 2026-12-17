"""Deterministic mock training adapter.

It writes a placeholder checkpoint and a deterministic loss curve so demos and
CI can exercise the full pipeline without a GPU or any model weights. The same
inputs always produce the same metrics.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

from ...util import utc_now, write_json_atomic
from . import TrainContext, TrainResult

DEFAULT_EPOCHS = 3
DEFAULT_BATCH = 8
DEFAULT_MAX_LEN = 128


def _loss_curve(total_steps: int, seed: int) -> list[dict[str, float]]:
    """A deterministic, monotonically decreasing loss curve."""
    base = 2.4 + (seed % 7) * 0.01
    points: list[dict[str, float]] = []
    for step in range(1, total_steps + 1):
        progress = step / max(total_steps, 1)
        decay = base * math.exp(-2.2 * progress)
        ripple = 0.02 * math.sin(step / 3.0 + seed)
        points.append({"step": step, "loss": round(max(decay + ripple, 0.05), 4)})
    return points


def _monotonic(points: list[dict[str, float]]) -> list[dict[str, float]]:
    """Force each loss point to be no larger than the previous one."""
    fixed: list[dict[str, float]] = []
    previous = math.inf
    for point in points:
        value = min(point["loss"], previous - 0.001) if previous != math.inf else point["loss"]
        value = max(round(value, 4), 0.01)
        fixed.append({"step": point["step"], "loss": value})
        previous = value
    return fixed


def run(context: TrainContext) -> TrainResult:
    started = time.perf_counter()
    ckpt_dir = Path(context.out_dir)
    ckpt_dir.mkdir(parents=True, exist_ok=True)

    params = context.params if isinstance(context.params, dict) else {}
    epochs = int(params.get("epochs") or DEFAULT_EPOCHS)
    batch = int(params.get("global_batch") or DEFAULT_BATCH)
    max_len = int(params.get("max_len") or DEFAULT_MAX_LEN)
    seed = int(params.get("seed") or 0)
    samples = max(context.sample_count, 1)
    steps_per_epoch = max(1, math.ceil(samples / max(batch, 1)))
    total_steps = steps_per_epoch * max(epochs, 1)

    loss = _monotonic(_loss_curve(total_steps, seed))
    train_tokens = samples * max_len
    duration = round(time.perf_counter() - started, 3)

    write_json_atomic(
        ckpt_dir / "config.json",
        {
            "adapter": "mock",
            "run_id": context.run_id,
            "base_model": context.base_model,
            "checkpoint": "mock",
            "created_at": utc_now(),
            "sample_count": samples,
            "params": params,
        },
    )
    write_json_atomic(
        ckpt_dir / "mock_weights.json",
        {
            "adapter": "mock",
            "note": "Placeholder weights; this checkpoint is not a trained model.",
            "shape": {"vocab": 32, "hidden": 16},
            "seed": seed,
        },
    )

    metrics = {
        "status": "ok",
        "steps": total_steps,
        "epochs": epochs,
        "loss": [point["loss"] for point in loss],
        "train_tokens": train_tokens,
        "duration_s": duration,
        "peak_mem_gb": 0.0,
        # TrainMetrics-compatible fields (API-FIELDS 3.4)
        "step": total_steps,
        "total_steps": total_steps,
        "eta_s": 0,
        "lr": float(params.get("lr") or 2e-5),
        "tokens_per_s": round(train_tokens / duration, 1) if duration else float(train_tokens),
        "loss_curve": loss,
        "final_loss": loss[-1]["loss"] if loss else 0.0,
        "device": "mock",
        "adapter": "mock",
    }
    write_json_atomic(Path(context.metrics_path), metrics)

    log_path = Path(context.log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(
            f"[mock] adapter=mock samples={samples} epochs={epochs} "
            f"steps={total_steps} final_loss={metrics['final_loss']}\n"
        )

    return TrainResult(
        status="ok",
        metrics=metrics,
        ckpt_dir=str(ckpt_dir),
        log_path=str(log_path),
        duration_s=duration,
    )
