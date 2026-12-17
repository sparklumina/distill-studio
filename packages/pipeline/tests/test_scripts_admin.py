"""Admin wrappers: request shape, exit codes and key confidentiality."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

from conftest import ProviderServer

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = REPO_ROOT / "presets" / "scripts"


def runtime_key(role: str) -> str:
    """Assemble a synthetic key at runtime so no literal key shape is stored."""
    return "-".join(["local", role, "key", "for", "tests", "0042"])


def run_script(name: str, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["DISTILL_STUDIO_PYTHON"] = sys.executable
    return subprocess.run(
        ["bash", str(SCRIPTS / name), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )


def write_keys(path: Path, *, with_admin: bool = True) -> dict[str, str]:
    keys = {"infer": runtime_key("infer")}
    payload: list[dict[str, Any]] = [
        {"name": "infer", "key": keys["infer"], "scopes": ["infer"]}
    ]
    if with_admin:
        keys["admin"] = runtime_key("admin")
        payload.append(
            {"name": "admin", "key": keys["admin"], "scopes": ["infer", "admin"]}
        )
    path.write_text(
        json.dumps({"version": 1, "keys": payload}, indent=2), encoding="utf-8"
    )
    return keys


def assert_no_key(text: str, keys: dict[str, str]) -> None:
    for value in keys.values():
        assert value not in text


def test_switch_dry_run_reads_no_key_and_sends_nothing(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    keys = write_keys(tmp_path / "keys.json")
    result = run_script(
        "switch_ckpt.sh",
        [
            "--line",
            "default",
            "--path",
            "/checkpoints/step-2",
            "--keys",
            str(tmp_path / "keys.json"),
            "--url",
            provider_server.base_url,
            "--dry-run",
            "--json",
        ],
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["method"] == "POST"
    assert payload["url"].endswith("/v1/admin/switch")
    assert payload["body"] == {"line": "default", "path": "/checkpoints/step-2"}
    assert provider_server.calls == 0
    assert_no_key(result.stdout + result.stderr, keys)


def test_switch_sends_the_admin_key_only_in_the_authorization_header(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    keys = write_keys(tmp_path / "keys.json")

    def responder(request: dict[str, Any]):
        return 200, {"ok": True, "line": "default", "model": "m2"}, {
            "X-Request-Id": "req-switch-1"
        }

    provider_server.responder = responder
    result = run_script(
        "switch_ckpt.sh",
        [
            "--line",
            "default",
            "--candidate",
            "candidate-3",
            "--keys",
            str(tmp_path / "keys.json"),
            "--url",
            provider_server.base_url,
            "--json",
        ],
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["request_id"] == "req-switch-1"
    assert payload["response"] == {"ok": True, "line": "default", "model": "m2"}
    assert_no_key(result.stdout + result.stderr, keys)
    request = provider_server.requests[-1]
    headers = {name.lower(): value for name, value in request["headers"].items()}
    assert headers["authorization"] == "Bearer " + keys["admin"]
    assert request["path"] == "/v1/admin/switch"
    assert request["body"] == {"line": "default", "candidate": "candidate-3"}


def test_auto_update_maps_enable_and_disable(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    keys = write_keys(tmp_path / "keys.json")
    provider_server.responder = lambda request: (
        200,
        {"ok": True, "line": "default", "auto_update": False},
        {"X-Request-Id": "req-auto-1"},
    )
    result = run_script(
        "auto_update.sh",
        [
            "--line",
            "default",
            "--disable",
            "--keys",
            str(tmp_path / "keys.json"),
            "--url",
            provider_server.base_url,
            "--json",
        ],
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["request_id"] == "req-auto-1"
    assert provider_server.requests[-1]["path"] == "/v1/admin/auto-update"
    assert provider_server.requests[-1]["body"] == {"line": "default", "enabled": False}
    assert_no_key(result.stdout + result.stderr, keys)


def test_unreachable_gateway_exits_1_without_the_key(tmp_path: Path) -> None:
    keys = write_keys(tmp_path / "keys.json")
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    result = run_script(
        "switch_ckpt.sh",
        [
            "--line",
            "default",
            "--path",
            "/checkpoints/step-3",
            "--keys",
            str(tmp_path / "keys.json"),
            "--url",
            f"http://127.0.0.1:{port}",
            "--timeout",
            "1",
        ],
        tmp_path,
    )
    assert result.returncode == 1
    assert "could not reach the gateway" in result.stderr
    assert_no_key(result.stdout + result.stderr, keys)


def test_missing_admin_scope_is_a_usage_error(tmp_path: Path) -> None:
    keys = write_keys(tmp_path / "keys.json", with_admin=False)
    result = run_script(
        "auto_update.sh",
        [
            "--line",
            "default",
            "--enable",
            "--keys",
            str(tmp_path / "keys.json"),
            "--url",
            "http://127.0.0.1:9",
        ],
        tmp_path,
    )
    assert result.returncode == 2
    assert "admin scope" in result.stderr
    assert_no_key(result.stdout + result.stderr, keys)


def test_usage_errors_do_not_send_requests(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    write_keys(tmp_path / "keys.json")
    missing_target = run_script(
        "switch_ckpt.sh",
        [
            "--line",
            "default",
            "--keys",
            str(tmp_path / "keys.json"),
            "--url",
            provider_server.base_url,
        ],
        tmp_path,
    )
    assert missing_target.returncode == 2
    missing_flag = run_script(
        "auto_update.sh",
        [
            "--line",
            "default",
            "--keys",
            str(tmp_path / "keys.json"),
            "--url",
            provider_server.base_url,
        ],
        tmp_path,
    )
    assert missing_flag.returncode == 2
    assert provider_server.calls == 0


def test_reload_uses_the_admin_endpoint(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    keys = write_keys(tmp_path / "keys.json")
    provider_server.responder = lambda request: (
        200,
        {"ok": True, "line": "default"},
        {"X-Request-Id": "req-reload-1"},
    )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "distill_studio_pipeline.scripts.admin",
            "reload",
            "--line",
            "default",
            "--keys",
            str(tmp_path / "keys.json"),
            "--url",
            provider_server.base_url,
            "--json",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={**os.environ, "DISTILL_STUDIO_PYTHON": sys.executable},
    )
    assert result.returncode == 0, result.stderr
    assert provider_server.requests[-1]["path"] == "/v1/admin/reload"
    assert provider_server.requests[-1]["body"] == {"line": "default"}
    assert_no_key(result.stdout + result.stderr, keys)
