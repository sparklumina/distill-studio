"""vLLM line tests driven by a mock engine script (no GPU, no real vLLM).

The mock script speaks just enough of the OpenAI-compatible surface for the
supervisor and gateway: ``/v1/models`` with a ``root`` field, and
``/v1/chat/completions`` for JSON and SSE. Failure modes are selected through
environment variables so the tests can exercise warmup timeouts, root
mismatches, rollback and orphan cleanup. Every child process runs in its own
session and is torn down in a ``finally`` block.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import socket
import sys
import time
import urllib.request
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from distill_studio_server.inference import app as app_mod
from distill_studio_server.inference import config as config_mod
from distill_studio_server.inference import keys, state
from distill_studio_server.inference import supervisor as sup

MOCK_VLLM = r'''
import json
import os
import signal
import socket
import subprocess
import sys
import time
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

argv = sys.argv[1:]
ckpt = argv[1] if argv and argv[0] == "serve" else argv[0]
port = int(argv[argv.index("--port") + 1])
served = argv[argv.index("--served-model-name") + 1]
fail_name = os.environ.get("MOCK_VLLM_FAIL_NAME")
if fail_name and fail_name in ckpt:
    sys.stderr.write("mock vllm refusing " + ckpt + "\n")
    sys.exit(3)
if os.environ.get("MOCK_VLLM_IGNORE_TERM") == "1":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
child_pid_file = os.environ.get("MOCK_VLLM_CHILD_PID_FILE")
if child_pid_file:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"],
                             start_new_session=True)
    with open(child_pid_file, "w") as handle:
        handle.write(str(child.pid))
hang = os.environ.get("MOCK_VLLM_HANG") == "1"
root = ckpt
mismatch = os.environ.get("MOCK_VLLM_MISMATCH_NAME")
if mismatch and mismatch in ckpt:
    root = "/nonexistent/other-ckpt"

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def _json(self, status, payload):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/v1/models"):
            self._json(200, {"object": "list", "data": [{"id": "mock", "root": root}]})
            return
        self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        if not self.path.startswith("/v1/chat/completions"):
            self._json(404, {"error": {"message": "not found"}})
            return
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in ["engine ", "says ", "hi"]:
                frame = {"choices": [{"index": 0, "delta": {"content": piece}}]}
                self.wfile.write(("data: " + json.dumps(frame) + "\n\n").encode())
                self.wfile.flush()
            usage = {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                     "usage": {"prompt_tokens": 4, "completion_tokens": 3,
                               "total_tokens": 7}}
            self.wfile.write(("data: " + json.dumps(usage) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        last = ""
        for message in reversed(body.get("messages") or []):
            if message.get("role") == "user":
                last = message.get("content", "")
                break
        self._json(200, {
            "id": "mock-1",
            "object": "chat.completion",
            "model": served,
            "choices": [{"index": 0,
                         "message": {"role": "assistant", "content": "echo: " + last},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 6, "completion_tokens": 2, "total_tokens": 8},
        })

if hang:
    sock = socket.socket()
    sock.bind(("127.0.0.1", port))
    sock.close()
    while True:
        time.sleep(0.2)
server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
server.daemon_threads = True
server.serve_forever()
'''


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def make_ckpt(root: Path, name: str, *, mtime: float | None = None) -> Path:
    ckpt = root / name
    ckpt.mkdir(parents=True, exist_ok=True)
    (ckpt / "config.json").write_text('{"model_type": "toy"}', encoding="utf-8")
    (ckpt / "model.safetensors").write_bytes(b"w" * 16)
    if mtime is not None:
        os.utime(ckpt, (mtime, mtime))
    return ckpt


def write_mock_bin(tmp_path: Path) -> Path:
    script = tmp_path / "mock-vllm"
    script.write_text(f"#!{sys.executable}\n{MOCK_VLLM}", encoding="utf-8")
    script.chmod(0o755)
    return script


def write_config(
    tmp_path: Path,
    *,
    vllm_port: int,
    ckpt_root: Path,
    model_name: str = "engine-model",
) -> Path:
    config = {
        "project": "demo",
        "version": 1,
        "paths": {"work_root": "./work"},
        "inference": {
            "keys_path": "./config/keys.json",
            "lines": [
                {
                    "name": "engine",
                    "mode": "vllm",
                    "model_name": model_name,
                    "vllm_port": vllm_port,
                    "ckpt_root": str(ckpt_root),
                    "gpu": 0,
                }
            ],
        },
    }
    path = tmp_path / "distill.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    keys.generate_keys(tmp_path / "config" / "keys.json")
    return path


def admin_key(tmp_path: Path) -> str:
    raw = json.loads((tmp_path / "config" / "keys.json").read_text(encoding="utf-8"))
    return raw["keys"][1]["key"]


def infer_key(tmp_path: Path) -> str:
    raw = json.loads((tmp_path / "config" / "keys.json").read_text(encoding="utf-8"))
    return raw["keys"][0]["key"]


def wait_until(predicate, timeout: float = 10.0, interval: float = 0.02) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


@pytest.fixture()
def fast_env(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("SUPERVISOR_INTERVAL_S", "0.05")
    monkeypatch.setenv("VLLM_WARMUP_TIMEOUT_S", "3")
    monkeypatch.setenv("SUPERVISOR_STOP_GRACE_S", "0.4")
    monkeypatch.setenv("SUPERVISOR_ORPHAN_GRACE_S", "0.4")
    monkeypatch.setenv("SUPERVISOR_GPU_RELEASE_TIMEOUT_S", "0.2")
    monkeypatch.setenv("VLLM_BIN", str(write_mock_bin(tmp_path)))
    return tmp_path


def build_supervisor(tmp_path: Path, config_path: Path) -> sup.Supervisor:
    loaded = config_mod.load_config(config_path)
    return sup.Supervisor(loaded)


def cleanup(supervisor: sup.Supervisor | None) -> None:
    if supervisor is None:
        return
    with contextlib.suppress(Exception):
        supervisor.stop()


def test_supervisor_brings_a_line_online_and_serves_infer(fast_env, monkeypatch) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    ckpt = make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    child_file = tmp_path / "child.pid"
    monkeypatch.setenv("MOCK_VLLM_CHILD_PID_FILE", str(child_file))
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        snapshot = supervisor.line_snapshot("engine")
        assert snapshot["status"] == "online"
        assert snapshot["ckpt_path"] == str(ckpt)
        assert snapshot["pointer_source"] == "initial"
        pointer = json.loads(
            (tmp_path / "work" / "inference" / "engine" / "pointer.json").read_text()
        )
        assert pointer["source"] == "initial"
        assert pointer["ckpt_path"] == str(ckpt)
        assert child_file.exists()
        child_pid = int(child_file.read_text())
        # The engine (and its escaped grandchild) is reachable on loopback only.
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=2) as resp:
            payload = json.loads(resp.read())
        assert payload["data"][0]["root"] == str(ckpt)
        supervisor.stop_line("engine")
        assert wait_until(lambda: not sup.pid_alive(child_pid), timeout=5.0)
        assert supervisor.line_snapshot("engine")["status"] == "stopped"
    finally:
        cleanup(supervisor)


def test_gateway_forwards_to_vllm_line(fast_env, monkeypatch) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        loaded = config_mod.load_config(config_path)
        app = app_mod.create_app(loaded, supervisor=supervisor)
        with TestClient(app) as client:
            health = client.get("/health").json()
            line = health["lines"][0]
            assert line["status"] == "online"
            assert line["port"] == port
            assert line["gpu"] == 0
            assert line["sha"]
            infer = client.post(
                "/v1/infer",
                json={"line": "engine", "input": "hello"},
                headers={"X-API-Key": infer_key(tmp_path)},
            )
            assert infer.status_code == 200
            assert infer.json()["output"].startswith("echo: ")
            assert infer.json()["meta"]["prompt_tokens"] == 6
            chat = client.post(
                "/v1/chat/completions",
                json={
                    "line": "engine",
                    "model": "engine-model",
                    "messages": [{"role": "user", "content": "chat me"}],
                },
                headers={"X-API-Key": infer_key(tmp_path)},
            )
            assert chat.status_code == 200
            assert chat.json()["choices"][0]["message"]["content"] == "echo: chat me"
            stream = client.post(
                "/v1/chat/completions",
                json={
                    "line": "engine",
                    "model": "engine-model",
                    "messages": [{"role": "user", "content": "stream"}],
                    "stream": True,
                },
                headers={"X-API-Key": infer_key(tmp_path)},
            )
            assert stream.status_code == 200
            frames = [
                json.loads(line[len("data: ") :])
                for line in stream.text.splitlines()
                if line.startswith("data: ") and "[DONE]" not in line
            ]
            content = "".join(
                frame["choices"][0]["delta"].get("content", "") for frame in frames
            )
            assert content == "engine says hi"
            assert frames[-1]["meta"]["ttft_ms"] >= 0
            assert frames[-1]["usage"]["total_tokens"] == 7
        supervisor.stop()
        supervisor = None
    finally:
        cleanup(supervisor)


def test_root_mismatch_marks_error(fast_env, monkeypatch) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    monkeypatch.setenv("MOCK_VLLM_MISMATCH_NAME", "run-a")
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(
            lambda: (supervisor.line_snapshot("engine") or {}).get("last_error")
            == "root_mismatch",
            timeout=8.0,
        )
        snapshot = supervisor.line_snapshot("engine")
        assert snapshot["status"] == "error"
        assert snapshot["pid"] is None
    finally:
        cleanup(supervisor)


def test_switch_success_writes_manual_pointer(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a", mtime=time.time() - 200)
    newer = make_ckpt(ckpts, "run-b")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        result = supervisor.switch("engine", candidate="run-b")
        assert result["ok"] is True
        assert result["pointer_source"] == "manual"
        assert result["ckpt_path"] == str(newer)
        assert result["rolled_back"] is False
        pointer = json.loads(
            (tmp_path / "work" / "inference" / "engine" / "pointer.json").read_text()
        )
        assert pointer["source"] == "manual"
        assert pointer["model"] == "run-b"
        assert wait_until(lambda: supervisor.is_online("engine"))
    finally:
        cleanup(supervisor)


def test_switch_rejects_paths_outside_ckpt_root(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    outside = make_ckpt(tmp_path / "outside", "run-x")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        with pytest.raises(sup.SupervisorValidationError):
            supervisor.switch("engine", path=str(outside))
        with pytest.raises(sup.SupervisorValidationError):
            supervisor.switch("engine", path="../outside/run-x")
        with pytest.raises(sup.SupervisorValidationError):
            supervisor.switch("engine", candidate="missing-run")
    finally:
        cleanup(supervisor)


def test_switch_resolves_a_nested_ckpt_and_reports_its_identity(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    nested = make_ckpt(ckpts / "run-extra", "ckpt")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    expected = state.checkpoint_fingerprint(nested)
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        for request in (
            {"candidate": "run-extra"},
            {"candidate": "run-extra/ckpt"},
            {"path": str(nested)},
        ):
            result = supervisor.switch("engine", **request)
            assert result["ok"] is True, request
            assert result["ckpt_path"] == str(nested.resolve()), request
            assert result["sha"] == expected, request
            assert wait_until(lambda: supervisor.is_online("engine")), request
        pointer = json.loads(
            (tmp_path / "work" / "inference" / "engine" / "pointer.json").read_text()
        )
        assert pointer["ckpt_path"] == str(nested.resolve())
        assert pointer["sha"] == expected
    finally:
        cleanup(supervisor)


def test_switch_failure_rolls_back(fast_env, monkeypatch) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    # run-a is the newest at start, so the initial pointer selects it.
    first = make_ckpt(ckpts, "run-a")
    make_ckpt(ckpts, "run-b", mtime=time.time() - 400)
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        monkeypatch.setenv("MOCK_VLLM_FAIL_NAME", "run-b")
        with pytest.raises(sup.SupervisorError) as excinfo:
            supervisor.switch("engine", candidate="run-b")
        error = excinfo.value
        assert error.rolled_back is True
        assert error.previous is not None
        assert error.previous.ckpt_path == str(first)
        assert wait_until(lambda: supervisor.is_online("engine"))
        snapshot = supervisor.line_snapshot("engine")
        assert snapshot["ckpt_path"] == str(first)
        pointer = json.loads(
            (tmp_path / "work" / "inference" / "engine" / "pointer.json").read_text()
        )
        assert pointer["ckpt_path"] == str(first)
    finally:
        cleanup(supervisor)


def test_switch_api_returns_500_with_rolled_back(fast_env, monkeypatch) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    make_ckpt(ckpts, "run-b", mtime=time.time() - 400)
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        loaded = config_mod.load_config(config_path)
        app = app_mod.create_app(loaded, supervisor=supervisor)
        supervisor.start()
        with TestClient(app) as client:
            monkeypatch.setenv("MOCK_VLLM_FAIL_NAME", "run-b")
            response = client.post(
                "/v1/admin/switch",
                json={"line": "engine", "candidate": "run-b"},
                headers={"X-API-Key": admin_key(tmp_path)},
            )
            assert response.status_code == 500
            body = response.json()
            assert body["error"]["code"] == "engine_failed"
            assert body["rolled_back"] is True
            assert body["previous"]["model"] == "run-a"
            assert body["request_id"] == response.headers["x-request-id"]
            traversal = client.post(
                "/v1/admin/switch",
                json={"line": "engine", "path": "../outside"},
                headers={"X-API-Key": admin_key(tmp_path)},
            )
            assert traversal.status_code == 400
            assert traversal.json()["error"]["field_path"] == "path"
            unknown = client.post(
                "/v1/admin/switch",
                json={"line": "nope", "candidate": "run-a"},
                headers={"X-API-Key": admin_key(tmp_path)},
            )
            assert unknown.status_code == 400
            assert unknown.json()["error"]["field_path"] == "line"
    finally:
        cleanup(supervisor)


def test_auto_update_switches_to_newest_candidate(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    first = make_ckpt(ckpts, "run-a", mtime=time.time() - 200)
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        assert supervisor.line_snapshot("engine")["ckpt_path"] == str(first)
        supervisor.set_auto_update("engine", True)
        newer = make_ckpt(ckpts, "run-b", mtime=time.time() + 30)
        assert wait_until(
            lambda: (supervisor.line_snapshot("engine") or {}).get("ckpt_path")
            == str(newer),
            timeout=8.0,
        )
        pointer = json.loads(
            (tmp_path / "work" / "inference" / "engine" / "pointer.json").read_text()
        )
        assert pointer["source"] == "auto-update"
        assert pointer["ckpt_path"] == str(newer)
        assert supervisor.line_snapshot("engine")["pointer_source"] == "auto-update"
    finally:
        cleanup(supervisor)


def test_crashed_engine_restarts_with_backoff(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        pid = supervisor.line_snapshot("engine")["pid"]
        os.kill(pid, signal.SIGKILL)
        assert wait_until(
            lambda: (supervisor.line_snapshot("engine") or {}).get("last_error")
            == "process_exited",
            timeout=5.0,
        )
        crashed = supervisor.line_snapshot("engine")
        assert crashed["restart_count"] >= 1
        assert crashed["backoff_s"] >= 1.0
        assert crashed["backoff_until"] > 0
        assert wait_until(lambda: supervisor.is_online("engine"), timeout=8.0)
        recovered = supervisor.line_snapshot("engine")
        assert recovered["pid"] != pid
        assert recovered["backoff_s"] == 0
    finally:
        cleanup(supervisor)


def test_orphan_grandchild_is_reaped_on_stop(fast_env, monkeypatch) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    child_file = tmp_path / "grandchild.pid"
    monkeypatch.setenv("MOCK_VLLM_CHILD_PID_FILE", str(child_file))
    monkeypatch.setenv("MOCK_VLLM_IGNORE_TERM", "1")
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        assert wait_until(child_file.exists)
        grandchild = int(child_file.read_text())
        assert sup.pid_alive(grandchild)
        supervisor.stop_line("engine")
        assert wait_until(lambda: not sup.pid_alive(grandchild), timeout=6.0)
        assert sup.orphan_pids("engine", os.getpid()) == []
    finally:
        cleanup(supervisor)


def test_gpu_gate_records_detail_without_nvidia_smi(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        snapshot = supervisor.stop_line("engine")
        assert snapshot["detail"] in {
            "gpu_gate=nvidia_smi_unavailable",
            "gpu_gate=no_gpu_processes",
            "gpu_gate=released",
        }
    finally:
        cleanup(supervisor)


def test_gpu_gate_timeout_is_recorded(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        loaded = config_mod.load_config(config_path)
        held: dict[str, int] = {}

        def probe(_gpu: int) -> set[int]:
            # Pretend the engine's own pid still holds the GPU context.
            return {held["pid"]} if held else set()

        supervisor = sup.Supervisor(loaded, gpu_probe=probe)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        held["pid"] = supervisor.line_snapshot("engine")["pid"]
        snapshot = supervisor.stop_line("engine")
        assert snapshot["detail"] == "gpu_gate=gpu_release_timeout"
        assert snapshot["last_error"] == "gpu_release_timeout"
    finally:
        cleanup(supervisor)


def test_reload_restarts_from_pointer(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        first_pid = supervisor.line_snapshot("engine")["pid"]
        result = supervisor.reload("engine")
        assert result["ok"] is True
        assert result["pointer_source"] == "initial"
        assert supervisor.line_snapshot("engine")["pid"] != first_pid
        assert wait_until(lambda: supervisor.is_online("engine"))
    finally:
        cleanup(supervisor)


def test_warmup_timeout_marks_error(fast_env, monkeypatch) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    monkeypatch.setenv("MOCK_VLLM_HANG", "1")
    monkeypatch.setenv("VLLM_WARMUP_TIMEOUT_S", "0.5")
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(
            lambda: (supervisor.line_snapshot("engine") or {}).get("status") == "error",
            timeout=6.0,
        )
        assert supervisor.line_snapshot("engine")["pid"] is None
    finally:
        cleanup(supervisor)


def test_control_plane_status_and_shutdown(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    control_port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    control = None
    shutdown = {"called": False}
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.set_shutdown_callback(lambda: shutdown.update(called=True))
        supervisor.start()
        control = supervisor.start_control(control_port)
        assert wait_until(lambda: supervisor.is_online("engine"))
        with urllib.request.urlopen(
            f"http://127.0.0.1:{control_port}/status", timeout=2
        ) as resp:
            payload = json.loads(resp.read())
        assert payload["ok"] is True
        line = payload["lines"][0]
        for key in (
            "name",
            "mode",
            "status",
            "pid",
            "pgid",
            "pointer",
            "pointer_source",
            "model",
            "sha",
            "ckpt_path",
            "restart_count",
            "backoff_s",
            "backoff_until",
            "last_error",
            "auto_update",
            "last_switch_at",
            "detail",
        ):
            assert key in line
        assert line["status"] == "online"
        request = urllib.request.Request(
            f"http://127.0.0.1:{control_port}/control/shutdown", data=b"", method="POST"
        )
        with urllib.request.urlopen(request, timeout=2) as resp:
            body = json.loads(resp.read())
        assert body == {"ok": True}
        assert wait_until(lambda: shutdown["called"], timeout=5.0)
        assert wait_until(
            lambda: supervisor is not None
            and (supervisor.line_snapshot("engine") or {}).get("status") == "stopped",
            timeout=5.0,
        )
    finally:
        if control is not None:
            control.stop()
        cleanup(supervisor)


def test_control_plane_rejects_unknown_routes(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    control_port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    control = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start_control(control_port)
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{control_port}/nope", timeout=2)
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
    finally:
        if control is not None:
            control.stop()
        cleanup(supervisor)


def test_supervisor_recovers_from_persisted_state(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    ckpt = make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    work = tmp_path / "work"
    pointer = state.make_pointer(
        ckpt, state.checkpoint_fingerprint(ckpt), "manual", "run-a"
    )
    state.atomic_write_json(state.pointer_path(work, "engine"), pointer.as_dict())
    state.atomic_write_json(
        state.state_path(work, "engine"),
        {"line": "engine", "status": "online", "pid": 999999, "model": "run-a"},
    )
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        snapshot = supervisor.line_snapshot("engine")
        assert snapshot["pointer_source"] == "manual"
        assert snapshot["ckpt_path"] == str(ckpt)
        assert snapshot["pid"] != 999999
    finally:
        cleanup(supervisor)


def test_online_line_clears_the_starting_detail(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        assert supervisor.line_snapshot("engine")["detail"] is None
        result = supervisor.switch("engine", candidate="run-a")
        assert result["ok"] is True
        assert supervisor.line_snapshot("engine")["detail"] is None
    finally:
        cleanup(supervisor)


def test_crash_backoff_saturates_at_sixty_seconds(fast_env, monkeypatch) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None

    class Clock:
        now = 1000.0

        def __call__(self) -> float:
            return self.now

    clock = Clock()
    try:
        loaded = config_mod.load_config(config_path)
        supervisor = sup.Supervisor(loaded, clock=clock)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        # Every sweep sees the engine as gone; the clock never passes the
        # backoff deadline, so only the crash path runs and no relaunch resets
        # the counter.
        monkeypatch.setattr(supervisor, "_process_matches", lambda *_a: False)
        managed = supervisor._lines["engine"]

        def crash_once(previous_backoff: float) -> float:
            with supervisor._lock:
                managed.backoff_s = previous_backoff
                managed.backoff_until = 0.0
                managed.status = "online"
                managed.intentional_stop = False
                managed.pid = 4242
                managed.pgid = 4242
            clock.now += 1.0
            supervisor.sweep_once()
            return supervisor.line_snapshot("engine")["backoff_s"]

        assert crash_once(30.0) == 60.0
        assert crash_once(60.0) == 60.0
        snapshot = supervisor.line_snapshot("engine")
        assert snapshot["last_error"] == "process_exited"
        assert snapshot["restart_count"] >= 2
    finally:
        cleanup(supervisor)


def test_auto_update_failure_restarts_the_previous_checkpoint(fast_env, monkeypatch) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    first = make_ckpt(ckpts, "run-a")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    supervisor = None
    try:
        loaded = config_mod.load_config(config_path)
        # A long sweep interval keeps the worker thread idle after the initial
        # pass, so the test drives the auto-update sweep itself.
        supervisor = sup.Supervisor(loaded, interval_s=3600.0)
        supervisor.start()
        assert wait_until(lambda: supervisor.is_online("engine"))
        supervisor.set_auto_update("engine", True)
        # The newest candidate crashes during startup. Auto-update must roll
        # the pointer back and relaunch the known-good checkpoint right away,
        # not wait for the next backoff sweep.
        monkeypatch.setenv("MOCK_VLLM_FAIL_NAME", "run-b")
        make_ckpt(ckpts, "run-b", mtime=time.time() + 30)
        supervisor.sweep_once()
        snapshot = supervisor.line_snapshot("engine")
        assert snapshot["status"] == "online"
        assert snapshot["ckpt_path"] == str(first)
        assert snapshot["backoff_s"] == 0
        pointer = json.loads(
            (tmp_path / "work" / "inference" / "engine" / "pointer.json").read_text()
        )
        assert pointer["ckpt_path"] == str(first)
        assert pointer["source"] == "initial"
    finally:
        cleanup(supervisor)


def test_pointer_outside_ckpt_root_is_refused_without_spawning(fast_env) -> None:
    tmp_path = fast_env
    ckpts = tmp_path / "ckpts"
    make_ckpt(ckpts, "run-a")
    outside = make_ckpt(tmp_path / "outside", "run-x")
    port = free_port()
    config_path = write_config(tmp_path, vllm_port=port, ckpt_root=ckpts)
    work = tmp_path / "work"
    pointer = state.make_pointer(
        outside, state.checkpoint_fingerprint(outside), "manual", "run-x"
    )
    state.atomic_write_json(state.pointer_path(work, "engine"), pointer.as_dict())
    supervisor = None
    try:
        supervisor = build_supervisor(tmp_path, config_path)
        supervisor.start()
        assert wait_until(
            lambda: (supervisor.line_snapshot("engine") or {}).get("last_error")
            == "pointer_outside_ckpt_root",
            timeout=5.0,
        )
        snapshot = supervisor.line_snapshot("engine")
        assert snapshot["status"] == "error"
        assert snapshot["pid"] is None
        # Nothing should answer on the engine port either.
        with pytest.raises(OSError):
            urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=0.2)
        state.pointer_path(work, "engine").unlink()
    finally:
        cleanup(supervisor)
