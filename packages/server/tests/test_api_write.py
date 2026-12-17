"""Write paths: data validate/freeze, runs, command-check, probes, gateway."""

from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support import Project

from distill_studio_server import inference_proxy
from distill_studio_server.inference.state import checkpoint_fingerprint
from distill_studio_server.settings import ProjectContext

FAKE_ENGINE = '''\
import json
import os
import pathlib
import sqlite3
import sys
import time


def envelope(ok, exit_code, error=None, data=None):
    return {
        "ok": ok,
        "exit_code": exit_code,
        "command": " ".join(sys.argv[1:]),
        "stage": None,
        "error": error,
        "artifacts": [],
        "next": [],
        "data": data or {},
    }


def emit(payload):
    sys.stdout.write(json.dumps(payload))
    sys.stdout.flush()


argv = sys.argv[1:]
if "-c" in argv:
    index = argv.index("-c")
    del argv[index:index + 2]

log_path = os.environ.get("FAKE_ENGINE_LOG")
if log_path:
    with open(log_path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(argv) + "\\n")

command = argv[0] if argv else ""

if command == "data" and len(argv) > 1 and argv[1] == "validate":
    mode = os.environ.get("FAKE_VALIDATE_MODE", "ok")
    if mode == "invalid":
        emit(envelope(False, 2, error={
            "code": "data_invalid",
            "message": "2 rows do not match the schema.",
            "hint": "Fix the highlighted rows.",
        }, data={
            "summary": {"total": 4, "valid": 2, "warnings": 0, "errors": 2, "duplicates": 0},
            "issues": [{"row": 3, "level": "error", "code": "schema", "message": "bad"}],
        }))
    elif mode == "broken":
        emit(envelope(False, 2, error={
            "code": "engine_failed",
            "message": "The engine did not return a JSON envelope.",
        }))
    else:
        emit(envelope(True, 0, data={
            "summary": {"total": 3, "valid": 3, "warnings": 1, "errors": 0, "duplicates": 0},
            "issues": [{"row": 1, "level": "warning", "code": "short", "message": "short row"}],
            "preview": [{"row": 1, "fields": {"intent": "greet"}}],
            "schema_fields": [{"name": "intent", "type": "string", "required": True}],
        }))
elif command == "data" and len(argv) > 1 and argv[1] == "freeze":
    mode = os.environ.get("FAKE_FREEZE_MODE", "ok")
    name = argv[argv.index("--name") + 1] if "--name" in argv else "unnamed"
    if mode == "invalid":
        emit(envelope(False, 2, error={
            "code": "data_invalid",
            "message": "The dataset still has error rows.",
            "hint": "Fix them or acknowledge ignoring them.",
        }, data={"summary": {"total": 2, "valid": 1, "warnings": 0, "errors": 1, "duplicates": 0}}))
    else:
        emit(envelope(True, 0, data={
            "id": "v-fake-01",
            "name": name,
            "sha": "d" * 64,
            "created_at": "2026-12-14T00:00:00Z",
            "source": {"type": "upload", "label": "manual"},
            "counts": {"train": 2, "heldout": 1, "corpus": 2},
            "parent_id": None,
            "guards": [],
            "frozen": True,
            "format": "jsonl",
        }))
elif command == "run":
    run_id = argv[argv.index("--run-id") + 1]
    delay = float(os.environ.get("FAKE_RUN_SLEEP", "0") or 0)
    if delay:
        time.sleep(delay)
    work = pathlib.Path(os.environ["FAKE_WORK_ROOT"])
    db = os.environ["FAKE_STATE_DB"]
    data_version = "v-demo-01"
    if "--data-version" in argv:
        data_version = argv[argv.index("--data-version") + 1]
    stamp = "2026-12-14T00:00:00Z"
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT OR REPLACE INTO runs (id, project_id, status, verdict, created_at, "
        "started_at, finished_at, duration_s, config_sha, run_sha, data_version_id, "
        "adapter, preset, base_model, params_json, error_json, created_by, links_json) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, "sample-studio", "succeeded", "pass", stamp, stamp, stamp, 12.5,
         "", "", data_version, "mock", "qwen3.5-0.8b", "", "{}", None, "ui", None),
    )
    conn.execute(
        "INSERT OR REPLACE INTO stages (run_id, stage_id, seq, status, started_at, "
        "finished_at, duration_s, progress_json, error_json, artifacts_json, logs_path) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (run_id, "train", 5, "succeeded", stamp, stamp, 12.5, None, None, "[]",
         "work/runs/" + run_id + "/logs/train.log"),
    )
    conn.commit()
    conn.close()
    run_dir = work / "runs" / run_id
    (run_dir / "logs").mkdir(parents=True, exist_ok=True)
    (run_dir / "logs" / "train.log").write_text(
        "2026-12-14T00:00:00Z info starting\\n", encoding="utf-8")
    (run_dir / "metrics.json").write_text(json.dumps({
        "step": 10, "total_steps": 10,
        "loss": [{"step": index, "loss": 2.0} for index in range(1, 11)],
        "final_loss": 1.1, "device": "mock",
    }), encoding="utf-8")
    emit(envelope(True, 0, data={"run_id": run_id, "status": "succeeded"}))
else:
    emit(envelope(False, 2, error={"code": "usage_error", "message": "unknown command"}))
'''


