"""The lineage database matches the shared DDL contract and stays append-only."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from distill_studio_pipeline import lineage, seals

EXPECTED_COLUMNS = {
    "projects": ["id", "name", "config_path", "config_sha", "created_at", "updated_at"],
    "data_versions": [
        "id",
        "name",
        "sha256",
        "source_type",
        "source_json",
        "parent_id",
        "created_at",
        "counts_json",
        "guards_json",
        "path",
        "frozen",
    ],
    "runs": [
        "id",
        "project_id",
        "status",
        "verdict",
        "created_at",
        "started_at",
        "finished_at",
        "duration_s",
        "config_sha",
        "run_sha",
        "data_version_id",
        "adapter",
        "preset",
        "base_model",
        "params_json",
        "error_json",
        "created_by",
        "links_json",
    ],
    "stages": [
        "run_id",
        "stage_id",
        "seq",
        "status",
        "started_at",
        "finished_at",
        "duration_s",
        "progress_json",
        "error_json",
        "artifacts_json",
        "logs_path",
    ],
    "artifacts": [
        "id",
        "run_id",
        "stage_id",
        "name",
        "path",
        "sha256",
        "bytes",
        "kind",
        "created_at",
    ],
    "seals": ["id", "run_id", "stage_id", "artifact_path", "sha256", "created_at"],
    "evals": [
        "run_id",
        "status",
        "verdict",
        "verdict_reason",
        "target_kind",
        "suites_json",
        "gates_json",
        "summary_json",
        "summary_path",
        "predictions_path",
        "baseline_run_id",
        "comparable",
        "delta_pp",
        "completed_at",
        "created_at",
    ],
    "reports": [
        "id",
        "run_id",
        "title",
        "verdict",
        "status",
        "created_at",
        "markdown_path",
        "report_json",
    ],
}


def test_ensure_schema_creates_every_contract_table(tmp_path: Path) -> None:
    path = lineage.ensure_schema(tmp_path)

    assert path == tmp_path / "state.sqlite"
    with sqlite3.connect(path) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert set(EXPECTED_COLUMNS) <= tables


def test_contract_columns_keep_their_names_and_order(tmp_path: Path) -> None:
    path = lineage.ensure_schema(tmp_path)

    with sqlite3.connect(path) as conn:
        for table, columns in EXPECTED_COLUMNS.items():
            actual = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
            assert actual[: len(columns)] == columns, table


def test_ensure_schema_is_idempotent(tmp_path: Path) -> None:
    lineage.ensure_schema(tmp_path)
    lineage.ensure_schema(tmp_path)

    with sqlite3.connect(tmp_path / "state.sqlite") as conn:
        count = conn.execute(
            "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'runs'"
        ).fetchone()[0]
    assert count == 1


def test_project_run_and_stage_rows_round_trip(tmp_path: Path) -> None:
    lineage.ensure_schema(tmp_path)
    with lineage.connect(tmp_path) as conn:
        lineage.upsert_project(conn, "demo", "distill.yaml", "abc")
        lineage.upsert_project(conn, "demo", "distill.yaml", "def")
        lineage.create_run(conn, run_id="run-20260101-000000", project_id="demo")
        lineage.update_run(
            conn,
            "run-20260101-000000",
            status="running",
            adapter="mock",
            data_version_id="v-1234",
        )
        lineage.upsert_stage(
            conn,
            "run-20260101-000000",
            "ingest",
            seq=0,
            status="succeeded",
            logs_path="runs/run-20260101-000000/logs/ingest.log",
        )
        conn.commit()

    with lineage.connect(tmp_path) as conn:
        project = conn.execute("SELECT id, name, config_sha FROM projects").fetchall()
        run = lineage.get_run(conn, "run-20260101-000000")
        stage = conn.execute("SELECT stage_id, status, logs_path FROM stages").fetchone()

    assert [tuple(row) for row in project] == [("demo", "demo", "def")]
    assert run is not None
    assert run["status"] == "running"
    assert run["adapter"] == "mock"
    assert tuple(stage) == ("ingest", "succeeded", "runs/run-20260101-000000/logs/ingest.log")


def test_latest_data_version_and_run_helpers(tmp_path: Path) -> None:
    lineage.ensure_schema(tmp_path)
    with lineage.connect(tmp_path) as conn:
        lineage.insert_data_version(
            conn,
            version_id="v-first",
            name="first",
            sha256="a" * 64,
            source_type="template",
            source={"type": "template", "template_id": "toy-nlu"},
            parent_id=None,
            counts={"train": 60, "heldout": 30},
            guards={"items": [], "summary": {}},
            path="data/versions/v-first",
            created_at="2026-01-01T00:00:00Z",
        )
        lineage.insert_data_version(
            conn,
            version_id="v-second",
            name="second",
            sha256="b" * 64,
            source_type="template",
            source={"type": "template", "template_id": "toy-nlu"},
            parent_id="v-first",
            counts={"train": 60, "heldout": 30},
            guards={"items": [], "summary": {}},
            path="data/versions/v-second",
            created_at="2026-01-02T00:00:00Z",
        )
        conn.commit()

    with lineage.connect(tmp_path) as conn:
        latest = lineage.latest_data_version(conn)
        by_id = lineage.get_data_version(conn, "v-first")

    assert latest is not None
    assert latest["id"] == "v-second"
    assert latest["parent_id"] == "v-first"
    assert by_id is not None
    assert by_id["name"] == "first"


def test_seals_are_idempotent_and_append_only(tmp_path: Path) -> None:
    lineage.ensure_schema(tmp_path)
    artifact = {"run_id": "run-1", "stage_id": "train", "path": "runs/run-1/metrics.json"}

    with lineage.connect(tmp_path) as conn:
        first = seals.seal(conn, "run-1", "train", artifact["path"], "a" * 64)
        second = seals.seal(conn, "run-1", "train", artifact["path"], "a" * 64)
        third = seals.seal(conn, "run-1", "train", artifact["path"], "b" * 64)
        conn.commit()

    with lineage.connect(tmp_path) as conn:
        rows = seals.list_seals(conn)
        count = conn.execute("SELECT count(*) FROM seals").fetchone()[0]

    assert first is True
    assert second is False
    assert third is True
    assert count == 2
    assert {row["sha256"] for row in rows} == {"a" * 64, "b" * 64}
