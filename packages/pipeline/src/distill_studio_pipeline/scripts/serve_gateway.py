"""Start the inference gateway (and its vLLM supervisor) for a project.

The gateway is the server package's entry point; this script exists so a fresh
checkout has one documented command that reads ``distill.yaml``, makes sure the
keys file exists, chooses the ports and starts the process. Keys are read from
the key file by the gateway itself; this script never prints key material.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import common

HELP = """\
serve_gateway.sh — start the OpenAI-compatible gateway and the vLLM supervisor

Usage:
  serve_gateway.sh --dry-run
  serve_gateway.sh [--foreground] [options]

Options:
  --config PATH, -c PATH   distill.yaml (default: ./distill.yaml)
  --port N                 gateway port (default: inference.port, 8440)
  --control-port N         supervisor control port (default: inference.control_port, 8443)
  --host HOST              bind host (default: 127.0.0.1)
  --no-supervisor          do not manage vLLM processes
  --foreground             run in this terminal instead of the background
  --dry-run                print the commands, ports and key-file state; start nothing
  --json                   print a JSON object
  -h, --help               print this help and exit

Environment:
  DISTILL_STUDIO_PYTHON    interpreter the shell wrapper should use
  DISTILL_GATEWAY_HOST     bind host used when --host is omitted

Behaviour:
  A missing key file is created once (mode 0600) through the server's
  ``--init-keys`` path. This script discards the server's one-time key print
  and never echoes key values; read the key file yourself. Existing key files
  are never overwritten. In the background mode the gateway pid and log live
  under <work_root>/inference and <work_root>/logs.

Exit codes:
  0  started (or the dry-run plan printed)
  1  the gateway failed to start or exited immediately
  2  usage or configuration error
  4  the server package is not installed
