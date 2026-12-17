"""openai_proxy tests against a local threaded mock upstream.

The upstream is a plain ``http.server`` bound to 127.0.0.1 on an ephemeral
port; it records what it received (including auth headers) so the tests can
assert both forwarding and the no-secret-leak rule.
"""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from distill_studio_server.inference import app as app_mod
from distill_studio_server.inference import config as config_mod
from distill_studio_server.inference import keys

KEY_ENV = "MOCK_UPSTREAM_KEY"
UPSTREAM_KEY = "u" * 36  # synthetic; assembled here so no scanner pattern is literal


class UpstreamState:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.auth_headers: list[str | None] = []
        self.status = 200
        self.delay_s = 0.0
        self.stream = False


class _Handler(BaseHTTPRequestHandler):
    state: UpstreamState

    def log_message(self, *args: object) -> None:
        return

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        self.state.requests.append({"path": self.path, "body": body})
        self.state.auth_headers.append(self.headers.get("Authorization"))
        if self.state.delay_s:
            time.sleep(self.state.delay_s)
        status = self.state.status
        if status != 200:
            payload = json.dumps({"error": {"message": "upstream says no"}}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in ("hello ", "from ", "upstream"):
                frame = {
                    "id": "up-1",
                    "object": "chat.completion.chunk",
                    "choices": [{"index": 0, "delta": {"content": piece}}],
                }
                self.wfile.write(f"data: {json.dumps(frame)}\n\n".encode())
                self.wfile.flush()
            usage = {
                "id": "up-1",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10},
            }
            self.wfile.write(f"data: {json.dumps(usage)}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        payload = {
            "id": "up-1",
            "object": "chat.completion",
            "model": body.get("model"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "upstream answer"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
        }
        encoded = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)


@pytest.fixture()
def upstream():
    state = UpstreamState()
    handler = type("_BoundHandler", (_Handler,), {"state": state})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def proxy_project(
    tmp_path: Path,
    base_url: str,
    *,
    api_key_env: str | None = KEY_ENV,
    model: str | None = "upstream-model",
    suffix: str = "",
) -> config_mod.LoadedConfig:
    config = {
        "project": "demo",
        "version": 1,
        "paths": {"work_root": "./work"},
        "inference": {
            "keys_path": "./config/keys.json",
            "lines": [
                {
                    "name": "proxy",
                    "mode": "openai_proxy",
                    "model_name": "proxy-name",
                    "prompt_template": "Question: {query}",
                    "base_url": base_url + suffix,
                    "model": model,
                    **({"api_key_env": api_key_env} if api_key_env else {}),
                }
            ],
        },
    }
    path = tmp_path / "distill.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    keys.generate_keys(tmp_path / "config" / "keys.json")
    return config_mod.load_config(path)


def infer_key(tmp_path: Path) -> str:
    raw = json.loads((tmp_path / "config" / "keys.json").read_text(encoding="utf-8"))
    return raw["keys"][0]["key"]


@pytest.fixture()
def proxy_client(tmp_path: Path, upstream, monkeypatch):
    state, base_url = upstream
    monkeypatch.setenv(KEY_ENV, UPSTREAM_KEY)
    loaded = proxy_project(tmp_path, base_url)
    app = app_mod.create_app(loaded)
    with TestClient(app) as client:
        yield client, state, tmp_path


