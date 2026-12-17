"""Provider resolution, the OpenAI-compatible client and ``providers`` CLI."""

from __future__ import annotations

import json
import socket
import time
import traceback
from pathlib import Path

import pytest
from conftest import ProviderServer, chat_completion

from distill_studio_pipeline.cli import main
from distill_studio_pipeline.config.models import Config
from distill_studio_pipeline.providers import (
    ProviderClient,
    ProviderError,
    chat_completions_url,
    check_providers,
    list_providers,
    resolve_provider,
)
from distill_studio_pipeline.util import redact_secrets

# Key-shaped values are assembled at runtime so the desensitization scanner
# never sees a literal secret in the test source.
KEY = "sk-" + "t" * 24
OTHER_KEY = "sk-" + "u" * 24


def _config(
    *providers: dict,
    teacher: str | None = None,
    judge_provider: str | None = None,
    eval_target: str | None = None,
) -> Config:
    raw: dict = {
        "project": "provider-test",
        "version": 1,
        "paths": {"work_root": "./work"},
        "models": {"providers": list(providers)},
        "stages": [
            {"id": "ingest"},
            {"id": "train", "kind": "adapter", "adapter": "mock"},
        ],
        "training": {"adapter": "mock"},
    }
    if teacher is not None:
        raw["models"]["teacher"] = teacher
    if judge_provider is not None:
        raw["models"]["judge"] = {"provider": judge_provider, "kind": "llm",
                                  "prompt_template": "judges/llm_default.md"}
    if eval_target is not None:
        raw["models"]["providers"].append(eval_target)
    return Config.model_validate(raw)


def _provider(
    name: str, base_url: str, *, roles: list[str], key_env: str = "TEACHER_API_KEY"
) -> dict:
    return {
        "name": name,
        "base_url": base_url,
        "api_key_env": key_env,
        "model": "mock-model",
        "timeout_s": 5,
        "concurrency": 2,
        "roles": roles,
    }


def _spec(config: Config, role: str = "teacher", name: str | None = None):
    return resolve_provider(config, role, name)


def _client(config: Config, env: dict[str, str] | None = None, **kwargs) -> ProviderClient:
    return ProviderClient(_spec(config), env=env or {}, **kwargs)


# ---------------------------------------------------------------------------
# URL joining and one successful call
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("http://127.0.0.1:9", "http://127.0.0.1:9/v1/chat/completions"),
        ("http://127.0.0.1:9/", "http://127.0.0.1:9/v1/chat/completions"),
        ("http://127.0.0.1:9/v1", "http://127.0.0.1:9/v1/chat/completions"),
        ("http://127.0.0.1:9/v1/", "http://127.0.0.1:9/v1/chat/completions"),
        ("http://127.0.0.1:9/openai/v1", "http://127.0.0.1:9/openai/v1/chat/completions"),
        ("http://127.0.0.1:9/openai", "http://127.0.0.1:9/openai/chat/completions"),
    ],
)
def test_chat_completions_url_joining(base: str, expected: str) -> None:
    assert chat_completions_url(base) == expected


def test_chat_sends_the_key_and_parses_usage(provider_server: ProviderServer) -> None:
    config = _config(_provider("teacher", provider_server.base_url + "/v1", roles=["teacher"]))
    client = _client(config, env={"TEACHER_API_KEY": KEY, "TEACHER_BASE_URL": "x"})

    result = client.chat([{"role": "user", "content": "hello"}], max_tokens=8)

    assert result["text"] == '{"intent": "chitchat", "slots": {}}'
    assert result["usage"] == {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}
    assert result["model"] == "mock-model"
    assert result["cost_estimate"] is None
    assert result["latency_ms"] >= 0
    request = provider_server.requests[0]
    assert request["path"] == "/v1/chat/completions"
    assert request["method"] == "POST"
    assert request["headers"]["Authorization"] == f"Bearer {KEY}"
    assert request["body"]["messages"] == [{"role": "user", "content": "hello"}]
    assert request["body"]["max_tokens"] == 8
    assert request["body"]["temperature"] == 0.0


def test_pricing_produces_a_cost_estimate(provider_server: ProviderServer) -> None:
    provider = _provider("teacher", provider_server.base_url, roles=["teacher"])
    provider["pricing"] = {"prompt_per_1k": 0.5, "completion_per_1k": 1.5}
    config = _config(provider)
    client = _client(config, env={"TEACHER_API_KEY": KEY})

    result = client.chat([{"role": "user", "content": "hi"}])

    assert result["cost_estimate"] == pytest.approx((11 * 0.5 + 7 * 1.5) / 1000)


