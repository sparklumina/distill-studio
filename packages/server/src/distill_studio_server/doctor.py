"""Environment doctor: wrap the Node CLI ``doctor`` command.

The Node CLI is the single implementation of the environment checks. This
module runs it as a subprocess and reshapes ``items[]`` into the documented
``{summary, items}`` payload.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .engine_bridge import engine_prefix
from .errors import ApiError
from .settings import ProjectContext, find_repo_root
from .util import tail_text

DOCTOR_TIMEOUT = 120.0


def locate_cli(ctx: ProjectContext, environ: dict[str, str] | None = None) -> Path | None:
    env = os.environ if environ is None else environ
    override = env.get("DISTILL_STUDIO_CLI")
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return candidate
    root = find_repo_root(ctx.config_dir)
    if root is not None:
        candidate = root / "packages" / "cli" / "bin" / "distill-studio.js"
        if candidate.is_file():
            return candidate
    return None


def run_doctor(ctx: ProjectContext, environ: dict[str, str] | None = None) -> dict[str, Any]:
    env = dict(os.environ if environ is None else environ)
    if not env.get("DISTILL_STUDIO_PYTHON"):
        # The Node pipeline probe must use the interpreter that runs this
        # server, otherwise a venv install is reported as missing.
        env["DISTILL_STUDIO_PYTHON"] = engine_prefix(env)[0]
    node = shutil.which("node")
    if node is None:
        raise ApiError(
            503,
            "engine_failed",
            "Node.js is not available, so the environment doctor cannot run.",
            hint="Install Node.js 18 or newer and retry.",
        )
    cli = locate_cli(ctx, env)
    if cli is None:
        raise ApiError(
            503,
            "engine_failed",
            "The distill-studio CLI entry point was not found.",
            hint=(
                "Run from a repository checkout, or set DISTILL_STUDIO_CLI to the path of "
                "packages/cli/bin/distill-studio.js."
            ),
        )
    argv = [node, str(cli), "doctor", "--json", "-c", str(ctx.config_path)]
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=DOCTOR_TIMEOUT,
            cwd=str(ctx.config_dir),
            env=env,
            shell=False,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ApiError(
            503,
            "engine_failed",
            f"The doctor timed out after {DOCTOR_TIMEOUT:g}s.",
            hint="Check for a stuck probe (for example a hung executable) and retry.",
        ) from exc
    except OSError as exc:
        raise ApiError(
            503,
            "engine_failed",
            f"Cannot start the doctor: {exc}",
            hint="Check that Node.js is installed and executable.",
        ) from exc

    envelope: dict[str, Any] | None = None
    try:
        parsed = json.loads(completed.stdout or "")
        envelope = parsed if isinstance(parsed, dict) else None
    except ValueError:
        envelope = None
    if envelope is None:
        raise ApiError(
            503,
            "engine_failed",
            "The doctor did not return a JSON envelope.",
            hint="Run `node packages/cli/bin/distill-studio.js doctor --json` manually.",
            extra={"detail": tail_text(completed.stderr or completed.stdout, 10)},
        )
    data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
    items = data.get("items") if isinstance(data.get("items"), list) else []
    summary = {"ok": 0, "warn": 0, "fail": 0, "skip": 0}
    normalised: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        status = item.get("status") if item.get("status") in summary else "skip"
        summary[status] += 1
        entry = {
            "id": item.get("id", ""),
            "status": status,
            "detail": item.get("detail", ""),
        }
        if item.get("fix"):
            entry["fix"] = item["fix"]
        normalised.append(entry)
    providers = _providers_item(ctx)
    if providers is not None:
        normalised.append(providers)
        summary[providers["status"]] += 1
    return {"summary": summary, "items": normalised}


def _providers_item(ctx: ProjectContext) -> dict[str, Any] | None:
    providers = ctx.providers()
    if not providers:
        return None
    missing = [
        str(provider.get("name"))
        for provider in providers
        if provider.get("api_key_env")
        and not (ctx.environ.get(str(provider["api_key_env"])) or "").strip()
    ]
    if missing:
        return {
            "id": "providers",
            "status": "warn",
            "detail": "No API key in the environment for: " + ", ".join(missing) + ".",
            "fix": "Export the named environment variable before running teacher or judge calls.",
        }
    return {
        "id": "providers",
        "status": "ok",
        "detail": f"{len(providers)} provider(s) configured; keys present where required.",
    }


__all__ = ["locate_cli", "run_doctor"]
