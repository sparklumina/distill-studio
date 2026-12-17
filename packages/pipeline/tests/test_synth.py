"""The synthesize stage: planning, validators, budgets, resume and freezing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import TOY_PACK, ProviderServer, chat_completion

from distill_studio_pipeline.cli import main
from distill_studio_pipeline.domain_pack import load_domain_pack
from distill_studio_pipeline.synth import (
    load_tasks,
    normalize_text,
    plan_calls,
    validate_candidate,
)
from distill_studio_pipeline.util import read_jsonl

KEY = "sk-" + "s" * 24

CONFIG = """\
project: synth-demo
version: 1
paths:
  work_root: ./work
  domain_pack: {pack}
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: synthesize, kind: builtin, teacher: {teacher} }}
  - {{ id: render, kind: builtin }}
  - {{ id: mix, kind: builtin }}
  - {{ id: train, kind: adapter, adapter: mock }}
  - {{ id: eval, kind: builtin, judge: {judge} }}
  - {{ id: gate, kind: builtin, gates: [pass_rate] }}
  - {{ id: report, kind: builtin }}
gates:
  pass_rate: {{ metric: pass_rate, op: ">=", value: 0.5 }}
models:
{models}
synthesize:
  enabled: {enabled}
  tasks_source: domain
  modes: [variant, generate, label]
  rounds: 1
  per_task: 2
  sample: {sample}
  budget: {{ max_calls: {max_calls}, max_tokens: {max_tokens}, concurrency: {concurrency} }}
  validators: [schema, dedupe, leak_check, no_new_facts]
  teacher: {teacher}
  out_mode: candidates
training:
  adapter: mock
  preset: qwen3.5-0.8b
eval:
  target: mock
