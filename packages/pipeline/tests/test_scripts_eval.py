"""Eval wrapper: judge/target mapping, dry runs and exit codes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import TOY_CONFIG, TOY_PACK

from distill_studio_pipeline.cli import main

REPO_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = REPO_ROOT / "presets" / "scripts"


def run_script(name: str, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["DISTILL_STUDIO_PYTHON"] = sys.executable
    return subprocess.run(
        ["bash", str(SCRIPTS / name), *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )


def prepare_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> Path:
    config = tmp_path / "distill.yaml"
    config.write_text(TOY_CONFIG.format(domain_pack=TOY_PACK), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()
    assert main(["run", "--run-id", "eval-wrapper", "--json"]) == 0
    capsys.readouterr()
    return config


def test_eval_run_reevaluates_a_run_with_the_rule_judge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    prepare_run(tmp_path, monkeypatch, capsys)
    result = run_script(
        "eval_run.sh",
        ["--run-id", "eval-wrapper", "--target", "rule", "--json"],
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["command"] == "eval"
    assert payload["ok"] is True
    assert payload["data"]["run_id"] == "eval-wrapper"
    result_data = payload["data"]["result"]
    assert result_data["pass_rate"] >= 0.85
    assert payload["artifacts"]


def test_eval_run_dry_run_maps_llm_to_judge_with_offline_target(tmp_path: Path) -> None:
    (tmp_path / "distill.yaml").write_text(
        TOY_CONFIG.format(domain_pack=TOY_PACK), encoding="utf-8"
    )
    result = run_script(
        "eval_run.sh", ["--dry-run", "--target", "llm", "--json"], tmp_path
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["target"] == "llm"
    assert payload["eval_target"] == "mock"
    assert payload["judge"] == "llm"
    assert any("engine CLI" in note for note in payload["notes"])


def test_eval_run_endpoint_maps_to_openai_proxy(tmp_path: Path) -> None:
    (tmp_path / "distill.yaml").write_text(
        TOY_CONFIG.format(domain_pack=TOY_PACK), encoding="utf-8"
    )
    result = run_script(
        "eval_run.sh",
        [
            "--dry-run",
            "--json",
            "--target",
            "openai_proxy",
            "--endpoint",
            "http://127.0.0.1:8440",
            "--model",
            "served-model",
        ],
        tmp_path,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["eval_target"] == "openai_proxy"
    assert payload["endpoint"] == "http://127.0.0.1:8440"


def test_eval_run_usage_errors(tmp_path: Path) -> None:
    (tmp_path / "distill.yaml").write_text(
        TOY_CONFIG.format(domain_pack=TOY_PACK), encoding="utf-8"
    )
    unknown = run_script("eval_run.sh", ["--target", "nope"], tmp_path)
    assert unknown.returncode == 2

    missing_ckpt = run_script(
        "eval_run.sh", ["--dry-run", "--ckpt", str(tmp_path / "missing")], tmp_path
    )
    assert missing_ckpt.returncode == 2

    endpoint = run_script(
        "eval_run.sh",
        ["--dry-run", "--endpoint", "http://127.0.0.1:8440"],
        tmp_path,
    )
    assert endpoint.returncode == 2
    assert "--model" in endpoint.stderr


def test_eval_run_reports_a_missing_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "distill.yaml").write_text(
        TOY_CONFIG.format(domain_pack=TOY_PACK), encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    result = run_script(
        "eval_run.sh", ["--run-id", "does-not-exist", "--json"], tmp_path
    )
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["error"]["code"] == "invalid_value"
