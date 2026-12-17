"""Subprocess bridge to the pipeline engine CLI.

The engine is invoked as ``python -m distill_studio_pipeline.cli [-c cfg]
<command> ... --json`` with an argv list (never a shell) and returns exactly one
JSON envelope on stdout. ``DISTILL_STUDIO_ENGINE_CMD`` overrides the command
prefix for tests (a JSON array, or a shell-like string parsed with ``shlex``);
``DISTILL_STUDIO_PYTHON`` selects the interpreter.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .util import tail_text

DEFAULT_MODULE = "distill_studio_pipeline.cli"
ENGINE_FAILED = "engine_failed"


@dataclass
class EngineResult:
    """One engine invocation: envelope fields plus raw streams for diagnostics."""

    ok: bool
    exit_code: int
    command: str
    stage: str | None = None
    error: dict[str, Any] | None = None
    artifacts: list[Any] = field(default_factory=list)
    next_steps: list[Any] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    envelope_seen: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "exit_code": self.exit_code,
            "command": self.command,
            "stage": self.stage,
            "error": self.error,
            "artifacts": self.artifacts,
            "next": self.next_steps,
            "data": self.data,
        }

    def log_tail(self, limit: int = 20) -> str:
        return tail_text(self.stderr or self.stdout, limit)


def engine_prefix(environ: dict[str, str] | None = None) -> list[str]:
    """Resolve the command prefix used to start the engine."""
    env = os.environ if environ is None else environ
    override = env.get("DISTILL_STUDIO_ENGINE_CMD")
    if override:
        text = override.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list) and all(isinstance(part, str) for part in parsed):
                    if parsed:
                        return parsed
            except ValueError:
                pass
        parts = shlex.split(text)
        if parts:
            return parts
    python = env.get("DISTILL_STUDIO_PYTHON") or sys.executable or "python3"
    return [python, "-m", DEFAULT_MODULE]


def engine_available(environ: dict[str, str] | None = None) -> bool:
    """Best-effort check that the configured engine executable exists."""
    prefix = engine_prefix(environ)
    if not prefix:
        return False
    executable = prefix[0]
    if os.path.isabs(executable) or os.sep in executable:
        return Path(executable).is_file()
    return shutil.which(executable) is not None


def _parse_envelope(stdout: str) -> dict[str, Any] | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    decoder = json.JSONDecoder()
    for index in range(len(text) - 1, -1, -1):
        if text[index] != "{":
            continue
        try:
            value, _end = decoder.raw_decode(text[index:])
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _looks_like_missing_engine(stderr: str, returncode: int) -> bool:
    if returncode == 0:
        return False
    lowered = stderr.lower()
    return (
        "no module named" in lowered
        or "modulenotfounderror" in lowered
        or "can't open file" in lowered
        or "cannot find module" in lowered
    )


def invoke(
    args: list[str],
    *,
    config_path: str | os.PathLike[str] | None,
    cwd: str | os.PathLike[str] | None = None,
    timeout: float = 300.0,
    environ: dict[str, str] | None = None,
    extra_env: dict[str, str] | None = None,
) -> EngineResult:
    """Run one engine command and parse its JSON envelope."""
    prefix = engine_prefix(environ)
    argv = list(prefix)
    if config_path is not None:
        argv.extend(["-c", str(config_path)])
    argv.extend(args)
    display = " ".join(shlex.quote(part) for part in argv)
    env = dict(os.environ if environ is None else environ)
    if config_path is not None:
        env.setdefault("DISTILL_STUDIO_CONFIG", str(config_path))
    if extra_env:
        env.update({key: str(value) for key, value in extra_env.items() if value is not None})
    workdir = str(cwd) if cwd is not None else None
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=workdir,
            env=env,
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        stdout = _as_text(exc.stdout)
        stderr = _as_text(exc.stderr)
        return EngineResult(
            ok=False,
            exit_code=-1,
            command=display,
            error={
                "code": ENGINE_FAILED,
                "message": f"The engine timed out after {timeout:g}s.",
                "hint": "Reduce the workload or raise the timeout, then retry.",
            },
            stdout=stdout,
            stderr=stderr,
            timed_out=True,
        )
    except FileNotFoundError as exc:
        return EngineResult(
            ok=False,
            exit_code=-1,
            command=display,
            error={
                "code": ENGINE_FAILED,
                "message": f"Cannot start the engine executable: {exc.filename or prefix[0]}",
                "hint": (
                    "Install the pipeline package with "
                    "`python3 -m pip install -e ./packages/pipeline` or set "
                    "DISTILL_STUDIO_PYTHON to a Python 3.10+ interpreter."
                ),
            },
        )
    except OSError as exc:
        return EngineResult(
            ok=False,
            exit_code=-1,
            command=display,
            error={
                "code": ENGINE_FAILED,
                "message": f"Cannot start the engine: {exc}",
                "hint": "Check DISTILL_STUDIO_PYTHON and the pipeline installation.",
            },
        )

    stdout = completed.stdout or ""
    stderr = completed.stderr or ""
    envelope = _parse_envelope(stdout)
    if envelope is None:
        missing = _looks_like_missing_engine(stderr, completed.returncode)
        message = (
            "The pipeline engine is not available in this Python environment."
            if missing
            else "The pipeline engine did not return a JSON envelope."
        )
        hint = (
            "Install the pipeline package with "
            "`python3 -m pip install -e ./packages/pipeline`, then retry."
            if missing
            else "Run the same command manually with --json and inspect stderr."
        )
        error: dict[str, Any] = {"code": ENGINE_FAILED, "message": message, "hint": hint}
        if stderr.strip():
            error["detail"] = tail_text(stderr, 20)
        return EngineResult(
            ok=False,
            exit_code=completed.returncode,
            command=display,
            error=error,
            stdout=stdout,
            stderr=stderr,
        )

    return EngineResult(
        ok=bool(envelope.get("ok")),
        exit_code=int(envelope.get("exit_code", completed.returncode)),
        command=str(envelope.get("command") or display),
        stage=envelope.get("stage"),
        error=envelope.get("error") if isinstance(envelope.get("error"), dict) else None,
        artifacts=list(envelope.get("artifacts") or []),
        next_steps=list(envelope.get("next") or []),
        data=envelope.get("data") if isinstance(envelope.get("data"), dict) else {},
        stdout=stdout,
        stderr=stderr,
        envelope_seen=True,
    )


def unavailable_result(command: str, message: str, hint: str) -> EngineResult:
    """Build a structured ``engine_failed`` result for a missing prerequisite."""
    return EngineResult(
        ok=False,
        exit_code=4,
        command=command,
        error={"code": ENGINE_FAILED, "message": message, "hint": hint},
    )


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


__all__ = [
    "DEFAULT_MODULE",
    "ENGINE_FAILED",
    "EngineResult",
    "engine_available",
    "engine_prefix",
    "invoke",
    "unavailable_result",
]
