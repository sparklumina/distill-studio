"""Validator and stage-runner plugins: discovery, contracts and failures.

Both extension points follow the same discovery model as the judge and
training-adapter plugins: a file in the domain pack first, then an entry point,
then the built-in implementation. Built-in validators are never replaceable; a
stage runner only replaces the implementation of one of the eight canonical
stage ids.
"""

from __future__ import annotations

import importlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from conftest import TOY_PACK

from distill_studio_pipeline import lineage, plugins
from distill_studio_pipeline.cli import main
from distill_studio_pipeline.config import validate_path
from distill_studio_pipeline.domain_pack import load_domain_pack
from distill_studio_pipeline.errors import PipelineError
from distill_studio_pipeline.synth import validate_candidate
from distill_studio_pipeline.util import read_jsonl

REPO_ROOT = Path(__file__).resolve().parents[3]
EXAMPLE_PLUGIN_SRC = REPO_ROOT / "examples" / "plugins" / "src"
EXAMPLE_VALIDATOR = EXAMPLE_PLUGIN_SRC / "distill_studio_plugin_example" / "validators.py"
EXAMPLE_RUNNER = EXAMPLE_PLUGIN_SRC / "distill_studio_plugin_example" / "report.py"

MIN_WORDS_PLUGIN = '''\
MIN_WORDS = 5


def validate(candidate):
    words = str(candidate.get("text") or "").split()
    if len(words) >= MIN_WORDS:
        return True, ""
    return False, f"text has only {len(words)} word(s)"
'''

REJECTING_PLUGIN = '''\
def validate(candidate):
    return False, "blocked by the test validator"
'''

BROKEN_IMPORT_PLUGIN = '''\
raise RuntimeError("this validator cannot import")
'''

NO_VALIDATE_PLUGIN = '''\
VALUE = 1
'''

BAD_RETURN_PLUGIN = '''\
def validate(candidate):
    return True
'''

BAD_FLAG_PLUGIN = '''\
def validate(candidate):
    return "yes", "not a boolean"
'''

RAISING_PLUGIN = '''\
def validate(candidate):
    raise KeyError("field")
'''

REPORT_RUNNER = '''\
from distill_studio_pipeline.stages import report as builtin_report
from distill_studio_pipeline.stages.base import StageResult
from distill_studio_pipeline.util import file_artifacts, write_text_atomic

MARKER = "REPORTED_BY_PLUGIN.txt"


def run(context):
    result = builtin_report.run(context)
    path = context.work_root / "reports" / context.run_id / MARKER
    write_text_atomic(path, "rendered by a domain-pack runner\\n")
    data = dict(result.data)
    data["plugin"] = "domain-pack"
    return StageResult(
        data=data,
        artifacts=[
            *result.artifacts,
            *file_artifacts([path], base=context.work_root, kind="report"),
        ],
    )
'''

BREAKING_RUNNER = '''\
raise RuntimeError("this runner cannot import")
'''

WRONG_RESULT_RUNNER = '''\
def run(context):
    return {"not": "a StageResult"}
'''

SYNTH_CONFIG = """\
project: plugin-synth
version: 1
paths:
  work_root: ./work
  domain_pack: {pack}
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: synthesize, kind: builtin, teacher: mock }}
  - {{ id: render, kind: builtin }}
  - {{ id: train, kind: adapter, adapter: mock }}
training:
  adapter: mock
  preset: qwen3.5-0.8b
synthesize:
  enabled: true
  modes: [variant, generate]
  rounds: 1
  per_task: 2
  sample: 1
  budget: {{ max_calls: 20, max_tokens: 50000, concurrency: 2 }}
  validators: {validators}
  teacher: mock
"""

RUN_CONFIG = """\
project: plugin-run
version: 1
paths:
  work_root: ./work
  domain_pack: {pack}
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: render, kind: builtin }}
  - {{ id: mix, kind: builtin }}
  - {{ id: train, kind: adapter, adapter: mock }}
  - {{ id: eval, kind: builtin, judge: rule }}
  - {{ id: gate, kind: builtin, gates: [pass_rate] }}
  - {{ id: report, kind: builtin }}
gates:
  pass_rate: {{ metric: pass_rate, op: ">=", value: 0.0 }}
training:
  adapter: mock
  preset: qwen3.5-0.8b
eval:
  target: mock
"""


class FakeEntryPoint:
    """A minimal stand-in for ``importlib.metadata.EntryPoint``."""

    def __init__(self, name: str, value: str, group: str) -> None:
        self.name = name
        self.value = value
        self.group = group

    def load(self) -> Any:
        module_name, _, attribute = self.value.partition(":")
        target = importlib.import_module(module_name)
        return getattr(target, attribute) if attribute else target


