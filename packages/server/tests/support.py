"""Test support: a temporary project with a hand-written lineage database.

The helpers never import private pipeline modules; the SQLite schema mirrors the
single-writer contract from the design notes and the files mirror the documented
artifact layout under ``work_root``.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

BASE_CONFIG = """\
project: sample-studio
version: 1
paths:
  work_root: ./work
  domain_pack: ./domain
  models_dir: ./work/models
models:
  providers:
    - name: teacher_cloud
      base_url: ${{TEACHER_BASE_URL}}
      api_key_env: TEACHER_API_KEY
      model: ${{TEACHER_MODEL}}
      timeout_s: 30
      concurrency: 2
      roles: [teacher]
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: synthesize, kind: builtin, teacher: teacher_cloud }}
  - {{ id: render, kind: builtin }}
  - {{ id: mix, kind: builtin }}
  - {{ id: train, kind: adapter, adapter: mock }}
  - {{ id: eval, kind: builtin }}
  - {{ id: gate, kind: builtin, gates: [pass_rate, format_rate] }}
  - {{ id: report, kind: builtin }}
gates:
  pass_rate: {{ metric: pass_rate, op: ">=", value: 0.85 }}
  format_rate: {{ metric: format_rate, op: ">=", value: 0.98 }}
training:
  adapter: mock
  preset: qwen3.5-0.8b
eval:
  target: mock
inference:
  port: {gateway_port}
  keys_path: ./config/keys.json
  cors_origins: ["http://localhost:{studio_port}"]
  lines:
    - name: default
      mode: mock
      model_name: sample-studio
service:
  host: 127.0.0.1
  port: {studio_port}
  static_dir: web/dist