"""

VALUE_OPTIONS = {
    "--config",
    "--port",
    "--control-port",
    "--host",
    "--log-level",
}
FLAG_OPTIONS = {"--foreground", "--dry-run", "--json", "--no-supervisor"}

SERVER_MODULE = "distill_studio_server.inference"


def main(argv: Sequence[str] | None = None) -> int:
    return common.execute(
        sys.argv[1:] if argv is None else argv, run=_run, help_text=HELP
    )


def _run(args: list[str]) -> int:
    values, flags, _ = common.parse_options(
        args, value_options=VALUE_OPTIONS, flag_options=FLAG_OPTIONS
    )
    as_json = "--json" in flags
    dry_run = "--dry-run" in flags

    config_path = Path(values["--config"]).resolve() if values.get("--config") else (
        Path.cwd() / "distill.yaml"
    )
    document = _load_document(config_path)
    config_dir = config_path.parent
    inference = document.get("inference") if isinstance(document, dict) else {}
    if not isinstance(inference, dict):
        inference = {}
    paths = document.get("paths") if isinstance(document.get("paths"), dict) else {}

    port = _integer(values.get("--port") or inference.get("port") or 8440, "--port")
    control_port = _integer(
        values.get("--control-port") or inference.get("control_port") or 8443,
        "--control-port",
    )
    host = values.get("--host") or os.environ.get("DISTILL_GATEWAY_HOST") or "127.0.0.1"
    keys_path = _resolve(config_dir, str(inference.get("keys_path") or "./config/keys.json"))
    work_root = _resolve(config_dir, str(paths.get("work_root") or "."))
    lines = _line_summary(inference.get("lines"))

    init_command = [
        sys.executable,
        "-m",
        SERVER_MODULE,
        "-c",
        str(config_path),
        "--init-keys",
    ]
    gateway_command = [
        sys.executable,
        "-m",
        SERVER_MODULE,
        "-c",
        str(config_path),
        "--port",
        str(port),
        "--control-port",
        str(control_port),
        "--host",
        host,
    ]
    if "--no-supervisor" in flags:
        gateway_command.append("--no-supervisor")
    log_level = values.get("--log-level")
    if log_level:
        gateway_command.extend(["--log-level", log_level])

    server_installed = _server_installed()
    payload: dict[str, Any] = {
        "dry_run": dry_run,
        "exit_code": common.EXIT_OK,
        "config": str(config_path),
        "host": host,
        "port": port,
        "control_port": control_port,
        "keys_path": str(keys_path),
        "keys_present": keys_path.is_file(),
        "work_root": str(work_root),
        "server_installed": server_installed,
        "lines": lines,
        "init_command": init_command,
        "gateway_command": gateway_command,
        "supervisor": "--no-supervisor" not in flags,
        "foreground": "--foreground" in flags,
        "log_path": None,
        "pid": None,
    }

    if dry_run:
        payload["notes"] = _notes(keys_path, lines, server_installed)
        return _emit_plan(payload, as_json)

    if not server_installed:
        raise common.environment_gap(
            "the server package is not importable from this interpreter",
            hint=(
                common.INSTALL_SERVER_HINT
                + "; or set DISTILL_STUDIO_PYTHON to an interpreter that has it"
            ),
        )

    if not keys_path.is_file():
        result = subprocess.run(init_command, stdout=subprocess.DEVNULL, check=False)
        if result.returncode != 0:
            raise common.ScriptError(
                "could not create the inference key file",
                hint=f"run `python -m {SERVER_MODULE} -c {config_path} --init-keys` manually",
                exit_code=common.EXIT_FAILURE,
            )
        print(
            f"serve_gateway: wrote {keys_path} (mode 0600); values are not printed",
            file=sys.stderr,
        )
        payload["keys_present"] = True

    if "--foreground" in flags:
        print(
            common.summary_line(
                f"serve_gateway: foreground gateway on {host}:{port}",
                f"(control {control_port}, supervisor={'on' if payload['supervisor'] else 'off'})",
            ),
            file=sys.stderr,
        )
        try:
            os.execvpe(sys.executable, gateway_command, dict(os.environ))
        except OSError as exc:  # pragma: no cover - host-specific
            raise common.ScriptError(
                f"failed to start the gateway: {exc}", exit_code=common.EXIT_FAILURE
            ) from None

    log_dir = work_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "gateway.log"
    inference_dir = work_root / "inference"
    inference_dir.mkdir(parents=True, exist_ok=True)
    pid_path = inference_dir / "gateway.pid"
    with log_path.open("ab") as log_handle:
        process = subprocess.Popen(
            gateway_command,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env=dict(os.environ),
        )
    time.sleep(0.2)
    if process.poll() is not None and process.returncode != 0:
        tail = _tail(log_path)
        raise common.ScriptError(
            f"the gateway exited immediately with code {process.returncode}",
            hint=f"see {log_path}" + (f": {tail}" if tail else ""),
            exit_code=common.EXIT_FAILURE,
        )
    pid_path.write_text(f"{process.pid}\n", encoding="utf-8")
    payload["pid"] = process.pid
    payload["log_path"] = str(log_path)
    payload["notes"] = _notes(keys_path, lines, server_installed)
    return _emit_plan(payload, as_json)


def _load_document(path: Path) -> dict[str, Any]:
    from ..config import StrictYamlError, load_yaml_file

    if not path.is_file():
        raise common.usage(
            f"configuration not found: {path}",
            hint="run `distill-studio init` or pass -c/--config",
        )
    try:
        document = load_yaml_file(path)
    except (OSError, StrictYamlError) as exc:
        raise common.usage(f"invalid configuration {path}: {exc}") from None
    if not isinstance(document, dict):
        raise common.usage(f"configuration must be a mapping: {path}")
    return document


def _server_installed() -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec("distill_studio_server") is not None
    except (ImportError, ValueError):  # pragma: no cover - broken installs
        return False


def _line_summary(lines: Any) -> list[dict[str, Any]]:
    summary: list[dict[str, Any]] = []
    for line in lines or []:
        if not isinstance(line, dict):
            continue
        summary.append(
            {
                "name": str(line.get("name") or ""),
                "mode": str(line.get("mode") or ""),
                "model_name": str(line.get("model_name") or ""),
                "vllm_port": line.get("vllm_port"),
            }
        )
    return summary


def _notes(keys_path: Path, lines: list[dict[str, Any]], server_installed: bool) -> list[str]:
    notes = []
    if not keys_path.is_file():
        notes.append("the key file will be created once; its values are never printed here")
    if not lines:
        notes.append("no inference lines are configured; add inference.lines to distill.yaml")
    if not server_installed:
        notes.append(
            f"the server package is not importable; install it with {common.INSTALL_SERVER_HINT}"
        )
    return notes


def _emit_plan(payload: dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        return common.EXIT_OK
    print(
        common.summary_line(
            "serve_gateway:",
            f"host={payload['host']}",
            f"port={payload['port']}",
            f"control_port={payload['control_port']}",
        )
    )
    key_state = "(present)" if payload["keys_present"] else "(missing)"
    print(common.summary_line("keys:", payload["keys_path"], key_state))
    for line in payload["lines"]:
        print(
            common.summary_line(
                "line:", line["name"], f"mode={line['mode']}", f"model={line['model_name']}"
            )
        )
    print(common.summary_line("gateway command:", " ".join(payload["gateway_command"])))
    if payload["dry_run"]:
        print(common.summary_line("keys command:", " ".join(payload["init_command"])))
        print("dry run: nothing was started")
    else:
        print(common.summary_line("pid:", payload["pid"], f"log={payload['log_path']}"))
    for note in payload.get("notes", []):
        print(f"note: {note}")
    return common.EXIT_OK


def _integer(value: Any, label: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise common.usage(f"{label} must be an integer: {value!r}") from None


def _resolve(base: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return base / path


def _tail(path: Path) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    return " | ".join(lines[-3:])


if __name__ == "__main__":  # pragma: no cover - exercised through the wrapper
    raise SystemExit(main())
