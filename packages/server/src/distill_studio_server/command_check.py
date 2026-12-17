"""``POST /api/wizard/command-check``: dry-run a user-supplied training command.

The command comes from the request, so this is the most security-sensitive
endpoint. It only ever runs a concrete executable (never a shell) inside a
fresh temporary directory, with substituted placeholders and a hard timeout.
"""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .errors import ApiError
from .settings import ProjectContext
from .util import tail_text

CHECK_TIMEOUT = 15.0
PLACEHOLDERS = ("{dataset}", "{manifest}", "{base_model}", "{out}", "{params}")
MINIMAL_DATASET = (
    '{"messages": [{"role": "user", "content": "example input"}, '
    '{"role": "assistant", "content": "example output"}]}\n'
)
MINIMAL_MANIFEST = {
    "version": 1,
    "name": "command-check",
    "counts": {"train": 1, "heldout": 0},
    "format": "jsonl",
}


def _validate_command(command: Any) -> list[str]:
    if not isinstance(command, list) or not command or not all(
        isinstance(part, str) for part in command
    ):
        raise ApiError(
            400,
            "invalid_value",
            "`command` must be a non-empty array of strings.",
            field_path="command",
            hint=(
                "Send the argv list, for example "
                '["python3", "train.py", "--dataset", "{dataset}"].'
            ),
        )
    if len(command) > 64:
        raise ApiError(
            400, "invalid_value", "`command` has too many arguments.", field_path="command"
        )
    for part in command:
        if "\x00" in part or "\n" in part or "\r" in part:
            raise ApiError(
                400,
                "invalid_value",
                "Command arguments must be single-line strings.",
                field_path="command",
            )
    return command


def _substitute(part: str, values: dict[str, str]) -> str:
    result = part
    for placeholder, value in values.items():
        result = result.replace(placeholder, value)
    return result


def command_check(ctx: ProjectContext, body: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ApiError(400, "invalid_value", "The request body must be an object.")
    command = _validate_command(body.get("command"))
    params = body.get("params")
    if params is not None and not isinstance(params, dict):
        raise ApiError(400, "invalid_value", "`params` must be an object.", field_path="params")

    missing = [
        part for part in command[0:1] if not part.strip()
    ]
    executable = command[0].strip()
    resolved = shutil.which(executable) if executable else None
    if resolved is None and not Path(executable).is_file():
        missing = [executable]
    if missing:
        return {
            "argv": list(command),
            "exit_code": 127,
            "checks": {"metrics_schema": "fail", "ckpt_dir": "fail"},
            "missing": missing,
            "log_tail": f"Executable not found: {executable}",
        }

    sandbox = Path(tempfile.mkdtemp(prefix="distill-command-check-"))
    try:
        dataset = sandbox / "dataset.jsonl"
        manifest = sandbox / "manifest.json"
        out_dir = sandbox / "ckpt"
        params_path = sandbox / "params.json"
        dataset.write_text(MINIMAL_DATASET, encoding="utf-8")
        manifest.write_text(json.dumps(MINIMAL_MANIFEST, indent=2) + "\n", encoding="utf-8")
        params_path.write_text(json.dumps(params or {}, indent=2) + "\n", encoding="utf-8")
        out_dir.mkdir(parents=True, exist_ok=True)
        values = {
            "{dataset}": str(dataset),
            "{manifest}": str(manifest),
            "{base_model}": str(ctx.models_dir),
            "{out}": str(out_dir),
            "{params}": str(params_path),
        }
        argv = [resolved or command[0]] + [
            _substitute(part, values) for part in command[1:]
        ]
        try:
            completed = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=CHECK_TIMEOUT,
                cwd=str(sandbox),
                env=dict(ctx.environ),
                shell=False,
                check=False,
                stdin=subprocess.DEVNULL,
            )
            exit_code = completed.returncode
            output = (completed.stdout or "") + (completed.stderr or "")
        except subprocess.TimeoutExpired as exc:
            exit_code = -1
            output = _text(exc.stdout) + _text(exc.stderr)
            output += f"\nTimed out after {CHECK_TIMEOUT:g}s."
        except OSError as exc:
            exit_code = 126
            output = f"Cannot start the command: {exc}"

        metrics_ok = _metrics_schema_ok(out_dir / "metrics.json")
        ckpt_ok = any(out_dir.iterdir()) if out_dir.is_dir() else False
        if not ckpt_ok:
            alt = sandbox / "ckpt"
            ckpt_ok = alt.is_dir() and any(alt.iterdir())
        return {
            "argv": argv,
            "exit_code": exit_code,
            "checks": {
                "metrics_schema": "ok" if metrics_ok else "fail",
                "ckpt_dir": "ok" if ckpt_ok else "fail",
            },
            "missing": [],
            "log_tail": tail_text(output, 20),
        }
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def _metrics_schema_ok(path: Path) -> bool:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(payload, dict):
        return False
    required = ("status", "steps", "loss")
    return all(key in payload for key in required)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def split_command_text(text: str) -> list[str]:
    """Parse a pasted command line into argv without invoking a shell."""
    return shlex.split(text)


__all__ = ["CHECK_TIMEOUT", "PLACEHOLDERS", "command_check", "split_command_text"]
