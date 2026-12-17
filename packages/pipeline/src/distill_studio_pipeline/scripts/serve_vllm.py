"""Start one vLLM engine for an inference line.

The argv convention mirrors ``distill_studio_server.inference.supervisor``:
``vllm serve <ckpt> --port <p> --host <h> --served-model-name <name>`` plus the
line's ``vllm_args``. This script adds the four template parameters
(``gpu-memory-utilization``, ``max-model-len``, ``max-num-seqs``,
``chat-template``) and lets a human override any of them from the command line
or an environment variable.

``--print-cmd`` prints the exact argv (shell-quoted) and exits 0; the Unix
supervisor prints the same argv in its log, so the two stay comparable.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import common

HELP = """\
serve_vllm.sh — start (or print) the vLLM engine command for one line

Usage:
  serve_vllm.sh --print-cmd --line NAME [options]
  serve_vllm.sh --line NAME [options]

Options:
  --config PATH, -c PATH        distill.yaml (default: ./distill.yaml)
  --line NAME                   inference line to serve (default: default)
  --ckpt PATH, --model PATH     checkpoint directory override
  --host HOST                   bind host (default: 127.0.0.1)
  --port N                      vLLM port (default: line.vllm_port, else 8000)
  --gpu N                       GPU index; exported as CUDA_VISIBLE_DEVICES
  --vllm-bin PATH               vllm executable (default: vllm)
  --gpu-memory-utilization F    engine memory fraction (default: 0.90)
  --max-model-len N             context length (default: 4096)
  --max-num-seqs N              concurrent sequences (default: 16)
  --chat-template PATH          optional chat template file
  --print-cmd                   print the command and exit 0; start nothing
  --dry-run                     alias for --print-cmd
  --json                        print a JSON object (with --print-cmd)
  -h, --help                    print this help and exit

Precedence:
  command-line flag > environment variable > line.vllm_args > template default
  Environment variables: DISTILL_VLLM_GPU_MEMORY_UTILIZATION,
  DISTILL_VLLM_MAX_MODEL_LEN, DISTILL_VLLM_MAX_NUM_SEQS,
  DISTILL_VLLM_CHAT_TEMPLATE, DISTILL_VLLM_PORT, DISTILL_VLLM_HOST,
  DISTILL_VLLM_BIN.

Checkpoint resolution:
  --ckpt/--model, then <work_root>/inference/<line>/pointer.json written by the
  supervisor, then the line's ckpt_root.

Exit codes:
  0  command printed (--print-cmd) or the engine replaced this process
  1  the engine exited with a failure
  2  usage or configuration error
  4  the vllm executable is not installed
