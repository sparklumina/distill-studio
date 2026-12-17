"""Cloud evaluation through an ``eval_target`` provider."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from conftest import TOY_PACK, ProviderServer, chat_completion

from distill_studio_pipeline.cli import main

KEY = "sk-" + "e" * 24
PREDICTION = json.dumps({"intent": "chitchat", "slots": {}})


def _project(
    tmp_path: Path,
    server: ProviderServer | None,
    *,
    timeout_s: float = 5,
    limit: int = 5,
    extra_provider: bool = False,
) -> Path:
    providers = "  providers: []\n"
    if server is not None:
        providers = (
            "  providers:\n"
            "    - name: cloud_eval\n"
            f"      base_url: {server.base_url}/v1\n"
            "      api_key_env: EVAL_API_KEY\n"
            "      model: example-eval\n"
            f"      timeout_s: {timeout_s}\n"
            "      concurrency: 2\n"
            "      roles: [eval_target]\n"
        )
        if extra_provider:
            providers += (
                "    - name: cloud_eval_second\n"
                f"      base_url: {server.base_url}/v1\n"
                "      api_key_env: EVAL_API_KEY\n"
                "      model: second-eval\n"
                "      timeout_s: 5\n"
                "      concurrency: 2\n"
                "      roles: [eval_target]\n"
            )
    text = f"""\
project: cloud-eval
version: 1
paths:
  work_root: ./work
  domain_pack: {TOY_PACK}
models:
{providers}stages:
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
  target: openai_proxy
  params: {{ temperature: 0.0, max_tokens: 64 }}
  max_consecutive_errors: {limit}
inference:
  lines:
    - name: default
      mode: mock
      model_name: demo
      prompt_template: "{{query}}"