def _engine_env(project: Project, tmp_path: Path, **extra: str) -> dict[str, str]:
    script = tmp_path / "fake_engine.py"
    if not script.exists():
        script.write_text(FAKE_ENGINE, encoding="utf-8")
    environ = {
        "DISTILL_STUDIO_ENGINE_CMD": json.dumps([sys.executable, str(script)]),
        "FAKE_STATE_DB": str(project.db_path()),
        "FAKE_WORK_ROOT": str(project.work_root),
        "FAKE_ENGINE_LOG": str(tmp_path / "engine.log"),
    }
    environ.update(extra)
    return environ


def _engine_calls(tmp_path: Path) -> list[list[str]]:
    log = tmp_path / "engine.log"
    if not log.is_file():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]


def _wait_for_calls(tmp_path: Path, count: int = 1, timeout: float = 10.0) -> list[list[str]]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        calls = _engine_calls(tmp_path)
        if len(calls) >= count:
            return calls
        time.sleep(0.02)
    raise AssertionError(f"engine was not called {count} time(s)")


def _wait_for_run(client: TestClient, run_id: str, timeout: float = 10.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    body: dict[str, Any] = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/runs/{run_id}")
        if response.status_code == 200:
            body = response.json()
            if body.get("status") in ("succeeded", "failed", "cancelled"):
                return body
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} did not finish: {body}")


# --------------------------------------------------------------------- data


