"""Evaluation through the local inference gateway (``eval.target: line``)."""

from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

import pytest
from conftest import TOY_PACK, ProviderServer, chat_completion

from distill_studio_pipeline.adapters.eval import line as line_target
from distill_studio_pipeline.cli import main
from distill_studio_pipeline.providers import ProviderError

# Deliberately not shaped like a provider key: the assertions prove this module
# keeps the value out of artifacts on its own, not because a redaction mask
# happened to match it.
KEY = "line-key-" + "k" * 24
OTHER_KEY = "admin-key-" + "a" * 24
SECOND_KEY = "line-key-" + "b" * 24
PREDICTION = json.dumps({"intent": "chitchat", "slots": {}})


def _gateway_completion(
    text: str, *, served: str = "toy-line-model", line: str = "local"
) -> dict[str, Any]:
    payload = chat_completion(text)
    payload["model"] = served
    payload["meta"] = {
        "line": line,
        "model": served,
        "sha": "sha-test",
        "ckpt_path": "ckpt-test",
        "pointer_source": "initial",
        "total_ms": 1.0,
    }
    return payload


def _error_envelope(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}, "request_id": "req-test"}


def _write_keys(
    tmp_path: Path,
    *,
    keys: list[dict[str, Any]] | None = None,
    mode: int = 0o600,
) -> Path:
    path = tmp_path / "config" / "keys.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "keys": keys
        if keys is not None
        else [
            # An admin-only key first: the infer key must be picked by scope,
            # and among infer keys the first one in file order wins.
            {"name": "admin", "key": OTHER_KEY, "scopes": ["admin"]},
            {"name": "infer", "key": KEY, "scopes": ["infer"]},
            {"name": "infer_second", "key": SECOND_KEY, "scopes": ["infer"]},
        ],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    path.chmod(mode)
    return path


def _project(
    tmp_path: Path,
    port: int,
    *,
    limit: int = 5,
    lines_block: str | None = None,
) -> Path:
    lines = lines_block
    if lines is None:
        lines = (
            "  lines:\n"
            "    - name: local\n"
            "      mode: mock\n"
            "      model_name: toy-line-model\n"
        )
    text = f"""\
project: line-eval
version: 1
paths:
  work_root: ./work
  domain_pack: {TOY_PACK}
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: eval, kind: builtin, judge: rule }}
  - {{ id: gate, kind: builtin, gates: [pass_rate] }}
  - {{ id: report, kind: builtin }}
gates:
  pass_rate: {{ metric: pass_rate, op: ">=", value: 0.0 }}
training:
  adapter: mock
  preset: qwen3.5-0.8b
eval:
  target: line
  params: {{ temperature: 0.0, max_tokens: 32 }}
  max_consecutive_errors: {limit}
inference:
  port: {port}
  keys_path: ./config/keys.json
{lines}service: {{ host: 127.0.0.1, port: 8427, static_dir: web/dist }}
"""
    path = tmp_path / "distill.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _freeze(capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(["data", "freeze", "--name", "toy-v1", "--source", "template:toy-nlu", "--json"])
        == 0
    )
    capsys.readouterr()


def _port_of(server: ProviderServer) -> int:
    return int(server.base_url.rsplit(":", 1)[1])