# ---------------------------------------------------------------------------
# Error classification and retry bounds
# ---------------------------------------------------------------------------


def test_missing_key_is_auth_and_never_sends(provider_server: ProviderServer) -> None:
    config = _config(_provider("teacher", provider_server.base_url, roles=["teacher"]))
    client = _client(config, env={})

    with pytest.raises(ProviderError) as info:
        client.chat([{"role": "user", "content": "hi"}])

    assert info.value.kind == "auth"
    assert "TEACHER_API_KEY" in info.value.hint
    assert provider_server.calls == 0


def test_401_is_auth_and_is_not_retried(provider_server: ProviderServer) -> None:
    provider_server.responder = lambda request: (401, {"error": {"message": "bad key"}}, {})
    config = _config(_provider("teacher", provider_server.base_url, roles=["teacher"]))
    client = _client(config, env={"TEACHER_API_KEY": KEY})

    with pytest.raises(ProviderError) as info:
        client.chat([{"role": "user", "content": "hi"}])

    assert info.value.kind == "auth"
    assert "TEACHER_API_KEY" in info.value.hint
    assert provider_server.calls == 1


@pytest.mark.parametrize(("status", "kind"), [(403, "auth"), (400, "invalid_response")])
def test_forbidden_and_bad_request_are_not_retried(
    provider_server: ProviderServer, status: int, kind: str
) -> None:
    provider_server.responder = lambda request: (status, {"error": {"message": "no"}}, {})
    config = _config(_provider("teacher", provider_server.base_url, roles=["teacher"]))
    client = _client(config, env={"TEACHER_API_KEY": KEY}, sleep=lambda _seconds: None)

    with pytest.raises(ProviderError) as info:
        client.chat([{"role": "user", "content": "hi"}])

    assert info.value.kind == kind
    assert provider_server.calls == 1


def test_429_is_retried_with_backoff_and_succeeds(provider_server: ProviderServer) -> None:
    responses = [(429, {"error": "slow down"}, {"Retry-After": "0"})] * 2
    provider_server.responder = lambda request: (
        responses.pop(0) if responses else (200, chat_completion("ok"), {})
    )
    config = _config(_provider("teacher", provider_server.base_url, roles=["teacher"]))
    sleeps: list[float] = []
    client = _client(config, env={"TEACHER_API_KEY": KEY}, sleep=sleeps.append)

    result = client.chat([{"role": "user", "content": "hi"}])

    assert result["text"] == "ok"
    assert provider_server.calls == 3
    assert len(sleeps) == 2
    assert sleeps[0] <= sleeps[1]


def test_429_stops_after_two_retries(provider_server: ProviderServer) -> None:
    provider_server.responder = lambda request: (429, {"error": "slow down"}, {})
    config = _config(_provider("teacher", provider_server.base_url, roles=["teacher"]))
    client = _client(config, env={"TEACHER_API_KEY": KEY}, sleep=lambda _seconds: None)

    with pytest.raises(ProviderError) as info:
        client.chat([{"role": "user", "content": "hi"}])

    assert info.value.kind == "rate_limit"
    assert provider_server.calls == 3


def test_retry_after_is_capped(provider_server: ProviderServer) -> None:
    responses = [(429, {"error": "slow"}, {"Retry-After": "999"})]
    provider_server.responder = lambda request: (
        responses.pop(0) if responses else (200, chat_completion("ok"), {})
    )
    config = _config(_provider("teacher", provider_server.base_url, roles=["teacher"]))
    sleeps: list[float] = []
    client = _client(
        config,
        env={"TEACHER_API_KEY": KEY},
        sleep=sleeps.append,
        max_retry_after=2.0,
    )

    client.chat([{"role": "user", "content": "hi"}])

    assert sleeps == [2.0]


def test_network_error_is_classified_and_bounded() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = _config(_provider("teacher", f"http://127.0.0.1:{port}", roles=["teacher"]))
    client = _client(
        config, env={"TEACHER_API_KEY": KEY}, sleep=lambda _seconds: None
    )

    with pytest.raises(ProviderError) as info:
        client.chat([{"role": "user", "content": "hi"}])

    assert info.value.kind == "network"
    assert info.value.data.get("attempts") == 3


def test_timeout_is_classified(provider_server: ProviderServer) -> None:
    def slow(_request):
        time.sleep(0.4)
        return 200, chat_completion("late"), {}

    provider_server.responder = slow
    provider = _provider("teacher", provider_server.base_url, roles=["teacher"])
    provider["timeout_s"] = 0.1
    config = _config(provider)
    client = _client(config, env={"TEACHER_API_KEY": KEY}, sleep=lambda _seconds: None)

    with pytest.raises(ProviderError) as info:
        client.chat([{"role": "user", "content": "hi"}])

    assert info.value.kind == "timeout"
    assert provider_server.calls == 3


