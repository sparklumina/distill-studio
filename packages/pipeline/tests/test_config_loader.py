"""Strict YAML loader: reject everything the contract forbids."""

from __future__ import annotations

import pytest

from distill_studio_pipeline.config import StrictYamlError, load_yaml_text


def test_loads_plain_mapping_and_preserves_env_placeholders() -> None:
    document = load_yaml_text("project: demo\npaths:\n  work_root: ${WORK_ROOT}\n")

    assert document["project"] == "demo"
    assert document["paths"]["work_root"] == "${WORK_ROOT}"


def test_duplicate_key_reports_the_line_of_the_second_occurrence() -> None:
    text = "project: first\nversion: 1\nproject: second\n"

    with pytest.raises(StrictYamlError) as caught:
        load_yaml_text(text)

    error = caught.value
    assert error.code == "duplicate_key"
    assert error.line == 3
    assert "project" in error.message
    assert "line 3" in error.message


def test_anchor_and_alias_are_rejected() -> None:
    text = "project: demo\nbase: &base\n  a: 1\ncopy: *base\n"

    with pytest.raises(StrictYamlError) as caught:
        load_yaml_text(text)

    assert caught.value.code == "yaml_alias_not_allowed"


def test_merge_key_is_rejected() -> None:
    text = "defaults: &defaults\n  a: 1\nproject:\n  <<: *defaults\n"

    with pytest.raises(StrictYamlError) as caught:
        load_yaml_text(text)

    assert caught.value.code == "yaml_alias_not_allowed"


def test_multi_document_input_is_rejected() -> None:
    text = "project: demo\n---\nproject: other\n"

    with pytest.raises(StrictYamlError) as caught:
        load_yaml_text(text)

    assert caught.value.code == "yaml_multi_document"


def test_non_mapping_root_is_rejected() -> None:
    with pytest.raises(StrictYamlError) as caught:
        load_yaml_text("- one\n- two\n")

    assert caught.value.code == "yaml_root_not_mapping"


def test_empty_document_is_rejected() -> None:
    with pytest.raises(StrictYamlError) as caught:
        load_yaml_text("# only a comment\n")

    assert caught.value.code == "yaml_empty"


def test_syntax_error_carries_line_and_column() -> None:
    text = "project: demo\npaths: [unclosed\n"

    with pytest.raises(StrictYamlError) as caught:
        load_yaml_text(text)

    error = caught.value
    assert error.code == "yaml_syntax_error"
    assert error.line is not None
    assert error.column is not None