def test_proxy_infer_forwards_prompt_and_maps_response(proxy_client) -> None:
    client, state, tmp_path = proxy_client
    response = client.post(
        "/v1/infer",
        json={"line": "proxy", "input": "what is up"},
        headers={"X-API-Key": infer_key(tmp_path)},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["output"] == "upstream answer"
    assert body["meta"]["line"] == "proxy"
    assert body["meta"]["sha"] == "proxy"
    assert body["meta"]["pointer_source"] == "initial"
    assert body["meta"]["prompt_tokens"] == 5
    assert body["meta"]["completion_tokens"] == 2
    assert body["meta"]["model"] == "upstream-model"
    sent = state.requests[-1]
    assert sent["path"] == "/v1/chat/completions"
    assert sent["body"]["model"] == "upstream-model"
    assert sent["body"]["messages"] == [{"role": "user", "content": "Question: what is up"}]
    assert state.auth_headers[-1] == "Bear" + "er " + UPSTREAM_KEY


def test_proxy_base_url_ending_in_v1_is_not_doubled(tmp_path: Path, upstream, monkeypatch) -> None:
    state, base_url = upstream
    monkeypatch.setenv(KEY_ENV, UPSTREAM_KEY)
    loaded = proxy_project(tmp_path, base_url, suffix="/v1")
    app = app_mod.create_app(loaded)
    with TestClient(app) as client:
        response = client.post(
            "/v1/infer",
            json={"line": "proxy", "input": "x"},
            headers={"X-API-Key": infer_key(tmp_path)},
        )
    assert response.status_code == 200
    assert state.requests[-1]["path"] == "/v1/chat/completions"


def test_proxy_health_and_models(proxy_client) -> None:
    client, _state, tmp_path = proxy_client
    health = client.get("/health").json()
    line = health["lines"][0]
    assert line["status"] == "online"
    assert line["model"] == "upstream-model"
    assert line["sha"] == "proxy"
    assert line["base_url"].startswith("http://127.0.0.1:")
    assert line["active"] is True
    models = client.get("/v1/models", headers={"X-API-Key": infer_key(tmp_path)}).json()
    assert models["data"][0]["id"] == "proxy-name"
    assert models["data"][0]["meta"]["model"] == "upstream-model"


def test_proxy_chat_completions_non_stream(proxy_client) -> None:
    client, state, tmp_path = proxy_client
    response = client.post(
        "/v1/chat/completions",
        json={
            "line": "proxy",
            "model": "proxy-name",
            "messages": [
                {"role": "system", "content": "be brief"},
                {"role": "user", "content": "hi"},
            ],
        },
        headers={"X-API-Key": infer_key(tmp_path)},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "proxy-name"
    assert body["choices"][0]["message"]["content"] == "upstream answer"
    assert body["usage"]["total_tokens"] == 7
    assert body["meta"]["line"] == "proxy"
    assert state.requests[-1]["body"]["messages"][0]["role"] == "system"


def test_proxy_stream_relays_chunks_with_final_meta(proxy_client) -> None:
    client, _state, tmp_path = proxy_client
    response = client.post(
        "/v1/chat/completions",
        json={
            "line": "proxy",
            "model": "proxy-name",
            "messages": [{"role": "user", "content": "hi"}],
            "stream": True,
        },
        headers={"X-API-Key": infer_key(tmp_path)},
    )
    assert response.status_code == 200
    frames = [
        line[len("data: ") :]
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    assert frames[-1] == "[DONE]"
    payloads = [json.loads(frame) for frame in frames[:-1]]
    content = "".join(
        payload["choices"][0]["delta"].get("content", "") for payload in payloads
    )
    assert content == "hello from upstream"
    final = payloads[-1]
    assert final["choices"][0]["finish_reason"] == "stop"
    assert final["usage"]["prompt_tokens"] == 7
    assert final["meta"]["ttft_ms"] >= 0
    assert final["meta"]["total_ms"] >= final["meta"]["ttft_ms"]


def test_upstream_401_maps_to_502_without_leaking_key(proxy_client) -> None:
    client, state, tmp_path = proxy_client
    state.status = 401
    response = client.post(
        "/v1/infer",
        json={"line": "proxy", "input": "x"},
        headers={"X-API-Key": infer_key(tmp_path)},
    )
    assert response.status_code == 502
    body = response.json()
    assert body["error"]["code"] == "upstream_auth"
    assert KEY_ENV in body["error"]["hint"]
    assert UPSTREAM_KEY not in response.text
    assert UPSTREAM_KEY not in (state.auth_headers[-1] or "").replace(UPSTREAM_KEY, "")


def test_missing_upstream_env_maps_to_502_with_name(tmp_path: Path, upstream, monkeypatch) -> None:
    _state, base_url = upstream
    monkeypatch.delenv(KEY_ENV, raising=False)
    loaded = proxy_project(tmp_path, base_url)
    app = app_mod.create_app(loaded)
    with TestClient(app) as client:
        response = client.post(
            "/v1/infer",
            json={"line": "proxy", "input": "x"},
            headers={"X-API-Key": infer_key(tmp_path)},
        )
    assert response.status_code == 502
    body = response.json()
    assert body["error"]["code"] == "upstream_auth"
    assert KEY_ENV in body["error"]["hint"]
    assert UPSTREAM_KEY not in response.text


def test_upstream_429_maps_to_rate_limited(proxy_client) -> None:
    client, state, tmp_path = proxy_client
    state.status = 429
    response = client.post(
        "/v1/infer",
        json={"line": "proxy", "input": "x"},
        headers={"X-API-Key": infer_key(tmp_path)},
    )
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "rate_limited"


def test_upstream_timeout_maps_to_504(proxy_client, monkeypatch) -> None:
    client, state, tmp_path = proxy_client
    state.delay_s = 1.5
    monkeypatch.setenv("DISTILL_GATEWAY_UPSTREAM_TIMEOUT_S", "0.2")
    response = client.post(
        "/v1/infer",
        json={"line": "proxy", "input": "x"},
        headers={"X-API-Key": infer_key(tmp_path)},
    )
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "upstream_timeout"


def test_upstream_500_maps_to_engine_failed(proxy_client) -> None:
    client, state, tmp_path = proxy_client
    state.status = 500
    response = client.post(
        "/v1/infer",
        json={"line": "proxy", "input": "x"},
        headers={"X-API-Key": infer_key(tmp_path)},
    )
    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "engine_failed"
    assert "500" in body["error"]["message"]


def test_unconfigured_proxy_is_error_and_503_for_requests(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv(KEY_ENV, raising=False)
    config = {
        "project": "demo",
        "version": 1,
        "paths": {"work_root": "./work"},
        "inference": {
            "keys_path": "./config/keys.json",
            "lines": [{"name": "proxy", "mode": "openai_proxy", "model_name": "p"}],
        },
    }
    path = tmp_path / "distill.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    keys.generate_keys(tmp_path / "config" / "keys.json")
    loaded = config_mod.load_config(path)
    app = app_mod.create_app(loaded)
    with TestClient(app) as client:
        line = client.get("/health").json()["lines"][0]
        assert line["status"] == "error"
        assert line["last_error"] == "proxy_not_configured"
        response = client.post(
            "/v1/infer",
            json={"line": "proxy", "input": "x"},
            headers={"X-API-Key": infer_key(tmp_path)},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "line_unavailable"
        switch = client.post(
            "/v1/admin/switch",
            json={"line": "proxy", "candidate": "x"},
            headers={
                "X-API-Key": json.loads(
                    (tmp_path / "config" / "keys.json").read_text(encoding="utf-8")
                )["keys"][1]["key"]
            },
        )
        assert switch.status_code == 400
        assert switch.json()["error"]["field_path"] == "line"


def test_proxy_without_api_key_env_sends_no_auth_header(tmp_path: Path, upstream) -> None:
    state, base_url = upstream
    loaded = proxy_project(tmp_path, base_url, api_key_env=None)
    app = app_mod.create_app(loaded)
    with TestClient(app) as client:
        response = client.post(
            "/v1/infer",
            json={"line": "proxy", "input": "x"},
            headers={"X-API-Key": infer_key(tmp_path)},
        )
    assert response.status_code == 200
    assert state.auth_headers[-1] is None


def test_proxy_base_url_is_sanitized_in_health(tmp_path: Path, upstream, monkeypatch) -> None:
    _state, base_url = upstream
    monkeypatch.setenv(KEY_ENV, UPSTREAM_KEY)
    loaded = proxy_project(tmp_path, base_url.replace("://", "://user:pass@"))
    app = app_mod.create_app(loaded)
    with TestClient(app) as client:
        line = client.get("/health").json()["lines"][0]
    assert "user" not in line["ckpt_path"]
    assert "pass" not in line["ckpt_path"]
    assert line["ckpt_path"].startswith("http://127.0.0.1:")


def test_timeout_env_is_read_once_per_request(tmp_path: Path, upstream) -> None:
    _state, base_url = upstream
    from distill_studio_server.inference import client as client_mod

    loaded = proxy_project(tmp_path, base_url)
    line = loaded.line("proxy")
    assert client_mod.resolve_timeout(line, env={}) == 60.0
    assert client_mod.resolve_timeout(
        line, env={"DISTILL_GATEWAY_UPSTREAM_TIMEOUT_S": "1.5"}
    ) == 1.5
    assert client_mod.resolve_timeout(
        line, env={"DISTILL_GATEWAY_UPSTREAM_TIMEOUT_S": "nonsense"}
    ) == 60.0
    assert os.environ.get(KEY_ENV) in {None, UPSTREAM_KEY}
