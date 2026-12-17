"""Same-origin Playground proxy: forwarding contract and its security rules.

A plain threaded ``http.server`` stands in for the gateway on loopback. It
records what arrived so the tests can prove the body and credential headers are
forwarded unchanged, and it answers with the exact status/envelope a real
gateway produces for 401/403/422/500. The infer key used here is assembled at
runtime so no credential shape is written literally.
"""

from __future__ import annotations

import json
import logging
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from support import Project

from distill_studio_server.authorization import LocalAuthorizer
from distill_studio_server.configgen import _merge_service_document
from distill_studio_server.inference import config as inference_config
from distill_studio_server.settings import ProjectContext

INFER_KEY = "-".join(["infer", "scope", "synthetic"]) + "-0" * 6
FORWARDED = "/v1/chat/completions"


class GatewayState:
    """What the fake gateway received plus how it should answer."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.status = 200
        self.payload: dict[str, Any] = {}
        self.request_id = "req-proxy-0001"


class _Handler(BaseHTTPRequestHandler):
    state: GatewayState

    def log_message(self, *args: object) -> None:  # noqa: D401 - silence test output
        return

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length else b""
        self.state.calls.append(
            {
                "path": self.path,
                "body": raw,
                "authorization": self.headers.get("Authorization"),
                "api_key": self.headers.get("X-API-Key"),
            }
        )
        payload = json.dumps(self.state.payload).encode()
        self.send_response(self.state.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("X-Request-Id", self.state.request_id)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture()
def gateway() -> Any:
    state = GatewayState()
    handler = type("_BoundHandler", (_Handler,), {"state": state})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _client(make_client: Any, base: str, **kwargs: Any) -> TestClient:
    environ = {"DISTILL_STUDIO_GATEWAY_BASE": base}
    environ.update(kwargs.pop("environ", {}))
    return make_client(environ=environ, **kwargs)


def _body() -> dict[str, Any]:
    return {
        "model": "demo-model",
        "messages": [{"role": "user", "content": "hello"}],
        "temperature": 0.2,
    }


def test_chat_success_is_forwarded_verbatim(
    project: Project, make_client: Any, gateway: Any
) -> None:
    state, base = gateway
    state.payload = {"choices": [{"message": {"role": "assistant", "content": "hi"}}]}
    client = _client(make_client, base)
    body = _body()

    response = client.post(
        "/api/inference/proxy/v1/chat/completions",
        json=body,
        headers={"Authorization": f"Bearer {INFER_KEY}"},
    )

    assert response.status_code == 200
    assert response.json() == state.payload
    assert response.headers["X-Request-Id"] == state.request_id
    assert len(state.calls) == 1
    call = state.calls[0]
    assert call["path"] == FORWARDED
    assert json.loads(call["body"]) == body
    assert call["authorization"] == f"Bearer {INFER_KEY}"


def test_infer_accepts_the_x_api_key_header(
    project: Project, make_client: Any, gateway: Any
) -> None:
    state, base = gateway
    state.payload = {"output": "single-output", "line": "default"}
    client = _client(make_client, base)

    response = client.post(
        "/api/inference/proxy/v1/infer",
        json={"input": "hello"},
        headers={"X-API-Key": INFER_KEY},
    )

    assert response.status_code == 200
    assert response.json()["output"] == "single-output"
    assert state.calls[0]["path"] == "/v1/infer"
    assert state.calls[0]["api_key"] == INFER_KEY


@pytest.mark.parametrize(
    ("status", "code"),
    [(401, "unauthorized"), (403, "forbidden"), (422, "invalid_value"), (500, "engine_failed")],
)
def test_error_status_and_envelope_are_passed_through(
    project: Project, make_client: Any, gateway: Any, status: int, code: str
) -> None:
    state, base = gateway
    state.status = status
    state.payload = {"error": {"code": code, "message": "gateway said no", "hint": "fix it"}}
    client = _client(make_client, base)

    response = client.post(
        "/api/inference/proxy/v1/infer",
        json={"input": "hello"},
        headers={"Authorization": f"Bearer {INFER_KEY}"},
    )

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["message"] == "gateway said no"
    assert response.headers["X-Request-Id"] == state.request_id


@pytest.mark.parametrize(
    "path",
    [
        "/api/inference/proxy/v1/admin/switch",
        "/api/inference/proxy/v1/admin/reload",
        "/api/inference/proxy/v1/infer/../admin/switch",
        "/api/inference/proxy/v1/infer/",
        "/api/inference/proxy/v1/models",
    ],
)
def test_admin_and_unknown_paths_are_never_forwarded(
    project: Project, make_client: Any, gateway: Any, path: str
) -> None:
    state, base = gateway
    client = _client(make_client, base)

    response = client.post(path, json={"input": "hello"})

    assert response.status_code in {404, 405}
    assert state.calls == []


def test_unreachable_gateway_returns_a_readable_502(
    project: Project, make_client: Any
) -> None:
    # Port 9 (discard) on loopback refuses connections on every platform.
    client = _client(make_client, "http://127.0.0.1:9")

    response = client.post(
        "/api/inference/proxy/v1/chat/completions",
        json=_body(),
        headers={"Authorization": f"Bearer {INFER_KEY}"},
    )

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "gateway_unreachable"
    assert "gateway" in error["hint"]
    assert INFER_KEY not in response.text


def test_the_infer_key_never_reaches_the_log(
    project: Project, make_client: Any, gateway: Any, caplog: pytest.LogCaptureFixture
) -> None:
    state, base = gateway
    state.payload = {"choices": [{"message": {"content": "hi"}}]}
    client = _client(make_client, base)

    with caplog.at_level(logging.DEBUG, logger="distill_studio_server"):
        ok = client.post(
            "/api/inference/proxy/v1/chat/completions",
            json=_body(),
            headers={"Authorization": f"Bearer {INFER_KEY}"},
        )
        state.status = 401
        state.payload = {"error": {"code": "unauthorized", "message": "unknown API key"}}
        denied = client.post(
            "/api/inference/proxy/v1/chat/completions",
            json=_body(),
            headers={"Authorization": f"Bearer {INFER_KEY}"},
        )

    assert ok.status_code == 200
    assert denied.status_code == 401
    assert INFER_KEY not in caplog.text
    assert INFER_KEY not in denied.text


def test_the_proxy_reuses_the_studio_authorizer(
    project: Project, make_client: Any, gateway: Any
) -> None:
    """A Studio token, when configured, gates the proxy like every other route."""
    state, base = gateway
    state.payload = {"output": "ok"}
    client = _client(make_client, base, authorizer=LocalAuthorizer(token="studio-token"))

    denied = client.post(
        "/api/inference/proxy/v1/infer",
        json={"input": "hello"},
        headers={"Authorization": f"Bearer {INFER_KEY}"},
    )

    assert denied.status_code == 401
    assert state.calls == []


def test_cors_defaults_cover_both_studio_origins() -> None:
    expected = ["http://127.0.0.1:8427", "http://localhost:8427"]
    gateway_config = inference_config.InferenceConfig()
    assert gateway_config.cors_origins == expected

    context = ProjectContext.__new__(ProjectContext)
    context.raw = {"service": {"port": 8427}}
    context.environ = {}
    context.config = None
    document = _merge_service_document(context, {"name": "default", "mode": "mock"})
    assert document["inference"]["cors_origins"] == [
        "http://127.0.0.1:8427",
        "http://localhost:8427",
    ]


def test_cors_settings_mirror_the_configured_origins() -> None:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "distill.yaml"
        path.write_text(
            yaml.safe_dump(
                {
                    "project": "cors-sample",
                    "version": 1,
                    "paths": {"work_root": "./work"},
                    "stages": [{"id": "ingest", "kind": "builtin"}],
                    "training": {"adapter": "mock"},
                    "eval": {"target": "mock"},
                    "inference": {
                        "lines": [{"name": "default", "mode": "mock", "model_name": "demo"}]
                    },
                }
            ),
            encoding="utf-8",
        )
        loaded = inference_config.parse_config(
            path, yaml.safe_load(path.read_text(encoding="utf-8"))
        )

    settings = inference_config.cors_settings(loaded.inference)
    assert settings["allow_origins"] == ["http://127.0.0.1:8427", "http://localhost:8427"]
    assert settings["allow_credentials"] is False
    assert "X-Request-Id" in settings["expose_headers"]