"""

RESERVED_ARGS = {
    "port",
    "host",
    "served_model_name",
    "gpu_memory_utilization",
    "max_model_len",
    "max_num_seqs",
    "chat_template",
}

VALUE_OPTIONS = {
    "--config",
    "--line",
    "--ckpt",
    "--model",
    "--host",
    "--port",
    "--gpu",
    "--vllm-bin",
    "--gpu-memory-utilization",
    "--max-model-len",
    "--max-num-seqs",
    "--chat-template",
}
FLAG_OPTIONS = {"--print-cmd", "--dry-run", "--json"}


def main(argv: Sequence[str] | None = None) -> int:
    return common.execute(
        sys.argv[1:] if argv is None else argv, run=_run, help_text=HELP
    )


def _run(args: list[str]) -> int:
    values, flags, _ = common.parse_options(
        args, value_options=VALUE_OPTIONS, flag_options=FLAG_OPTIONS
    )
    as_json = "--json" in flags
    print_only = bool({"--print-cmd", "--dry-run"} & flags)

    document, config_path = _load_document(values.get("--config"))
    config_dir = config_path.parent if config_path else None
    inference = document.get("inference") if isinstance(document, dict) else None
    if not isinstance(inference, dict):
        inference = {}
    lines = inference.get("lines") or []
    line_name = values.get("--line") or "default"
    line = _select_line(lines, line_name, explicit=bool(values.get("--line")))
    line_args = line.get("vllm_args") if isinstance(line.get("vllm_args"), dict) else {}

    ckpt = _resolve_ckpt(values, line, document, config_dir, line_name)
    host = values.get("--host") or os.environ.get("DISTILL_VLLM_HOST") or "127.0.0.1"
    port = (
        values.get("--port")
        or os.environ.get("DISTILL_VLLM_PORT")
        or line.get("vllm_port")
        or 8000
    )
    model_name = str(line.get("model_name") or line.get("name") or line_name)
    vllm_bin = (
        values.get("--vllm-bin") or os.environ.get("DISTILL_VLLM_BIN") or "vllm"
    )

    gpu_memory = _pick(
        values.get("--gpu-memory-utilization"),
        os.environ.get("DISTILL_VLLM_GPU_MEMORY_UTILIZATION"),
        line_args,
        ("gpu_memory_utilization", "gpu-memory-utilization"),
        "0.90",
    )
    max_model_len = _pick(
        values.get("--max-model-len"),
        os.environ.get("DISTILL_VLLM_MAX_MODEL_LEN"),
        line_args,
        ("max_model_len", "max-model-len"),
        "4096",
    )
    max_num_seqs = _pick(
        values.get("--max-num-seqs"),
        os.environ.get("DISTILL_VLLM_MAX_NUM_SEQS"),
        line_args,
        ("max_num_seqs", "max-num-seqs"),
        "16",
    )
    chat_template = _pick(
        values.get("--chat-template"),
        os.environ.get("DISTILL_VLLM_CHAT_TEMPLATE"),
        line_args,
        ("chat_template", "chat-template"),
        None,
    )

    command = [
        vllm_bin,
        "serve",
        str(ckpt),
        "--port",
        str(port),
        "--host",
        str(host),
        "--served-model-name",
        model_name,
        "--gpu-memory-utilization",
        str(gpu_memory),
        "--max-model-len",
        str(max_model_len),
        "--max-num-seqs",
        str(max_num_seqs),
    ]
    if chat_template:
        command.extend(["--chat-template", str(chat_template)])
    command.extend(_extra_args(line_args))

    environment = dict(os.environ)
    gpu = values.get("--gpu") if values.get("--gpu") is not None else line.get("gpu")
    if gpu not in (None, ""):
        environment["CUDA_VISIBLE_DEVICES"] = str(gpu)

    payload = {
        "line": str(line.get("name") or line_name),
        "ckpt": str(ckpt),
        "command": command,
        "shell": shlex.join(command),
        "port": int(port),
        "host": host,
        "gpu": gpu,
        "env": {
            key: value
            for key, value in environment.items()
            if key == "CUDA_VISIBLE_DEVICES"
        },
    }
    if print_only:
        if as_json:
            print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        else:
            print(payload["shell"])
        return common.EXIT_OK

    if shutil.which(vllm_bin) is None:
        raise common.environment_gap(
            f"vllm executable not found: {vllm_bin}",
            hint="install vLLM, pass --vllm-bin, or use --print-cmd to inspect the command",
        )
    print(
        common.summary_line(
            f"serve_vllm: exec line={payload['line']} port={payload['port']} ckpt={ckpt}"
        ),
        file=sys.stderr,
    )
    try:
        os.execvpe(vllm_bin, command, environment)
    except OSError as exc:  # pragma: no cover - exec failures are host-specific
        raise common.ScriptError(
            f"failed to start vllm: {exc}", exit_code=common.EXIT_FAILURE
        ) from None
    return common.EXIT_OK


def _load_document(option: str | None) -> tuple[dict[str, Any], Path | None]:
    from ..config import StrictYamlError, load_yaml_file

    path = Path(option) if option else Path.cwd() / "distill.yaml"
    if not path.is_file():
        if option:
            raise common.usage(f"configuration not found: {path}")
        return {}, None
    try:
        document = load_yaml_file(path)
    except (OSError, StrictYamlError) as exc:
        raise common.usage(f"invalid configuration {path}: {exc}") from None
    if not isinstance(document, dict):
        raise common.usage(f"configuration must be a mapping: {path}")
    return document, path


def _select_line(lines: Any, name: str, *, explicit: bool) -> dict[str, Any]:
    entries = [line for line in lines or [] if isinstance(line, dict)]
    for entry in entries:
        if entry.get("name") == name:
            return entry
    if explicit:
        available = ", ".join(str(entry.get("name")) for entry in entries) or "none"
        raise common.usage(
            f"inference line not found: {name}",
            hint=f"available lines: {available}",
        )
    if entries:
        return entries[0]
    return {}


def _pick(
    cli_value: str | None,
    env_value: str | None,
    line_args: dict[str, Any],
    keys: tuple[str, ...],
    default: str | None,
) -> str | None:
    if cli_value:
        return cli_value
    if env_value:
        return env_value
    for key in keys:
        value = line_args.get(key)
        if value is not None:
            return str(value)
    return default


def _resolve_ckpt(
    values: dict[str, str],
    line: dict[str, Any],
    document: dict[str, Any],
    config_dir: Path | None,
    line_name: str,
) -> Path:
    explicit = values.get("--ckpt") or values.get("--model")
    if explicit:
        return Path(explicit)
    pointer = _pointer_ckpt(document, config_dir, str(line.get("name") or line_name))
    if pointer is not None:
        return pointer
    root = line.get("ckpt_root")
    if root:
        return _resolve_against(config_dir, str(root))
    raise common.usage(
        f"no checkpoint configured for line {line_name}",
        hint=(
            "pass --ckpt PATH, run the supervisor once to write pointer.json, "
            "or set inference.lines.<name>.ckpt_root"
        ),
    )


def _pointer_ckpt(
    document: dict[str, Any], config_dir: Path | None, line_name: str
) -> Path | None:
    paths = document.get("paths") if isinstance(document.get("paths"), dict) else {}
    work_root = paths.get("work_root")
    if not work_root:
        return None
    base = _resolve_against(config_dir, str(work_root))
    pointer = base / "inference" / line_name / "pointer.json"
    if not pointer.is_file():
        return None
    try:
        payload = json.loads(pointer.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if isinstance(payload, dict):
        ckpt_path = payload.get("ckpt_path")
        if isinstance(ckpt_path, str) and ckpt_path:
            return Path(ckpt_path)
    return None


def _resolve_against(base: Path | None, value: str) -> Path:
    path = Path(value)
    if path.is_absolute() or base is None:
        return path
    return base / path


def _extra_args(line_args: dict[str, Any]) -> list[str]:
    """Remaining ``vllm_args``, emitted the way the supervisor emits them."""
    command: list[str] = []
    for key in sorted(line_args):
        if key in RESERVED_ARGS:
            continue
        value = line_args[key]
        flag = "--" + key.replace("_", "-")
        if isinstance(value, bool):
            if value:
                command.append(flag)
        elif value is None:
            continue
        elif isinstance(value, (list, tuple)):
            for item in value:
                command.extend([flag, str(item)])
        else:
            command.extend([flag, str(value)])
    return command


if __name__ == "__main__":  # pragma: no cover - exercised through the wrapper
    raise SystemExit(main())
