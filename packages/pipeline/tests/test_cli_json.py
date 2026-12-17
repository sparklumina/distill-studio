"""The Python engine CLI emits the shared JSON envelope and exit codes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from distill_studio_pipeline.cli import main

ENVELOPE_KEYS = {
    "ok",
    "exit_code",
    "command",
    "stage",
    "error",
    "artifacts",
    "next",
    "data",
}


def _json_stdout(capsys) -> dict:
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert set(payload) == ENVELOPE_KEYS
    return payload


def test_validate_emits_a_success_envelope(valid_config_file: Path, capsys) -> None:
    code = main(["validate", str(valid_config_file), "--json"])

    payload = _json_stdout(capsys)
    assert code == 0
    assert payload["ok"] is True
    assert payload["exit_code"] == 0
    assert payload["command"] == "validate"
    assert payload["error"] is None
    assert payload["stage"] is None
    assert payload["data"]["config_path"].endswith("distill.yaml")


def test_validate_emits_an_error_envelope_for_invalid_config(tmp_path: Path, capsys) -> None:
    path = tmp_path / "distill.yaml"
    path.write_text(
        "version: 1\npaths:\n  work_root: ./work\ntraining:\n  adapter: mock\n",
        encoding="utf-8",
    )

    code = main(["validate", str(path), "--json"])

    payload = _json_stdout(capsys)
    assert code == 2
    assert payload["ok"] is False
    assert payload["exit_code"] == 2
    assert payload["error"]["code"] == "missing_key"
    assert payload["error"]["field_path"] == "project"
    assert payload["data"]["errors"]


def test_missing_config_is_config_not_found(tmp_path: Path, capsys) -> None:
    code = main(["validate", str(tmp_path / "absent.yaml"), "--json"])

    payload = _json_stdout(capsys)
    assert code == 2
    assert payload["error"]["code"] == "config_not_found"


def test_config_check_exports_the_schema(valid_config_file: Path, tmp_path: Path, capsys) -> None:
    target = tmp_path / "out" / "distill.schema.json"

    code = main(
        [
            "config",
            "check",
            str(valid_config_file),
            "--export-schema",
            str(target),
            "--json",
        ]
    )

    payload = _json_stdout(capsys)
    assert code == 0
    assert target.is_file()
    assert str(target) in payload["artifacts"]
    assert json.loads(target.read_text(encoding="utf-8"))["$schema"].endswith("2020-12/schema")


def test_config_check_accepts_a_project_directory(valid_config_file: Path, capsys) -> None:
    code = main(["config", "check", str(valid_config_file.parent), "--json"])

    payload = _json_stdout(capsys)
    assert code == 0
    assert payload["ok"] is True


def test_non_json_mode_uses_the_same_exit_codes(
    valid_config_file: Path, tmp_path: Path, capsys
) -> None:
    assert main(["validate", str(valid_config_file)]) == 0
    success = capsys.readouterr()
    assert "valid" in success.out.lower()

    invalid = tmp_path / "bad.yaml"
    invalid.write_text("project: demo\n", encoding="utf-8")
    assert main(["validate", str(invalid)]) == 2
    failure = capsys.readouterr()
    assert "missing_key" in failure.err


def test_error_object_has_exactly_the_five_documented_keys(tmp_path: Path, capsys) -> None:
    path = tmp_path / "distill.yaml"
    path.write_text("project: first\nversion: 1\nproject: second\n", encoding="utf-8")

    code = main(["validate", str(path), "--json"])

    payload = _json_stdout(capsys)
    assert code == 2
    assert set(payload["error"]) == {
        "code",
        "message",
        "hint",
        "field_path",
        "did_you_mean",
    }
    assert payload["error"]["code"] == "duplicate_key"
    assert "line 3" in payload["error"]["message"]
    entry = payload["data"]["errors"][0]
    assert entry["line"] == 3
    assert entry["column"] == 1


def test_human_output_keeps_the_line_number(tmp_path: Path, capsys) -> None:
    path = tmp_path / "distill.yaml"
    path.write_text("project: first\nversion: 1\nproject: second\n", encoding="utf-8")

    assert main(["validate", str(path)]) == 2

    captured = capsys.readouterr()
    assert "duplicate_key" in captured.err
    assert "line 3" in captured.err


def test_validate_honours_the_global_config_option(
    tmp_path: Path, valid_config_file: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)
    project = tmp_path / "project"
    project.mkdir()
    config = project / "distill.yaml"
    config.write_text(valid_config_file.read_text(encoding="utf-8"), encoding="utf-8")

    code = main(["-c", str(config), "validate", "--json"])

    payload = _json_stdout(capsys)
    assert code == 0, payload
    assert payload["ok"] is True
    assert payload["data"]["config_path"] == str(config)


def test_config_check_honours_the_global_config_option(
    tmp_path: Path, valid_config_file: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)
    project = tmp_path / "project"
    project.mkdir()
    config = project / "distill.yaml"
    config.write_text(valid_config_file.read_text(encoding="utf-8"), encoding="utf-8")

    code = main(["-c", str(config), "config", "check", "--json"])

    payload = _json_stdout(capsys)
    assert code == 0, payload
    assert payload["command"] == "config check"
    assert payload["data"]["config_path"] == str(config)


def test_a_conflicting_positional_path_and_config_option_is_a_usage_error(
    tmp_path: Path, valid_config_file: Path, capsys
) -> None:
    other = tmp_path / "other.yaml"
    other.write_text(valid_config_file.read_text(encoding="utf-8"), encoding="utf-8")

    code = main(["-c", str(valid_config_file), "validate", str(other), "--json"])

    payload = _json_stdout(capsys)
    assert code == 2
    assert payload["error"]["code"] == "usage_error"


def test_a_matching_positional_path_and_config_option_is_accepted(
    valid_config_file: Path, capsys
) -> None:
    code = main(
        ["-c", str(valid_config_file), "validate", str(valid_config_file), "--json"]
    )

    payload = _json_stdout(capsys)
    assert code == 0, payload


def test_help_is_available(capsys) -> None:
    code = main(["--help"])

    captured = capsys.readouterr()
    assert code == 0
    assert "validate" in captured.out
    assert "config" in captured.out