service: {{ host: 127.0.0.1, port: 8427, static_dir: web/dist }}
"""
    path = tmp_path / "distill.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _envelope(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out)


def _freeze(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(
        ["data", "freeze", "--name", "toy-v1", "--source", "template:toy-nlu", "--json"]
    ) == 0
    capsys.readouterr()


def test_cloud_eval_records_target_provider_model_latency_and_tokens(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EVAL_API_KEY", KEY)
    provider_server.responder = lambda _request: (200, chat_completion(PREDICTION), {})
    _project(tmp_path, provider_server)
    _freeze(capsys)

    code = main(["run", "--run-id", "cloud-run", "--to", "eval", "--json"])
    payload = _envelope(capsys)

    assert code == 0, payload
    run_id = payload["data"]["run_id"]
    eval_dir = tmp_path / "work" / "eval" / run_id
    summary = json.loads((eval_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["target"] == "openai_proxy"
    assert summary["target_kind"] == "cloud"
    assert summary["provider"] == "cloud_eval"
    assert summary["model"] == "example-eval"
    assert summary["suites"][0]["total"] == 30
    assert set(summary["latency_ms"]) == {"mean", "total"}
    assert summary["latency_ms"]["total"] >= summary["latency_ms"]["mean"] > 0
    predictions = [
        json.loads(line)
        for line in (eval_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(predictions) == 30
    assert all(row["meta"]["target"] == "openai_proxy" for row in predictions)
    assert all(row["predicted"] == PREDICTION for row in predictions)
    assert provider_server.calls == 30
    request = provider_server.requests[0]
    assert request["path"] == "/v1/chat/completions"
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    assert request["body"]["temperature"] == 0.0
    assert request["body"]["max_tokens"] == 64
    # The system/user prompts come from the domain pack; the answer is not sent.
    contents = [message["content"] for message in request["body"]["messages"]]
    roles = [message["role"] for message in request["body"]["messages"]]
    assert len(contents) == 2
    assert roles == ["system", "user"]
    evals = _sqlite_rows(tmp_path / "work" / "state.sqlite")
    assert evals["cloud"][0] == 1


def _sqlite_rows(path: Path) -> dict[str, list[Any]]:
    import sqlite3

    with sqlite3.connect(path) as conn:
        rows = conn.execute(
            "SELECT target_kind, count(*) FROM evals GROUP BY target_kind"
        ).fetchall()
    grouped: dict[str, list[Any]] = {}
    for kind, count in rows:
        grouped.setdefault(kind, []).append(count)
    return grouped


def test_auth_failures_become_failed_predictions_without_aborting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EVAL_API_KEY", KEY)
    calls = {"count": 0}

    def responder(_request: Any):
        calls["count"] += 1
        if calls["count"] % 2 == 0:
            return 401, {"error": "unauthorized"}, {}
        return 200, chat_completion(PREDICTION), {}

    provider_server.responder = responder
    _project(tmp_path, provider_server, limit=2)
    _freeze(capsys)

    code = main(["run", "--run-id", "cloud-run", "--to", "eval", "--json"])
    payload = _envelope(capsys)

    assert code == 0, payload
    run_id = payload["data"]["run_id"]
    eval_dir = tmp_path / "work" / "eval" / run_id
    predictions = [
        json.loads(line)
        for line in (eval_dir / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(predictions) == 30
    failures = [row for row in predictions if row["status"] == "fail"]
    auth_failures = [
        row for row in predictions if row["meta"].get("error", {}).get("kind") == "auth"
    ]
    assert len(auth_failures) == 15
    assert all("auth" in row["reason"] for row in auth_failures)
    summary = json.loads((eval_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["failure_count"] == len(failures)


def test_consecutive_auth_errors_stop_the_run_and_keep_predictions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EVAL_API_KEY", KEY)
    provider_server.responder = lambda _request: (401, {"error": "unauthorized"}, {})
    _project(tmp_path, provider_server, limit=2)
    _freeze(capsys)

    code = main(["run", "--run-id", "cloud-run", "--to", "eval", "--json"])
    payload = _envelope(capsys)

    assert code == 1, payload
    assert payload["error"]["code"] == "provider_consecutive_errors"
    assert "2 consecutive provider errors" in payload["error"]["message"]
    assert "auth" in payload["error"]["message"]
    predictions_path = tmp_path / "work" / "eval" / "cloud-run" / "predictions.jsonl"
    rows = [
        json.loads(line)
        for line in predictions_path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == 2
    assert all(row["status"] == "fail" for row in rows)
    assert all(row["meta"]["error"]["kind"] == "auth" for row in rows)
    assert not (predictions_path.parent / "summary.json").exists()


def test_timeouts_are_classified_and_marked_as_failed_predictions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EVAL_API_KEY", KEY)

    def slow(_request: Any):
        time.sleep(0.4)
        return 200, chat_completion(PREDICTION), {}

    provider_server.responder = slow
    _project(tmp_path, provider_server, timeout_s=0.1, limit=2)
    _freeze(capsys)

    code = main(["run", "--run-id", "cloud-run", "--to", "eval", "--json"])
    payload = _envelope(capsys)

    assert code == 1, payload
    assert payload["error"]["code"] == "provider_consecutive_errors"
    assert "timeout" in payload["error"]["message"]
    rows = [
        json.loads(line)
        for line in (tmp_path / "work" / "eval" / "cloud-run" / "predictions.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert len(rows) == 2
    assert all(row["meta"]["error"]["kind"] == "timeout" for row in rows)


def test_multiple_eval_targets_use_the_first_in_config_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EVAL_API_KEY", KEY)
    provider_server.responder = lambda _request: (200, chat_completion(PREDICTION), {})
    _project(tmp_path, provider_server, extra_provider=True)
    _freeze(capsys)

    code = main(["run", "--run-id", "cloud-run", "--to", "eval", "--json"])
    payload = _envelope(capsys)

    assert code == 0, payload
    summary = json.loads(
        (tmp_path / "work" / "eval" / payload["data"]["run_id"] / "summary.json").read_text(
            encoding="utf-8"
        )
    )
    assert summary["provider"] == "cloud_eval"
    assert summary["model"] == "example-eval"
    request = provider_server.requests[0]["body"]
    assert request["model"] == "example-eval"


def test_no_key_value_reaches_artifacts_or_the_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("EVAL_API_KEY", KEY)
    provider_server.responder = lambda _request: (200, chat_completion(PREDICTION), {})
    _project(tmp_path, provider_server)
    _freeze(capsys)

    code = main(["run", "--run-id", "cloud-run", "--to", "eval", "--json"])
    payload = _envelope(capsys)
    assert code == 0, payload
    assert KEY not in json.dumps(payload)
    for path in (tmp_path / "work").rglob("*"):
        if path.is_file():
            assert KEY.encode() not in path.read_bytes(), path


def test_missing_eval_target_provider_is_a_config_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path, None)
    _freeze(capsys)

    code = main(["run", "--run-id", "cloud-run", "--to", "eval", "--json"])
    payload = _envelope(capsys)

    assert code == 2
    assert payload["error"]["code"] == "invalid_value"
    assert "eval_target" in payload["error"]["message"]
    assert "roles: [eval_target]" in payload["error"]["hint"]