def test_non_json_response_is_invalid_response(provider_server: ProviderServer) -> None:
    provider_server.responder = lambda request: (200, "not json at all", {})
    config = _config(_provider("teacher", provider_server.base_url, roles=["teacher"]))
    client = _client(config, env={"TEACHER_API_KEY": KEY})

    with pytest.raises(ProviderError) as info:
        client.chat([{"role": "user", "content": "hi"}])

    assert info.value.kind == "invalid_response"
    assert provider_server.calls == 1


def test_key_value_never_appears_in_error_text(provider_server: ProviderServer) -> None:
    provider_server.responder = lambda request: (
        401,
        {"error": {"message": f"invalid credential {KEY} suppressed"}},
        {},
    )
    config = _config(_provider("teacher", provider_server.base_url, roles=["teacher"]))
    client = _client(config, env={"TEACHER_API_KEY": KEY})

    with pytest.raises(ProviderError) as info:
        client.chat([{"role": "user", "content": "hi"}])

    text = f"{info.value.message} {info.value.hint} {json.dumps(info.value.data)}"
    assert KEY not in text
    assert KEY not in str(info.value)
    assert KEY not in "".join(traceback.format_exception(info.value))
    assert "[REDACTED]" in text or "suppressed" in text


def test_redact_secrets_replaces_key_shapes() -> None:
    text = f"Authorization: Bearer {KEY} and raw {KEY} plus sk-{'z' * 20}"

    redacted = redact_secrets(text, secrets=[KEY])

    assert KEY not in redacted
    assert "sk-" + "z" * 20 not in redacted


# ---------------------------------------------------------------------------
# Mock provider and resolution
# ---------------------------------------------------------------------------


def test_mock_provider_is_deterministic_and_offline() -> None:
    config = _config(teacher="mock")
    client = ProviderClient(resolve_provider(config, "teacher"), env={})

    first = client.chat([{"role": "user", "content": "Intent: chitchat"}], max_tokens=64)
    second = client.chat([{"role": "user", "content": "Intent: chitchat"}], max_tokens=64)

    assert first["text"] == second["text"]
    assert first["model"] == "mock"
    assert first["usage"]["total_tokens"] > 0


