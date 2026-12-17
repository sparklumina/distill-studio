"""Semantic validation of distill.yaml v1."""

from __future__ import annotations

from pathlib import Path

from distill_studio_pipeline.config import validate_path

BASE = """\
project: demo
version: 1
paths:
  work_root: ./work
stages:
  - { id: ingest, kind: builtin }
  - { id: train, kind: adapter, adapter: mock }
training:
  adapter: mock
"""


def _validate(tmp_path: Path, text: str):
    path = tmp_path / "distill.yaml"
    path.write_text(text, encoding="utf-8")
    return validate_path(path)


def _codes(result) -> list[str]:
    return [error["code"] for error in result.errors]


def _error(result, code: str, field_path: str | None = None):
    for error in result.errors:
        if error["code"] == code and (field_path is None or error["field_path"] == field_path):
            return error
    raise AssertionError(f"no {code} error for {field_path}: {result.errors}")


def test_full_config_is_valid_and_normalised(valid_config_file: Path) -> None:
    result = validate_path(valid_config_file)

    assert result.ok, result.errors
    assert result.error is None
    assert result.config is not None
    assert result.config["project"] == "toy-studio"
    assert result.config["data"]["format"] == "jsonl"
    assert result.config["inference"]["port"] == 8440
    assert result.config["inference"]["lines"][0]["name"] == "default"
    assert result.config["service"]["port"] == 8427


def test_minimal_config_gets_defaults(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE)

    assert result.ok, result.errors
    assert result.config is not None
    paths = result.config["paths"]
    assert paths["domain_pack"] == "./domain"
    assert paths["models_dir"] == "./work/models"
    line = result.config["inference"]["lines"][0]
    assert line == {
        "name": "default",
        "mode": "mock",
        "model_name": "demo",
        "prompt_template": "{query}",
        "defaults": {
            "temperature": 0.0,
            "top_p": 1.0,
            "max_tokens": 256,
            "system_prompt": "",
        },
        "gpu": None,
        "vllm_port": None,
        "ckpt_root": None,
        "vllm_args": {},
        "base_url": None,
        "api_key_env": None,
        "model": None,
        "timeout_s": None,
    }
    assert result.config["synthesize"]["validators"] == [
        "schema",
        "dedupe",
        "leak_check",
        "no_new_facts",
    ]


def test_missing_project_is_missing_key(tmp_path: Path) -> None:
    text = BASE.replace("project: demo\n", "")

    result = _validate(tmp_path, text)

    assert not result.ok
    error = _error(result, "missing_key", "project")
    assert error["hint"]


def test_unknown_top_level_key_suggests_project(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE.replace("project: demo", "projct: demo"))

    assert not result.ok
    error = _error(result, "unknown_key", "projct")
    assert error["did_you_mean"] == "project"


def test_unknown_nested_key_suggests_full_path(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE.replace("work_root: ./work", "work_rot: ./work"))

    assert not result.ok
    error = _error(result, "unknown_key", "paths.work_rot")
    assert error["did_you_mean"] == "paths.work_root"


def test_relative_path_escaping_the_config_dir_is_rejected(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE.replace("work_root: ./work", "work_root: ../../escape"))

    assert not result.ok
    error = _error(result, "path_out_of_bounds", "paths.work_root")
    assert error["hint"]


def test_absolute_paths_are_allowed(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE.replace("work_root: ./work", "work_root: /tmp/absolute"))

    assert result.ok, result.errors


def test_empty_path_is_out_of_bounds(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE.replace("work_root: ./work", 'work_root: ""'))

    assert not result.ok
    _error(result, "path_out_of_bounds", "paths.work_root")


def test_secret_literal_is_rejected(tmp_path: Path) -> None:
    secret = "sk" + "-" + "A" * 24

    result = _validate(tmp_path, BASE.replace("project: demo", f'project: "{secret}"'))

    assert not result.ok
    error = _error(result, "secret_literal", "project")
    assert "api_key_env" in error["hint"] or "${" in error["hint"]


