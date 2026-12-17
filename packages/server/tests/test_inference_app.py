"""HTTP contract tests: auth, error envelopes, CORS, mock line, admin ops."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from distill_studio_server.inference import app as app_mod
from distill_studio_server.inference import config as config_mod
from distill_studio_server.inference import keys

MOCK_CONFIG = {
    "project": "demo",
    "version": 1,
    "paths": {"work_root": "./work"},
    "stages": [{"id": "ingest", "kind": "builtin"}],
    "training": {"adapter": "mock"},
    "inference": {
        "port": 18440,
        "control_port": 18443,
        "keys_path": "./config/keys.json",
        "cors_origins": ["http://localhost:8427"],
        "lines": [
            {
                "name": "default",
                "mode": "mock",
                "model_name": "demo",
                "prompt_template": "Q: {query}",
            },
            {
                "name": "second",
                "mode": "mock",
                "model_name": "demo-2",
                "defaults": {"temperature": 0.5, "max_tokens": 32},
            },
        ],
    },
}


def write_project(tmp_path: Path, config: dict | None = None) -> Path:
    path = tmp_path / "distill.yaml"
    path.write_text(yaml.safe_dump(config or MOCK_CONFIG), encoding="utf-8")
    return path


def auth_headers(key: str) -> dict[str, str]:
    return {"Authorization": "Bear" + "er " + key}


def read_keys(tmp_path: Path) -> dict[str, str]:
    raw = json.loads((tmp_path / "config" / "keys.json").read_text(encoding="utf-8"))
    return {entry["name"]: entry["key"] for entry in raw["keys"]}


@pytest.fixture()
def gateway(tmp_path: Path) -> tuple[TestClient, config_mod.LoadedConfig, dict[str, str]]:
    keys.generate_keys(tmp_path / "config" / "keys.json")
    loaded = config_mod.load_config(write_project(tmp_path))
    app = app_mod.create_app(loaded)
    with TestClient(app) as client:
        yield client, loaded, read_keys(tmp_path)


def _infer(client: TestClient, headers: dict[str, str], **body: object) -> object:
    payload = {"line": "default", "input": "hello", **body}
    return client.post("/v1/infer", json=payload, headers=headers)


# ------------------------------------------------------------------ health ---


def test_health_is_public_and_describes_lines(gateway) -> None:
    client, _loaded, _keys_by_name = gateway
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.0.1"
    assert [line["name"] for line in body["lines"]] == ["default", "second"]
    line = body["lines"][0]
    for key in (
        "name",
        "mode",
        "status",
        "model",
        "model_name",
        "sha",
        "ckpt_path",
        "pointer_source",
        "defaults",
        "detail",
        "last_error",
        "auto_update",
        "last_switch_at",
        "candidates_count",
        "active",
    ):
        assert key in line
    assert line["status"] == "online"
    assert line["sha"] == "mock"
    assert line["ckpt_path"] == "mock"
    assert line["pointer_source"] == "initial"
    assert line["defaults"] == {
        "temperature": 0.0,
        "top_p": 1.0,
        "max_tokens": 256,
        "system_prompt": "",
    }
    assert line["active"] is True
    assert line["last_switch_at"] is None


# -------------------------------------------------------------------- auth ---


def test_missing_key_file_is_401_with_hint(tmp_path: Path) -> None:
    loaded = config_mod.load_config(write_project(tmp_path))
    app = app_mod.create_app(loaded)
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        response = client.get("/v1/models")
    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "unauthorized"
    assert "init-keys" in body["error"]["hint"]
    assert body["request_id"]
    assert response.headers["x-request-id"] == body["request_id"]


def test_unknown_key_is_401(gateway) -> None:
    client, _loaded, _keys_by_name = gateway
    response = client.get("/v1/models", headers=auth_headers("n" * 40))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_non_ascii_api_key_is_401_envelope(gateway) -> None:
    client, _loaded, _keys_by_name = gateway
    # httpx only sends non-ASCII header values as raw bytes, which is exactly
    # what a hostile client can put on the wire; Starlette decodes them as
    # latin-1, so the store still sees non-ASCII str values.
    encoded = "\u00e9".encode("utf-8")
    for headers in (
        {b"Authorization": ("Bear" + "er ").encode("ascii") + encoded * 4},
        {b"X-API-Key": encoded * 40},
    ):
        response = client.get("/v1/models", headers=headers)
        assert response.status_code == 401
        body = response.json()
        assert body["error"]["code"] == "unauthorized"
        assert body["request_id"] == response.headers["x-request-id"]


def test_infer_key_cannot_use_admin_routes(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.post(
        "/v1/admin/switch",
        json={"line": "default", "candidate": "x"},
        headers=auth_headers(keys_by_name["infer"]),
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_admin_key_can_use_every_route(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.get("/v1/models", headers=auth_headers(keys_by_name["admin"]))
    assert response.status_code == 200


def test_client_request_id_is_echoed_and_invalid_one_replaced(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.get(
        "/v1/models",
        headers={**auth_headers(keys_by_name["infer"]), "X-Request-Id": "trace.1_ok"},
    )
    assert response.headers["x-request-id"] == "trace.1_ok"
    invalid = client.get(
        "/v1/models",
        headers={**auth_headers(keys_by_name["infer"]), "X-Request-Id": "bad value!"},
    )
    assert invalid.headers["x-request-id"] != "bad value!"
    assert invalid.headers["x-request-id"].startswith("req-")


# ------------------------------------------------------------------ errors ---


def test_unknown_path_is_404_envelope(gateway) -> None:
    client, _loaded, _keys_by_name = gateway
    response = client.get("/v1/nope")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "not_found"
    assert body["request_id"] == response.headers["x-request-id"]


def test_wrong_method_is_405_envelope(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.get("/v1/infer", headers=auth_headers(keys_by_name["infer"]))
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "invalid_value"
    assert "method" in response.json()["error"]["message"].lower()


def test_malformed_json_is_400_invalid_value(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.post(
        "/v1/infer",
        content=b"{not json",
        headers={**auth_headers(keys_by_name["infer"]), "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_value"
    assert response.json()["error"]["field_path"] == "body"


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"line": "missing", "input": "x"}, "line"),
        ({"line": "default"}, "input"),
        ({"line": "default", "input": 3}, "input"),
        ({"line": "default", "input": "x", "temperature": 2.5}, "temperature"),
        ({"line": "default", "input": "x", "temperature": True}, "temperature"),
        ({"line": "default", "input": "x", "top_p": 0}, "top_p"),
        ({"line": "default", "input": "x", "max_tokens": 0}, "max_tokens"),
        ({"line": "default", "input": "x", "max_tokens": "3"}, "max_tokens"),
        ({"line": "default", "input": "x", "system_prompt": 42}, "system_prompt"),
        ({"line": "default", "input": "x", "model": "other"}, "model"),
    ],
)
def test_infer_validation_errors(gateway, payload: dict, field: str) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.post("/v1/infer", json=payload, headers=auth_headers(keys_by_name["infer"]))
    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "invalid_value"
    assert body["error"]["field_path"] == field


def test_internal_error_is_500_without_traceback(tmp_path: Path) -> None:
    keys.generate_keys(tmp_path / "config" / "keys.json")
    loaded = config_mod.load_config(write_project(tmp_path))
    app = app_mod.create_app(loaded)
    with TestClient(app, raise_server_exceptions=False) as client:
        runtime = app.state.gateway.lines["default"]
        runtime.adapter.complete = _explode
        response = client.post(
            "/v1/chat/completions",
            json={"model": "demo", "messages": [{"role": "user", "content": "hi"}]},
            headers=auth_headers(read_keys(tmp_path)["infer"]),
        )
    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "engine_failed"
    assert "Traceback" not in response.text


def _explode(*_args: object, **_kwargs: object) -> None:
    raise RuntimeError("boom with a secret " + "k" * 40)


# -------------------------------------------------------------------- mock ---


def test_models_lists_lines_with_meta(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.get("/v1/models", headers=auth_headers(keys_by_name["infer"]))
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "list"
    ids = [entry["id"] for entry in body["data"]]
    assert ids == ["demo", "demo-2"]
    entry = body["data"][0]
    assert entry["object"] == "model"
    assert entry["owned_by"] == "distill-studio"
    assert isinstance(entry["created"], int)
    assert entry["meta"]["line"] == "default"
    assert entry["meta"]["sha"] == "mock"
    assert entry["meta"]["pointer_source"] == "initial"


def test_mock_infer_is_deterministic_with_full_meta(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    first = _infer(client, auth_headers(keys_by_name["infer"]), input="hello {braces}")
    second = _infer(client, auth_headers(keys_by_name["infer"]), input="hello {braces}")
    assert first.status_code == 200
    body = first.json()
    assert body["output"] == {"echo": "hello {braces}", "line": "default", "model": "demo"}
    meta = body["meta"]
    for key in (
        "line",
        "model",
        "sha",
        "ckpt_path",
        "pointer_source",
        "prompt_tokens",
        "completion_tokens",
        "finish_reason",
        "sampling",
        "ttft_ms",
        "total_ms",
    ):
        assert key in meta
    assert meta["sampling"] == {"temperature": 0.0, "top_p": 1.0, "max_tokens": 256}
    assert meta["prompt_tokens"] >= 1
    assert meta["completion_tokens"] >= 1
    assert meta["finish_reason"] == "stop"
    assert meta["ttft_ms"] >= 0
    assert meta["total_ms"] >= 0
    assert second.json()["output"] == body["output"]
    assert first.headers["x-request-id"]


def test_mock_infer_prefers_first_line_and_uses_defaults(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.post(
        "/v1/infer", json={"input": "x"}, headers=auth_headers(keys_by_name["infer"])
    )
    assert response.status_code == 200
    assert response.json()["meta"]["line"] == "default"
    second = client.post(
        "/v1/infer",
        json={"line": "second", "input": "x"},
        headers=auth_headers(keys_by_name["infer"]),
    )
    assert second.status_code == 200
    assert second.json()["meta"]["sampling"]["temperature"] == 0.5
    assert second.json()["meta"]["sampling"]["max_tokens"] == 32


def test_chat_completions_non_stream(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "demo",
            "messages": [{"role": "user", "content": "hello there"}],
        },
        headers=auth_headers(keys_by_name["infer"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["id"].startswith("chatcmpl-")
    assert body["object"] == "chat.completion"
    assert body["model"] == "demo"
    choice = body["choices"][0]
    assert choice["message"]["role"] == "assistant"
    assert choice["message"]["content"] == "mock response from demo (line default): hello there"
    assert choice["finish_reason"] == "stop"
    assert body["usage"]["total_tokens"] == (
        body["usage"]["prompt_tokens"] + body["usage"]["completion_tokens"]
    )
    assert body["meta"]["line"] == "default"


def test_chat_stream_emits_chunks_final_usage_and_done(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.post(
        "/v1/chat/completions",
        json={
            "model": "demo",
            "messages": [{"role": "user", "content": "stream please"}],
            "stream": True,
            "max_tokens": 16,
        },
        headers=auth_headers(keys_by_name["infer"]),
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    frames = [
        line[len("data: ") :]
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    assert frames[-1] == "[DONE]"
    payloads = [json.loads(frame) for frame in frames[:-1]]
    assert all(frame["object"] == "chat.completion.chunk" for frame in payloads)
    content = "".join(
        frame["choices"][0]["delta"].get("content", "")
        for frame in payloads
        if frame["choices"][0]["delta"].get("content")
    )
    assert content == "mock response from demo (line default): stream please"
    final = payloads[-1]
    assert final["choices"][0]["finish_reason"] == "stop"
    assert final["usage"]["prompt_tokens"] >= 1
    assert final["meta"]["ttft_ms"] >= 0
    assert final["meta"]["total_ms"] >= final["meta"]["ttft_ms"]
    assert final["id"].startswith("chatcmpl-")


def test_chat_mid_stream_error_ends_with_done_and_no_success_tail(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    runtime = client.app.state.gateway.runtime("default")

    class BrokenAdapter:
        model_name = "demo"

        def stream(self, _messages, _sampling):
            yield app_mod.adapters.StreamEvent(content="partial ")
            raise app_mod.errors.GatewayError("engine_failed", "upstream fell over")

    original = runtime.adapter
    runtime.adapter = BrokenAdapter()
    try:
        response = client.post(
            "/v1/chat/completions",
            json={
                "line": "default",
                "model": "demo",
                "messages": [{"role": "user", "content": "hi"}],
                "stream": True,
            },
            headers=auth_headers(keys_by_name["infer"]),
        )
    finally:
        runtime.adapter = original
    assert response.status_code == 200
    frames = [
        line[len("data: ") :]
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    assert frames[-1] == "[DONE]"
    payloads = [json.loads(frame) for frame in frames[:-1]]
    assert payloads[0]["choices"][0]["delta"]["content"] == "partial "
    assert payloads[-1]["error"]["code"] == "engine_failed"
    assert all("usage" not in payload and "meta" not in payload for payload in payloads)
    assert not any(
        payload.get("choices", [{}])[0].get("finish_reason") == "stop"
        for payload in payloads
        if "error" not in payload
    )


def test_chat_requires_model_and_valid_messages(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    headers = auth_headers(keys_by_name["infer"])
    missing = client.post(
        "/v1/chat/completions",
        json={"messages": [{"role": "user", "content": "x"}]},
        headers=headers,
    )
    assert missing.status_code == 400
    assert missing.json()["error"]["field_path"] == "model"
    bad_messages = client.post(
        "/v1/chat/completions",
        json={"model": "demo", "messages": []},
        headers=headers,
    )
    assert bad_messages.status_code == 400
    assert bad_messages.json()["error"]["field_path"] == "messages"
    bad_role = client.post(
        "/v1/chat/completions",
        json={"model": "demo", "messages": [{"role": "root", "content": "x"}]},
        headers=headers,
    )
    assert bad_role.status_code == 400
    assert bad_role.json()["error"]["field_path"].startswith("messages")
    bad_stream = client.post(
        "/v1/chat/completions",
        json={
            "model": "demo",
            "messages": [{"role": "user", "content": "x"}],
            "stream": "yes",
        },
        headers=headers,
    )
    assert bad_stream.status_code == 400
    assert bad_stream.json()["error"]["field_path"] == "stream"


# -------------------------------------------------------------------- CORS ---


def test_cors_allows_configured_origin_only(gateway) -> None:
    client, _loaded, _keys_by_name = gateway
    allowed = client.options(
        "/v1/infer",
        headers={
            "Origin": "http://localhost:8427",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:8427"
    assert "access-control-allow-credentials" not in allowed.headers
    denied = client.options(
        "/v1/infer",
        headers={
            "Origin": "http://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert "access-control-allow-origin" not in denied.headers


def test_wildcard_origin_never_enables_credentials(tmp_path: Path) -> None:
    keys.generate_keys(tmp_path / "config" / "keys.json")
    config = json.loads(json.dumps(MOCK_CONFIG))
    config["inference"]["cors_origins"] = ["*"]
    loaded = config_mod.load_config(write_project(tmp_path, config))
    app = app_mod.create_app(loaded)
    with TestClient(app) as client:
        response = client.options(
            "/v1/infer",
            headers={
                "Origin": "http://localhost:8427",
                "Access-Control-Request-Method": "POST",
            },
        )
    assert response.headers.get("access-control-allow-origin") in {"*", "http://localhost:8427"}
    assert "access-control-allow-credentials" not in response.headers


# ------------------------------------------------------------------ admin ---


def test_admin_switch_mock_changes_model_everywhere(gateway) -> None:
    client, loaded, keys_by_name = gateway
    headers = auth_headers(keys_by_name["admin"])
    response = client.post(
        "/v1/admin/switch",
        json={"line": "default", "candidate": "demo-v2"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json() == {
        "ok": True,
        "line": "default",
        "model": "demo-v2",
        "sha": "mock",
        "ckpt_path": "mock",
        "pointer_source": "manual",
        "rolled_back": False,
    }
    health = client.get("/health").json()
    default = next(line for line in health["lines"] if line["name"] == "default")
    assert default["model"] == "demo-v2"
    assert default["pointer_source"] == "manual"
    models = client.get("/v1/models", headers=auth_headers(keys_by_name["infer"])).json()
    assert models["data"][0]["id"] == "demo-v2"
    assert models["data"][0]["meta"]["model"] == "demo-v2"
    infer = client.post(
        "/v1/infer",
        json={"line": "default", "input": "x", "model": "demo-v2"},
        headers=auth_headers(keys_by_name["infer"]),
    )
    assert infer.status_code == 200
    assert infer.json()["output"]["model"] == "demo-v2"
    pointer = json.loads(
        (loaded.work_root / "inference" / "default" / "pointer.json").read_text(encoding="utf-8")
    )
    assert pointer["source"] == "manual"
    assert pointer["model"] == "demo-v2"


def test_admin_switch_mock_requires_a_candidate(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.post(
        "/v1/admin/switch",
        json={"line": "default"},
        headers=auth_headers(keys_by_name["admin"]),
    )
    assert response.status_code == 400
    assert response.json()["error"]["field_path"] == "candidate"


def test_admin_auto_update_toggle_writes_file(gateway) -> None:
    client, loaded, keys_by_name = gateway
    headers = auth_headers(keys_by_name["admin"])
    response = client.post(
        "/v1/admin/auto-update",
        json={"line": "default", "enabled": True},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "line": "default", "auto_update": True}
    payload = json.loads(
        (
            loaded.work_root / "inference" / "default" / "auto-update.json"
        ).read_text(encoding="utf-8")
    )
    assert payload["enabled"] is True
    assert payload["updated_at"].endswith("Z")
    bad = client.post(
        "/v1/admin/auto-update",
        json={"line": "default", "enabled": "yes"},
        headers=headers,
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["field_path"] == "enabled"


def test_admin_reload_switches_to_the_new_keys_path(gateway, tmp_path: Path) -> None:
    client, _loaded, keys_by_name = gateway
    moved = tmp_path / "config" / "moved-keys.json"
    keys.generate_keys(moved)
    moved_keys = json.loads(moved.read_text(encoding="utf-8"))["keys"]
    new_infer = moved_keys[0]["key"]
    new_admin = moved_keys[1]["key"]

    config = dict(MOCK_CONFIG)
    config["inference"] = {
        **MOCK_CONFIG["inference"],
        "keys_path": "./config/moved-keys.json",
    }
    write_project(tmp_path, config)

    response = client.post(
        "/v1/admin/reload",
        json={"line": "default"},
        headers=auth_headers(keys_by_name["admin"]),
    )
    assert response.status_code == 200
    assert client.get("/v1/models", headers=auth_headers(new_infer)).status_code == 200
    assert client.get("/v1/models", headers=auth_headers(keys_by_name["infer"])).status_code == 401
    admin = client.post(
        "/v1/admin/reload",
        json={"line": "default"},
        headers=auth_headers(new_admin),
    )
    assert admin.status_code == 200


def test_admin_reload_rebuilds_a_mock_line(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    response = client.post(
        "/v1/admin/reload",
        json={"line": "default"},
        headers=auth_headers(keys_by_name["admin"]),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["line"] == "default"
    assert body["sha"] == "mock"


# -------------------------------------------------------------- concurrency --


def test_concurrent_mock_infer_requests(gateway) -> None:
    client, _loaded, keys_by_name = gateway
    headers = auth_headers(keys_by_name["infer"])

    def call(index: int) -> int:
        response = client.post(
            "/v1/infer", json={"line": "default", "input": f"q{index}"}, headers=headers
        )
        assert response.json()["output"]["echo"] == f"q{index}"
        return response.status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(call, range(16)))
    assert statuses == [200] * 16


# --------------------------------------------------------- no supervisor -----


def test_no_supervisor_reports_unknown_vllm_without_managing(tmp_path: Path) -> None:
    keys.generate_keys(tmp_path / "config" / "keys.json")
    config = json.loads(json.dumps(MOCK_CONFIG))
    (tmp_path / "ckpts").mkdir()
    config["inference"]["lines"] = [
        {
            "name": "engine",
            "mode": "vllm",
            "model_name": "demo",
            "vllm_port": 18441,
            "ckpt_root": "./ckpts",
        }
    ]
    loaded = config_mod.load_config(write_project(tmp_path, config))
    app = app_mod.create_app(loaded, supervisor_disabled=True)
    with TestClient(app) as client:
        health = client.get("/health").json()
    line = health["lines"][0]
    assert line["status"] == "unknown"
    assert line["detail"] == "supervisor disabled"
    infer = client.post(
        "/v1/infer",
        json={"line": "engine", "input": "x"},
        headers=auth_headers(read_keys(tmp_path)["infer"]),
    )
    assert infer.status_code == 503
    assert infer.json()["error"]["code"] == "line_unavailable"
