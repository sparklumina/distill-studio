"""Run ids and run lifecycle: generated ids and the queued → running transition."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from distill_studio_pipeline import lineage, runner
from distill_studio_pipeline.config import Config, validate_path

MOMENT = datetime(2026, 12, 16, 13, 14, 33, tzinfo=timezone.utc)


def test_a_generated_run_id_uses_the_utc_timestamp_shape() -> None:
    assert runner.generate_run_id(MOMENT) == "run-20261216-131433"


def test_a_generated_run_id_skips_ids_already_in_the_database(tmp_path: Path) -> None:
    with lineage.connect(tmp_path) as conn:
        lineage.create_run(conn, run_id="run-20261216-131433", project_id="demo")
        lineage.create_run(conn, run_id="run-20261216-131433-2", project_id="demo")
        conn.commit()

    assert runner.generate_run_id(MOMENT, work_root=tmp_path) == "run-20261216-131433-3"


def test_a_generated_run_id_skips_an_existing_run_directory(tmp_path: Path) -> None:
    (tmp_path / "runs" / "run-20261216-131433").mkdir(parents=True)

    assert runner.generate_run_id(MOMENT, work_root=tmp_path) == "run-20261216-131433-2"


def test_an_explicit_run_id_is_never_rewritten(tmp_path: Path) -> None:
    config_path = tmp_path / "distill.yaml"
    config_path.write_text(_config_text(tmp_path), encoding="utf-8")

    session = runner.create_session(
        _config(config_path), config_path, run_id="my-explicit-run"
    )

    assert session.run_id == "my-explicit-run"


def test_a_new_run_row_is_queued_before_it_is_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_path = tmp_path / "distill.yaml"
    config_path.write_text(_config_text(tmp_path), encoding="utf-8")
    config = _config(config_path)
    session = runner.create_session(config, config_path, run_id="lifecycle-1")
    statuses: list[str] = []
    create_run = lineage.create_run

    def spy(conn, **fields):
        statuses.append(fields["status"])
        create_run(conn, **fields)

    monkeypatch.setattr(runner.lineage, "create_run", spy)
    session.begin(existing_run=False)

    assert statuses == ["queued"]
    with lineage.connect(session.work_root) as conn:
        row = lineage.get_run(conn, "lifecycle-1")
    assert row["status"] == "running"
    assert row["started_at"] is not None
    assert row["finished_at"] is None


def _config_text(tmp_path: Path) -> str:
    return f"""\
project: lifecycle-demo
version: 1
paths:
  work_root: {tmp_path / "work"}
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: report, kind: builtin }}
training:
  adapter: mock
inference:
  lines:
    - name: default
      mode: mock
      model_name: demo
service: {{ host: 127.0.0.1, port: 8427, static_dir: web/dist }}
"""


def _config(config_path: Path) -> Config:
    result = validate_path(str(config_path))
    assert result.ok, result.errors
    return Config.model_validate(result.config)