def test_bearer_token_literal_is_rejected(tmp_path: Path) -> None:
    secret = "Bear" + "er " + "x" * 24

    result = _validate(tmp_path, BASE.replace("project: demo", f'project: "{secret}"'))

    assert not result.ok
    _error(result, "secret_literal", "project")


def test_invalid_api_key_env_name_is_rejected(tmp_path: Path) -> None:
    text = BASE + """\
models:
  providers:
    - name: p
      base_url: https://example.com
      api_key_env: "bad-name"
      model: m
      roles: [teacher]
"""
    result = _validate(tmp_path, text)

    assert not result.ok
    _error(result, "invalid_value", "models.providers.0.api_key_env")


def test_teacher_reference_must_exist(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE + "models:\n  teacher: nonexistent\n")

    assert not result.ok
    _error(result, "invalid_reference", "models.teacher")


def test_teacher_may_reference_mock(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE + "models:\n  teacher: mock\n")

    assert result.ok, result.errors


def test_stage_gate_reference_must_exist(tmp_path: Path) -> None:
    text = BASE + """\
gates: {}
"""
    text = text.replace(
        "  - { id: ingest, kind: builtin }",
        "  - { id: ingest, kind: builtin }\n  - { id: gate, kind: builtin, gates: [missing_gate] }",
    )
    result = _validate(tmp_path, text)

    assert not result.ok
    _error(result, "invalid_reference", "stages.1.gates.0")


def test_stage_order_must_follow_the_canonical_sequence(tmp_path: Path) -> None:
    text = BASE.replace(
        "  - { id: ingest, kind: builtin }\n"
        "  - { id: train, kind: adapter, adapter: mock }",
        "  - { id: ingest, kind: builtin }\n"
        "  - { id: eval, kind: builtin }\n"
        "  - { id: train, kind: adapter, adapter: mock }",
    )

    result = _validate(tmp_path, text)

    assert not result.ok
    _error(result, "invalid_value", "stages.2.id")


def test_duplicate_stage_id_is_rejected(tmp_path: Path) -> None:
    text = BASE.replace(
        "  - { id: train, kind: adapter, adapter: mock }",
        "  - { id: ingest, kind: builtin }",
    )

    result = _validate(tmp_path, text)

    assert not result.ok
    _error(result, "duplicate_key", "stages.1.id")


def test_unknown_training_preset_is_invalid_reference(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE + "  preset: nope\n")

    assert not result.ok
    _error(result, "invalid_reference", "training.preset")


def test_duplicate_provider_name_is_rejected(tmp_path: Path) -> None:
    text = BASE + """\
models:
  providers:
    - { name: p, base_url: https://a.example, model: m, roles: [teacher] }
    - { name: p, base_url: https://b.example, model: m, roles: [judge] }
"""
    result = _validate(tmp_path, text)

    assert not result.ok
    _error(result, "duplicate_key", "models.providers.1.name")


def test_openai_proxy_line_requires_base_url_and_model(tmp_path: Path) -> None:
    text = BASE + """\
inference:
  lines:
    - { name: proxy, mode: openai_proxy, model_name: p }
"""
    result = _validate(tmp_path, text)

    assert not result.ok
    _error(result, "missing_key", "inference.lines.0.base_url")
    _error(result, "missing_key", "inference.lines.0.model")


def test_vllm_line_requires_ckpt_root(tmp_path: Path) -> None:
    text = BASE + """\
inference:
  lines:
    - { name: local, mode: vllm, model_name: p }
"""
    result = _validate(tmp_path, text)

    assert not result.ok
    _error(result, "missing_key", "inference.lines.0.ckpt_root")


def test_llm_judge_requires_prompt_template(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE + "models:\n  judge: { kind: llm }\n")

    assert not result.ok
    _error(result, "missing_key", "models.judge.prompt_template")


def test_command_adapter_requires_a_command(tmp_path: Path) -> None:
    text = BASE.replace("  adapter: mock\n", "  adapter: command\n")
    result = _validate(tmp_path, text)

    assert not result.ok
    _error(result, "missing_key", "training.command")


def test_port_out_of_range_is_invalid_value(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE + "inference:\n  port: 70000\n")

    assert not result.ok
    _error(result, "invalid_value", "inference.port")


