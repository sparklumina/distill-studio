"""Data validation and content-addressed freezing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import TOY_CONFIG, TOY_PACK

from distill_studio_pipeline import lineage
from distill_studio_pipeline.config.loader import load_yaml_file
from distill_studio_pipeline.config.models import Config
from distill_studio_pipeline.dataset import DatasetError, freeze_data, validate_source


def _config(path: Path) -> Config:
    return Config.model_validate(load_yaml_file(path))


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_validate_template_source_is_side_effect_free(toy_project: Path) -> None:
    config = _config(toy_project)
    work_root = toy_project.parent / "work"

    result = validate_source(config, toy_project.parent, "template:toy-nlu")

    assert result["summary"]["total"] == 90
    assert result["summary"]["valid"] == 90
    assert result["summary"]["errors"] == 0
    assert result["issues"] == []
    assert result["preview"]
    assert {field["name"] for field in result["schema_fields"]} >= {"text", "intent", "slots"}
    assert not work_root.exists()


def test_freeze_template_source_is_content_addressed(toy_project: Path) -> None:
    config = _config(toy_project)
    work_root = toy_project.parent / "work"

    data = freeze_data(config, toy_project.parent, work_root, "template:toy-nlu", "toy-v1")

    assert data["id"].startswith("v-")
    assert len(data["id"]) == 16
    assert data["counts"]["train"] == 60
    assert data["counts"]["heldout"] == 30
    assert data["counts"]["corpus"] == 90
    assert data["source"]["type"] == "template"
    assert data["source"]["template_id"] == "toy-nlu"
    assert data["frozen"] is True
    assert data["format"] == "jsonl"
    assert data["parent_id"] is None

    version_dir = work_root / "data" / "versions" / data["id"]
    for name in ("corpus", "train", "heldout"):
        assert (version_dir / f"{name}.jsonl").is_file()
        assert len(_rows(version_dir / f"{name}.jsonl")) == data["counts"][name]
    manifest = json.loads((version_dir / "manifest.json").read_text(encoding="utf-8"))
    checks = json.loads((version_dir / "checks.json").read_text(encoding="utf-8"))
    assert manifest["version_id"] == data["id"]
    assert manifest["sha256"] == data["sha"]
    assert manifest["files"]["train"]["lines"] == 60
    assert checks["items"]
    assert set(checks["summary"]) == {"pass", "warn", "fail", "skip"}
    assert checks["summary"]["fail"] == 0
    assert isinstance(data["guards"], list)
    assert [item["id"] for item in data["guards"]] == [item["id"] for item in checks["items"]]
    assert data["guards_summary"] == checks["summary"]


def test_version_payload_tolerates_a_legacy_list_guards_row(toy_project: Path) -> None:
    config = _config(toy_project)
    work_root = toy_project.parent / "work"
    data = freeze_data(config, toy_project.parent, work_root, "template:toy-nlu", "toy-v1")

    with lineage.connect(work_root) as conn:
        conn.execute(
            "UPDATE data_versions SET guards_json = ? WHERE id = ?",
            (
                json.dumps(
                    [
                        {"id": "schema_valid", "status": "pass", "label": "Schema", "value": "1/1"},
                        {"id": "no_leak", "status": "warn", "label": "Leak", "value": "1"},
                    ]
                ),
                data["id"],
            ),
        )
        conn.commit()
        row = lineage.get_data_version(conn, data["id"])

    from distill_studio_pipeline.dataset import _version_payload

    payload = _version_payload(row, work_root)

    assert [item["id"] for item in payload["guards"]] == ["schema_valid", "no_leak"]
    assert payload["guards_summary"] == {"pass": 1, "warn": 1, "fail": 0, "skip": 0}


def test_freezing_the_same_input_twice_reuses_the_id_and_one_row(toy_project: Path) -> None:
    config = _config(toy_project)
    work_root = toy_project.parent / "work"

    first = freeze_data(config, toy_project.parent, work_root, "template:toy-nlu", "first")
    second = freeze_data(config, toy_project.parent, work_root, "template:toy-nlu", "second")

    assert first["id"] == second["id"]
    assert second["name"] == "first"
    with lineage.connect(work_root) as conn:
        count = conn.execute("SELECT count(*) FROM data_versions").fetchone()[0]
    assert count == 1


def test_unknown_template_lists_available_templates(toy_project: Path) -> None:
    config = _config(toy_project)

    with pytest.raises(DatasetError) as caught:
        freeze_data(config, toy_project.parent, toy_project.parent / "work", "template:nope", "x")

    assert caught.value.code == "invalid_value"
    assert caught.value.exit_code == 2
    assert "toy-nlu" in caught.value.message


def test_directory_source_reads_jsonl_and_honours_split_labels(
    tmp_path: Path, toy_project: Path
) -> None:
    config = _config(toy_project)
    source_dir = tmp_path / "inputs"
    source_dir.mkdir()
    rows = [
        {"text": "set an alarm for 7", "intent": "alarm_set", "slots": {"time": "07:00"}},
        {"text": "start a timer for 5", "intent": "timer_start", "slots": {"time": "05:00"}},
        {
            "text": "what is the weather",
            "intent": "weather_query",
            "slots": {"query": "weather"},
            "split": "heldout",
        },
    ]
    (source_dir / "a.jsonl").write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
    )

    data = freeze_data(
        config, toy_project.parent, tmp_path / "work", f"dir:{source_dir}", "dir-source"
    )

    assert data["counts"]["train"] == 2
    assert data["counts"]["heldout"] == 1
    assert data["counts"]["corpus"] == 3
    assert data["source"]["type"] == "dir"


def test_relative_source_path_may_not_escape_the_config_directory(
    tmp_path: Path, toy_project: Path
) -> None:
    config = _config(toy_project)
    outside = tmp_path / "outside"
    outside.mkdir()

    with pytest.raises(DatasetError) as caught:
        freeze_data(config, toy_project.parent, toy_project.parent / "work", "dir:../outside", "x")

    assert caught.value.code == "path_out_of_bounds"
    assert caught.value.exit_code == 2


def test_leaked_heldout_text_blocks_freezing_unless_errors_are_ignored(
    tmp_path: Path, toy_project: Path
) -> None:
    config = _config(toy_project)
    source_dir = tmp_path / "leaky"
    source_dir.mkdir()
    shared = "start a timer for 5"
    rows = [
        {"text": shared, "intent": "timer_start", "slots": {"time": "05:00"}},
        {
            "text": shared,
            "intent": "timer_start",
            "slots": {"time": "05:00"},
            "split": "heldout",
        },
    ]
    (source_dir / "leak.jsonl").write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
    )

    with pytest.raises(DatasetError) as caught:
        freeze_data(config, toy_project.parent, tmp_path / "work", f"dir:{source_dir}", "leak")
    assert caught.value.code == "data_invalid"
    assert caught.value.exit_code == 2
    error_data = caught.value.as_error()["data"]
    guards = error_data["guards"]
    assert isinstance(guards, list)
    assert any(item["id"] == "no_leak" and item["status"] == "fail" for item in guards)
    assert error_data["guards_summary"]["fail"] >= 1

    data = freeze_data(
        config,
        toy_project.parent,
        tmp_path / "work",
        f"dir:{source_dir}",
        "leak",
        ignore_errors=True,
    )
    assert isinstance(data["guards"], list)
    assert data["guards_summary"]["fail"] >= 1


def test_a_second_version_records_the_previous_version_as_parent(
    tmp_path: Path, toy_project: Path
) -> None:
    config = _config(toy_project)
    work_root = tmp_path / "work"
    first = freeze_data(config, toy_project.parent, work_root, "template:toy-nlu", "first")

    source_dir = tmp_path / "other"
    source_dir.mkdir()
    (source_dir / "rows.jsonl").write_text(
        "\n".join(
            json.dumps(row)
            for row in (
                {"text": "hello there", "intent": "chitchat", "slots": {}},
                {
                    "text": "good to see you again",
                    "intent": "chitchat",
                    "slots": {},
                    "split": "heldout",
                },
            )
        )
        + "\n",
        encoding="utf-8",
    )
    second = freeze_data(config, toy_project.parent, work_root, f"dir:{source_dir}", "second")

    assert second["parent_id"] == first["id"]


def test_default_source_uses_the_domain_pack_template(tmp_path: Path) -> None:
    """An omitted --source falls back to the domain pack id as a template."""
    config_path = tmp_path / "distill.yaml"
    config_path.write_text(TOY_CONFIG.format(domain_pack=TOY_PACK), encoding="utf-8")
    config = _config(config_path)

    result = validate_source(config, tmp_path, None)

    assert result["source"]["type"] == "template"
    assert result["source"]["template_id"] == "toy-nlu"