def _patch_entry_points(
    monkeypatch: pytest.MonkeyPatch, entries: list[FakeEntryPoint]
) -> None:
    def fake(group: str | None = None, **_kwargs: Any) -> list[FakeEntryPoint]:
        if group is None:
            return list(entries)
        return [entry for entry in entries if entry.group == group]

    monkeypatch.setattr("importlib.metadata.entry_points", fake)
    plugins.reset_cache()


@pytest.fixture(autouse=True)
def _fresh_plugin_cache():
    plugins.reset_cache()
    yield
    plugins.reset_cache()


def _copy_pack(tmp_path: Path) -> Path:
    target = tmp_path / "domain"
    shutil.copytree(TOY_PACK, target)
    return target


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _write_config(tmp_path: Path, template: str, **values: Any) -> Path:
    path = tmp_path / "distill.yaml"
    path.write_text(template.format(**values), encoding="utf-8")
    return path


def _config_error(result: Any, code: str):
    for error in result.errors:
        if error["code"] == code:
            return error
    raise AssertionError(f"no {code} error: {result.errors}")


def _freeze_data(capsys: pytest.CaptureFixture[str]) -> None:
    """Freeze the toy template so ``run`` has a data version to ingest."""
    assert (
        main(["data", "freeze", "--name", "toy-v1", "--source", "template:toy-nlu", "--json"])
        == 0
    )
    capsys.readouterr()


