"""The toy-nlu example pack is a complete, neutral, leak-free domain pack."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import TOY_PACK, make_domain_pack

from distill_studio_pipeline.config.validate import validate_path
from distill_studio_pipeline.domain_pack import DomainPackError, load_domain_pack

INTENTS = {
    "alarm_set",
    "timer_start",
    "music_play",
    "weather_query",
    "translate",
    "chitchat",
    "unsupported",
    "calendar_add",
    "reminder_add",
    "navigation_query",
    "call_contact",
    "unit_convert",
}


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_toy_pack_loads_with_every_required_file() -> None:
    pack = load_domain_pack(TOY_PACK)

    assert pack.domain["id"] == "toy-nlu"
    assert pack.judge_name == "toy_nlu"
    assert pack.judge_rules["fields"]["intent"]["kind"] == "exact"
    assert pack.templates["prompt_template"]
    assert pack.templates["inference"]["prompt_template"] == pack.templates["prompt_template"]
    assert pack.templates["eval"]["prompt_template"] == pack.templates["prompt_template"]


def test_toy_pack_has_twelve_disjoint_intents() -> None:
    pack = load_domain_pack(TOY_PACK)
    intents = set(pack.intents)

    assert intents == INTENTS
    assert len(intents) == 12
    for name, definition in pack.intents.items():
        assert isinstance(definition.get("slots", []), list), name


def test_seed_and_heldout_counts_match_the_contract() -> None:
    seed = _rows(TOY_PACK / "seeds" / "seed.jsonl")
    heldout = _rows(TOY_PACK / "gold" / "heldout.jsonl")

    assert len(seed) == 60
    assert len(heldout) == 30
    per_intent = {intent: 0 for intent in INTENTS}
    for row in seed:
        per_intent[row["intent"]] += 1
    assert set(per_intent.values()) == {5}

    heldout_intents = {row["intent"] for row in heldout}
    assert heldout_intents >= INTENTS


def test_train_and_heldout_text_do_not_overlap() -> None:
    train_text = {row["text"].strip().lower() for row in _rows(TOY_PACK / "seeds" / "seed.jsonl")}
    heldout_text = {
        row["text"].strip().lower() for row in _rows(TOY_PACK / "gold" / "heldout.jsonl")
    }

    assert train_text & heldout_text == set()


def test_toy_pack_configuration_validates(toy_project: Path) -> None:
    result = validate_path(str(toy_project))

    assert result.ok is True, result.errors
    assert result.errors == []


def test_missing_templates_file_is_reported_with_the_missing_item(tmp_path: Path) -> None:
    pack = make_domain_pack(tmp_path / "pack", include_templates=False)

    with pytest.raises(DomainPackError) as caught:
        load_domain_pack(pack)

    error = caught.value
    assert error.code == "domain_pack_invalid"
    assert any("templates.yaml" in item for item in error.missing)
    assert "templates.yaml" in error.message


def test_validate_reports_domain_pack_invalid_for_a_missing_template(
    tmp_path: Path, toy_project: Path
) -> None:
    pack = make_domain_pack(tmp_path / "pack", include_templates=False)
    config = tmp_path / "distill.yaml"
    config.write_text(
        toy_project.read_text(encoding="utf-8").replace(str(TOY_PACK), str(pack)),
        encoding="utf-8",
    )

    result = validate_path(str(config))

    assert result.ok is False
    assert [error["code"] for error in result.errors] == ["domain_pack_invalid"]
    assert result.errors[0]["field_path"] == "paths.domain_pack"
    assert "templates.yaml" in result.errors[0]["message"]


def test_toy_pack_readme_documents_the_layout() -> None:
    readme = TOY_PACK / "README.md"

    assert readme.is_file()
    text = readme.read_text(encoding="utf-8")
    assert "Placeholder" not in text
    for name in ("domain.yaml", "templates.yaml", "judges/"):
        assert name in text
    for name in ("seeds/seed.jsonl", "gold/heldout.jsonl"):
        assert name in text