"""

DDL = (
    "CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, "
    "config_path TEXT, config_sha TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
    "CREATE TABLE data_versions (id TEXT PRIMARY KEY, name TEXT NOT NULL, "
    "sha256 TEXT NOT NULL, source_type TEXT NOT NULL, source_json TEXT NOT NULL, "
    "parent_id TEXT, created_at TEXT NOT NULL, counts_json TEXT NOT NULL, "
    "guards_json TEXT NOT NULL, path TEXT NOT NULL, frozen INTEGER NOT NULL DEFAULT 1)",
    "CREATE TABLE runs (id TEXT PRIMARY KEY, project_id TEXT, status TEXT NOT NULL, "
    "verdict TEXT, created_at TEXT NOT NULL, started_at TEXT, finished_at TEXT, "
    "duration_s REAL, config_sha TEXT, run_sha TEXT, data_version_id TEXT, adapter TEXT, "
    "preset TEXT, base_model TEXT, params_json TEXT, error_json TEXT, created_by TEXT, "
    "links_json TEXT)",
    "CREATE TABLE stages (run_id TEXT NOT NULL, stage_id TEXT NOT NULL, seq INTEGER NOT NULL, "
    "status TEXT NOT NULL, started_at TEXT, finished_at TEXT, duration_s REAL, "
    "progress_json TEXT, error_json TEXT, artifacts_json TEXT, logs_path TEXT, "
    "PRIMARY KEY (run_id, stage_id))",
    "CREATE TABLE artifacts (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, stage_id TEXT, "
    "name TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, bytes INTEGER, kind TEXT, "
    "created_at TEXT NOT NULL)",
    "CREATE TABLE seals (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, stage_id TEXT, "
    "artifact_path TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL)",
    "CREATE TABLE evals (run_id TEXT PRIMARY KEY, status TEXT NOT NULL, verdict TEXT, "
    "verdict_reason TEXT, target_kind TEXT, suites_json TEXT, gates_json TEXT, "
    "summary_json TEXT, summary_path TEXT, predictions_path TEXT, baseline_run_id TEXT, "
    "comparable INTEGER, delta_pp REAL, completed_at TEXT, created_at TEXT NOT NULL)",
    "CREATE TABLE reports (id TEXT PRIMARY KEY, run_id TEXT NOT NULL, title TEXT, verdict TEXT, "
    "status TEXT NOT NULL, created_at TEXT NOT NULL, markdown_path TEXT, report_json TEXT)",
)

SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64


class Project:
    """A temporary project directory plus helpers to seed lineage rows."""

    def __init__(self, root: Path, studio_port: int, gateway_port: int) -> None:
        self.root = root
        self.config_path = root / "distill.yaml"
        self.work_root = root / "work"
        self.studio_port = studio_port
        self.gateway_port = gateway_port

    # ------------------------------------------------------------------ config

    def write_config(self, text: str | None = None) -> Path:
        self.config_path.write_text(
            text
            if text is not None
            else BASE_CONFIG.format(
                studio_port=self.studio_port, gateway_port=self.gateway_port
            ),
            encoding="utf-8",
        )
        return self.config_path

    def db_path(self) -> Path:
        self.work_root.mkdir(parents=True, exist_ok=True)
        return self.work_root / "state.sqlite"

    # ---------------------------------------------------------------- lineage

    def seed_lineage(self) -> None:
        path = self.db_path()
        conn = sqlite3.connect(path)
        try:
            for statement in DDL:
                conn.execute(statement)
            conn.commit()
        finally:
            conn.close()

    def write_rows(self, table: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        path = self.db_path()
        if not path.is_file():
            self.seed_lineage()
        conn = sqlite3.connect(path)
        try:
            for row in rows:
                columns = ", ".join(row)
                placeholders = ", ".join("?" for _ in row)
                conn.execute(
                    f"INSERT INTO {table} ({columns}) VALUES ({placeholders})",
                    tuple(row.values()),
                )
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------------- files

    def write_file(self, relative: str, text: str) -> Path:
        path = self.work_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def write_json(self, relative: str, payload: Any) -> Path:
        return self.write_file(relative, json.dumps(payload, indent=2) + "\n")

    def write_jsonl(self, relative: str, records: list[Any]) -> Path:
        body = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
        return self.write_file(relative, body)


def seed_populated(project: Project) -> Project:
    """A project with two data versions, two runs, an eval and a report."""
    project.seed_lineage()
    project.write_jsonl(
        "data/versions/v-demo-01/train.jsonl",
        [
            {"messages": [{"role": "user", "content": "alpha"}], "intent": "greet"},
            {"messages": [{"role": "user", "content": "beta"}], "intent": "bye"},
        ],
    )
    project.write_jsonl(
        "data/versions/v-demo-01/heldout.jsonl",
        [{"messages": [{"role": "user", "content": "gamma"}], "intent": "greet"}],
    )
    project.write_jsonl(
        "data/versions/v-demo-02/train.jsonl",
        [
            {"messages": [{"role": "user", "content": "alpha"}], "intent": "greet"},
            {"messages": [{"role": "user", "content": "beta"}], "intent": "bye"},
            {"messages": [{"role": "user", "content": "delta"}], "intent": "help"},
        ],
    )
    project.write_jsonl(
        "data/versions/v-demo-02/heldout.jsonl",
        [{"messages": [{"role": "user", "content": "gamma"}], "intent": "greet"}],
    )
    guards_v1 = [
        {
            "id": "schema_valid",
            "status": "pass",
            "label": "Schema valid",
            "value": "2/2",
            "threshold": {"op": ">=", "value": "100%"},
        }
    ]
    guards_v2 = [
        {
            "id": "schema_valid",
            "status": "pass",
            "label": "Schema valid",
            "value": "3/3",
            "threshold": {"op": ">=", "value": "100%"},
        },
        {"id": "dedupe", "status": "warn", "label": "Duplicates", "value": "0"},
    ]
    project.write_rows(
        "data_versions",
        [
            {
                "id": "v-demo-01",
                "name": "first",
                "sha256": SHA_A,
                "source_type": "template",
                "source_json": json.dumps({"type": "template", "template_id": "toy-nlu"}),
                "parent_id": None,
                "created_at": "2026-12-10T00:00:00Z",
                "counts_json": json.dumps({"train": 2, "heldout": 1, "corpus": 2}),
                "guards_json": json.dumps(guards_v1),
                "path": "data/versions/v-demo-01",
                "frozen": 1,
            },
            {
                "id": "v-demo-02",
                "name": "second",
                "sha256": SHA_B,
                "source_type": "upload",
                "source_json": json.dumps({"type": "upload", "label": "manual"}),
                "parent_id": "v-demo-01",
                "created_at": "2026-12-11T00:00:00Z",
                "counts_json": json.dumps({"train": 3, "heldout": 1, "corpus": 3}),
                "guards_json": json.dumps(guards_v2),
                "path": "data/versions/v-demo-02",
                "frozen": 1,
            },
        ],
    )
    project.write_rows(
        "runs",
        [
            {
                "id": "run-20261211-010101",
                "project_id": "sample-studio",
                "status": "succeeded",
                "verdict": "fail",
                "created_at": "2026-12-11T01:01:01Z",
                "started_at": "2026-12-11T01:01:02Z",
                "finished_at": "2026-12-11T01:09:00Z",
                "duration_s": 478.0,
                "config_sha": SHA_A,
                "run_sha": SHA_B,
                "data_version_id": "v-demo-01",
                "adapter": "mock",
                "preset": "qwen3.5-0.8b",
                "base_model": "work/models/qwen3.5-0.8b",
                "params_json": json.dumps({"epochs": 2}),
                "error_json": None,
                "created_by": "ui",
                "links_json": None,
            },
            {
                "id": "run-20261212-020202",
                "project_id": "sample-studio",
                "status": "succeeded",
                "verdict": "pass",
                "created_at": "2026-12-12T02:02:02Z",
                "started_at": "2026-12-12T02:02:03Z",
                "finished_at": "2026-12-12T02:10:00Z",
                "duration_s": 477.0,
                "config_sha": SHA_A,
                "run_sha": SHA_C,
                "data_version_id": "v-demo-02",
                "adapter": "mock",
                "preset": "qwen3.5-0.8b",
                "base_model": "work/models/qwen3.5-0.8b",
                "params_json": json.dumps({"epochs": 2}),
                "error_json": None,
                "created_by": "cli",
                "links_json": None,
            },
        ],
    )
    project.write_rows(
        "stages",
        [
            {
                "run_id": "run-20261212-020202",
                "stage_id": "train",
                "seq": 4,
                "status": "succeeded",
                "started_at": "2026-12-12T02:03:00Z",
                "finished_at": "2026-12-12T02:06:00Z",
                "duration_s": 180.0,
                "progress_json": json.dumps({"current": 20, "total": 20, "percent": 100}),
                "error_json": None,
                "artifacts_json": json.dumps(
                    [
                        {
                            "name": "adapter.bin",
                            "path": "work/runs/run-20261212-020202/ckpt/adapter.bin",
                            "sha": SHA_A,
                        }
                    ]
                ),
                "logs_path": "work/runs/run-20261212-020202/logs/train.log",
            },
            {
                "run_id": "run-20261212-020202",
                "stage_id": "eval",
                "seq": 5,
                "status": "succeeded",
                "started_at": "2026-12-12T02:06:00Z",
                "finished_at": "2026-12-12T02:08:00Z",
                "duration_s": 120.0,
                "progress_json": None,
                "error_json": None,
                "artifacts_json": json.dumps([]),
                "logs_path": None,
            },
        ],
    )
    project.write_rows(
        "artifacts",
        [
            {
                "run_id": "run-20261212-020202",
                "stage_id": "train",
                "name": "adapter.bin",
                "path": "work/runs/run-20261212-020202/ckpt/adapter.bin",
                "sha256": SHA_A,
                "bytes": 1024,
                "kind": "checkpoint",
                "created_at": "2026-12-12T02:06:00Z",
            }
        ],
    )
    project.write_json(
        "runs/run-20261212-020202/metrics.json",
        {
            "step": 20,
            "steps": 20,
            "total_steps": 20,
            "loss": [
                {"step": index, "loss": round(2.5 - index * 0.05, 4)}
                for index in range(1, 21)
            ],
            "final_loss": 1.55,
            "device": "mock",
        },
    )
    project.write_json(
        "runs/run-20261212-020202/train_live.json",
        {"step": 20, "total_steps": 20, "eta_s": 0, "lr": 0.00002, "tokens_per_s": 900.0},
    )
    project.write_file(
        "runs/run-20261212-020202/logs/train.log",
        "2026-12-12T02:03:00Z info starting\n"
        "2026-12-12T02:04:00Z [warn] slow step\n"
        "2026-12-12T02:05:00Z [error] transient failure\n",
    )
    project.write_json(
        "eval/run-20261212-020202/summary.json",
        {
            "verdict": "fail",
            "verdict_reason": "pass_rate below the gate",
            "baseline_run_id": "run-20261211-010101",
            "comparable": True,
            "delta_pp": 1.2,
            "completed_at": "2026-12-12T02:08:00Z",
            "suites": [
                {
                    "id": "demo-heldout",
                    "name": "Demo held-out",
                    "total": 5,
                    "passed": 4,
                    "failed": 1,
                    "metrics": [{"id": "pass_rate", "label": "Pass rate", "value": 0.8}],
                }
            ],
        },
    )
    project.write_json(
        "gate/run-20261212-020202/result.json",
        {
            "verdict": "fail",
            "gates": [
                {
                    "id": "pass_rate",
                    "metric": "pass_rate",
                    "op": ">=",
                    "value": 0.85,
                    "status": "fail",
                    "passed": 4,
                    "total": 5,
                    "rate": 0.8,
                    "reason": "4/5 passed",
                },
                {
                    "id": "format_rate",
                    "metric": "format_rate",
                    "op": ">=",
                    "value": 0.98,
                    "status": "pass",
                    "passed": 5,
                    "total": 5,
                    "rate": 1.0,
                },
            ],
        },
    )
    project.write_jsonl(
        "eval/run-20261212-020202/predictions.jsonl",
        [
            {
                "id": "s-1",
                "suite": "demo-heldout",
                "input": {"query": "alpha"},
                "predicted": "greet",
                "reference": "greet",
                "passed": True,
            },
            {
                "id": "s-2",
                "suite": "demo-heldout",
                "input": {"query": "unknown"},
                "predicted": "bye",
                "reference": "help",
                "passed": False,
                "reason": "wrong intent",
            },
        ],
    )
    project.write_rows(
        "evals",
        [
            {
                "run_id": "run-20261211-010101",
                "status": "completed",
                "verdict": "fail",
                "verdict_reason": None,
                "target_kind": "mock",
                "suites_json": json.dumps([{"id": "demo-heldout"}]),
                "gates_json": json.dumps([{"id": "pass_rate", "status": "fail", "rate": 0.7}]),
                "summary_json": json.dumps({"metrics": [{"id": "pass_rate", "value": 0.7}]}),
                "summary_path": None,
                "predictions_path": None,
                "baseline_run_id": None,
                "comparable": 1,
                "delta_pp": None,
                "completed_at": "2026-12-11T01:09:00Z",
                "created_at": "2026-12-11T01:01:01Z",
            },
            {
                "run_id": "run-20261212-020202",
                "status": "completed",
                "verdict": "fail",
                "verdict_reason": "pass_rate below the gate",
                "target_kind": "mock",
                "suites_json": json.dumps([{"id": "demo-heldout"}]),
                "gates_json": json.dumps([{"id": "pass_rate", "status": "fail", "rate": 0.8}]),
                "summary_json": json.dumps({"metrics": [{"id": "pass_rate", "value": 0.8}]}),
                "summary_path": None,
                "predictions_path": "work/eval/run-20261212-020202/predictions.jsonl",
                "baseline_run_id": "run-20261211-010101",
                "comparable": 1,
                "delta_pp": 1.2,
                "completed_at": "2026-12-12T02:08:00Z",
                "created_at": "2026-12-12T02:02:02Z",
            },
        ],
    )
    project.write_rows(
        "reports",
        [
            {
                "id": "run-20261212-020202",
                "run_id": "run-20261212-020202",
                "title": "Distillation report",
                "verdict": "fail",
                "status": "ready",
                "created_at": "2026-12-12T02:09:00Z",
                "markdown_path": "work/reports/run-20261212-020202/REPORT.md",
                "report_json": None,
            }
        ],
    )
    project.write_file(
        "reports/run-20261212-020202/REPORT.md",
        "# Distillation report\n\nPass rate 80.0%.\n",
    )
    project.write_json(
        "reports/run-20261212-020202/report.json",
        {
            "numbers": [
                {"id": "pass_rate", "label": "Pass rate", "value": "80.0%"},
                {"id": "eval_samples", "label": "Eval samples", "value": "5"},
            ],
            "links": [{"label": "Evaluation", "href": "/eval?run=run-20261212-020202"}],
        },
    )
    return project