def _envelope(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    return json.loads(capsys.readouterr().out)


def _candidate_entry() -> dict[str, Any]:
    task = {
        "id": "alarm-time",
        "intent": "alarm_set",
        "description": "Ask to set an alarm at a particular time.",
        "slots": ["time"],
        "constraints": [],
        "seed_examples": [],
        "target_count": None,
    }
    return {
        "key": "alarm-time:variant:r1:0",
        "task": task,
        "seed": {
            "text": "Set an alarm for 06:45",
            "intent": "alarm_set",
            "slots": {"time": "06:45"},
        },
        "seed_sha": "b" * 64,
        "mode": "variant",
        "round": 1,
        "index": 0,
    }


def _validate(
    pack_root: Path, *, text: str, validators: list[str]
) -> tuple[str | None, str]:
    pack = load_domain_pack(pack_root)
    slots = {"time": "06:45"}
    return validate_candidate(
        entry=_candidate_entry(),
        parsed={"text": text, "intent": "alarm_set", "slots": slots},
        text=text,
        intent="alarm_set",
        slots=slots,
        validators=validators,
        pack=pack,
        known_intents=set(pack.intents),
        seen_texts=set(),
        heldout_rows=[],
        heldout_grams=[],
    )


# ---------------------------------------------------------------------------
# Validator discovery through the configuration contract
# ---------------------------------------------------------------------------


def test_the_builtin_validator_list_is_valid(tmp_path: Path) -> None:
    _write_config(
        tmp_path,
        SYNTH_CONFIG,
        pack=TOY_PACK,
        validators="[schema, dedupe, leak_check, no_new_facts]",
    )

    result = validate_path(tmp_path / "distill.yaml")

    assert result.ok, result.errors


def test_an_unknown_validator_name_lists_the_available_names(tmp_path: Path) -> None:
    _write_config(tmp_path, SYNTH_CONFIG, pack=TOY_PACK, validators="[schema, shcema]")

    result = validate_path(tmp_path / "distill.yaml")

    assert not result.ok
    error = _config_error(result, "validator_invalid")
    assert error["field_path"] == "synthesize.validators.1"
    assert error["did_you_mean"] == "schema"
    assert "schema" in error["hint"]
    assert "dedupe" in error["hint"]


def test_a_domain_pack_validator_file_is_a_valid_name(tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    _write(pack / "validators" / "min_words.py", MIN_WORDS_PLUGIN)
    _write_config(
        tmp_path,
        SYNTH_CONFIG,
        pack=pack,
        validators="[schema, dedupe, leak_check, no_new_facts, min_words]",
    )

    result = validate_path(tmp_path / "distill.yaml")

    assert result.ok, result.errors


def test_a_broken_validator_file_is_not_imported_by_a_config_check(tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    _write(pack / "validators" / "broken.py", BROKEN_IMPORT_PLUGIN)
    _write_config(tmp_path, SYNTH_CONFIG, pack=pack, validators="[broken]")

    result = validate_path(tmp_path / "distill.yaml")

    # Name resolution is read-only: the file is discoverable, so the config is
    # valid and the import failure surfaces when synthesize actually runs.
    assert result.ok, result.errors
    with pytest.raises(PipelineError) as caught:
        _validate(pack, text="Set an alarm for 06:45 tomorrow", validators=["broken"])
    assert caught.value.code == "validator_invalid"
    assert "failed to import" in caught.value.message


def test_a_config_check_does_not_load_entry_point_plugins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class NeverLoad(FakeEntryPoint):
        def load(self) -> Any:
            raise AssertionError("a config check must not import a plugin")

    _patch_entry_points(
        monkeypatch,
        [
            NeverLoad(
                "min_words",
                "distill_studio_plugin_example.validators:validate",
                plugins.VALIDATOR_GROUP,
            )
        ],
    )
    _write_config(tmp_path, SYNTH_CONFIG, pack=TOY_PACK, validators="[schema, min_words]")

    result = validate_path(tmp_path / "distill.yaml")

    assert result.ok, result.errors


def test_a_broken_entry_point_validator_is_structured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class BrokenEntry(FakeEntryPoint):
        def load(self) -> Any:
            raise ImportError("missing dependency")

    pack = _copy_pack(tmp_path)
    _patch_entry_points(
        monkeypatch,
        [
            BrokenEntry(
                "min_words",
                "distill_studio_plugin_example.validators:validate",
                plugins.VALIDATOR_GROUP,
            )
        ],
    )

    with pytest.raises(PipelineError) as caught:
        _validate(pack, text="Set an alarm for 06:45 tomorrow", validators=["min_words"])

    assert caught.value.code == "validator_invalid"
    assert "failed to import" in caught.value.message
    assert "missing dependency" in caught.value.message


def test_a_stage_runner_plugin_is_reported_as_a_warning(tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    _write(pack / "runners" / "report.py", REPORT_RUNNER)
    _write_config(tmp_path, RUN_CONFIG, pack=pack)

    result = validate_path(tmp_path / "distill.yaml")

    assert result.ok, result.errors
    warning = next(
        warning for warning in result.warnings if warning["code"] == "stage_runner_plugin"
    )
    assert warning["field_path"] == "stages.6.id"
    assert "domain pack" in warning["message"]


# ---------------------------------------------------------------------------
# The validator runtime contract
# ---------------------------------------------------------------------------


def test_a_file_validator_accepts_and_rejects_candidates(tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    _write(pack / "validators" / "min_words.py", MIN_WORDS_PLUGIN)

    accepted, detail = _validate(
        pack, text="Set an alarm for 06:45 tomorrow", validators=["min_words"]
    )
    assert accepted is None and detail == ""

    reason, detail = _validate(pack, text="Set alarm", validators=["min_words"])

    assert reason == "text has only 2 word(s)"
    assert "min_words" in detail


def test_a_builtin_validator_cannot_be_overridden(tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    _write(pack / "validators" / "schema.py", REJECTING_PLUGIN)

    reason, _ = _validate(
        pack, text="Set an alarm for 06:45 tomorrow", validators=["schema"]
    )

    assert reason is None
    assert plugins.validator_source("schema", pack_root=pack) == "builtin"


@pytest.mark.parametrize(
    ("source", "needle"),
    [
        (BROKEN_IMPORT_PLUGIN, "failed to import"),
        (NO_VALIDATE_PLUGIN, "does not define"),
        (RAISING_PLUGIN, "raised KeyError"),
        (BAD_RETURN_PLUGIN, "two-item tuple"),
        (BAD_FLAG_PLUGIN, "boolean"),
    ],
)
def test_a_broken_validator_is_a_structured_error(
    tmp_path: Path, source: str, needle: str
) -> None:
    pack = _copy_pack(tmp_path)
    _write(pack / "validators" / "broken.py", source)

    with pytest.raises(PipelineError) as caught:
        _validate(pack, text="Set an alarm for 06:45 tomorrow", validators=["broken"])

    error = caught.value
    assert error.code == "validator_invalid", error
    assert error.exit_code == 2
    assert error.field_path == "synthesize.validators"
    assert needle in error.message
    assert "broken.py" in error.message


def test_an_entry_point_validator_is_discovered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack = _copy_pack(tmp_path)
    monkeypatch.syspath_prepend(str(EXAMPLE_PLUGIN_SRC))
    _patch_entry_points(
        monkeypatch,
        [
            FakeEntryPoint(
                "min_words",
                "distill_studio_plugin_example.validators:validate",
                plugins.VALIDATOR_GROUP,
            )
        ],
    )

    assert plugins.validator_source("min_words", pack_root=pack) == "entry_point"
    accepted, _ = _validate(
        pack, text="Please set an alarm for 06:45 tomorrow", validators=["min_words"]
    )
    assert accepted is None
    reason, _ = _validate(pack, text="set alarm", validators=["min_words"])
    assert reason is not None and "5" in reason


def test_a_validator_name_cannot_escape_the_domain_pack(tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    _write(tmp_path / "evil.py", MIN_WORDS_PLUGIN)

    assert plugins.validator_source("../../evil", pack_root=pack) is None
    with pytest.raises(PipelineError) as caught:
        _validate(pack, text="Set an alarm", validators=["../../evil"])

    assert caught.value.code == "validator_invalid"
    assert "Unknown validator" in caught.value.message


def test_an_unknown_validator_at_runtime_stops_the_chain() -> None:
    with pytest.raises(PipelineError) as caught:
        _validate(TOY_PACK, text="Set an alarm", validators=["nope"])

    assert caught.value.code == "validator_invalid"
    assert "nope" in caught.value.message


def test_synthesize_runs_a_plugin_validator_end_to_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    pack = _copy_pack(tmp_path)
    _write(pack / "validators" / "min_words.py", MIN_WORDS_PLUGIN)
    _write_config(
        tmp_path,
        SYNTH_CONFIG,
        pack=pack,
        validators="[schema, dedupe, leak_check, no_new_facts, min_words]",
    )

    code = main(["synthesize", "--yes", "--sample", "1", "--json"])

    payload = _envelope(capsys)
    assert code == 0, payload
    report = payload["data"]
    assert report["accepted"] == 1
    assert report["rejected"] == 1
    assert "text has only 4 word(s)" in json.dumps(report["rejected_by_reason"])
    synth_dir = tmp_path / "work" / "data" / "synth" / report["run_id"]
    rejected = read_jsonl(synth_dir / "rejected.jsonl")
    assert rejected[0]["reason"] == "text has only 4 word(s)"


# ---------------------------------------------------------------------------
# Stage runner plugins
# ---------------------------------------------------------------------------


def test_a_domain_pack_runner_replaces_a_builtin_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    pack = _copy_pack(tmp_path)
    _write(pack / "runners" / "report.py", REPORT_RUNNER)
    _write_config(tmp_path, RUN_CONFIG, pack=pack)
    _freeze_data(capsys)

    code = main(["run", "--run-id", "plugin-run", "--json"])

    payload = _envelope(capsys)
    assert code == 0, payload
    assert payload["data"]["status"] == "succeeded"
    work = tmp_path / "work"
    marker = work / "reports" / "plugin-run" / "REPORTED_BY_PLUGIN.txt"
    assert marker.is_file()
    assert "reports/plugin-run/REPORTED_BY_PLUGIN.txt" in payload["data"]["artifacts"]
    with lineage.connect(work) as conn:
        stage = lineage.get_stage(conn, "plugin-run", "report")
        assert stage["status"] == "succeeded"
        seals = [row["artifact_path"] for row in conn.execute("SELECT * FROM seals")]
    assert "reports/plugin-run/REPORTED_BY_PLUGIN.txt" in seals


def test_a_domain_pack_runner_serves_a_from_to_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    pack = _copy_pack(tmp_path)
    _write_config(tmp_path, RUN_CONFIG, pack=pack)
    _freeze_data(capsys)
    assert main(["run", "--run-id", "resume-run", "--json"]) == 0
    capsys.readouterr()
    _write(pack / "runners" / "report.py", REPORT_RUNNER)

    code = main(
        ["run", "--run-id", "resume-run", "--from", "report", "--to", "report", "--json"]
    )

    payload = _envelope(capsys)
    assert code == 0, payload
    assert payload["data"]["status"] == "succeeded"
    marker = tmp_path / "work" / "reports" / "resume-run" / "REPORTED_BY_PLUGIN.txt"
    assert marker.is_file()
    with lineage.connect(tmp_path / "work") as conn:
        assert conn.execute("SELECT count(*) FROM runs").fetchone()[0] == 1
        assert lineage.get_stage(conn, "resume-run", "train")["status"] == "succeeded"


def test_an_entry_point_runner_replaces_a_builtin_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(EXAMPLE_PLUGIN_SRC))
    _write_config(tmp_path, RUN_CONFIG, pack=TOY_PACK)
    _freeze_data(capsys)
    _patch_entry_points(
        monkeypatch,
        [
            FakeEntryPoint(
                "report",
                "distill_studio_plugin_example.report:run",
                plugins.STAGE_RUNNER_GROUP,
            )
        ],
    )

    code = main(["run", "--run-id", "entry-run", "--json"])

    payload = _envelope(capsys)
    assert code == 0, payload
    summary = tmp_path / "work" / "reports" / "entry-run" / "plugin-summary.json"
    assert summary.is_file()
    detail = json.loads(summary.read_text(encoding="utf-8"))
    assert detail["plugin"] == "distill-studio-plugin-example"
    assert payload["data"]["report"]["verdict"] == detail["verdict"]


def test_a_broken_stage_runner_fails_the_stage_structurally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    pack = _copy_pack(tmp_path)
    _write(pack / "runners" / "report.py", BREAKING_RUNNER)
    _write_config(tmp_path, RUN_CONFIG, pack=pack)
    _freeze_data(capsys)

    code = main(["run", "--run-id", "broken-run", "--json"])

    payload = _envelope(capsys)
    assert code == 2, payload
    assert payload["data"]["status"] == "failed"
    errors = payload["data"]["result"]["errors"]
    assert errors[0]["code"] == "stage_runner_invalid"
    assert "failed to import" in errors[0]["message"]
    with lineage.connect(tmp_path / "work") as conn:
        stage = lineage.get_stage(conn, "broken-run", "report")
        assert stage["status"] == "failed"
        assert json.loads(stage["error_json"])["code"] == "stage_runner_invalid"
        assert lineage.get_stage(conn, "broken-run", "train")["status"] == "succeeded"


def test_a_stage_runner_must_return_a_stage_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    pack = _copy_pack(tmp_path)
    _write(pack / "runners" / "report.py", WRONG_RESULT_RUNNER)
    _write_config(tmp_path, RUN_CONFIG, pack=pack)
    _freeze_data(capsys)

    code = main(["run", "--run-id", "wrong-run", "--json"])

    payload = _envelope(capsys)
    assert code == 2
    assert payload["data"]["result"]["errors"][0]["code"] == "stage_runner_invalid"
    assert "StageResult" in payload["data"]["result"]["errors"][0]["message"]


def test_a_domain_pack_runner_wins_over_an_entry_point(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(EXAMPLE_PLUGIN_SRC))
    pack = _copy_pack(tmp_path)
    _write(pack / "runners" / "report.py", REPORT_RUNNER)
    _write_config(tmp_path, RUN_CONFIG, pack=pack)
    _freeze_data(capsys)
    _patch_entry_points(
        monkeypatch,
        [
            FakeEntryPoint(
                "report",
                "distill_studio_plugin_example.report:run",
                plugins.STAGE_RUNNER_GROUP,
            )
        ],
    )

    code = main(["run", "--run-id", "precedence-run", "--json"])

    payload = _envelope(capsys)
    assert code == 0, payload
    reports = tmp_path / "work" / "reports" / "precedence-run"
    assert (reports / "REPORTED_BY_PLUGIN.txt").is_file()
    assert not (reports / "plugin-summary.json").exists()


def test_a_single_stage_command_uses_a_domain_pack_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    pack = _copy_pack(tmp_path)
    _write_config(tmp_path, RUN_CONFIG, pack=pack)
    _freeze_data(capsys)
    assert main(["run", "--run-id", "single-run", "--json"]) == 0
    capsys.readouterr()
    _write(pack / "runners" / "report.py", REPORT_RUNNER)

    code = main(["report", "--run", "single-run", "--json"])

    payload = _envelope(capsys)
    assert code == 0, payload
    assert payload["ok"] is True
    marker = tmp_path / "work" / "reports" / "single-run" / "REPORTED_BY_PLUGIN.txt"
    assert marker.is_file()


def test_a_plugin_cannot_add_a_stage_id(tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    _write(pack / "runners" / "explode.py", REPORT_RUNNER)

    with pytest.raises(KeyError):
        plugins.resolve_stage_runner("explode", pack_root=pack)
    assert plugins.stage_runner_source("explode", pack_root=pack) is None


# ---------------------------------------------------------------------------
# The shipped example plugin package
# ---------------------------------------------------------------------------


def test_the_example_plugin_files_exist() -> None:
    assert EXAMPLE_VALIDATOR.is_file()
    assert EXAMPLE_RUNNER.is_file()
    pyproject = REPO_ROOT / "examples" / "plugins" / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    assert "distill_studio.validator" in text
    assert "distill_studio.stage_runner" in text


def test_the_example_validator_module_honours_the_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(EXAMPLE_PLUGIN_SRC))
    module = importlib.import_module("distill_studio_plugin_example.validators")

    assert module.validate({"text": "Please set an alarm for 06:45 tomorrow"}) == (True, "")
    passed, reason = module.validate({"text": "set alarm"})
    assert passed is False
    assert "5" in reason
