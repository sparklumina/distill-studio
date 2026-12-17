"""Admin API client used by ``switch_ckpt.sh`` and ``auto_update.sh``.

The gateway exposes ``POST /v1/admin/switch``, ``POST /v1/admin/reload``,
``POST /v1/admin/auto-update`` and ``GET /v1/admin/status`` behind an
``admin``-scoped bearer key.

Security contract enforced here:

* the key is read from ``keys.json`` and placed **only** in the ``Authorization``
  request header;
* it is never printed, never included in a dry run, never echoed from an error
  body and is scrubbed from every printed message;
* ``--dry-run`` does not read the key file at all.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..util import redact_secrets
from . import common

HELP = """\
switch_ckpt.sh — switch a line to a checkpoint through the gateway admin API
auto_update.sh — enable or disable automatic checkpoint updates for a line

Usage:
  switch_ckpt.sh --line NAME (--path PATH | --candidate NAME) [options]
  auto_update.sh --line NAME (--enable | --disable) [options]
  python -m distill_studio_pipeline.scripts.admin reload --line NAME [options]
  python -m distill_studio_pipeline.scripts.admin status [options]

Options:
  --line NAME           inference line (default: default)
  --path PATH           checkpoint path for a switch
  --ckpt PATH           alias for --path
  --candidate NAME      candidate checkpoint name for a switch
  --enable              auto-update on (auto_update only)
  --disable             auto-update off (auto_update only)
  --enabled true|false  explicit boolean form (auto_update only)
  --keys PATH           key file (default: inference.keys_path, then
                        <work_root>/inference/keys.json)
  --url URL             gateway base URL (default: http://127.0.0.1:<inference.port>)
  --config PATH, -c     distill.yaml used for the defaults above
  --timeout SECONDS     request timeout (default: 10)
  --dry-run             print the method, URL and body; read no key, send nothing
  --json                print one JSON object
  -h, --help            print this help and exit

Environment:
  DISTILL_STUDIO_GATEWAY_BASE   gateway base URL when --url is omitted
  DISTILL_KEYS_PATH             key file when --keys is omitted
  DISTILL_STUDIO_PYTHON         interpreter the shell wrapper should use

Exit codes:
  0  the request succeeded
  1  the request failed or the gateway was unreachable
  2  usage or configuration error (including a missing admin-scoped key)

The admin key is sent only in the Authorization header. It is never printed and
is removed from any error text before it reaches stdout or stderr.
"""

COMMANDS = ("switch", "reload", "auto-update", "status")

VALUE_OPTIONS = {
    "--config",
    "--line",
    "--keys",
    "--url",
    "--base-url",
    "--timeout",
    "--path",
    "--ckpt",
    "--candidate",
    "--enabled",
}
FLAG_OPTIONS = {"--enable", "--disable", "--dry-run", "--json"}


def main(argv: Sequence[str] | None = None) -> int:
    return common.execute(
        sys.argv[1:] if argv is None else argv, run=_run, help_text=HELP
    )


def _run(args: list[str]) -> int:
    if not args:
        raise common.usage(
            "no command given",
            hint="commands: " + ", ".join(COMMANDS),
        )
    command, rest = args[0], args[1:]
    if command not in COMMANDS:
        raise common.usage(
            f"unknown command: {command}",
            hint="commands: " + ", ".join(COMMANDS),
        )
    values, flags, positionals = common.parse_options(
        rest, value_options=VALUE_OPTIONS, flag_options=FLAG_OPTIONS
    )
    if positionals:
        raise common.usage(f"unexpected argument: {positionals[0]}")
    as_json = "--json" in flags
    dry_run = "--dry-run" in flags
    body = _build_body(command, values, flags)
    method = "GET" if command == "status" else "POST"
    path = "/v1/admin/status" if command == "status" else f"/v1/admin/{command}"

    keys_path, base_url = _defaults(values)
    url = base_url.rstrip("/") + path

    if dry_run:
        payload = {
            "dry_run": True,
            "exit_code": common.EXIT_OK,
            "method": method,
            "url": url,
            "body": body,
            "keys_path": str(keys_path),
            "note": "the key file was not read and no request was sent",
        }
        if as_json:
            print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        else:
            print(f"{method} {url}")
            if body is not None:
                print("body: " + json.dumps(body, sort_keys=True))
            print(f"keys: {keys_path} (not read in a dry run)")
            print("dry run: no request was sent")
        return common.EXIT_OK

    key = _load_admin_key(keys_path)
    timeout = common.option_number(values, "--timeout", float) or 10.0
    status, request_id, response = _request(
        method, url, body, key=key, timeout=timeout
    )
    summary = {
        "ok": bool(response.get("ok", True)) and 200 <= status < 300,
        "exit_code": common.EXIT_OK,
        "command": command,
        "status": status,
        "request_id": request_id,
        "url": url,
        "response": response,
    }
    if as_json:
        print(json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        print(f"request_id: {request_id or '-'}")
        print(json.dumps(response, indent=2, sort_keys=True, ensure_ascii=False))
    return common.EXIT_OK


def _build_body(
    command: str, values: dict[str, str], flags: set[str]
) -> dict[str, Any] | None:
    line = values.get("--line") or "default"
    if command == "status":
        return None
    body: dict[str, Any] = {"line": line}
    if command == "switch":
        path = values.get("--path") or values.get("--ckpt")
        candidate = values.get("--candidate")
        if not path and not candidate:
            raise common.usage(
                "a switch needs --path or --candidate",
                hint="the gateway rejects a switch without a target checkpoint",
            )
        if path:
            body["path"] = path
        if candidate:
            body["candidate"] = candidate
        return body
    if command == "reload":
        return body
    enabled = _auto_update_value(values, flags)
    body["enabled"] = enabled
    return body


def _auto_update_value(values: dict[str, str], flags: set[str]) -> bool:
    enable = "--enable" in flags
    disable = "--disable" in flags
    explicit = values.get("--enabled")
    if enable and disable:
        raise common.usage("pass only one of --enable and --disable")
    if explicit is not None:
        if enable or disable:
            raise common.usage("pass --enabled or --enable/--disable, not both")
        return _as_bool(explicit)
    if enable:
        return True
    if disable:
        return False
    raise common.usage(
        "auto-update needs --enable or --disable",
        hint='use --enable, --disable or --enabled true|false',
    )


def _as_bool(text: str) -> bool:
    lowered = text.strip().lower()
    if lowered in {"1", "true", "yes", "on"}:
        return True
    if lowered in {"0", "false", "no", "off"}:
        return False
    raise common.usage(f"--enabled must be true or false, not {text!r}")


def _defaults(values: dict[str, str]) -> tuple[Path, str]:
    """Resolve the key file and gateway base URL from config and environment."""
    config, config_path = common.load_config(values.get("--config"))
    keys_path: Path | None = None
    base_url = (
        values.get("--url")
        or values.get("--base-url")
        or os.environ.get("DISTILL_STUDIO_GATEWAY_BASE")
        or os.environ.get("DISTILL_GATEWAY_URL")
    )
    port = 8440
    work_root = Path.cwd()
    if config is not None and config_path is not None:
        base = config_path.parent
        port = config.inference.port
        keys_path = _resolve(base, config.inference.keys_path)
        work_root = _resolve(base, config.paths.work_root)
    if not keys_path:
        keys_path = work_root / "inference" / "keys.json"
    keys_override = values.get("--keys") or os.environ.get("DISTILL_KEYS_PATH")
    if keys_override:
        keys_path = Path(keys_override)
    if not base_url:
        base_url = f"http://127.0.0.1:{port}"
    parsed = urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise common.usage(
            f"invalid gateway URL: {base_url}",
            hint="pass an absolute URL such as http://127.0.0.1:8440",
        )
    return keys_path, base_url


def _load_admin_key(keys_path: Path) -> str:
    if not keys_path.is_file():
        raise common.usage(
            f"key file not found: {keys_path}",
            hint=(
                "start the gateway with --init-keys (serve_gateway.sh does this), "
                "or pass --keys PATH"
            ),
        )
    try:
        payload = json.loads(keys_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise common.usage(
            f"key file is unreadable or not valid JSON: {keys_path}",
            hint="regenerate it with the gateway's --init-keys --apply path",
        ) from None
    entries = payload.get("keys") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise common.usage(
            f"key file has no keys list: {keys_path}",
            hint="expected {\"version\": 1, \"keys\": [...]}",
        )
    candidates: list[dict[str, Any]] = [
        entry for entry in entries if isinstance(entry, dict)
    ]
    for entry in candidates:
        scopes = entry.get("scopes")
        if entry.get("name") == "admin" and isinstance(scopes, list) and "admin" in scopes:
            return _key_of(entry)
    for entry in candidates:
        scopes = entry.get("scopes")
        if isinstance(scopes, list) and "admin" in scopes:
            return _key_of(entry)
    raise common.usage(
        f"no key with the admin scope in {keys_path}",
        hint=(
            "regenerate the key file with the gateway's --init-keys --apply path; "
            "existing key files are never modified automatically"
        ),
    )


def _key_of(entry: dict[str, Any]) -> str:
    key = entry.get("key")
    if not isinstance(key, str) or not key:
        raise common.usage("the admin key entry has no key value")
    return key


def _request(
    method: str,
    url: str,
    body: dict[str, Any] | None,
    *,
    key: str,
    timeout: float,
) -> tuple[int, str | None, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(response.status)
            request_id = response.headers.get("X-Request-Id")
            raw = response.read()
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        request_id = exc.headers.get("X-Request-Id") if exc.headers else None
        raw = exc.read() if hasattr(exc, "read") else b""
        detail = _error_detail(raw, key)
        raise common.ScriptError(
            _scrub(f"the gateway rejected the request with HTTP {status}: {detail}", key),
            hint=f"check --line and the key scopes; request id: {request_id or 'unknown'}",
            exit_code=common.EXIT_FAILURE,
            data={"status": status, "request_id": request_id},
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise common.ScriptError(
            _scrub(f"could not reach the gateway at {url}: {reason}", key),
            hint=(
                "is the gateway running (serve_gateway.sh) and is --url correct? "
                "No key value is included in this message."
            ),
            exit_code=common.EXIT_FAILURE,
        ) from None
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = {"ok": False, "raw": _scrub(raw.decode("utf-8", "replace")[:500], key)}
    if not isinstance(payload, dict):
        payload = {"ok": False, "raw": payload}
    return status, request_id, payload


def _error_detail(raw: bytes, key: str) -> str:
    text = raw.decode("utf-8", errors="replace")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return _scrub(text[:300], key) or "no response body"
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            message = error.get("message")
            if isinstance(message, str):
                return _scrub(message, key)
        message = payload.get("message")
        if isinstance(message, str):
            return _scrub(message, key)
    return _scrub(text[:300], key)


def _scrub(text: str, key: str) -> str:
    """Remove the key and key-shaped strings from any printable text."""
    return redact_secrets(str(text), [key])


def _resolve(base: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return base / path


if __name__ == "__main__":  # pragma: no cover - exercised through the wrappers
    raise SystemExit(main())
