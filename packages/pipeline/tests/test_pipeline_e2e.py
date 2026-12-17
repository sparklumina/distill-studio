"""End-to-end pipeline runs over the toy-nlu domain pack."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
from conftest import TOY_CONFIG, TOY_PACK

from distill_studio_pipeline import lineage
from distill_studio_pipeline.cli import main


def _project(tmp_path: Path, *, pass_value: str = "0.85") -> Path:
    path = tmp_path / "distill.yaml"
    text = TOY_CONFIG.format(domain_pack=TOY_PACK)
    path.write_text(text.replace("value: 0.85", f"value: {pass_value}"), encoding="utf-8")
    return path


def _envelope(capsys) -> dict:
    payload = json.loads(capsys.readouterr().out)
    return payload


def _rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def test_toy_pipeline_freezes_runs_and_reports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)

    assert main(
        ["data", "freeze", "--name", "toy-v1", "--source", "template:toy-nlu", "--json"]
    ) == 0
    frozen = _envelope(capsys)
    version_id = frozen["data"]["id"]
    assert frozen["data"]["counts"] == {
        "corpus": 90,
        "train": 60,
        "heldout": 30,
        "removed_duplicates": 0,
    }

    started = time.perf_counter()
    code = main(["run", "--json"])
    elapsed = time.perf_counter() - started

    payload = _envelope(capsys)
    assert code == 0
    assert payload["ok"] is True
    assert payload["data"]["status"] == "succeeded"
    assert payload["data"]["verdict"] == "pass"
    assert elapsed < 10, f"toy pipeline took {elapsed:.2f}s"

    work = tmp_path / "work"
    run_id = payload["data"]["run_id"]
    assert re.fullmatch(r"run-\d{8}-\d{6}", run_id), run_id
    expected = [
        f"data/versions/{version_id}/corpus.jsonl",
        f"data/versions/{version_id}/train.jsonl",
        f"data/versions/{version_id}/heldout.jsonl",
        f"data/versions/{version_id}/manifest.json",
        f"data/versions/{version_id}/checks.json",
        f"rendered/{version_id}/train.jsonl",
        f"rendered/{version_id}/manifest.json",
        f"mix/{version_id}/dataset.jsonl",
        f"mix/{version_id}/spec.json",
        f"runs/{run_id}/ckpt",
        f"runs/{run_id}/metrics.json",
        f"runs/{run_id}/train.log",
        f"runs/{run_id}/dataset.jsonl",
        f"runs/{run_id}/manifest.json",
        f"eval/{run_id}/predictions.jsonl",
        f"eval/{run_id}/summary.json",
        f"gate/{run_id}/result.json",
        f"reports/{run_id}/REPORT.md",
        f"reports/{run_id}/report.json",
    ]
    for relative in expected:
        assert (work / relative).exists(), relative

    summary = json.loads((work / "eval" / run_id / "summary.json").read_text(encoding="utf-8"))
    assert summary["verdict"] == "pass"
    assert summary["suites"][0]["total"] == 30
    gate = json.loads((work / "gate" / run_id / "result.json").read_text(encoding="utf-8"))
    assert gate["gates"][0]["status"] == "pass"
    assert gate["gates"][0]["measured"] is True

    report = json.loads((work / "reports" / run_id / "report.json").read_text(encoding="utf-8"))
    assert report["id"] == run_id
    assert report["verdict"] == "pass"
    assert all(isinstance(number["value"], str) for number in report["numbers"])
    markdown = (work / "reports" / run_id / "REPORT.md").read_text(encoding="utf-8")
    assert "<div" not in markdown and "<span" not in markdown

    # Lineage: every table has rows and artifact hashes match the files.
    with lineage.connect(work) as conn:
        tables = (
            "projects",
            "data_versions",
            "runs",
            "stages",
            "artifacts",
            "seals",
            "evals",
            "reports",
        )
        for table in tables:
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 0, table
        run = lineage.get_run(conn, run_id)
        assert run["status"] == "succeeded"
        assert run["verdict"] == "pass"
        artifacts = lineage.list_artifacts(conn, run_id)
        assert len(artifacts) >= 15
        import hashlib

        for artifact in artifacts:
            data = (work / artifact["path"]).read_bytes()
            assert hashlib.sha256(data).hexdigest() == artifact["sha256"], artifact["path"]


def test_gate_failure_exits_three_but_completes_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path, pass_value="0.99")
    assert main(
        ["data", "freeze", "--name", "toy-v1", "--source", "template:toy-nlu", "--json"]
    ) == 0
    capsys.readouterr()

    code = main(["run", "--json"])

    payload = _envelope(capsys)
    run_id = payload["data"]["run_id"]
    assert code == 3
    assert payload["ok"] is False
    assert payload["exit_code"] == 3
    assert payload["data"]["verdict"] == "fail"
    assert payload["data"]["gate"]["gates"][0]["status"] == "fail"
    assert payload["data"]["gate"]["gates"][0]["measured"] is True
    assert {stage["status"] for stage in payload["data"]["stages"]} == {"succeeded"}

    work = tmp_path / "work"
    summary = json.loads((work / "eval" / run_id / "summary.json").read_text(encoding="utf-8"))
    assert summary["verdict"] == "fail"
    markdown = (work / "reports" / run_id / "REPORT.md").read_text(encoding="utf-8")
    assert "NOT PASSED" in markdown
    with lineage.connect(work) as conn:
        assert lineage.get_stage(conn, run_id, "gate")["status"] == "succeeded"
        assert lineage.get_run(conn, run_id)["verdict"] == "fail"


def test_reusing_a_run_id_is_refused_without_touching_the_first_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()

    assert main(["run", "--run-id", "fixed-1", "--json"]) == 0
    capsys.readouterr()
    work = tmp_path / "work"
    metrics = work / "runs" / "fixed-1" / "metrics.json"
    before = metrics.read_bytes()
    seal_count = _seal_count(work)

    code = main(["run", "--run-id", "fixed-1", "--json"])

    payload = _envelope(capsys)
    assert code == 2
    assert payload["error"]["code"] == "file_exists"
    assert metrics.read_bytes() == before
    assert _seal_count(work) == seal_count


def _seal_count(work: Path) -> int:
    with lineage.connect(work) as conn:
        return conn.execute("SELECT count(*) FROM seals").fetchone()[0]


def test_run_resumes_an_existing_run_for_an_explicit_stage_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()
    assert main(["run", "--run-id", "fixed-2", "--json"]) == 0
    first = _envelope(capsys)
    assert first["data"]["status"] == "succeeded"
    work = tmp_path / "work"
    train_metrics = (work / "runs" / "fixed-2" / "metrics.json").read_bytes()
    report_before = (work / "reports" / "fixed-2" / "report.json").read_bytes()

    code = main(
        ["run", "--run-id", "fixed-2", "--from", "eval", "--to", "report", "--json"]
    )

    payload = _envelope(capsys)
    assert code == 0, payload
    assert payload["data"]["run_id"] == "fixed-2"
    assert payload["data"]["status"] == "succeeded"
    assert payload["data"]["verdict"] == "pass"
    assert [stage["id"] for stage in payload["data"]["stages"]] == [
        "ingest",
        "render",
        "mix",
        "train",
        "eval",
        "gate",
        "report",
    ]
    assert (work / "runs" / "fixed-2" / "metrics.json").read_bytes() == train_metrics
    assert (work / "reports" / "fixed-2" / "report.json").read_bytes() != report_before
    with lineage.connect(work) as conn:
        assert conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
        assert lineage.get_run(conn, "fixed-2")["verdict"] == "pass"
        assert lineage.get_stage(conn, "fixed-2", "train")["status"] == "succeeded"


def test_run_resume_reports_a_gate_failure_for_the_replayed_range(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()
    assert main(["run", "--run-id", "fixed-3", "--json"]) == 0
    capsys.readouterr()
    _project(tmp_path, pass_value="0.99")

    code = main(["run", "--run-id", "fixed-3", "--from", "gate", "--to", "gate", "--json"])

    payload = _envelope(capsys)
    assert code == 3
    assert payload["data"]["verdict"] == "fail"
    assert payload["data"]["gate"]["gates"][0]["status"] == "fail"


def test_run_resume_without_both_bounds_is_still_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()
    assert main(["run", "--run-id", "fixed-4", "--json"]) == 0
    capsys.readouterr()
    metrics = tmp_path / "work" / "runs" / "fixed-4" / "metrics.json"
    before = metrics.read_bytes()

    for extra in (["--from", "eval"], ["--to", "report"], []):
        code = main(["run", "--run-id", "fixed-4", *extra, "--json"])
        payload = _envelope(capsys)
        assert code == 2, extra
        assert payload["error"]["code"] == "file_exists"
        assert metrics.read_bytes() == before


def test_single_stage_commands_reuse_the_latest_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()
    assert main(["run", "--json"]) == 0
    run_payload = _envelope(capsys)
    run_id = run_payload["data"]["run_id"]

    assert main(["eval", "--json"]) == 0
    evaluated = _envelope(capsys)
    assert evaluated["stage"] == "eval"
    assert evaluated["data"]["run_id"] == run_id
    assert evaluated["data"]["result"]["passed"] == 28

    assert main(["gate", "--json"]) == 0
    gated = _envelope(capsys)
    assert gated["stage"] == "gate"
    assert gated["data"]["verdict"] == "pass"

    assert main(["report", "--json"]) == 0
    reported = _envelope(capsys)
    assert reported["stage"] == "report"
    assert reported["data"]["result"]["verdict"] == "pass"

    assert main(["train", "--dry-run", "--json"]) == 0
    planned = _envelope(capsys)
    assert planned["data"]["dry_run"] is True
    assert planned["data"]["adapter"] == "mock"


def test_reports_are_plain_markdown_with_formatted_numbers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    capsys.readouterr()
    assert main(["run", "--json"]) == 0
    run_id = _envelope(capsys)["data"]["run_id"]

    report = json.loads(
        (tmp_path / "work" / "reports" / run_id / "report.json").read_text(encoding="utf-8")
    )
    by_id = {item["id"]: item for item in report["numbers"]}
    assert by_id["pass_rate"]["value"].endswith("%")
    assert by_id["gates_passed"]["value"] == "1/1"
    assert by_id["eval_samples"]["value"] == "30"
    assert isinstance(report["links"], list) and report["links"]
    assert report["train"]["steps"] == 16
    assert report["failures_summary"]["total"] == 2

    markdown = (tmp_path / "work" / "reports" / run_id / "REPORT.md").read_text(encoding="utf-8")
    assert "Pass rate: 93.3%" in markdown


def test_data_validate_never_writes_and_reports_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)

    assert main(["data", "validate", "--source", "template:toy-nlu", "--json"]) == 0
    payload = _envelope(capsys)
    assert payload["data"]["summary"]["total"] == 90
    assert payload["data"]["summary"]["errors"] == 0
    assert not (tmp_path / "work").exists()

    source = tmp_path / "broken"
    source.mkdir()
    (source / "rows.jsonl").write_text(
        json.dumps({"text": "hello", "intent": "not-an-intent", "slots": {}}) + "\n",
        encoding="utf-8",
    )

    assert main(["data", "validate", "--source", f"dir:{source}", "--json"]) == 2
    broken = _envelope(capsys)
    assert broken["ok"] is False
    assert any(issue["code"] == "unknown_intent" for issue in broken["data"]["issues"])


def test_data_validate_schema_overlay_fields_and_reruns_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)

    schema = json.dumps(
        {
            "fields": {
                "intent": {"type": "string", "required": True, "description": "Overridden."},
                "locale": {"type": "string", "required": False},
            }
        }
    )
    code = main(
        ["data", "validate", "--source", "template:toy-nlu", "--schema", schema, "--json"]
    )

    payload = _envelope(capsys)
    assert code == 0, payload
    by_name = {field["name"]: field for field in payload["data"]["schema_fields"]}
    assert by_name["intent"]["description"] == "Overridden."
    assert by_name["locale"] == {
        "name": "locale",
        "type": "string",
        "required": False,
        "description": "",
    }

    required_schema = json.dumps(
        {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "intent": {"type": "string"},
                "slots": {"type": "object"},
                "language": {"type": "string"},
            },
            "required": ["text", "intent", "slots", "language"],
        }
    )
    code = main(
        [
            "data",
            "validate",
            "--source",
            "template:toy-nlu",
            "--schema",
            required_schema,
            "--json",
        ]
    )
    payload = _envelope(capsys)
    assert code == 2
    assert any(
        issue["code"] == "schema" and issue.get("field") == "language"
        for issue in payload["data"]["issues"]
    )


def test_data_validate_schema_accepts_a_file_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)
    schema_path = tmp_path / "schema.json"
    schema_path.write_text(
        json.dumps(
            {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            }
        ),
        encoding="utf-8",
    )

    code = main(
        ["data", "validate", "--source", "template:toy-nlu", "--schema", str(schema_path), "--json"]
    )

    payload = _envelope(capsys)
    assert code == 0, payload
    assert {field["name"] for field in payload["data"]["schema_fields"]} >= {
        "text",
        "intent",
        "slots",
    }


def test_data_validate_rejects_a_malformed_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)

    for value, needle in (
        ("{not json", "JSON"),
        ("[1, 2]", "object"),
        ('{"fields": {"intent": {"type": "mystery"}}}', "mystery"),
        ("missing-schema.json", "not found"),
    ):
        code = main(
            ["data", "validate", "--source", "template:toy-nlu", "--schema", value, "--json"]
        )
        payload = _envelope(capsys)
        assert code == 2, value
        assert payload["error"]["code"] == "invalid_value", value
        assert needle in payload["error"]["message"], (value, payload["error"])
        assert payload["error"]["hint"]


def test_frozen_data_is_immutable_across_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    monkeypatch.chdir(tmp_path)
    _project(tmp_path)
    assert main(["data", "freeze", "--name", "toy-v1", "--json"]) == 0
    first = _envelope(capsys)["data"]
    version_dir = tmp_path / "work" / "data" / "versions" / first["id"]
    manifest_before = (version_dir / "manifest.json").read_bytes()

    assert main(["run", "--json"]) == 0
    capsys.readouterr()

    assert (version_dir / "manifest.json").read_bytes() == manifest_before
    assert len(_rows(version_dir / "train.jsonl")) == 60
