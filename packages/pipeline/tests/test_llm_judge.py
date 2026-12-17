"""The LLM judge: strict parsing, retry, caching and eval/report wiring."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from conftest import TOY_CONFIG, TOY_PACK, ProviderServer, chat_completion

from distill_studio_pipeline.cli import main
from distill_studio_pipeline.config.models import Config
from distill_studio_pipeline.domain_pack import load_domain_pack
from distill_studio_pipeline.judges.llm import build_llm_judge
from distill_studio_pipeline.providers import ProviderError

KEY = "sk-" + "j" * 24
SAMPLE = {"text": "Set an alarm for 06:45", "intent": "alarm_set", "slots": {"time": "06:45"}}
PREDICTION = '{"intent": "alarm_set", "slots": {"time": "06:45"}}'


def _config(
    work_root: Path,
    *,
    server: ProviderServer | None = None,
    selector: str = "llm",
    kind: str = "llm",
    provider: str = "cloud_judge",
) -> Config:
    models: dict[str, Any] = {
        "judge": {
            "provider": provider,
            "kind": kind,
            "prompt_template": "judges/llm_default.md",
        }
    }
    if server is not None:
        models["providers"] = [
            {
                "name": "cloud_judge",
                "base_url": server.base_url,
                "api_key_env": "JUDGE_API_KEY",
                "model": "example-judge",
                "timeout_s": 5,
                "concurrency": 2,
                "roles": ["judge"],
            }
        ]
    return Config.model_validate(
        {
            "project": "judge-test",
            "version": 1,
            "paths": {"work_root": str(work_root)},
            "models": models,
            "stages": [{"id": "eval", "kind": "builtin", "judge": selector}],
            "training": {"adapter": "mock"},
        }
    )


def _judge(work_root: Path, server: ProviderServer):
    return build_llm_judge(
        _config(work_root, server=server),
        load_domain_pack(TOY_PACK),
        work_root,
        env={"JUDGE_API_KEY": KEY},
    )


def _verdict(passed: bool = True, score: float = 0.9) -> dict[str, Any]:
    return chat_completion(
        json.dumps({"passed": passed, "score": score, "reason": "Looks right."})
    )


def test_valid_json_is_parsed_and_cached_without_the_key(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    provider_server.responder = lambda _request: (200, _verdict(), {})
    judge = _judge(tmp_path, provider_server)

    result = judge.score(SAMPLE, PREDICTION)

    assert result["passed"] is True
    assert result["score"] == 0.9
    assert result["reason"] == "Looks right."
    assert judge.calls == 1
    assert judge.prompt_tokens == 11
    assert judge.completion_tokens == 7
    request = provider_server.requests[0]["body"]
    assert request["temperature"] == 0.0
    assert request["max_tokens"] == 256
    prompt = request["messages"][0]["content"]
    assert "Set an alarm for 06:45" in prompt
    assert PREDICTION in prompt
    assert '"alarm_set"' in prompt
    cache_files = list((tmp_path / "cache" / "judge").glob("*.json"))
    assert len(cache_files) == 1
    cached_text = cache_files[0].read_text(encoding="utf-8")
    assert KEY not in cached_text
    assert "Authorization" not in cached_text
    assert json.loads(cached_text)["judge_sha"]
    summary = judge.summary()
    assert summary["kind"] == "llm"
    assert summary["provider"] == "cloud_judge"
    assert summary["model"] == "example-judge"
    assert summary["calls"] == 1
    assert summary["cached"] == 0
    assert summary["parse_errors"] == 0


def test_repeated_scores_hit_the_cache(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    provider_server.responder = lambda _request: (200, _verdict(), {})
    judge = _judge(tmp_path, provider_server)

    first = judge.score(SAMPLE, PREDICTION)
    second = judge.score(SAMPLE, PREDICTION)

    assert first["passed"] == second["passed"] is True
    assert second["details"]["cached"] is True
    assert provider_server.calls == 1
    assert judge.calls == 1
    assert judge.cached == 1


def test_a_parse_failure_is_retried_once_and_then_succeeds(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    responses = [chat_completion("not json"), _verdict()]
    provider_server.responder = lambda _request: (200, responses.pop(0), {})
    judge = _judge(tmp_path, provider_server)

    result = judge.score(SAMPLE, PREDICTION)

    assert result["passed"] is True
    assert result["score"] == 0.9
    assert result["reason"] == "Looks right."
    assert result["details"]["attempts"] == 2
    assert result["details"]["parse_error"] is False
    assert provider_server.calls == 2
    assert judge.calls == 2
    assert judge.parse_errors == 0


def test_parse_failure_is_retried_once_then_scores_zero(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    provider_server.responder = lambda _request: (200, chat_completion("not json"), {})
    judge = _judge(tmp_path, provider_server)

    result = judge.score(SAMPLE, PREDICTION)

    assert result["passed"] is False
    assert result["score"] == 0.0
    assert result["reason"] == "parse_error"
    assert result["details"]["parse_error"] is True
    assert provider_server.calls == 2
    assert judge.calls == 2
    assert judge.parse_errors == 1


def test_out_of_range_scores_are_a_parse_error(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    provider_server.responder = lambda _request: (200, _verdict(score=1.5), {})
    judge = _judge(tmp_path, provider_server)

    result = judge.score(SAMPLE, PREDICTION)

    assert result["reason"] == "parse_error"
    assert provider_server.calls == 2


def test_changed_template_or_rules_invalidate_the_cache(tmp_path: Path) -> None:
    pack = tmp_path / "pack"
    shutil.copytree(TOY_PACK, pack)
    judge = build_llm_judge(
        _config(tmp_path / "work", provider="mock"),
        load_domain_pack(pack),
        tmp_path / "work",
        env={},
    )
    # The mock provider never calls HTTP, so this exercises cache keys only
    # through the template/rules hash.
    assert judge.client.spec.mock is True
    assert judge.judge_sha
    rules = pack / "judges" / "llm_default.yaml"
    rules.write_text(rules.read_text(encoding="utf-8") + "\nversion: 2\n", encoding="utf-8")
    changed = build_llm_judge(
        _config(tmp_path / "work", provider="mock"),
        load_domain_pack(pack),
        tmp_path / "work",
        env={},
    )
    assert changed.judge_sha != judge.judge_sha

    prompt = pack / "judges" / "llm_default.md"
    prompt.write_text(
        prompt.read_text(encoding="utf-8") + "\nReview the answer twice.\n",
        encoding="utf-8",
    )
    changed_template = build_llm_judge(
        _config(tmp_path / "work", provider="mock"),
        load_domain_pack(pack),
        tmp_path / "work",
        env={},
    )
    assert changed_template.judge_sha != changed.judge_sha


def test_mock_judge_is_deterministic_and_needs_no_network(tmp_path: Path) -> None:
    config = _config(tmp_path, selector="llm", provider="mock")
    judge = build_llm_judge(config, load_domain_pack(TOY_PACK), tmp_path, env={})

    assert judge.score(SAMPLE, PREDICTION)["passed"] is True
    wrong = judge.score(
        SAMPLE, '{"intent": "timer_start", "slots": {"time": "06:45"}}'
    )
    assert wrong["passed"] is False
    assert judge.calls == 2
    assert judge.summary()["calls"] == 2


def test_auth_errors_propagate_with_their_kind(
    tmp_path: Path, provider_server: ProviderServer
) -> None:
    provider_server.responder = lambda _request: (401, {"error": "nope"}, {})
    judge = _judge(tmp_path, provider_server)

    with pytest.raises(ProviderError) as caught:
        judge.score(SAMPLE, PREDICTION)

    assert caught.value.kind == "auth"
    assert provider_server.calls == 1


def _project(tmp_path: Path, selector: str) -> Path:
    text = TOY_CONFIG.format(domain_pack=TOY_PACK)
    text = text.replace(
        "  - { id: eval, kind: builtin, judge: rule }",
        f"  - {{ id: eval, kind: builtin, judge: {selector} }}",
    )
    text += (
        "models:\n"
        "  judge:\n"
        "    provider: mock\n"
        "    kind: llm\n"
        "    prompt_template: judges/llm_default.md\n"
    )
    path = tmp_path / "distill.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _envelope(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out)


def test_eval_stage_selector_beats_models_kind_and_reports_judge_usage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path, "rule")
    code = main(
        ["data", "freeze", "--name", "toy-v1", "--source", "template:toy-nlu", "--json"]
    )
    assert code == 0
    capsys.readouterr()

    assert main(["run", "--run-id", "judge-rule", "--json"]) == 0
    rule_payload = _envelope(capsys)
    rule_summary = json.loads(
        (tmp_path / "work" / "eval" / "judge-rule" / "summary.json").read_text(encoding="utf-8")
    )
    assert "judge" not in rule_summary
    report = json.loads(
        (tmp_path / "work" / "reports" / "judge-rule" / "report.json").read_text(encoding="utf-8")
    )
    assert report["judge_calls"] == 0
    assert all(number["id"] != "judge_tokens" for number in report["numbers"])

    _project(tmp_path, "llm")
    assert main(["run", "--run-id", "judge-llm", "--json"]) == 0
    llm_payload = _envelope(capsys)
    assert llm_payload["data"]["verdict"] == rule_payload["data"]["verdict"] == "pass"
    summary = json.loads(
        (tmp_path / "work" / "eval" / "judge-llm" / "summary.json").read_text(encoding="utf-8")
    )
    judge = summary["judge"]
    assert judge["kind"] == "llm"
    assert judge["provider"] == "mock"
    assert judge["model"] == "mock"
    assert judge["calls"] == 30
    assert judge["cached"] == 0
    assert judge["parse_errors"] == 0
    assert set(judge) == {
        "kind",
        "provider",
        "model",
        "calls",
        "cached",
        "prompt_tokens",
        "completion_tokens",
        "cost_estimate",
        "parse_errors",
        "judge_sha",
    }
    report = json.loads(
        (tmp_path / "work" / "reports" / "judge-llm" / "report.json").read_text(encoding="utf-8")
    )
    assert report["judge_calls"] == 30
    assert report["judge_tokens"] == (
        judge["prompt_tokens"] + judge["completion_tokens"]
    )
    assert report["judge_cost_estimate"] == judge["cost_estimate"]
    assert report["judge_parse_errors"] == 0
    card = next(number for number in report["numbers"] if number["id"] == "judge_tokens")
    assert "30 calls" in card["value"]
    markdown = (tmp_path / "work" / "reports" / "judge-llm" / "REPORT.md").read_text(
        encoding="utf-8"
    )
    assert "Judge tokens" in markdown
    # The mock judge has no pricing, so the cost card says so instead of a number.
    assert "Judge cost estimate: n/a" in markdown


def test_report_markdown_records_the_judge_cost_estimate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("JUDGE_API_KEY", KEY)
    provider_server.responder = lambda _request: (200, _verdict(), {})
    text = TOY_CONFIG.format(domain_pack=TOY_PACK)
    text = text.replace(
        "  - { id: eval, kind: builtin, judge: rule }",
        "  - { id: eval, kind: builtin, judge: llm }",
    )
    text += (
        "models:\n"
        "  providers:\n"
        "    - name: cloud_judge\n"
        f"      base_url: {provider_server.base_url}/v1\n"
        "      api_key_env: JUDGE_API_KEY\n"
        "      model: example-judge\n"
        "      timeout_s: 5\n"
        "      concurrency: 2\n"
        "      roles: [judge]\n"
        "      pricing: {prompt_per_1k: 0.5, completion_per_1k: 1.5}\n"
        "  judge:\n"
        "    provider: cloud_judge\n"
        "    kind: llm\n"
        "    prompt_template: judges/llm_default.md\n"
    )
    path = tmp_path / "distill.yaml"
    path.write_text(text, encoding="utf-8")

    assert main(
        ["data", "freeze", "--name", "toy-v1", "--source", "template:toy-nlu", "--json"]
    ) == 0
    capsys.readouterr()
    assert main(["run", "--run-id", "judge-cost", "--json"]) == 0
    capsys.readouterr()

    report = json.loads(
        (tmp_path / "work" / "reports" / "judge-cost" / "report.json").read_text(
            encoding="utf-8"
        )
    )
    cost = report["judge_cost_estimate"]
    assert isinstance(cost, float) and cost > 0
    markdown = (tmp_path / "work" / "reports" / "judge-cost" / "REPORT.md").read_text(
        encoding="utf-8"
    )
    assert f"Judge cost estimate: {cost:.6f}" in markdown
    assert "Judge tokens: 540 (30 calls)" in markdown
    assert KEY not in markdown
