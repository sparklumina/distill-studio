"""The rule judge and the ``judges/*.py`` plugin loader."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import TOY_PACK, make_domain_pack

from distill_studio_pipeline.domain_pack import load_domain_pack
from distill_studio_pipeline.judges import (
    JudgeError,
    load_judge,
    parse_first_json_object,
    score_prediction,
)


def _judge():
    return load_judge(load_domain_pack(TOY_PACK))


def test_correct_output_passes() -> None:
    judge = _judge()
    sample = {"intent": "alarm_set", "slots": {"time": "07:30"}}

    result = judge.score(sample, '{"intent": "alarm_set", "slots": {"time": "07:30"}}')

    assert result["passed"] is True
    assert result["score"] == 1.0
    assert result["reason"]


def test_wrong_intent_fails_with_a_readable_reason() -> None:
    judge = _judge()
    sample = {"intent": "alarm_set", "slots": {"time": "07:30"}}

    result = judge.score(sample, '{"intent": "timer_start", "slots": {"time": "07:30"}}')

    assert result["passed"] is False
    assert "intent" in result["reason"]
    assert result["details"]["expected"]["intent"] == "alarm_set"
    assert result["details"]["actual"]["intent"] == "timer_start"


def test_missing_slot_field_fails() -> None:
    judge = _judge()
    sample = {"intent": "translate", "slots": {"target": "Japanese", "query": "hello"}}

    result = judge.score(sample, '{"intent": "translate"}')

    assert result["passed"] is False
    assert "slots" in result["reason"]


def test_non_json_output_fails_with_a_readable_reason() -> None:
    judge = _judge()
    sample = {"intent": "alarm_set", "slots": {"time": "07:30"}}

    result = judge.score(sample, "I am not sure what you mean.")

    assert result["passed"] is False
    assert result["score"] == 0.0
    assert "JSON" in result["reason"]
    assert result["details"]["actual"] is None


def test_code_fences_and_surrounding_text_are_tolerated() -> None:
    judge = _judge()
    sample = {"intent": "chitchat", "slots": {}}

    result = judge.score(
        sample,
        'Sure!\n```json\n{"intent": "chitchat", "slots": {}}\n```\nHope that helps.',
    )

    assert result["passed"] is True


def test_parse_first_json_object_tolerates_whitespace_and_fences() -> None:
    assert parse_first_json_object('  {"a": 1}  ') == {"a": 1}
    assert parse_first_json_object('```\n{"a": {"b": 2}}\n```') == {"a": {"b": 2}}
    assert parse_first_json_object("prefix {not json} suffix") is None
    assert parse_first_json_object("") is None


def test_exact_comparison_can_be_case_insensitive(tmp_path: Path) -> None:
    pack = make_domain_pack(tmp_path / "pack", judge_name="case")
    (pack / "judges" / "case.yaml").write_text(
        "name: case\nfields:\n  intent: {kind: exact, case_insensitive: true}\n",
        encoding="utf-8",
    )

    judge = load_judge(load_domain_pack(pack))
    result = judge.score({"intent": "Greet"}, '{"intent": "greet"}')

    assert result["passed"] is True


def test_regex_contains_and_set_comparisons(tmp_path: Path) -> None:
    pack = make_domain_pack(tmp_path / "pack", judge_name="kinds")
    (pack / "judges" / "kinds.yaml").write_text(
        "name: kinds\n"
        "fields:\n"
        "  intent: {kind: regex, pattern: '^g[a-z]+$'}\n"
        "  message: {kind: contains, value: hello, case_insensitive: true}\n"
        "  tags: {kind: set}\n",
        encoding="utf-8",
    )

    judge = load_judge(load_domain_pack(pack))
    result = judge.score(
        {"intent": "greet", "message": "Say hello there", "tags": ["a", "b"]},
        '{"intent": "greet", "message": "HELLO", "tags": ["b", "a", "a"]}',
    )

    assert result["passed"] is True, result


def test_a_judge_with_no_fields_is_rejected(tmp_path: Path) -> None:
    pack = make_domain_pack(tmp_path / "pack", judge_name="empty")
    (pack / "judges" / "empty.yaml").write_text("name: empty\n", encoding="utf-8")

    with pytest.raises(JudgeError) as caught:
        load_judge(load_domain_pack(pack))

    assert "fields" in caught.value.message


def test_a_python_judge_plugin_is_loaded_and_used(tmp_path: Path) -> None:
    pack = make_domain_pack(tmp_path / "pack", judge_name="custom")
    (pack / "judges" / "custom.yaml").write_text(
        "name: custom\nfields:\n  intent: {kind: exact}\n", encoding="utf-8"
    )
    (pack / "judges" / "custom.py").write_text(
        "def score(sample, prediction):\n"
        "    ok = prediction.strip() == str(sample.get('intent', ''))\n"
        "    return {'passed': ok, 'score': 1.0 if ok else 0.0,\n"
        "            'reason': 'plugin verdict', 'details': {'expected': sample.get('intent')}}\n",
        encoding="utf-8",
    )

    judge = load_judge(load_domain_pack(pack))
    passing = judge.score({"intent": "greet"}, "greet")
    failing = judge.score({"intent": "greet"}, "leave")

    assert judge.source == "plugin"
    assert passing["passed"] is True
    assert passing["reason"] == "plugin verdict"
    assert failing["passed"] is False


def test_a_broken_python_judge_is_a_judge_error(tmp_path: Path) -> None:
    pack = make_domain_pack(tmp_path / "pack", judge_name="broken")
    (pack / "judges" / "broken.yaml").write_text(
        "name: broken\nfields:\n  intent: {kind: exact}\n", encoding="utf-8"
    )
    (pack / "judges" / "broken.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")

    with pytest.raises(JudgeError) as caught:
        load_judge(load_domain_pack(pack))

    assert caught.value.code == "judge_invalid"


def test_score_prediction_is_the_documented_entry_point() -> None:
    judge = _judge()

    direct = score_prediction(
        judge, {"intent": "chitchat", "slots": {}}, '{"intent": "chitchat", "slots": {}}'
    )

    assert direct["passed"] is True
    assert json.dumps(direct)
