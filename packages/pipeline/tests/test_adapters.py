"""Training adapters: command success, failure and contract violations."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from conftest import TOY_CONFIG, TOY_PACK

from distill_studio_pipeline.cli import main

GOOD_SCRIPT = """\
import json, os, sys
args = sys.argv[1:]
out = args[args.index("--out") + 1]
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "weights.json"), "w", encoding="utf-8") as handle:
    json.dump({"checkpoint": "stub"}, handle)
metrics = {
    "status": "ok",
    "steps": 4,
    "epochs": 1,
    "loss": [1.0, 0.8, 0.6, 0.4],
    "final_loss": 0.4,
    "train_tokens": 64,
    "duration_s": 0.01,
    "peak_mem_gb": 0.0,
    "device": "cpu",
}
with open("metrics.json", "w", encoding="utf-8") as handle:
    json.dump(metrics, handle)
print("stub training finished")
"""

FAIL_SCRIPT = """\
import sys
sys.stderr.write("the stub trainer refused to start\\n")
sys.exit(7)
"""

NO_METRICS_SCRIPT = """\
import os, sys
args = sys.argv[1:]
out = args[args.index("--out") + 1]
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "weights.json"), "w", encoding="utf-8") as handle:
    handle.write("{}")
"""


def _write_script(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return path


def _project(tmp_path: Path, script: Path) -> Path:
    text = TOY_CONFIG.format(domain_pack=TOY_PACK).replace(
        "training:\n  adapter: mock\n  preset: qwen3.5-0.8b\n",
        "training:\n  adapter: command\n  preset: qwen3.5-0.8b\n"
        f"  command: [{json.dumps(sys.executable)}, {json.dumps(str(script))}]\n",
    )
    path = tmp_path / "distill.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def _envelope(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


def _prepare(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()


def test_command_adapter_succeeds_and_records_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    script = _write_script(tmp_path, "train_stub.py", GOOD_SCRIPT)
    _project(tmp_path, script)
    _prepare(tmp_path, monkeypatch, capsys)

    code = main(["run", "--json"])

    payload = _envelope(capsys)
    assert code == 0
    assert payload["data"]["verdict"] == "pass"
    run_id = payload["data"]["run_id"]
    run_dir = tmp_path / "work" / "runs" / run_id
    assert (run_dir / "ckpt" / "weights.json").is_file()
    assert (run_dir / "metrics.json").is_file()
    log = (run_dir / "train.log").read_text(encoding="utf-8")
    assert "stub training finished" in log


def test_command_adapter_failure_keeps_the_scene_and_reports_the_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    script = _write_script(tmp_path, "train_fail.py", FAIL_SCRIPT)
    _project(tmp_path, script)
    _prepare(tmp_path, monkeypatch, capsys)

    code = main(["run", "--json"])

    payload = _envelope(capsys)
    assert code == 1
    assert payload["ok"] is False
    assert payload["error"]["code"] == "adapter_failed"
    assert payload["data"]["status"] == "failed"
    run_id = payload["data"]["run_id"]
    failed = [stage for stage in payload["data"]["stages"] if stage["status"] == "failed"]
    assert [stage["id"] for stage in failed] == ["train"]
    log = (tmp_path / "work" / "runs" / run_id / "train.log").read_text(encoding="utf-8")
    assert "the stub trainer refused to start" in log
    assert payload["error"]["message"]

    from distill_studio_pipeline import lineage

    with lineage.connect(tmp_path / "work") as conn:
        stage = lineage.get_stage(conn, run_id, "train")
        assert stage["status"] == "failed"
        error = json.loads(stage["error_json"])
        assert error["data"]["exit_code"] == 7
        assert "refused to start" in error["data"]["stderr_tail"]
        assert lineage.get_run(conn, run_id)["status"] == "failed"


def test_command_adapter_without_metrics_is_a_contract_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    script = _write_script(tmp_path, "train_quiet.py", NO_METRICS_SCRIPT)
    _project(tmp_path, script)
    _prepare(tmp_path, monkeypatch, capsys)

    code = main(["run", "--json"])

    payload = _envelope(capsys)
    assert code == 1
    assert payload["error"]["code"] == "adapter_contract"
    assert payload["data"]["status"] == "failed"


def test_sft_adapter_reports_missing_dependencies_when_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    pytest.importorskip("distill_studio_pipeline")
    from distill_studio_pipeline.adapters.train import sft

    if not sft.missing_dependencies():
        pytest.skip("the optional training dependencies are installed here")

    text = TOY_CONFIG.format(domain_pack=TOY_PACK).replace(
        "training:\n  adapter: mock\n", "training:\n  adapter: sft\n"
    )
    (tmp_path / "distill.yaml").write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()

    code = main(["run", "--json"])

    payload = _envelope(capsys)
    assert code == 1
    assert payload["error"]["code"] == "adapter_unavailable"
    assert "mock" in (payload["error"]["hint"] or "")
    assert payload["error"]["field_path"] == "training.adapter"


def test_unknown_adapter_lists_the_available_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    (tmp_path / "distill.yaml").write_text(
        TOY_CONFIG.format(domain_pack=TOY_PACK), encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()

    code = main(["train", "--adapter", "nope", "--json"])

    payload = _envelope(capsys)
    assert code == 2
    assert payload["error"]["code"] == "unknown_adapter"
    assert "mock" in payload["error"]["message"]


def test_runs_row_records_the_effective_adapter_and_preset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    script = _write_script(tmp_path, "train_stub.py", GOOD_SCRIPT)
    text = TOY_CONFIG.format(domain_pack=TOY_PACK).replace(
        "  preset: qwen3.5-0.8b\n",
        "  preset: qwen3.5-0.8b\n"
        f"  command: [{json.dumps(sys.executable)}, {json.dumps(str(script))}]\n",
    )
    (tmp_path / "distill.yaml").write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()

    assert main(["run", "--json"]) == 0
    run_id = _envelope(capsys)["data"]["run_id"]

    from distill_studio_pipeline import lineage

    with lineage.connect(tmp_path / "work") as conn:
        run = lineage.get_run(conn, run_id)
    assert run["adapter"] == "mock"
    assert run["preset"] == "qwen3.5-0.8b"
    assert run["base_model"] == "./work/models/qwen3.5-0.8b"

    assert main(["train", "--run", run_id, "--adapter", "command", "--json"]) == 0
    capsys.readouterr()

    with lineage.connect(tmp_path / "work") as conn:
        updated = lineage.get_run(conn, run_id)
    assert updated["adapter"] == "command"
    assert updated["preset"] == "qwen3.5-0.8b"
    assert updated["base_model"] == "./work/models/qwen3.5-0.8b"

    assert main(["train", "--run", run_id, "--preset", "qwen3-0.6b", "--json"]) == 0
    capsys.readouterr()

    with lineage.connect(tmp_path / "work") as conn:
        changed = lineage.get_run(conn, run_id)
    assert changed["adapter"] == "command"
    assert changed["preset"] == "qwen3-0.6b"
    assert changed["base_model"] == "./work/models/qwen3-0.6b"