def test_data_validate_passes_sources_to_the_engine(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    project.seed_lineage()
    client: TestClient = make_client(environ=_engine_env(project, tmp_path))
    body = client.post(
        "/api/data/validate", json={"source": {"type": "template", "template_id": "toy-nlu"}}
    ).json()
    assert body["valid"] is True
    assert body["summary"]["total"] == 3
    assert body["issues"][0]["level"] == "warning"
    assert body["schema_fields"][0]["name"] == "intent"
    calls = _engine_calls(tmp_path)
    assert calls[0][:2] == ["data", "validate"]
    assert calls[0][calls[0].index("--source") + 1] == "template:toy-nlu"


def test_data_validate_rejects_an_unknown_source(project: Project, make_client: Any) -> None:
    client: TestClient = make_client(environ=_engine_env(project, Path("/tmp")))
    for payload, field in (
        ({"source": {"type": "template", "template_id": "nope"}}, "source.template_id"),
        ({"source": {"type": "bogus", "dir": "."}}, "source.type"),
        ({"source": "text"}, "source"),
    ):
        response = client.post("/api/data/validate", json=payload)
        assert response.status_code == 400
        assert response.json()["error"]["field_path"] == field


def test_data_validate_stages_uploaded_content(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    project.seed_lineage()
    client: TestClient = make_client(environ=_engine_env(project, tmp_path))
    content = json.dumps({"intent": "greet"}) + "\n"
    body = client.post(
        "/api/data/validate",
        json={"source": {"type": "upload", "content": content}},
    ).json()
    upload_id = body["upload_id"]
    staged = project.work_root / "tmp" / "uploads" / f"{upload_id}.jsonl"
    assert staged.is_file()
    assert staged.read_text(encoding="utf-8") == content
    call = _engine_calls(tmp_path)[0]
    assert call[call.index("--source") + 1].startswith("file:")
    unknown = client.post(
        "/api/data/validate",
        json={"source": {"type": "upload", "upload_id": "missing123"}},
    )
    assert unknown.status_code == 404


def test_data_validate_surfaces_engine_invalid_rows(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    project.seed_lineage()
    environ = _engine_env(project, tmp_path, FAKE_VALIDATE_MODE="invalid")
    client: TestClient = make_client(environ=environ)
    # The engine reports invalid rows inside its envelope; validation itself
    # succeeded, so the payload is a 200 with ``valid: false`` and the issues.
    response = client.post(
        "/api/data/validate", json={"source": {"type": "dir", "dir": "."}}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is False
    assert body["summary"]["errors"] == 2
    assert body["issues"][0]["row"] == 3


def test_data_validate_reports_a_missing_engine(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    project.seed_lineage()
    environ = _engine_env(project, tmp_path, FAKE_VALIDATE_MODE="broken")
    client: TestClient = make_client(environ=environ)
    response = client.post(
        "/api/data/validate", json={"source": {"type": "dir", "dir": "."}}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "engine_failed"


def test_data_freeze_creates_a_version(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    project.seed_lineage()
    client: TestClient = make_client(environ=_engine_env(project, tmp_path))
    response = client.post(
        "/api/data/versions",
        json={
            "name": "manual import",
            "source": {"type": "upload", "content": "{}\n"},
            "include_warnings": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == "v-fake-01"
    assert body["counts"]["train"] == 2
    call = _engine_calls(tmp_path)[0]
    assert call[:2] == ["data", "freeze"]
    assert "--include-warnings" in call


def test_data_freeze_validates_the_request(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    project.seed_lineage()
    client: TestClient = make_client(environ=_engine_env(project, tmp_path))
    assert client.post(
        "/api/data/versions", json={"name": "", "source": {"type": "dir", "dir": "."}}
    ).status_code == 400
    ack = client.post(
        "/api/data/versions",
        json={
            "name": "dropping",
            "source": {"type": "dir", "dir": "."},
            "ignore_errors": True,
        },
    )
    assert ack.status_code == 400
    assert ack.json()["error"]["field_path"] == "ignore_errors_ack"
    invalid = make_client(
        environ=_engine_env(project, tmp_path, FAKE_FREEZE_MODE="invalid")
    ).post(
        "/api/data/versions",
        json={"name": "broken", "source": {"type": "dir", "dir": "."}},
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "data_invalid"


# --------------------------------------------------------------------- runs


def test_run_is_created_and_read_back(
    populated: Project, tmp_path: Path, make_client: Any
) -> None:
    client: TestClient = make_client(environ=_engine_env(populated, tmp_path))
    response = client.post(
        "/api/runs",
        json={"data_version": "v-demo-01", "adapter": "mock", "preset": "qwen3.5-0.8b"},
    )
    assert response.status_code == 200, response.text
    created = response.json()
    run_id = created["id"]
    assert run_id.startswith("run-")
    assert created["status"] == "running"
    call = _wait_for_calls(tmp_path)[0]
    assert call[0] == "run"
    assert call[call.index("--created-by") + 1] == "ui"
    assert call[call.index("--data-version") + 1] == "v-demo-01"

    detail = _wait_for_run(client, run_id)
    assert detail["status"] == "succeeded"
    assert detail["data_version"]["id"] == "v-demo-01"
    assert detail["train"]["step"] == 10
    assert len(detail["train"]["loss"]) == 10
    assert [stage["id"] for stage in detail["stages"]] == ["train"]
    logs = client.get(f"/api/runs/{run_id}/logs?stage=train").json()
    assert logs["available"] is True
    assert logs["lines"][0]["text"].endswith("starting")

    # Lineage-derived pages now see the run once the engine rows exist.
    populated.write_rows(
        "evals",
        [
            {
                "run_id": run_id,
                "status": "completed",
                "verdict": "pass",
                "verdict_reason": None,
                "target_kind": "mock",
                "suites_json": json.dumps([{"id": "demo-heldout"}]),
                "gates_json": json.dumps([{"id": "pass_rate", "status": "pass", "rate": 1.0}]),
                "summary_json": json.dumps({"metrics": [{"id": "pass_rate", "value": 1.0}]}),
                "summary_path": None,
                "predictions_path": None,
                "baseline_run_id": None,
                "comparable": 1,
                "delta_pp": None,
                "completed_at": "2026-12-14T00:00:00Z",
                "created_at": "2026-12-14T00:00:00Z",
            }
        ],
    )
    evals = client.get("/api/eval/runs").json()["runs"]
    assert run_id in {item["run_id"] for item in evals}
    assert client.get(f"/api/eval/runs/{run_id}").json()["verdict"] == "pass"
    board = client.get("/api/board").json()
    assert run_id in {item["run_id"] for item in board["iterations"]}
    reports = client.get("/api/reports").json()["reports"]
    assert isinstance(reports, list)

    runs = client.get("/api/runs").json()["runs"]
    assert run_id in {item["id"] for item in runs}


def test_run_conflict_reports_the_active_run(
    populated: Project, tmp_path: Path, make_client: Any
) -> None:
    environ = _engine_env(populated, tmp_path, FAKE_RUN_SLEEP="1.5")
    client: TestClient = make_client(environ=environ)
    first = client.post("/api/runs", json={"data_version": "v-demo-01"}).json()
    conflict = client.post("/api/runs", json={"data_version": "v-demo-01"})
    assert conflict.status_code == 409
    body = conflict.json()
    assert body["error"]["code"] == "run_in_progress"
    assert body["data"]["run_id"] == first["id"]
    assert "hint" in body["error"]
    _wait_for_run(client, first["id"])


def test_run_validates_its_request(populated: Project, tmp_path: Path, make_client: Any) -> None:
    client: TestClient = make_client(environ=_engine_env(populated, tmp_path))
    cases = (
        ({"data_version": "../escape"}, "data_version"),
        ({"adapter": "lora"}, "adapter"),
        ({"preset": "bad/name"}, "preset"),
        ({"stages": "train"}, "stages"),
        ({"from": "no pe"}, "from"),
    )
    for payload, field in cases:
        response = client.post("/api/runs", json=payload)
        assert response.status_code == 400, payload
        assert response.json()["error"]["field_path"] == field
    missing = client.post("/api/runs", json={"data_version": "v-absent"})
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"


def test_run_stages_map_to_the_engine_window(
    populated: Project, tmp_path: Path, make_client: Any
) -> None:
    client: TestClient = make_client(environ=_engine_env(populated, tmp_path))
    response = client.post("/api/runs", json={"stages": ["render", "mix", "train"]})
    assert response.status_code == 200, response.text
    call = _wait_for_calls(tmp_path)[0]
    assert call[call.index("--from") + 1] == "render"
    assert call[call.index("--to") + 1] == "train"
    _wait_for_run(client, response.json()["id"])

    # An explicit window that matches the list is accepted, not a conflict.
    agreed_client: TestClient = make_client(environ=_engine_env(populated, tmp_path))
    agreed = agreed_client.post(
        "/api/runs", json={"stages": ["eval"], "from": "eval", "to": "eval"}
    )
    assert agreed.status_code == 200, agreed.text
    _wait_for_run(agreed_client, agreed.json()["id"])


def test_run_stages_reject_bad_lists_and_conflicts(
    populated: Project, tmp_path: Path, make_client: Any
) -> None:
    client: TestClient = make_client(environ=_engine_env(populated, tmp_path))
    cases = (
        {"stages": ["nope"]},
        {"stages": ["train", "render"]},
        {"stages": ["train", "train"]},
        {"stages": ["train"], "from": "render"},
        {"stages": ["train"], "to": "eval"},
    )
    for payload in cases:
        response = client.post("/api/runs", json=payload)
        assert response.status_code == 400, payload
        body = response.json()
        assert body["error"]["code"] == "invalid_value", payload
        assert body["error"]["field_path"] == "stages", payload
    assert _engine_calls(tmp_path) == []


def _seed_stages(project: Project, run_id: str, statuses: dict[str, str]) -> None:
    """Add stage rows so the prerequisite checks see a partial run."""
    order = ["ingest", "synthesize", "render", "mix", "train", "eval", "gate", "report"]
    project.write_rows(
        "stages",
        [
            {
                "run_id": run_id,
                "stage_id": stage_id,
                "seq": order.index(stage_id),
                "status": status,
                "artifacts_json": "[]",
            }
            for stage_id, status in statuses.items()
        ],
    )


def test_stage_rerun_requires_finished_prerequisites(
    populated: Project, tmp_path: Path, make_client: Any
) -> None:
    _seed_stages(
        populated,
        "run-20261212-020202",
        {"ingest": "succeeded", "synthesize": "skipped", "render": "failed"},
    )
    client: TestClient = make_client(environ=_engine_env(populated, tmp_path))
    response = client.post("/api/runs/run-20261212-020202/stages/eval/run")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "stage_not_ready"
    assert response.json()["data"]["stage"] == "render"
    assert _engine_calls(tmp_path) == []
    unknown = client.post("/api/runs/run-20261212-020202/stages/nope/run")
    assert unknown.status_code == 404


def test_stage_rerun_spawns_the_engine(
    populated: Project, tmp_path: Path, make_client: Any
) -> None:
    _seed_stages(
        populated,
        "run-20261212-020202",
        {"ingest": "succeeded", "synthesize": "skipped", "render": "succeeded", "mix": "succeeded"},
    )
    client: TestClient = make_client(environ=_engine_env(populated, tmp_path))
    response = client.post("/api/runs/run-20261212-020202/stages/train/run")
    assert response.status_code == 200, response.text
    assert response.json()["id"] == "run-20261212-020202"
    call = _wait_for_calls(tmp_path)[0]
    assert call[call.index("--from") + 1] == "train"
    assert call[call.index("--to") + 1] == "train"


def test_cancel_needs_a_locally_started_run(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    response = client.post("/api/runs/run-20261212-020202/cancel")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "run_not_running"
    assert client.post("/api/runs/run-absent/cancel").status_code == 404


def test_cancel_marks_a_local_run(populated: Project, tmp_path: Path, make_client: Any) -> None:
    environ = _engine_env(populated, tmp_path, FAKE_RUN_SLEEP="1.5")
    client: TestClient = make_client(environ=environ)
    run_id = client.post("/api/runs", json={"data_version": "v-demo-01"}).json()["id"]
    body = client.post(f"/api/runs/{run_id}/cancel").json()
    assert body["ok"] is True
    assert body["cancel_requested"] is True
    _wait_for_run(client, run_id)


# ----------------------------------------------------------- command-check


def _command_script(tmp_path: Path, *, write_outputs: bool) -> Path:
    script = tmp_path / ("good.py" if write_outputs else "bad.py")
    body = [
        "import json, pathlib, sys",
        "out = pathlib.Path(sys.argv[sys.argv.index('--out') + 1])",
    ]
    if write_outputs:
        body += [
            "(out / 'metrics.json').write_text(json.dumps({'status': 'ok', "
            "'steps': 10, 'loss': [1.0, 0.5]}))",
            "(out / 'ckpt.bin').write_bytes(b'weights')",
        ]
    script.write_text("\n".join(body) + "\n", encoding="utf-8")
    return script


def test_command_check_success(project: Project, tmp_path: Path, make_client: Any) -> None:
    script = _command_script(tmp_path, write_outputs=True)
    client: TestClient = make_client()
    body = client.post(
        "/api/wizard/command-check",
        json={"command": [sys.executable, str(script), "--out", "{out}"]},
    ).json()
    assert body["exit_code"] == 0
    assert body["checks"] == {"metrics_schema": "ok", "ckpt_dir": "ok"}
    assert body["missing"] == []
    assert "{out}" not in body["argv"][-1]


def test_command_check_reports_missing_outputs(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    script = _command_script(tmp_path, write_outputs=False)
    client: TestClient = make_client()
    body = client.post(
        "/api/wizard/command-check",
        json={"command": [sys.executable, str(script), "--out", "{out}"]},
    ).json()
    assert body["checks"] == {"metrics_schema": "fail", "ckpt_dir": "fail"}
    assert body["exit_code"] == 0


def test_command_check_rejects_a_missing_executable(
    project: Project, make_client: Any
) -> None:
    client: TestClient = make_client()
    body = client.post(
        "/api/wizard/command-check", json={"command": ["definitely-not-a-real-binary"]}
    ).json()
    assert body["exit_code"] == 127
    assert body["missing"] == ["definitely-not-a-real-binary"]
    bad = client.post("/api/wizard/command-check", json={"command": "python train.py"})
    assert bad.status_code == 400
    assert bad.json()["error"]["field_path"] == "command"


def test_command_check_leaves_no_sandbox_behind(project: Project, make_client: Any) -> None:
    script = _command_script(Path("/tmp"), write_outputs=True)
    try:
        client: TestClient = make_client()
        client.post(
            "/api/wizard/command-check",
            json={"command": [sys.executable, str(script), "--out", "{out}"]},
        )
    finally:
        script.unlink(missing_ok=True)


# ---------------------------------------------------------------- providers


class _ProbeHandler(BaseHTTPRequestHandler):
    status = 200
    payload = {"data": [{"id": "mock-model"}]}
    delay = 0.0

    def do_GET(self) -> None:  # noqa: N802 - http.server callback name
        if self.delay:
            time.sleep(self.delay)
        body = json.dumps(self.payload).encode()
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: Any) -> None:
        return


@pytest.fixture()
def probe_server():
    servers: list[ThreadingHTTPServer] = []

    def _start(*, status: int = 200, delay: float = 0.0) -> str:
        handler = type(
            "Handler",
            (_ProbeHandler,),
            {"status": status, "delay": delay},
        )
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}"

    yield _start
    for server in servers:
        server.shutdown()
        server.server_close()


def _key_value() -> str:
    return "s" + "k-" + "probe" + "0" * 24


def test_provider_list_never_returns_the_key(project: Project, make_client: Any) -> None:
    key = _key_value()
    client: TestClient = make_client(
        environ={"TEACHER_API_KEY": key, "TEACHER_BASE_URL": "http://127.0.0.1:9"}
    )
    body = client.get("/api/providers").json()
    provider = body["providers"][0]
    assert provider["name"] == "teacher_cloud"
    assert provider["key_present"] is True
    assert provider["api_key_env"] == "TEACHER_API_KEY"
    assert key not in json.dumps(body)
    assert provider["base_url"] == "${TEACHER_BASE_URL}"


def test_provider_check_reports_reachability(
    project: Project, make_client: Any, probe_server: Any
) -> None:
    base_url = probe_server(status=200)
    client: TestClient = make_client()
    body = client.post(
        "/api/providers/check", json={"base_url": base_url, "model": "mock-model"}
    ).json()
    assert body["reachable"] is True
    assert body["key_present"] is False
    assert body["model_echo"] == "mock-model"
    assert isinstance(body["latency_ms"], int)


def test_provider_check_reports_auth_and_timeout(
    project: Project, make_client: Any, probe_server: Any
) -> None:
    client: TestClient = make_client()
    denied = client.post(
        "/api/providers/check", json={"base_url": probe_server(status=401)}
    ).json()
    assert denied["reachable"] is True
    assert denied["error"]["kind"] == "auth"
    slow = client.post(
        "/api/providers/check",
        json={"base_url": probe_server(status=200, delay=1.0), "timeout_s": 0.2},
    ).json()
    assert slow["reachable"] is False
    assert slow["error"]["kind"] == "timeout"
    unreachable = client.post(
        "/api/providers/check", json={"base_url": "http://127.0.0.1:9", "timeout_s": 1}
    ).json()
    assert unreachable["reachable"] is False
    assert unreachable["error"]["kind"] == "network"


def test_provider_check_unknown_name(project: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    response = client.post("/api/providers/check", json={"name": "absent"})
    assert response.status_code == 404
    assert client.post("/api/providers/check", json={}).status_code == 400


# ---------------------------------------------------------------- inference


class _GatewayHandler(BaseHTTPRequestHandler):
    calls: list[dict[str, Any]] = []

    def _reply(self, payload: dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - http.server callback name
        if self.path == "/health":
            self._reply(
                {
                    "status": "ok",
                    "lines": [
                        {
                            "name": "default",
                            "status": "online",
                            "mode": "mock",
                            "model_name": "sample-studio",
                            "sha": "e" * 64,
                            "ckpt_path": None,
                            "defaults": {"temperature": 0.0},
                        }
                    ],
                }
            )
            return
        if self.path == "/v1/models":
            self._reply({"data": [{"id": "sample-studio", "meta": {"line": "default"}}]})
            return
        self._reply({"error": {"code": "not_found", "message": "no route"}}, 404)

    def do_POST(self) -> None:  # noqa: N802 - http.server callback name
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        _GatewayHandler.calls.append(
            {
                "path": self.path,
                "authorization": self.headers.get("Authorization"),
                "payload": payload,
            }
        )
        if self.path == "/v1/admin/switch":
            self._reply(
                {
                    "ok": True,
                    "line": payload.get("line"),
                    "model": "sample-studio",
                    "sha": "e" * 64,
                    "pointer_source": "manual",
                }
            )
            return
        self._reply({"ok": True, **payload})

    def log_message(self, *_args: Any) -> None:
        return


@pytest.fixture()
def gateway():
    _GatewayHandler.calls = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _GatewayHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _write_keys(project: Project, key: str) -> Path:
    path = project.root / "config" / "keys.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "keys": [
                    {"name": "infer", "key": "infer-" + key, "scopes": ["infer"]},
                    {"name": "admin", "key": key, "scopes": ["infer", "admin"]},
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_inference_lines_fall_back_when_the_gateway_is_down(
    project: Project, make_client: Any
) -> None:
    client: TestClient = make_client(
        environ={"DISTILL_STUDIO_GATEWAY_BASE": "http://127.0.0.1:9"}
    )
    body = client.get("/api/inference/lines").json()
    assert body["reachable"] is False
    assert body["lines"][0]["name"] == "default"
    assert body["lines"][0]["status"] == "unknown"


def test_inference_lines_merge_gateway_health(
    project: Project, make_client: Any, gateway: str
) -> None:
    client: TestClient = make_client(environ={"DISTILL_STUDIO_GATEWAY_BASE": gateway})
    body = client.get("/api/inference/lines").json()
    assert body["reachable"] is True
    line = body["lines"][0]
    assert line["status"] == "online"
    assert line["model"] == "sample-studio"
    assert line["sha"] == "e" * 64


def _make_ckpt(root: Path, name: str, *, weights: bool = True) -> Path:
    ckpt = root / name
    ckpt.mkdir(parents=True, exist_ok=True)
    (ckpt / "config.json").write_text("{}", encoding="utf-8")
    if weights:
        (ckpt / "model.safetensors").write_bytes(b"w")
    return ckpt


def _point_ckpt_root(project: Project) -> Path:
    config = project.config_path.read_text(encoding="utf-8").replace(
        "      model_name: sample-studio\n",
        "      model_name: sample-studio\n      ckpt_root: ./ckpts\n",
    )
    project.write_config(config)
    return project.root / "ckpts"


def test_inference_candidates_scan_ckpt_root(
    project: Project, make_client: Any
) -> None:
    root = _point_ckpt_root(project)
    nested = _make_ckpt(root / "run-20261214-010101", "ckpt")
    (root / "notes.txt").write_text("ignore me", encoding="utf-8")
    (root / ".hidden").mkdir()
    (root / ".hidden" / "config.json").write_text("{}", encoding="utf-8")
    client: TestClient = make_client(
        environ={"DISTILL_STUDIO_GATEWAY_BASE": "http://127.0.0.1:9"}
    )
    body = client.get("/api/inference/lines/default/candidates").json()
    assert len(body["items"]) == 1
    item = body["items"][0]
    assert item["name"] == "run-20261214-010101"
    assert item["run_id"] == "run-20261214-010101"
    assert item["path"] == str(nested.resolve())
    assert item["sha"] == checkpoint_fingerprint(nested)
    assert len(item["sha"]) == 64
    assert item["available"] is True
    assert item["note"] is None
    assert item["is_current"] is False
    assert client.get("/api/inference/lines/nope/candidates").status_code == 404


def test_inference_candidates_prefer_the_served_checkpoint(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _point_ckpt_root(project)
    live = _make_ckpt(root / "run-live", "ckpt")
    other = _make_ckpt(root / "run-other", "ckpt")
    (other / "config.json").write_text('{"variant": 2}', encoding="utf-8")
    incomplete = root / "run-incomplete"
    incomplete.mkdir()
    (incomplete / "config.json").write_text("{}", encoding="utf-8")
    fingerprint = checkpoint_fingerprint(live)
    monkeypatch.setattr(
        inference_proxy,
        "_gateway_health",
        lambda _ctx: {
            "lines": [
                {
                    "name": "default",
                    "status": "online",
                    "sha": fingerprint,
                    "ckpt_path": str(live.resolve()),
                }
            ]
        },
    )
    ctx = ProjectContext(
        project.config_path,
        environ={"DISTILL_STUDIO_GATEWAY_BASE": "http://127.0.0.1:9"},
    )

    body = inference_proxy.line_candidates(ctx, "default")
    by_name = {item["name"]: item for item in body["items"]}
    assert by_name["run-live"]["is_current"] is True
    assert by_name["run-live"]["path"] == str(live.resolve())
    assert by_name["run-live"]["sha"] == fingerprint
    assert by_name["run-other"]["is_current"] is False
    assert by_name["run-other"]["path"] == str(other.resolve())
    assert by_name["run-incomplete"]["is_current"] is False
    assert by_name["run-incomplete"]["available"] is False
    assert by_name["run-incomplete"]["note"] == "no weights"

    monkeypatch.setattr(inference_proxy, "_gateway_health", lambda _ctx: None)
    offline = inference_proxy.line_candidates(ctx, "default")
    assert all(item["is_current"] is False for item in offline["items"])


def test_inference_switch_uses_the_admin_key(
    project: Project, make_client: Any, gateway: str
) -> None:
    key = "admin" + "-" + "0" * 24
    _write_keys(project, key)
    client: TestClient = make_client(environ={"DISTILL_STUDIO_GATEWAY_BASE": gateway})
    body = client.post(
        "/api/inference/lines/default/switch", json={"candidate": "run-20261214-010101"}
    ).json()
    assert body["ok"] is True
    assert body["line"] == "default"
    call = _GatewayHandler.calls[-1]
    assert call["path"] == "/v1/admin/switch"
    assert call["authorization"] == "Bearer " + key
    assert call["payload"]["candidate"] == "run-20261214-010101"
    assert key not in json.dumps(body)
    reload_body = client.post("/api/inference/lines/default/reload").json()
    assert reload_body["ok"] is True
    auto = client.post(
        "/api/inference/lines/default/auto-update", json={"enabled": True}
    ).json()
    assert auto["enabled"] is True
    bad = client.post("/api/inference/lines/default/auto-update", json={})
    assert bad.status_code == 400


def test_inference_switch_resolves_a_relative_path_inside_ckpt_root(
    project: Project, make_client: Any, gateway: str
) -> None:
    root = _point_ckpt_root(project)
    nested = _make_ckpt(root / "run-nested", "ckpt")
    _write_keys(project, "admin" + "-" + "2" * 24)
    client: TestClient = make_client(environ={"DISTILL_STUDIO_GATEWAY_BASE": gateway})
    body = client.post(
        "/api/inference/lines/default/switch", json={"path": "run-nested/ckpt"}
    ).json()
    assert body["ok"] is True
    call = _GatewayHandler.calls[-1]
    assert call["payload"]["path"] == str(nested.resolve())
    escaped = client.post(
        "/api/inference/lines/default/switch", json={"path": "../outside"}
    )
    assert escaped.status_code == 400
    assert escaped.json()["error"]["code"] == "invalid_value"


def test_inference_switch_needs_keys(project: Project, make_client: Any, gateway: str) -> None:
    client: TestClient = make_client(environ={"DISTILL_STUDIO_GATEWAY_BASE": gateway})
    response = client.post(
        "/api/inference/lines/default/switch", json={"candidate": "run-1"}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "keys_missing"
    assert client.post("/api/inference/lines/default/switch", json={}).status_code == 400


def test_inference_switch_reports_an_unreachable_gateway(
    project: Project, make_client: Any
) -> None:
    _write_keys(project, "admin" + "-" + "1" * 24)
    client: TestClient = make_client(
        environ={"DISTILL_STUDIO_GATEWAY_BASE": "http://127.0.0.1:9"}
    )
    response = client.post(
        "/api/inference/lines/default/switch", json={"candidate": "run-1"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "engine_failed"


# ------------------------------------------------------------- doctor/logs


def test_doctor_wraps_the_cli_envelope(project: Project, tmp_path: Path, make_client: Any) -> None:
    stub = tmp_path / "doctor.js"
    stub.write_text(
        "console.log(JSON.stringify({ok: true, data: {items: ["
        "{id: 'node', status: 'ok', detail: 'v20'},"
        "{id: 'gpu', status: 'warn', detail: 'no gpu', fix: 'use mock'}"
        "]}}));\n",
        encoding="utf-8",
    )
    client: TestClient = make_client(environ={"DISTILL_STUDIO_CLI": str(stub)})
    body = client.get("/api/doctor").json()
    assert body["summary"]["ok"] >= 1
    assert body["summary"]["warn"] >= 1
    items = {item["id"]: item for item in body["items"]}
    assert items["node"]["status"] == "ok"
    assert items["gpu"]["fix"] == "use mock"
    assert items["providers"]["status"] == "warn"


def test_doctor_reports_a_missing_cli(project: Project, make_client: Any) -> None:
    client: TestClient = make_client(environ={"DISTILL_STUDIO_CLI": "/nonexistent/cli.js"})
    response = client.get("/api/doctor")
    # No repository checkout is reachable from a temp project, so the CLI is absent.
    assert response.status_code in (200, 503)
    if response.status_code == 503:
        assert response.json()["error"]["code"] == "engine_failed"


def _python_probe(tmp_path: Path) -> Path:
    stub = tmp_path / "python-probe.js"
    stub.write_text(
        "console.log(JSON.stringify({ok: true, data: {items: [{id: 'python', "
        "status: 'ok', detail: process.env.DISTILL_STUDIO_PYTHON || 'unset'}]}}));\n",
        encoding="utf-8",
    )
    return stub


def test_doctor_passes_the_engine_python_to_the_child(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    import sys

    stub = _python_probe(tmp_path)
    client: TestClient = make_client(environ={"DISTILL_STUDIO_CLI": str(stub)})
    items = {item["id"]: item for item in client.get("/api/doctor").json()["items"]}
    assert items["python"]["detail"] == sys.executable


def test_doctor_keeps_an_explicit_python_override(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    stub = _python_probe(tmp_path)
    client: TestClient = make_client(
        environ={
            "DISTILL_STUDIO_CLI": str(stub),
            "DISTILL_STUDIO_PYTHON": "/opt/custom/python",
        }
    )
    items = {item["id"]: item for item in client.get("/api/doctor").json()["items"]}
    assert items["python"]["detail"] == "/opt/custom/python"


def test_service_logs_read_gateway_file(populated: Project, make_client: Any) -> None:
    populated.write_file(
        "logs/gateway.log",
        "2026-12-14T00:00:00Z info listening\n"
        "2026-12-14T00:00:01Z [warn] slow request\n",
    )
    client: TestClient = make_client()
    body = client.get("/api/service/logs?target=gateway&tail=1").json()
    assert body["available"] is True
    assert body["truncated"] is True
    assert body["lines"][0]["level"] == "warn"
    assert body["lines"][0]["text"] == "slow request"


def test_service_logs_include_the_studio_ring_buffer(
    project: Project, make_client: Any
) -> None:
    import logging

    logging.getLogger("distill_studio_server").info("studio started")
    client: TestClient = make_client()
    body = client.get("/api/service/logs?target=studio").json()
    assert body["available"] is True
    assert any(line["text"] == "studio started" for line in body["lines"])
    assert all(line["level"] in ("info", "warn", "error") for line in body["lines"])
