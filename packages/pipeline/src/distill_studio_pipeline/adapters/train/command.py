"""Shell-free command training adapter.

``training.command`` is an argv list (or one string split with ``shlex``).
``{dataset}``, ``{manifest}``, ``{base_model}``, ``{out}`` and ``{params}`` are
replaced literally; the result is executed with ``subprocess`` and an argv list,
never through a shell, so config values cannot inject commands.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
from pathlib import Path

from ...errors import AdapterContractError, AdapterFailed
from ...util import utc_now, write_json_atomic
from . import TrainContext, TrainResult

STDERR_TAIL_BYTES = 4096
COMMAND_KEYS = ("dataset", "manifest", "base_model", "out", "params")


def build_argv(command: list[str], values: dict[str, str]) -> list[str]:
    """Expand placeholders in every token without invoking a shell."""
    argv: list[str] = []
    for token in command:
        expanded = token
        for key in COMMAND_KEYS:
            expanded = expanded.replace("{" + key + "}", values[key])
        argv.append(expanded)
    if not argv:
        raise AdapterFailed(
            "training.command is empty.",
            exit_code=2,
            stderr_tail="",
            log_path="",
            hint="Provide the command argv, for example ['python', 'train.py'].",
        )
    return argv


def normalise_command(command: list[str] | str) -> list[str]:
    """Accept an argv list or a single command string (split, never shelled)."""
    if isinstance(command, str):
        return shlex.split(command, posix=True)
    return [str(part) for part in command]


def _read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _tail(path: Path, limit: int = STDERR_TAIL_BYTES) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    return data[-limit:].decode("utf-8", errors="replace")


def run(context: TrainContext) -> TrainResult:
    started = time.perf_counter()
    raw = context.params.get("command") if isinstance(context.params, dict) else None
    if not raw:
        raise AdapterContractError(
            "training.adapter is command but no training.command was provided.",
            log_path=context.log_path,
            hint="Set training.command to an argv list.",
        )
    values = {
        "dataset": context.dataset_path,
        "manifest": context.manifest_path,
        "base_model": context.base_model,
        "out": context.out_dir,
        "params": context.params_path,
    }
    argv = build_argv(normalise_command(raw), values)
    argv.extend(
        [
            "--dataset",
            context.dataset_path,
            "--manifest",
            context.manifest_path,
            "--base-model",
            context.base_model,
            "--out",
            context.out_dir,
            "--params",
            context.params_path,
        ]
    )

    Path(context.out_dir).mkdir(parents=True, exist_ok=True)
    log_path = Path(context.log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    environment = dict(os.environ)
    environment.update({str(key): str(value) for key, value in context.env.items()})
    environment.setdefault("DISTILL_RUN_ID", context.run_id)

    with log_path.open("wb") as log:
        log.write(f"[command] {shlex.join(argv)}\n".encode())
        log.flush()
        try:
            completed = subprocess.run(  # noqa: S603 - argv list, no shell
                argv,
                stdout=log,
                stderr=subprocess.STDOUT,
                cwd=str(Path(context.out_dir).parent),
                env=environment,
                check=False,
            )
        except OSError as exc:
            message = f"Could not start the training command: {exc}"
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(f"[command] {message}\n")
            raise AdapterFailed(
                message,
                exit_code=0,
                stderr_tail=_tail(log_path),
                log_path=str(log_path),
                hint="Check that the executable exists and is runnable.",
            ) from exc

    if completed.returncode != 0:
        tail = _tail(log_path)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"[command] exited with code {completed.returncode}\n")
        raise AdapterFailed(
            f"The training command exited with code {completed.returncode}.",
            exit_code=completed.returncode,
            stderr_tail=tail,
            log_path=str(log_path),
        )

    metrics_path = Path(context.metrics_path)
    metrics = _read_json(metrics_path)
    if metrics is None:
        raise AdapterContractError(
            "The training command exited 0 but did not write a valid metrics.json.",
            log_path=str(log_path),
        )
    missing = [key for key in ("status",) if key not in metrics]
    if missing:
        raise AdapterContractError(
            "metrics.json is missing required keys: " + ", ".join(missing) + ".",
            log_path=str(log_path),
        )
    metrics.setdefault("adapter", "command")
    metrics.setdefault("duration_s", round(time.perf_counter() - started, 3))
    metrics.setdefault("created_at", utc_now())
    write_json_atomic(metrics_path, metrics)

    ckpt_dir = Path(context.out_dir)
    if not any(ckpt_dir.iterdir()):
        raise AdapterContractError(
            "The training command exited 0 but left the output directory empty.",
            log_path=str(log_path),
            hint="Write the checkpoint files into --out before exiting.",
        )

    return TrainResult(
        status=str(metrics.get("status", "ok")),
        metrics=metrics,
        ckpt_dir=str(ckpt_dir),
        log_path=str(log_path),
        duration_s=float(metrics.get("duration_s", 0.0) or 0.0),
    )