def test_missing_domain_pack_is_a_warning_not_an_error(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE)

    assert result.ok
    assert any(warning["code"] == "domain_pack_missing" for warning in result.warnings)
    warning = next(w for w in result.warnings if w["code"] == "domain_pack_missing")
    assert warning["hint"]
    assert warning["field_path"] == "paths.domain_pack"


def test_an_incomplete_domain_pack_is_domain_pack_invalid(tmp_path: Path) -> None:
    (tmp_path / "domain").mkdir()

    result = _validate(tmp_path, BASE)

    assert not result.ok
    error = _error(result, "domain_pack_invalid", "paths.domain_pack")
    assert "domain.yaml" in error["message"]
    assert "templates.yaml" in error["message"]


def test_empty_provider_roles_is_invalid_value(tmp_path: Path) -> None:
    text = BASE + """\
models:
  providers:
    - { name: p, base_url: https://example.com, model: m, roles: [] }
"""
    result = _validate(tmp_path, text)

    assert not result.ok
    error = _error(result, "invalid_value", "models.providers.0.roles")
    assert error["hint"]


def test_string_port_is_invalid_value(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE + 'service:\n  port: "8427"\n')

    assert not result.ok
    _error(result, "invalid_value", "service.port")


def test_string_gate_value_is_invalid_value(tmp_path: Path) -> None:
    result = _validate(
        tmp_path,
        BASE + 'gates:\n  pass_rate: { metric: pass_rate, op: ">=", value: "0.85" }\n',
    )

    assert not result.ok
    _error(result, "invalid_value", "gates.pass_rate.value")


def test_boolean_gate_value_is_invalid_value(tmp_path: Path) -> None:
    result = _validate(
        tmp_path,
        BASE + 'gates:\n  pass_rate: { metric: pass_rate, op: ">=", value: true }\n',
    )

    assert not result.ok
    _error(result, "invalid_value", "gates.pass_rate.value")


def test_integer_literals_are_still_accepted_for_float_fields(tmp_path: Path) -> None:
    text = BASE + """\
models:
  providers:
    - { name: p, base_url: https://example.com, model: m, timeout_s: 120, roles: [teacher] }
gates:
  pass_rate: { metric: pass_rate, op: ">=", value: 1 }
service:
  port: 8427
"""
    result = _validate(tmp_path, text)

    assert result.ok, result.errors
    assert result.config is not None
    assert result.config["models"]["providers"][0]["timeout_s"] == 120.0
    assert result.config["gates"]["pass_rate"]["value"] == 1.0


def test_line_timeout_s_is_accepted_and_published_in_the_schema(tmp_path: Path) -> None:
    text = BASE + """\
inference:
  lines:
    - { name: default, mode: mock, model_name: demo, timeout_s: 30 }
"""
    result = _validate(tmp_path, text)

    assert result.ok, result.errors
    assert result.config is not None
    assert result.config["inference"]["lines"][0]["timeout_s"] == 30.0


def test_line_timeout_s_must_be_a_positive_number(tmp_path: Path) -> None:
    for literal in ("0", "-5", '"30"'):
        result = _validate(
            tmp_path,
            BASE + f"""\
inference:
  lines:
    - {{ name: default, mode: mock, model_name: demo, timeout_s: {literal} }}
""",
        )

        assert not result.ok, literal
        error = _error(result, "invalid_value", "inference.lines.0.timeout_s")
        assert error["hint"]


def test_unrelated_unknown_key_has_no_suggestion(tmp_path: Path) -> None:
    result = _validate(tmp_path, BASE + "synthesize:\n  bogus: 1\n")

    assert not result.ok
    error = _error(result, "unknown_key", "synthesize.bogus")
    assert error["did_you_mean"] is None


def test_multiple_errors_are_all_reported(tmp_path: Path) -> None:
    text = BASE.replace("project: demo\n", "").replace(
        "work_root: ./work", "work_root: ../../escape"
    )

    result = _validate(tmp_path, text)

    assert not result.ok
    assert len(result.errors) >= 2
    assert "missing_key" in _codes(result)
    assert "path_out_of_bounds" in _codes(result)
    assert result.error == result.errors[0]