def test_list_providers_reports_key_presence_without_values(
    provider_server: ProviderServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEACHER_BASE_URL", provider_server.base_url)
    monkeypatch.setenv("TEACHER_API_KEY", KEY)
    provider = _provider("teacher", "${TEACHER_BASE_URL}", roles=["teacher"])
    config = _config(provider)

    rows = list_providers(config, env={"TEACHER_BASE_URL": provider_server.base_url,
                                       "TEACHER_API_KEY": KEY})
    text = json.dumps(rows)

    assert rows[0]["name"] == "teacher"
    assert rows[0]["base_url"] == "${TEACHER_BASE_URL}"
    assert rows[0]["key_present"] is True
    assert rows[0]["roles"] == ["teacher"]
    assert KEY not in text
    assert provider_server.base_url not in text


def test_env_reference_missing_gives_a_readable_error() -> None:
    config = _config(_provider("teacher", "${TEACHER_BASE_URL}", roles=["teacher"]))
    client = _client(config, env={"TEACHER_API_KEY": KEY})

    with pytest.raises(ProviderError) as info:
        client.chat([{"role": "user", "content": "hi"}])

    assert info.value.code == "env_missing"
    assert "TEACHER_BASE_URL" in info.value.message
    assert "base_url:" in info.value.hint


def test_resolve_provider_rejects_a_role_mismatch() -> None:
    config = _config(_provider("judge_only", "http://127.0.0.1:9", roles=["judge"]))

    with pytest.raises(ProviderError) as info:
        resolve_provider(config, "teacher", "judge_only")

    assert info.value.code == "invalid_reference"
    assert "judge" in info.value.message
    assert "teacher" in info.value.message


def test_resolve_provider_missing_teacher_has_a_config_example() -> None:
    config = _config()

    with pytest.raises(ProviderError) as info:
        resolve_provider(config, "teacher")

    assert info.value.code == "invalid_value"
    assert "synthesize" in info.value.hint
    assert "cloud_teacher" in info.value.hint


def test_resolve_provider_picks_the_first_eval_target() -> None:
    config = _config(
        _provider("first", "http://127.0.0.1:9", roles=["eval_target"]),
        _provider("second", "http://127.0.0.1:10", roles=["eval_target"]),
    )

    spec = resolve_provider(config, "eval_target")

    assert spec.name == "first"


def test_check_providers_reports_reachable_and_unreachable(
    provider_server: ProviderServer,
) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
    config = _config(
        _provider("ok", provider_server.base_url, roles=["teacher"]),
        _provider("down", f"http://127.0.0.1:{closed_port}", roles=["teacher"],
                  key_env="OTHER_KEY"),
    )

    result = check_providers(
        config,
        env={"TEACHER_API_KEY": KEY, "OTHER_KEY": OTHER_KEY},
        timeout=0.5,
        sleep=lambda _seconds: None,
    )

    by_name = {row["name"]: row for row in result["results"]}
    assert by_name["ok"]["reachable"] is True
    assert by_name["ok"]["key_present"] is True
    assert "latency_ms" in by_name["ok"]
    assert by_name["down"]["reachable"] is False
    assert by_name["down"]["error"]["kind"] == "network"
    assert result["reachable"] is False


def test_check_providers_mock_needs_no_key_and_reports_none() -> None:
    provider = _provider("offline", "mock://local", roles=["teacher"])
    provider["api_key_env"] = None
    result = check_providers(_config(provider), env={})

    row = result["results"][0]
    # The mock has no environment variable to read, so key_present stays false
    # just like `providers list`; it is reachable without a key.
    assert row["key_present"] is False
    assert row["reachable"] is True
    assert row["mock"] is True
    assert result["reachable"] is True


# ---------------------------------------------------------------------------
# Engine CLI: providers list / check
# ---------------------------------------------------------------------------

CONFIG_TEMPLATE = """\
project: provider-cli
version: 1
paths:
  work_root: ./work
models:
  providers:
    - name: teacher
      base_url: {base_url}
      api_key_env: TEACHER_API_KEY
      model: mock-model
      timeout_s: 2
      concurrency: 2
      roles: [teacher]
  teacher: teacher
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: train, kind: adapter, adapter: mock }}
training:
  adapter: mock
"""


def _project(tmp_path: Path, base_url: str) -> Path:
    path = tmp_path / "distill.yaml"
    path.write_text(CONFIG_TEMPLATE.format(base_url=base_url), encoding="utf-8")
    return path


def test_cli_providers_list_never_prints_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TEACHER_API_KEY", KEY)
    _project(tmp_path, "http://127.0.0.1:9/v1")

    code = main(["providers", "list", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["data"]["providers"][0]["key_present"] is True
    assert payload["data"]["providers"][0]["roles"] == ["teacher"]
    assert KEY not in json.dumps(payload)


def test_cli_providers_check_reachable_exits_zero(
    provider_server: ProviderServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TEACHER_API_KEY", KEY)
    _project(tmp_path, provider_server.base_url)

    code = main(["providers", "check", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 0, payload
    assert payload["ok"] is True
    assert payload["data"]["results"][0]["reachable"] is True
    assert payload["data"]["results"][0]["key_present"] is True
    assert KEY not in json.dumps(payload)
    assert provider_server.last_json()["max_tokens"] == 1


def test_cli_providers_check_unreachable_exits_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TEACHER_API_KEY", KEY)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    _project(tmp_path, f"http://127.0.0.1:{port}")

    code = main(["providers", "check", "--timeout", "0.3", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    assert payload["ok"] is False
    assert payload["error"]["code"] == "provider_unreachable"
    assert payload["data"]["results"][0]["reachable"] is False
    assert payload["data"]["results"][0]["error"]["kind"] == "network"
    assert payload["data"]["results"][0]["error"]["hint"]


def test_cli_providers_check_missing_key_does_not_call(
    provider_server: ProviderServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TEACHER_API_KEY", raising=False)
    _project(tmp_path, provider_server.base_url)

    code = main(["providers", "check", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 1
    result = payload["data"]["results"][0]
    assert result["key_present"] is False
    assert result["reachable"] is False
    assert result["error"]["kind"] == "auth"
    assert "TEACHER_API_KEY" in result["error"]["hint"]
    assert provider_server.calls == 0


def test_cli_providers_unconfigured_exits_two_with_an_example(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "distill.yaml"
    path.write_text(
        "project: empty\nversion: 1\npaths:\n  work_root: ./work\n"
        "stages:\n  - {id: ingest}\ntraining:\n  adapter: mock\n",
        encoding="utf-8",
    )

    code = main(["providers", "check", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 2
    assert payload["error"]["code"] == "invalid_value"
    assert "models.providers" in payload["error"]["hint"]
    assert "base_url" in payload["error"]["hint"]
