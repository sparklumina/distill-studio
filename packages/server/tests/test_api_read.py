"""Read endpoints: meta, overview, health, data, runs, evals, reports, board."""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient
from support import Project


def _error(payload: dict[str, Any]) -> dict[str, Any]:
    assert "error" in payload, payload
    error = payload["error"]
    assert isinstance(error["code"], str) and error["code"]
    assert isinstance(error["message"], str) and error["message"]
    return error


def test_health_reports_status_without_a_config(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["config_valid"] is True
    assert body["api_token_required"] is False
    assert body["gateway"]["reachable"] is False
    assert body["work_root"]["writable"] is True


def test_health_stays_available_when_the_config_is_missing(
    project: Project, make_client: Any
) -> None:
    project.config_path.unlink()
    client: TestClient = make_client()
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["config_valid"] is False


def test_meta_exposes_the_documented_fields(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    response = client.get("/api/meta")
    assert response.status_code == 200
    meta = response.json()
    assert meta["project"]["name"] == "sample-studio"
    assert meta["project"]["version"] == "1"
    stage_ids = [stage["id"] for stage in meta["stages"]]
    assert stage_ids == [
        "ingest",
        "synthesize",
        "render",
        "mix",
        "train",
        "eval",
        "gate",
        "report",
    ]
    for stage in meta["stages"]:
        assert set(stage) >= {"id", "label", "kind", "enabled", "order", "optional"}
        assert stage["enabled"] is True
    assert meta["model_lines"][0]["name"] == "default"
    assert meta["model_lines"][0]["mode"] == "mock"
    assert meta["model_lines"][0]["is_default"] is True
    assert meta["wizard"]["status"] == "not_started"
    assert meta["gateway_base"] == f"http://127.0.0.1:{populated.gateway_port}"
    assert meta["api_base"] == "/api"
    assert len(meta["templates"]) == 4
    assert len(meta["presets"]) == 8
    licenses = {preset["id"]: preset for preset in meta["presets"]}
    for preset in meta["presets"]:
        assert isinstance(preset["present"], bool)
        assert isinstance(preset["present_partial"], bool)
        assert preset["target_dir"]
        assert preset["license_verified"] is True, preset["id"]
        assert preset["license"] in {"apache-2.0", "other"}, preset["id"]
        assert preset["license_display"], preset["id"]
    assert licenses["qwen3.5-0.8b"]["license_display"] == "Apache-2.0"
    assert licenses["lfm2-700m"]["license_name"] == "lfm1.0"
    assert licenses["lfm2-700m"]["license_display"] == "LFM Open License v1.0"
    assert {gate["id"] for gate in meta["gates"]} == {"pass_rate", "format_rate"}
    capabilities = meta["capabilities"]
    assert capabilities["synthesize"] is True
    assert capabilities["cloud_providers"] is True
    assert capabilities["embed"] is False
    assert capabilities["api_token_required"] is False
    assert set(meta["commands"]) == {"serve", "gateway", "doctor"}
    assert meta["embed"]["mode"] is False
    assert meta["generated_at"].endswith("Z")


def test_meta_reports_active_run_from_lineage(populated: Project, make_client: Any) -> None:
    populated.write_rows(
        "runs",
        [
            {
                "id": "run-20261213-030303",
                "project_id": "sample-studio",
                "status": "running",
                "verdict": None,
                "created_at": "2026-12-13T03:03:03Z",
                "started_at": "2026-12-13T03:03:04Z",
                "data_version_id": "v-demo-02",
                "adapter": "mock",
                "preset": "qwen3.5-0.8b",
                "created_by": "ui",
            }
        ],
    )
    populated.write_rows(
        "stages",
        [
            {
                "run_id": "run-20261213-030303",
                "stage_id": "train",
                "seq": 4,
                "status": "running",
                "artifacts_json": "[]",
            }
        ],
    )
    client: TestClient = make_client()
    meta = client.get("/api/meta").json()
    assert meta["active_run"] == {
        "id": "run-20261213-030303",
        "status": "running",
        "stage": "train",
    }


def test_overview_prefers_the_import_action_without_data(
    project: Project, make_client: Any
) -> None:
    client: TestClient = make_client()
    body = client.get("/api/overview").json()
    assert body["latest_data_version"] is None
    assert body["next_action"]["id"] == "resume_wizard"
    assert body["health"]["api"] == "ok"
    assert body["project"]["name"] == "sample-studio"
    assert body["generated_at"].endswith("Z")


def test_overview_reports_the_latest_run_and_conclusion(
    populated: Project, make_client: Any
) -> None:
    client: TestClient = make_client()
    body = client.get("/api/overview").json()
    assert body["data_versions_count"] == 2
    assert body["latest_data_version"]["id"] == "v-demo-02"
    latest = body["latest_run"]
    assert latest["id"] == "run-20261212-020202"
    assert latest["status"] == "succeeded"
    assert isinstance(latest["stages"], list)
    assert latest["report_id"] == "run-20261212-020202"
    assert body["next_action"]["id"] == "view_failures"
    assert body["conclusion"]["headline"]
    assert body["conclusion"]["verdict"] == "fail"
    assert body["recent_runs"][0]["id"] == "run-20261212-020202"
    assert len(body["recent_versions"]) == 2


def test_data_versions_and_detail(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    versions = client.get("/api/data/versions").json()["versions"]
    assert [item["id"] for item in versions] == ["v-demo-02", "v-demo-01"]
    for item in versions:
        assert set(item) >= {
            "id",
            "name",
            "sha",
            "created_at",
            "source",
            "counts",
            "parent_id",
            "guards",
            "frozen",
            "format",
        }
    detail = client.get("/api/data/versions/v-demo-01").json()
    assert detail["name"] == "first"
    assert detail["sha"] == "a" * 64
    assert detail["counts"]["train"] == 2
    missing = client.get("/api/data/versions/v-absent")
    assert missing.status_code == 404
    _error(missing.json())


def test_guards_shape_and_summary(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    body = client.get("/api/data/versions/v-demo-02/guards").json()
    assert [item["id"] for item in body["items"]] == ["schema_valid", "dedupe"]
    assert body["summary"] == {"pass": 1, "warn": 1, "fail": 0, "skip": 0}
    detail = client.get("/api/data/versions/v-demo-02").json()
    assert isinstance(detail["guards"], list)
    assert [item["id"] for item in detail["guards"]] == ["schema_valid", "dedupe"]
    listing = client.get("/api/data/versions").json()["versions"]
    assert isinstance(listing[0]["guards"], list)


def test_guards_payload_accepts_the_object_shape(populated: Project, make_client: Any) -> None:
    """Rows written by the pipeline keep ``{items, summary}`` in the column."""
    items = [
        {"id": "schema_valid", "status": "pass", "label": "Schema", "value": "3/3"},
        {"id": "dedupe", "status": "fail", "label": "Duplicates", "value": "2"},
    ]
    stored_summary = {"pass": 1, "warn": 0, "fail": 1, "skip": 0}
    populated.write_rows(
        "data_versions",
        [
            {
                "id": "v-object-01",
                "name": "object-shaped",
                "sha256": "d" * 64,
                "source_type": "upload",
                "source_json": json.dumps({"type": "upload"}),
                "parent_id": None,
                "created_at": "2026-12-12T00:00:00Z",
                "counts_json": json.dumps({"train": 1, "heldout": 1, "corpus": 2}),
                "guards_json": json.dumps({"items": items, "summary": stored_summary}),
                "path": "data/versions/v-object-01",
                "frozen": 1,
            }
        ],
    )
    client: TestClient = make_client()
    detail = client.get("/api/data/versions/v-object-01").json()
    assert detail["guards"] == items
    guards = client.get("/api/data/versions/v-object-01/guards").json()
    assert guards["items"] == items
    assert guards["summary"] == stored_summary


def test_guards_summary_is_recomputed_when_the_object_summary_is_invalid(
    populated: Project, make_client: Any
) -> None:
    items = [
        {"id": "schema_valid", "status": "pass", "label": "Schema", "value": "3/3"},
        {"id": "no_leak", "status": "skip", "label": "Leak", "value": "0"},
    ]
    populated.write_rows(
        "data_versions",
        [
            {
                "id": "v-object-02",
                "name": "partial-summary",
                "sha256": "e" * 64,
                "source_type": "upload",
                "source_json": json.dumps({"type": "upload"}),
                "parent_id": None,
                "created_at": "2026-12-12T00:00:00Z",
                "counts_json": json.dumps({"train": 1, "heldout": 1, "corpus": 2}),
                "guards_json": json.dumps({"items": items, "summary": {"pass": 9}}),
                "path": "data/versions/v-object-02",
                "frozen": 1,
            }
        ],
    )
    client: TestClient = make_client()
    guards = client.get("/api/data/versions/v-object-02/guards").json()
    assert guards["items"] == items
    assert guards["summary"] == {"pass": 1, "warn": 0, "fail": 0, "skip": 1}


def test_samples_paginate_and_filter(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    body = client.get("/api/data/versions/v-demo-02/samples?split=train&limit=2").json()
    assert body["total"] == 3
    assert body["split"] == "train"
    assert len(body["samples"]) == 2
    first = body["samples"][0]
    assert first["row"] == 1
    assert first["meta"]["source"] == "upload"
    assert first["messages"][0]["content"] == "alpha"
    filtered = client.get(
        "/api/data/versions/v-demo-02/samples?split=train&q=delta"
    ).json()
    assert filtered["total"] == 1
    assert filtered["samples"][0]["raw"]["intent"] == "help"
    bad = client.get("/api/data/versions/v-demo-02/samples?split=bogus")
    assert bad.status_code == 400
    assert _error(bad.json())["code"] == "invalid_value"


def test_diff_reports_counts_and_sample_changes(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    body = client.get("/api/data/versions/v-demo-01/diff?against=v-demo-02").json()
    assert body["base"]["id"] == "v-demo-01"
    assert body["against"]["id"] == "v-demo-02"
    assert body["counts"]["train"] == {"a": 2, "b": 3, "delta": 1}
    assert body["meta"]["sha_changed"] is True
    assert [item["id"] for item in body["guards"]["added"]] == ["dedupe"]
    assert body["guards"]["changed"][0]["id"] == "schema_valid"
    assert body["samples"]["added_count"] == 1
    assert body["samples"]["removed_count"] == 0
    assert body["samples"]["added"][0]["raw"]["intent"] == "help"
    assert body["samples"]["truncated"] is False
    missing = client.get("/api/data/versions/v-demo-02/diff?against=v-absent")
    assert missing.status_code == 404


def test_diff_normalises_object_shaped_guards(populated: Project, make_client: Any) -> None:
    base_items = [
        {"id": "schema_valid", "status": "pass", "label": "Schema", "value": "2/2"},
        {"id": "retired", "status": "skip", "label": "Retired", "value": "0"},
    ]
    against_items = [
        {"id": "schema_valid", "status": "warn", "label": "Schema", "value": "2/3"},
        {"id": "dedupe", "status": "pass", "label": "Duplicates", "value": "0"},
    ]
    for version_id, items, sha in (
        ("v-object-base", base_items, "1" * 64),
        ("v-object-against", against_items, "2" * 64),
    ):
        populated.write_jsonl(
            f"data/versions/{version_id}/train.jsonl",
            [{"messages": [{"role": "user", "content": version_id}], "intent": "greet"}],
        )
        populated.write_rows(
            "data_versions",
            [
                {
                    "id": version_id,
                    "name": version_id,
                    "sha256": sha,
                    "source_type": "upload",
                    "source_json": json.dumps({"type": "upload"}),
                    "parent_id": None,
                    "created_at": "2026-12-12T00:00:00Z",
                    "counts_json": json.dumps({"train": 1, "heldout": 0, "corpus": 1}),
                    "guards_json": json.dumps(
                        {"items": items, "summary": {"pass": 0, "warn": 0, "fail": 0, "skip": 0}}
                    ),
                    "path": f"data/versions/{version_id}",
                    "frozen": 1,
                }
            ],
        )
    client: TestClient = make_client()
    body = client.get("/api/data/versions/v-object-base/diff?against=v-object-against").json()
    assert [item["id"] for item in body["guards"]["added"]] == ["dedupe"]
    assert [item["id"] for item in body["guards"]["removed"]] == ["retired"]
    assert [item["id"] for item in body["guards"]["changed"]] == ["schema_valid"]


def test_runs_list_and_detail(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    runs = client.get("/api/runs").json()["runs"]
    assert [run["id"] for run in runs] == ["run-20261212-020202", "run-20261211-010101"]
    required = {
        "id",
        "status",
        "verdict",
        "started_at",
        "finished_at",
        "duration_s",
        "adapter",
        "preset",
        "data_version",
        "current_stage",
        "created_by",
    }
    assert required <= set(runs[0])
    detail = client.get("/api/runs/run-20261212-020202").json()
    assert detail["data_version"]["id"] == "v-demo-02"
    assert detail["training"]["adapter"] == "mock"
    assert detail["training"]["preset"] == "qwen3.5-0.8b"
    assert [stage["id"] for stage in detail["stages"]] == ["train", "eval"]
    train = detail["train"]
    assert train["step"] == 20
    assert train["total_steps"] == 20
    assert len(train["loss"]) == 20
    assert train["loss"][0]["step"] == 1
    assert train["downsampled"] is False
    assert detail["links"]["eval"].endswith("run-20261212-020202")
    assert detail["links"]["report"].startswith("/reports?id=")


def test_run_stage_artifacts_and_logs(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    stage = client.get("/api/runs/run-20261212-020202/stages/train").json()
    assert stage["id"] == "train"
    assert stage["status"] == "succeeded"
    assert stage["artifacts"][0]["name"] == "adapter.bin"
    assert stage["logs_tail"][0] == "info starting"
    unknown = client.get("/api/runs/run-20261212-020202/stages/nope")
    assert unknown.status_code == 404
    artifacts = client.get("/api/runs/run-20261212-020202/artifacts").json()["artifacts"]
    assert artifacts[0]["sha"] == "a" * 64
    assert artifacts[0]["bytes"] == 1024
    logs = client.get("/api/runs/run-20261212-020202/logs?stage=train&tail=2").json()
    assert logs["available"] is True
    assert logs["truncated"] is True
    assert len(logs["lines"]) == 2
    assert logs["lines"][0]["level"] == "warn"
    assert logs["lines"][1]["level"] == "error"
    assert logs["lines"][1]["text"].strip().endswith("transient failure")
    absent = client.get("/api/runs/run-20261211-010101/logs")
    assert absent.status_code == 200
    assert absent.json()["available"] is False


def test_train_metrics_are_downsampled_above_five_hundred_points(
    populated: Project, make_client: Any
) -> None:
    populated.write_json(
        "runs/run-20261212-020202/metrics.json",
        {
            "step": 900,
            "total_steps": 900,
            "loss": [{"step": index, "loss": 2.0} for index in range(1, 901)],
        },
    )
    client: TestClient = make_client()
    train = client.get("/api/runs/run-20261212-020202").json()["train"]
    assert train["downsampled"] is True
    assert len(train["loss"]) == 500
    assert train["loss"][0]["step"] == 1
    assert train["loss"][-1]["step"] == 900


def test_eval_endpoints(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    runs = client.get("/api/eval/runs").json()["runs"]
    assert [item["run_id"] for item in runs] == [
        "run-20261212-020202",
        "run-20261211-010101",
    ]
    assert runs[0]["suites"] == ["demo-heldout"]
    detail = client.get("/api/eval/runs/run-20261212-020202").json()
    assert detail["verdict"] == "fail"
    assert detail["verdict_reason"] == "pass_rate below the gate"
    assert detail["baseline_run_id"] == "run-20261211-010101"
    assert detail["comparable"] is True
    assert detail["delta_pp"] == 1.2
    assert [gate["status"] for gate in detail["gates"]] == ["fail", "pass"]
    assert detail["failures"]["total"] == 1
    assert [item["id"] for item in detail["failures"]["items"]] == ["s-2"]
    failure = detail["failures"]["items"][0]
    assert failure["status"] == "fail"
    assert failure["input"] == {"query": "unknown"}
    assert detail["failure_summary"]["total"] == 1
    assert detail["failure_summary"]["by_suite"] == [{"suite": "demo-heldout", "failed": 1}]
    missing = client.get("/api/eval/runs/run-20261211-010101")
    assert missing.status_code == 200
    absent = client.get("/api/eval/runs/run-20990101-000000")
    assert absent.status_code == 404


def test_eval_failure_filtering(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    body = client.get("/api/eval/runs/run-20261212-020202/failures").json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == "s-2"
    every = client.get(
        "/api/eval/runs/run-20261212-020202/failures?only_fail=false"
    ).json()
    assert every["total"] == 2
    assert client.get(
        "/api/eval/runs/run-20261212-020202/failures?q=alpha&only_fail=false"
    ).json()["total"] == 1


def test_eval_detail_counts_only_failed_samples_across_suites(
    populated: Project, make_client: Any
) -> None:
    run_id = "run-20261212-030303"
    populated.write_jsonl(
        f"eval/{run_id}/predictions.jsonl",
        [
            {
                "id": "a-1",
                "suite": "suite-a",
                "input": {"query": "one"},
                "predicted": "yes",
                "reference": "yes",
                "passed": True,
            },
            {
                "id": "a-2",
                "suite": "suite-a",
                "input": {"query": "two"},
                "predicted": "no",
                "reference": "yes",
                "passed": False,
                "reason": "mismatch",
            },
            {
                "id": "a-3",
                "suite": "suite-a",
                "input": {"query": "three"},
                "predicted": "yes",
                "reference": "yes",
                "passed": True,
            },
            {
                "id": "b-1",
                "suite": "suite-b",
                "input": {"query": "four"},
                "predicted": "no",
                "reference": "yes",
                "passed": False,
                "reason": "mismatch",
            },
            {
                "id": "b-2",
                "suite": "suite-b",
                "input": {"query": "five"},
                "predicted": "yes",
                "reference": "yes",
                "passed": True,
            },
        ],
    )
    populated.write_rows(
        "evals",
        [
            {
                "run_id": run_id,
                "status": "completed",
                "verdict": "fail",
                "verdict_reason": None,
                "target_kind": "mock",
                "suites_json": json.dumps([{"id": "suite-a"}, {"id": "suite-b"}]),
                "gates_json": json.dumps([]),
                "summary_json": json.dumps({"pass_rate": 0.6}),
                "summary_path": None,
                "predictions_path": None,
                "baseline_run_id": None,
                "comparable": 1,
                "delta_pp": None,
                "completed_at": "2026-12-12T03:09:00Z",
                "created_at": "2026-12-12T03:03:03Z",
            }
        ],
    )
    client: TestClient = make_client()
    detail = client.get(f"/api/eval/runs/{run_id}").json()
    assert detail["failure_summary"]["total"] == 2
    assert detail["failure_summary"]["by_suite"] == [
        {"suite": "suite-a", "failed": 1},
        {"suite": "suite-b", "failed": 1},
    ]
    assert detail["failures"]["total"] == 2
    assert [item["id"] for item in detail["failures"]["items"]] == ["a-2", "b-1"]
    assert all(item["status"] == "fail" for item in detail["failures"]["items"])
    failures = client.get(f"/api/eval/runs/{run_id}/failures").json()
    assert failures["total"] == 2
    assert [item["id"] for item in failures["items"]] == ["a-2", "b-1"]
    every = client.get(f"/api/eval/runs/{run_id}/failures?only_fail=false").json()
    assert every["total"] == 5
    assert [item["id"] for item in every["items"]] == ["a-1", "a-2", "a-3", "b-1", "b-2"]


def test_eval_detail_keeps_summary_failure_summary_override(
    populated: Project, make_client: Any
) -> None:
    run_id = "run-20261212-020202"
    populated.write_json(
        f"eval/{run_id}/summary.json",
        {
            "verdict": "fail",
            "pass_rate": 0.5,
            "failure_summary": {
                "total": 4,
                "by_suite": [{"suite": "summary-suite", "failed": 4}],
            },
        },
    )
    client: TestClient = make_client()
    detail = client.get(f"/api/eval/runs/{run_id}").json()
    assert detail["failure_summary"] == {
        "total": 4,
        "by_suite": [{"suite": "summary-suite", "failed": 4}],
    }
    assert detail["failures"]["total"] == 1
    assert [item["id"] for item in detail["failures"]["items"]] == ["s-2"]


def test_board_orders_iterations_and_marks_comparability(
    populated: Project, make_client: Any
) -> None:
    client: TestClient = make_client()
    board = client.get("/api/board").json()
    assert [item["run_id"] for item in board["iterations"]] == [
        "run-20261211-010101",
        "run-20261212-020202",
    ]
    assert board["baseline"]["run_id"] == "run-20261211-010101"
    points = board["series"]["pass_rate"]
    assert [point["value"] for point in points] == [0.7, 0.8]
    assert points[0]["percent"] == 70.0
    assert all(point["comparable"] for point in points)
    assert board["comparability_note"] == ""


def test_reports_list_and_detail(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    reports = client.get("/api/reports").json()["reports"]
    assert reports[0]["id"] == "run-20261212-020202"
    assert reports[0]["status"] == "ready"
    detail = client.get("/api/reports/run-20261212-020202").json()
    assert detail["markdown"].startswith("# Distillation report")
    assert detail["numbers"][0]["value"] == "80.0%"
    assert detail["links"][0]["href"].startswith("/eval?run=")
    export = client.get("/api/reports/run-20261212-020202/export?format=md")
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("text/markdown")
    assert "Distillation report" in export.text
    assert client.get("/api/reports/nope").status_code == 404


def test_unknown_paths_use_the_error_envelope(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    response = client.get("/api/runs/nope")
    assert response.status_code == 404
    error = _error(response.json())
    assert error["code"] == "not_found"
    assert "hint" in error
    unknown = client.get("/api/nowhere")
    assert unknown.status_code == 404
    _error(unknown.json())
    wrong_method = client.delete("/api/meta")
    assert wrong_method.status_code == 405
    _error(wrong_method.json())


def test_download_guide_reports_verified_licence_fields(
    populated: Project, make_client: Any
) -> None:
    client: TestClient = make_client()

    lfm = client.get("/api/models/presets/lfm2-700m/download-guide")
    assert lfm.status_code == 200
    body = lfm.json()
    assert body["license"] == "other"
    assert body["license_name"] == "lfm1.0"
    assert body["license_display"] == "LFM Open License v1.0"
    assert body["license_verified"] is True

    apache = client.get("/api/models/presets/qwen3.5-0.8b/download-guide").json()
    assert apache["license"] == "apache-2.0"
    assert apache["license_display"] == "Apache-2.0"
    assert apache["license_verified"] is True
    assert "license_name" not in apache


def test_json_payloads_serialise_without_python_types(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    for path in (
        "/api/meta",
        "/api/overview",
        "/api/runs",
        "/api/board",
        "/api/reports",
        "/api/eval/runs",
    ):
        response = client.get(path)
        assert response.status_code == 200
        json.dumps(response.json())