def _read_predictions(eval_dir: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in (eval_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ]


def _stage_error(payload: dict[str, Any]) -> dict[str, Any]:
    """The structured error, whichever envelope slot carries it for this exit code."""
    if payload.get("error"):
        return payload["error"]
    result = payload.get("data", {}).get("result", {})
    errors = result.get("errors") or [result.get("error") or {}]
    return errors[0]


def test_line_target_posts_to_the_gateway_and_records_the_served_model(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    provider_server.responder = lambda _request: (
        200,
        _gateway_completion(PREDICTION),
        {},
    )
    _project(tmp_path, _port_of(provider_server))
    _write_keys(tmp_path)
    _freeze(capsys)

    code = main(["run", "--run-id", "line-run", "--to", "eval", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0, payload
    eval_dir = tmp_path / "work" / "eval" / "line-run"
    summary = json.loads((eval_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["target"] == "line"
    assert summary["target_kind"] == "line"
    assert summary["model"] == "toy-line-model"
    assert summary["provider"] == "local"
    assert summary["suites"][0]["total"] == 30
    assert set(summary["latency_ms"]) == {"mean", "total"}
    assert summary["latency_ms"]["mean"] >= 0.0

    predictions = _read_predictions(eval_dir)
    assert len(predictions) == 30
    assert all(row["meta"]["target"] == "line" for row in predictions)
    assert all(row["predicted"] == PREDICTION for row in predictions)
    assert provider_server.calls == 30

    request = provider_server.requests[0]
    assert request["path"] == "/v1/chat/completions"
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    assert request["body"]["model"] == "toy-line-model"
    assert request["body"]["line"] == "local"
    assert request["body"]["temperature"] == 0.0
    assert request["body"]["max_tokens"] == 32
    roles = [message["role"] for message in request["body"]["messages"]]
    assert roles == ["system", "user"]


def test_line_target_falls_back_to_the_gateway_default_line_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_text = f"""\
project: line-eval
version: 1
paths: {{ work_root: ./work, domain_pack: {TOY_PACK} }}
stages: [{{ id: ingest, kind: builtin }}]
training: {{ adapter: mock, preset: qwen3.5-0.8b }}
eval: {{ target: line }}
inference: {{ port: 8440 }}
"""
    path = tmp_path / "distill.yaml"
    path.write_text(config_text, encoding="utf-8")

    from distill_studio_pipeline.config.models import Config
    from distill_studio_pipeline.config.validate import validate_path

    result = validate_path(str(path))
    assert result.ok, result.errors
    config = Config.model_validate(result.config)
    # The config model fills a default mock line, which is exactly the line the
    # gateway would pick for a request without ``line``.
    assert line_target.resolve_line(config) == ("default", "line-eval")


def test_gateway_error_envelopes_map_to_classified_provider_errors() -> None:
    cases = {
        "unauthorized": ("auth", 401),
        "forbidden": ("auth", 403),
        "upstream_auth": ("auth", 502),
        "rate_limited": ("rate_limit", 429),
        "upstream_timeout": ("timeout", 504),
        "line_unavailable": ("unavailable", 503),
        "engine_failed": ("unknown", 500),
        "invalid_value": ("invalid_response", 400),
        "not_found": ("invalid_response", 404),
    }
    for code, (kind, status) in cases.items():
        failure = line_target.classify_gateway_error(
            status, {"error": {"code": code, "message": "boom", "hint": "fix it"}}
        )
        assert failure.kind == kind, code
        assert failure.message == "boom"
    # An unknown code still classifies by HTTP status.
    failure = line_target.classify_gateway_error(503, {"error": {"code": "mystery"}})
    assert failure.kind == "unavailable"
    # A non-JSON body does not crash the classifier.
    failure = line_target.classify_gateway_error(500, None)
    assert failure.kind == "unknown"


def test_unauthorized_envelope_becomes_failed_predictions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    provider_server.responder = lambda _request: (
        401,
        _error_envelope("unauthorized", "unknown API key"),
        {},
    )
    _project(tmp_path, _port_of(provider_server), limit=2)
    _write_keys(tmp_path)
    _freeze(capsys)

    code = main(["run", "--run-id", "line-run", "--to", "eval", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 1, payload
    assert payload["error"]["code"] == "provider_consecutive_errors"
    assert "2 consecutive provider errors" in payload["error"]["message"]
    assert "auth" in payload["error"]["message"]
    rows = _read_predictions(tmp_path / "work" / "eval" / "line-run")
    assert len(rows) == 2
    assert all(row["meta"]["error"]["kind"] == "auth" for row in rows)
    assert all(row["status"] == "fail" for row in rows)


def test_line_unavailable_is_a_single_failed_prediction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    calls = {"count": 0}

    def responder(_request: Any):
        calls["count"] += 1
        if calls["count"] == 1:
            return 503, _error_envelope("line_unavailable", "line 'local' is starting"), {}
        return 200, _gateway_completion(PREDICTION), {}

    provider_server.responder = responder
    _project(tmp_path, _port_of(provider_server), limit=5)
    _write_keys(tmp_path)
    _freeze(capsys)

    code = main(["run", "--run-id", "line-run", "--to", "eval", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 0, payload
    rows = _read_predictions(tmp_path / "work" / "eval" / "line-run")
    assert len(rows) == 30
    failures = [row for row in rows if row["meta"].get("error")]
    assert len(failures) == 1
    assert failures[0]["meta"]["error"]["kind"] == "unavailable"
    assert failures[0]["score"] == 0.0


def test_missing_key_file_is_target_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path, 9, limit=2)
    _freeze(capsys)

    code = main(["run", "--run-id", "line-run", "--to", "eval", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 4, payload
    error = _stage_error(payload)
    assert error["code"] == "target_unavailable"
    assert "gateway --init-keys" in error["hint"]
    assert not (tmp_path / "work" / "eval" / "line-run" / "predictions.jsonl").exists()


def test_key_file_without_an_infer_scope_is_target_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path, 9, limit=2)
    _write_keys(
        tmp_path, keys=[{"name": "admin", "key": OTHER_KEY, "scopes": ["admin"]}]
    )
    _freeze(capsys)

    code = main(["run", "--run-id", "line-run", "--to", "eval", "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert code == 4, payload
    error = _stage_error(payload)
    assert error["code"] == "target_unavailable"
    assert "infer" in error["message"]
    assert OTHER_KEY not in json.dumps(payload)


def test_unreachable_gateway_is_classified_without_leaking_the_key(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = int(probe.getsockname()[1])
    _project(tmp_path, free_port, limit=2)
    _write_keys(tmp_path)
    _freeze(capsys)

    code = main(["run", "--run-id", "line-run", "--to", "eval", "--json"])
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert code == 1, payload
    assert payload["error"]["code"] == "provider_consecutive_errors"
    assert "network" in payload["error"]["message"]
    assert KEY not in captured.out and KEY not in captured.err
    rows = _read_predictions(tmp_path / "work" / "eval" / "line-run")
    assert all(row["meta"]["error"]["kind"] == "network" for row in rows)


def test_the_infer_key_never_reaches_artifacts_or_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    provider_server.responder = lambda _request: (200, _gateway_completion(PREDICTION), {})
    _project(tmp_path, _port_of(provider_server))
    _write_keys(tmp_path)
    _freeze(capsys)

    code = main(["run", "--run-id", "line-run", "--to", "eval", "--json"])
    captured = capsys.readouterr()
    assert code == 0, captured.out
    assert KEY not in captured.out
    assert KEY not in captured.err
    for path in (tmp_path / "work").rglob("*"):
        if path.is_file():
            assert KEY.encode() not in path.read_bytes(), path


def test_line_client_never_reprs_the_key() -> None:
    client = line_target.LineClient(
        base_url="http://127.0.0.1:9",
        line="local",
        model="m",
        key=KEY,
    )
    assert KEY not in repr(client)


def test_gateway_failure_text_is_redacted(monkeypatch: pytest.MonkeyPatch) -> None:
    client = line_target.LineClient(
        base_url="http://127.0.0.1:9", line="local", model="m", key=KEY
    )
    error = client._provider_error(
        "auth",
        f"the gateway echoed {KEY} back",
        hint="rotate the key",
        status_code=401,
    )
    assert isinstance(error, ProviderError)
    assert KEY not in error.message
    assert error.kind == "auth"