"""


def _write_config(
    path: Path,
    *,
    pack: Path = TOY_PACK,
    teacher: str = "mock",
    enabled: bool = True,
    max_calls: int = 100,
    max_tokens: int = 50000,
    concurrency: int = 2,
    judge: str = "rule",
    models: str = "  providers: []\n  teacher: mock",
    sample: int | None = None,
) -> Path:
    config_path = path / "distill.yaml"
    config_path.write_text(
        CONFIG.format(
            pack=pack,
            teacher=teacher,
            enabled="true" if enabled else "false",
            max_calls=max_calls,
            max_tokens=max_tokens,
            concurrency=concurrency,
            judge=judge,
            models=models,
            sample="null" if sample is None else sample,
        ),
        encoding="utf-8",
    )
    return config_path


def _envelope(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out)


def _run(args: list[str], capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    code = main([*args, "--json"])
    return code, _envelope(capsys)


def _task(pack: Any, intent: str) -> dict[str, Any]:
    return next(task for task in load_tasks(pack) if task["intent"] == intent)


def _entry(pack: Any, *, intent: str = "alarm_set", mode: str = "variant") -> dict[str, Any]:
    task = _task(pack, intent)
    seed = {
        "text": "Set an alarm for 06:45 tomorrow",
        "intent": "alarm_set",
        "slots": {"time": "06:45"},
    }
    return {
        "key": f"{task['id']}:{mode}:r1:0",
        "task": task,
        "seed": seed,
        "seed_sha": "a" * 64,
        "mode": mode,
        "round": 1,
        "index": 0,
    }


def _validate(
    tmp_path: Path,
    *,
    entry: dict[str, Any] | None = None,
    text: str,
    intent: Any,
    slots: Any,
    parsed: dict[str, Any] | None | bool = True,
    validators: list[str] | None = None,
    seen_texts: set[str] | None = None,
) -> tuple[str | None, str]:
    pack = load_domain_pack(TOY_PACK)
    entry = entry or _entry(pack)
    heldout_rows = read_jsonl(TOY_PACK / "gold" / "heldout.jsonl")
    from distill_studio_pipeline.synth import _ngrams

    parsed_value = (
        {"text": text, "intent": intent, "slots": slots} if parsed is True else parsed
    )
    return validate_candidate(
        entry=entry,
        parsed=parsed_value,
        text=text,
        intent=intent,
        slots=slots,
        validators=validators or ["schema", "dedupe", "leak_check", "no_new_facts"],
        pack=pack,
        known_intents=set(pack.intents),
        seen_texts=seen_texts or set(),
        heldout_rows=heldout_rows,
        heldout_grams=[_ngrams(str(row.get("text", ""))) for row in heldout_rows],
    )


# ---------------------------------------------------------------------------
# Planning and the dry run
# ---------------------------------------------------------------------------


def test_plan_is_deterministic_and_cycles_modes() -> None:
    pack = load_domain_pack(TOY_PACK)
    tasks = load_tasks(pack)
    from distill_studio_pipeline.config.models import Config

    config = Config.model_validate(
        {
            "project": "plan",
            "version": 1,
            "paths": {"work_root": "./work"},
            "stages": [{"id": "ingest"}],
            "training": {"adapter": "mock"},
            "synthesize": {
                "enabled": True,
                "modes": ["variant", "generate", "label"],
                "rounds": 2,
                "per_task": 3,
                "teacher": "mock",
            },
        }
    )
    pool = {"alarm_set": [{"text": "Set an alarm for 06:45", "intent": "alarm_set",
                           "slots": {"time": "06:45"}}]}
    first = plan_calls(config, tasks, pool, sample=2)
    second = plan_calls(config, tasks, pool, sample=2)

    assert first == second
    assert len(first) == 2 * 2 * 3
    assert [entry["mode"] for entry in first[:3]] == ["variant", "generate", "label"]
    assert len({entry["key"] for entry in first}) == len(first)


def test_dry_run_estimates_without_calls_or_writes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    provider_server: ProviderServer,
) -> None:
    models = (
        "  providers:\n"
        "    - name: cloud_teacher\n"
        f"      base_url: {provider_server.base_url}/v1\n"
        "      api_key_env: TEACHER_API_KEY\n"
        "      model: example-model\n"
        "      timeout_s: 5\n"
        "      concurrency: 2\n"
        "      roles: [teacher]\n"
        "  teacher: cloud_teacher"
    )
    path = _write_config(tmp_path, teacher="cloud_teacher", models=models)
    monkeypatch_env = {"TEACHER_API_KEY": KEY}

    import os

    previous = os.environ.get("TEACHER_API_KEY")
    os.environ["TEACHER_API_KEY"] = monkeypatch_env["TEACHER_API_KEY"]
    try:
        code, payload = _run(["synthesize", "--dry-run", "-c", str(path)], capsys)
    finally:
        if previous is None:
            os.environ.pop("TEACHER_API_KEY", None)
        else:
            os.environ["TEACHER_API_KEY"] = previous

    assert code == 0, payload
    assert payload["data"]["dry_run"] is True
    assert payload["data"]["estimated_calls"] == 24
    assert payload["data"]["estimated_tokens"] > 0
    assert payload["data"]["fits_budget"] is True
    assert provider_server.calls == 0
    assert not (tmp_path / "work" / "data" / "synth").exists()
    assert KEY not in json.dumps(payload)


# ---------------------------------------------------------------------------
# Validators
# ---------------------------------------------------------------------------


def test_validator_schema_rejects_non_json_and_unknown_values(tmp_path: Path) -> None:
    assert _validate(tmp_path, text="hello", intent=None, slots=None, parsed=None)[0] == "schema"
    assert _validate(tmp_path, text="x", intent="not_an_intent", slots={})[0] == "schema"
    assert (
        _validate(tmp_path, text="x", intent="alarm_set", slots={"unknown": "x"})[0]
        == "schema"
    )
    assert (
        _validate(tmp_path, text="x", intent="alarm_set", slots={"time": ["x"]})[0]
        == "schema"
    )


def test_validator_dedupe_rejects_seed_text(tmp_path: Path) -> None:
    seed_text = "Set an alarm for 06:45 tomorrow"
    reason, detail = _validate(
        tmp_path,
        text=seed_text,
        intent="alarm_set",
        slots={"time": "06:45"},
        seen_texts={normalize_text(seed_text)},
    )
    assert reason == "dedupe"
    assert "duplicates" in detail


def test_validator_leak_check_rejects_heldout_text(tmp_path: Path) -> None:
    heldout = read_jsonl(TOY_PACK / "gold" / "heldout.jsonl")[0]
    reason, detail = _validate(
        tmp_path,
        text=heldout["text"],
        intent=heldout["intent"],
        slots=heldout["slots"],
    )
    assert reason == "leak_check"
    assert "heldout" in detail


def test_validator_no_new_facts_rejects_changed_slots_and_numbers(tmp_path: Path) -> None:
    reason, detail = _validate(
        tmp_path,
        text="Please set the alarm for 06:45 tomorrow",
        intent="alarm_set",
        slots={"time": "09:99"},
    )
    assert reason == "no_new_facts"
    assert "slot map" in detail

    reason, detail = _validate(
        tmp_path,
        text="Set an alarm for 9:99 tomorrow",
        intent="alarm_set",
        slots={"time": "06:45"},
    )
    assert reason == "no_new_facts"
    assert "numeric" in detail


# ---------------------------------------------------------------------------
# Real runs
# ---------------------------------------------------------------------------


def test_synthesize_requires_enablement_and_confirmation(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_config(tmp_path, enabled=False)
    code, payload = _run(["synthesize", "-c", str(path)], capsys)
    assert code == 2
    assert payload["error"]["code"] == "invalid_value"
    assert payload["error"]["field_path"] == "synthesize.enabled"

    _write_config(tmp_path)
    code, payload = _run(["synthesize", "-c", str(path)], capsys)
    assert code == 2
    assert payload["error"]["code"] == "confirmation_required"


def test_synthesize_writes_all_artifacts_and_metadata(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_config(tmp_path)
    code, payload = _run(["synthesize", "--yes", "-c", str(path)], capsys)

    assert code == 0, payload
    data = payload["data"]
    run_dir = tmp_path / "work" / "data" / "synth" / data["run_id"]
    for name in ("candidates.jsonl", "accepted.jsonl", "rejected.jsonl",
                 "report.json", "state.json"):
        assert (run_dir / name).is_file(), name
    assert data["calls"] == data["accepted"] + data["rejected"] == 24
    assert data["stopped_reason"] == "complete"
    assert data["pass_rate"] == 1.0
    assert set(data["rejected_by_reason"]) == set()
    for key in (
        "run_id",
        "teacher",
        "teacher_model",
        "modes",
        "rounds",
        "per_task",
        "sample",
        "calls",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "accepted",
        "rejected",
        "rejected_by_reason",
        "pass_rate",
        "budget",
        "stopped_reason",
        "started_at",
        "completed_at",
        "duration_s",
    ):
        assert key in data, key
    assert data["calls"] > 0
    assert data["total_tokens"] == data["prompt_tokens"] + data["completion_tokens"]

    accepted = read_jsonl(run_dir / "accepted.jsonl")
    assert accepted
    for row in accepted:
        meta = row["meta"]
        assert meta["source"] == "teacher"
        assert meta["teacher_model"] == "mock"
        assert meta["round"] == 1
        assert len(meta["seed_sha"]) == 64
        assert meta["task_id"]
        assert meta["mode"] in {"variant", "generate", "label"}


def test_synthesize_rejects_bad_teacher_output_with_a_reason_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = ProviderServer()
    server.responder = lambda _request: (200, chat_completion("not json at all"), {})
    try:
        models = (
            "  providers:\n"
            "    - name: cloud_teacher\n"
            f"      base_url: {server.base_url}\n"
            "      api_key_env: TEACHER_API_KEY\n"
            "      model: example-model\n"
            "      timeout_s: 5\n"
            "      concurrency: 2\n"
            "      roles: [teacher]\n"
            "  teacher: cloud_teacher"
        )
        path = _write_config(tmp_path, teacher="cloud_teacher", models=models)
        import os

        previous = os.environ.get("TEACHER_API_KEY")
        os.environ["TEACHER_API_KEY"] = KEY
        try:
            code, payload = _run(["synthesize", "--yes", "--sample", "1", "-c", str(path)], capsys)
        finally:
            if previous is None:
                os.environ.pop("TEACHER_API_KEY", None)
            else:
                os.environ["TEACHER_API_KEY"] = previous
    finally:
        server.close()

    assert code == 0, payload
    assert payload["data"]["accepted"] == 0
    assert payload["data"]["rejected"] == 2
    assert payload["data"]["rejected_by_reason"]["schema"] == 2
    assert KEY not in json.dumps(payload)
    rejected = read_jsonl(
        tmp_path / "work" / "data" / "synth" / payload["data"]["run_id"] / "rejected.jsonl"
    )
    assert all(row["reason"] == "schema" for row in rejected)
    assert all(row["raw_response"] == "not json at all" for row in rejected)


def test_budget_stops_and_resume_completes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_config(tmp_path, max_calls=3, concurrency=1)
    code, first = _run(["synthesize", "--yes", "-c", str(path)], capsys)
    assert code == 0, first
    assert first["data"]["stopped_reason"] == "budget"
    assert first["data"]["calls"] == 3
    run_id = first["data"]["run_id"]
    run_dir = tmp_path / "work" / "data" / "synth" / run_id
    assert (run_dir / "accepted.jsonl").is_file()
    partial = read_jsonl(run_dir / "candidates.jsonl")
    assert len(partial) == 3

    _write_config(tmp_path, max_calls=100, concurrency=1)
    code, second = _run(
        ["synthesize", "--yes", "--resume", "--run-id", run_id, "-c", str(path)], capsys
    )
    assert code == 0, second
    assert second["data"]["run_id"] == run_id
    assert second["data"]["stopped_reason"] == "complete"
    assert second["data"]["calls"] == 24
    assert len(read_jsonl(run_dir / "candidates.jsonl")) == 24
    assert len(read_jsonl(run_dir / "accepted.jsonl")) == 24
    assert (run_dir / "rejected.jsonl").is_file()


def test_resume_reuses_the_first_run_sample_without_repeating_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_config(tmp_path, max_calls=2, concurrency=1, sample=None)
    code, first = _run(
        ["synthesize", "--yes", "--sample", "2", "--run-id", "sampled-run", "-c", str(path)],
        capsys,
    )
    assert code == 0, first
    assert first["data"]["stopped_reason"] == "budget"
    assert first["data"]["calls"] == 2
    run_dir = tmp_path / "work" / "data" / "synth" / "sampled-run"
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    assert state["sample"] == 2

    _write_config(tmp_path, max_calls=100, concurrency=1, sample=None)
    code, second = _run(
        ["synthesize", "--yes", "--resume", "--run-id", "sampled-run", "-c", str(path)], capsys
    )
    assert code == 0, second
    assert second["data"]["stopped_reason"] == "complete"
    assert second["data"]["calls"] == 4
    assert second["data"]["sample"] == 2
    assert len(read_jsonl(run_dir / "candidates.jsonl")) == 4
    assert len(read_jsonl(run_dir / "accepted.jsonl")) == 4

    # An explicit --sample still wins on resume: widen the plan to two tasks.
    wider = tmp_path / "wider"
    wider.mkdir()
    path = _write_config(wider, max_calls=1, concurrency=1)
    code, narrow = _run(
        ["synthesize", "--yes", "--sample", "1", "--run-id", "widened", "-c", str(path)],
        capsys,
    )
    assert code == 0, narrow
    assert narrow["data"]["stopped_reason"] == "budget"
    assert narrow["data"]["calls"] == 1

    _write_config(wider, max_calls=100, concurrency=1)
    code, widened = _run(
        [
            "synthesize",
            "--yes",
            "--resume",
            "--sample",
            "2",
            "--run-id",
            "widened",
            "-c",
            str(path),
        ],
        capsys,
    )
    assert code == 0, widened
    assert widened["data"]["sample"] == 2
    assert widened["data"]["calls"] == 4
    assert widened["data"]["stopped_reason"] == "complete"


def test_token_budget_stops_after_the_first_bounded_chunk(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_config(tmp_path, max_calls=100, max_tokens=1, concurrency=1)
    code, payload = _run(["synthesize", "--yes", "-c", str(path)], capsys)
    assert code == 0, payload
    assert payload["data"]["stopped_reason"] == "budget"
    assert payload["data"]["calls"] >= 1
    assert payload["data"]["completion_tokens"] >= 0


def test_resume_rejects_an_unknown_run_id(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_config(tmp_path)
    code, payload = _run(
        ["synthesize", "--yes", "--resume", "--run-id", "missing-run", "-c", str(path)],
        capsys,
    )
    assert code == 2
    assert payload["error"]["code"] == "invalid_value"
    assert "unknown synthesis run" in payload["error"]["message"].lower()


def test_missing_teacher_reports_a_readable_config_example(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "distill.yaml"
    path.write_text(
        CONFIG.format(
            pack=TOY_PACK,
            teacher="none",
            enabled="true",
            max_calls=10,
            max_tokens=1000,
            concurrency=1,
            judge="rule",
            models="  providers: []",
            sample="null",
        ).replace("teacher: none", "teacher: null"),
        encoding="utf-8",
    )
    code, payload = _run(["synthesize", "--dry-run", "-c", str(path)], capsys)
    assert code == 2
    assert payload["error"]["code"] == "invalid_value"
    assert "models:\n  providers:" in payload["error"]["hint"]
    assert "teacher: cloud_teacher" in payload["error"]["hint"]


def test_accepted_rows_freeze_into_a_teacher_version_and_run_consumes_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_config(tmp_path)
    code, synth = _run(["synthesize", "--yes", "-c", str(path)], capsys)
    assert code == 0, synth

    run_id = synth["data"]["run_id"]
    code, frozen = _run(
        ["data", "freeze", "--name", "synth-v1", "--source", f"synth:{run_id}", "-c", str(path)],
        capsys,
    )
    assert code == 0, frozen
    manifest_path = tmp_path / "work" / "data" / "versions" / frozen["data"]["id"] / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["source"] == {
        "type": "teacher",
        "label": f"synth:{run_id}",
        "run_id": run_id,
    }

    code, alias = _run(
        [
            "data",
            "freeze",
            "--name",
            "synth-alias",
            "--source",
            f"teacher:{run_id}",
            "-c",
            str(path),
        ],
        capsys,
    )
    assert code == 0, alias
    assert alias["data"]["id"] == frozen["data"]["id"]

    code, run = _run(["run", "--run-id", "full-synth", "--from", "ingest", "-c", str(path)], capsys)
    assert code == 0, run
    assert [stage["id"] for stage in run["data"]["stages"]].count("synthesize") == 1
    assert run["data"]["verdict"] == "pass"
    summary = json.loads(
        (tmp_path / "work" / "eval" / "full-synth" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["suites"][0]["total"] == 30


def test_synthesize_stage_can_override_the_teacher(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    models = (
        "  providers:\n"
        "    - name: cloud_teacher\n"
        "      base_url: http://127.0.0.1:9/v1\n"
        "      api_key_env: TEACHER_API_KEY\n"
        "      model: example-model\n"
        "      roles: [teacher]\n"
        "  teacher: cloud_teacher"
    )
    path = _write_config(tmp_path, teacher="mock", models=models)
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "  teacher: mock\n", "  teacher: cloud_teacher\n"
        ),
        encoding="utf-8",
    )

    code, payload = _run(
        ["run", "--run-id", "stage-teacher", "--from", "synthesize", "-c", str(path)],
        capsys,
    )

    assert code == 0, payload
    report = json.loads(
        (tmp_path / "work" / "data" / "synth" / "stage-teacher" / "report.json").read_text(
            encoding="utf-8"
        )
    )
    assert report["teacher"] == "mock"


def test_run_from_synthesize_records_the_stage_before_ingest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _write_config(tmp_path)
    code, payload = _run(
        ["run", "--run-id", "from-synth", "--from", "synthesize", "-c", str(path)], capsys
    )
    assert code == 0, payload
    stages = [stage["id"] for stage in payload["data"]["stages"]]
    assert stages[:2] == ["synthesize", "ingest"]
    assert payload["data"]["verdict"] == "pass"
    with __import__("sqlite3").connect(tmp_path / "work" / "state.sqlite") as conn:
        row = conn.execute(
            "SELECT status FROM stages WHERE run_id = ? AND stage_id = 'synthesize'",
            ("from-synth",),
        ).fetchone()
    assert row is not None
    assert row[0] == "succeeded"


def test_run_from_synthesize_honours_the_configured_sample(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # The stage reads sample from config only; two tasks cost four calls.
    path = _write_config(tmp_path, sample=2)
    code, payload = _run(
        ["run", "--run-id", "sampled-stage", "--from", "synthesize", "-c", str(path)], capsys
    )
    assert code == 0, payload
    report = json.loads(
        (tmp_path / "work" / "data" / "synth" / "sampled-stage" / "report.json").read_text(
            encoding="utf-8"
        )
    )
    assert report["sample"] == 2
    assert report["calls"] == 4
    assert report["stopped_reason"] == "complete"
