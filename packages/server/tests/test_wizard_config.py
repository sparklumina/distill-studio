"""Wizard, configuration read/validate/write and generation endpoints."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support import Project

from distill_studio_server.inference.config import InferenceConfig


def _error(payload: dict[str, Any]) -> dict[str, Any]:
    assert "error" in payload, payload
    return payload["error"]


def test_wizard_starts_empty(project: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    body = client.get("/api/wizard").json()
    assert body["status"] == "not_started"
    assert body["draft"] == {}
    assert body["completed_steps"] == []
    assert body["keys_generated"] is False
    assert body["has_service_config"] is True


def test_wizard_put_merges_and_advances(project: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    first = client.put(
        "/api/wizard", json={"step": 2, "draft": {"template_id": "toy-nlu"}}
    )
    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "in_progress"
    assert body["current_step"] == 2
    assert body["completed_steps"] == [1]
    assert body["draft"]["template_id"] == "toy-nlu"
    second = client.put(
        "/api/wizard", json={"step": 3, "draft": {"preset_id": "qwen3.5-0.8b"}}
    ).json()
    assert second["completed_steps"] == [1, 2]
    assert second["draft"] == {"template_id": "toy-nlu", "preset_id": "qwen3.5-0.8b"}
    reloaded = client.get("/api/wizard").json()
    assert reloaded["draft"]["preset_id"] == "qwen3.5-0.8b"


def test_wizard_skip_and_done(project: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    skipped = client.put("/api/wizard", json={"skip_step": 2}).json()
    assert skipped["skipped_steps"] == [2]
    done = client.put("/api/wizard", json={"done": True}).json()
    assert done["status"] == "done"
    assert done["draft"]["done"] is True


def test_wizard_rejects_invalid_payloads(project: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    assert client.put("/api/wizard", json={"step": 9}).status_code == 400
    assert client.put("/api/wizard", json={"step": "two"}).status_code == 400
    assert client.put("/api/wizard", json={"draft": []}).status_code == 400
    empty = client.put("/api/wizard", json={})
    assert empty.status_code == 400
    assert _error(empty.json())["code"] == "invalid_value"


def test_config_get_describes_fields(project: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    body = client.get("/api/config").json()
    assert body["path"] == "distill.yaml"
    assert body["exists"] is True
    assert body["valid"] is True
    assert len(body["sha"]) == 64
    assert body["raw"].startswith("project: sample-studio")
    assert isinstance(body["parsed"], dict)
    fields = {field["path"]: field for field in body["fields"]}
    assert fields["project"]["value"] == "sample-studio"
    assert fields["project"]["source"] == "file"
    assert fields["training.adapter"]["options"] == ["mock", "sft", "command"]
    assert fields["inference.port"]["value"] == project.gateway_port
    # The operations view must not advertise a stale CORS default; it has to
    # match what the gateway actually falls back to when the key is absent.
    assert fields["inference.cors_origins"]["default"] == InferenceConfig().cors_origins
    assert len(fields["inference.cors_origins"]["default"]) == 2
    assert fields["paths.work_root"]["source"] == "file"
    line_mode = fields["inference.lines[0].mode"]
    assert line_mode["value"] == "mock"
    assert line_mode["options"] == ["mock", "vllm", "openai_proxy"]
    provider_base = fields["models.providers[0].base_url"]
    assert provider_base["source"] == "env_ref"
    assert provider_base["env_var"] == "TEACHER_BASE_URL"
    assert fields["models.providers[0].api_key_env"]["value"] == "TEACHER_API_KEY"


def test_config_rejects_and_masks_a_literal_secret(project: Project, make_client: Any) -> None:
    secret_shape = "s" + "k-" + "a" * 20
    text = project.config_path.read_text(encoding="utf-8").replace(
        "${TEACHER_MODEL}", secret_shape
    )
    project.write_config(text)
    client: TestClient = make_client()
    body = client.get("/api/config").json()
    assert body["valid"] is False
    codes = {error["code"] for error in body["errors"]}
    assert "secret_literal" in codes
    assert any(
        error["field_path"] == "models.providers.0.model" for error in body["errors"]
    )
    fields = {field["path"]: field for field in body["fields"]}
    assert fields["models.providers[0].model"]["secret"] is True
    assert fields["models.providers[0].model"]["value"] == "••••••"
    assert secret_shape not in json.dumps(body["fields"])


def test_config_get_handles_a_missing_file(project: Project, make_client: Any) -> None:
    project.config_path.unlink()
    client: TestClient = make_client()
    body = client.get("/api/config").json()
    assert body["exists"] is False
    assert body["valid"] is False
    assert body["raw"] == ""
    assert isinstance(body["fields"], list)


def test_config_validate_never_writes(project: Project, make_client: Any) -> None:
    before = project.config_path.read_text(encoding="utf-8")
    client: TestClient = make_client()
    good = client.post(
        "/api/config/validate", json={"raw": before}
    ).json()
    assert good["valid"] is True
    assert good["errors"] == []
    broken = client.post(
        "/api/config/validate", json={"raw": "project: ''\nversion: 99\n"}
    ).json()
    assert broken["valid"] is False
    assert broken["errors"]
    assert project.config_path.read_text(encoding="utf-8") == before
    leftovers = [
        path for path in project.root.iterdir() if path.name.startswith(".distill-validate-")
    ]
    assert leftovers == []


def test_config_raw_uses_an_optimistic_lock(project: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    current = client.get("/api/config").json()
    stale = client.post(
        "/api/config/raw", json={"raw": "project: other\n", "expected_sha": "deprecated"}
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "config_changed"
    assert "hint" in stale.json()["error"]
    updated = current["raw"].replace("project: sample-studio", "project: renamed-studio")
    saved = client.post(
        "/api/config/raw", json={"raw": updated, "expected_sha": current["sha"]}
    )
    assert saved.status_code == 200
    body = saved.json()
    assert body["ok"] is True
    assert body["valid"] is True
    assert body["reload_required"] is True
    assert body["sha"] != current["sha"]
    assert "renamed-studio" in project.config_path.read_text(encoding="utf-8")
    backups = list(project.root.glob("distill.yaml.bak.*"))
    assert len(backups) == 1
    assert "sample-studio" in backups[0].read_text(encoding="utf-8")


def test_config_raw_rejects_invalid_text_without_writing(
    project: Project, make_client: Any
) -> None:
    before = project.config_path.read_text(encoding="utf-8")
    client: TestClient = make_client()
    sha = client.get("/api/config").json()["sha"]
    response = client.post(
        "/api/config/raw",
        json={"raw": "project: broken\nversion: 1\nstages: []\n", "expected_sha": sha},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "invalid_value"
    assert body["errors"]
    assert project.config_path.read_text(encoding="utf-8") == before
    missing = client.post("/api/config/raw", json={"raw": "project: x\n"})
    assert missing.status_code == 400
    assert missing.json()["error"]["field_path"] == "expected_sha"


def test_generate_preview_lists_targets(project: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    body = client.get("/api/config/generate-preview").json()
    paths = [item["path"] for item in body["files"]]
    assert paths == [
        "distill.yaml",
        "config/keys.json",
        "scripts/serve.sh",
        "scripts/start_vllm.sh",
    ]
    yaml_entry = body["files"][0]
    assert yaml_entry["kind"] == "yaml"
    assert yaml_entry["exists"] is True
    assert yaml_entry["conflict"] is True
    assert "backup_hint" in yaml_entry
    assert yaml_entry["sections"] == ["inference", "service"]
    keys_entry = body["files"][1]
    assert keys_entry["exists"] is False
    assert keys_entry["conflict"] is False
    assert body["files"][2]["kind"] == "script"
    assert body["summary"]["studio_port"] == project.studio_port
    assert body["summary"]["gateway_port"] == project.gateway_port
    assert body["summary"]["mode"] == "mock"


def test_generate_service_is_read_only_without_apply(project: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    response = client.post(
        "/api/config/generate-service",
        json={"line": {"mode": "mock", "model_name": "sample-studio"}},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "read_only"
    assert not (project.root / "config" / "keys.json").exists()


def test_generate_service_writes_once_only_keys(project: Project, make_client: Any) -> None:
    client: TestClient = make_client(apply=True)
    response = client.post(
        "/api/config/generate-service",
        json={
            "line": {
                "name": "default",
                "mode": "mock",
                "model_name": "sample-studio",
                "defaults": {"temperature": 0.0, "top_p": 1.0, "max_tokens": 128},
            }
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["keys_shown_once"] is True
    assert set(body["keys"]) == {"infer", "admin"}
    for record in body["keys"].values():
        assert record["value"]
        assert len(record["fingerprint"]) == 12
        assert record["fingerprint"] != record["value"]
    assert set(body["keys"]["admin"]) == {"value", "fingerprint"}
    actions = {item["path"]: item["action"] for item in body["files"]}
    assert actions["distill.yaml"] == "kept"
    assert actions["config/keys.json"] == "created"
    assert actions["scripts/serve.sh"] == "created"
    assert actions["scripts/start_vllm.sh"] == "created"
    assert body["config_valid"] is True

    keys_path = project.root / "config" / "keys.json"
    assert keys_path.is_file()
    mode = stat.S_IMODE(os.stat(keys_path).st_mode)
    assert mode == 0o600
    document = json.loads(keys_path.read_text(encoding="utf-8"))
    assert document["version"] == 1
    assert [record["name"] for record in document["keys"]] == ["infer", "admin"]
    assert document["keys"][0]["scopes"] == ["infer"]
    assert document["keys"][1]["scopes"] == ["infer", "admin"]

    script = (project.root / "scripts" / "serve.sh").read_text(encoding="utf-8")
    assert script.startswith("#!/usr/bin/env sh")
    assert "distill_studio_server.cli serve" in script
    assert "--apply" in script
    assert stat.S_IMODE(os.stat(project.root / "scripts" / "serve.sh").st_mode) == 0o755

    # The plaintext key must not be readable through any GET afterwards.
    later = client.get("/api/config")
    assert later.status_code == 200
    for record in body["keys"].values():
        assert record["value"] not in json.dumps(later.json())
    wizard = client.get("/api/wizard").json()
    assert wizard["keys_generated"] is True


def test_generate_service_keeps_existing_keys_and_returns_fingerprints(
    project: Project, make_client: Any
) -> None:
    client: TestClient = make_client(apply=True)
    first = client.post(
        "/api/config/generate-service",
        json={"line": {"name": "default", "mode": "mock", "model_name": "sample-studio"}},
    ).json()
    original = (project.root / "config" / "keys.json").read_text(encoding="utf-8")
    second = client.post(
        "/api/config/generate-service",
        json={"line": {"name": "default", "mode": "mock", "model_name": "sample-studio"}},
    ).json()
    actions = {item["path"]: item["action"] for item in second["files"]}
    assert actions["config/keys.json"] == "kept"
    assert (project.root / "config" / "keys.json").read_text(encoding="utf-8") == original
    assert set(second["keys"]) == {"infer", "admin"}
    for name, record in second["keys"].items():
        assert set(record) == {"fingerprint"}
        assert record["fingerprint"] == first["keys"][name]["fingerprint"]


def test_generate_service_honours_decisions(project: Project, make_client: Any) -> None:
    client: TestClient = make_client(apply=True)
    response = client.post(
        "/api/config/generate-service",
        json={
            "decide": {
                "distill.yaml": "overwrite_backup",
                "config/keys.json": "skip",
                "scripts/serve.sh": "keep",
            },
            "line": {"name": "default", "mode": "mock", "model_name": "sample-studio"},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    actions = {item["path"]: item["action"] for item in body["files"]}
    assert actions["distill.yaml"] == "overwritten"
    assert actions["config/keys.json"] == "skipped"
    assert "keys" not in body
    assert list(project.root.glob("distill.yaml.bak.*"))
    assert not (project.root / "config" / "keys.json").exists()
    assert (project.root / "scripts" / "serve.sh").is_file()
    assert body["config_valid"] is True


def test_generate_service_validates_the_line(project: Project, make_client: Any) -> None:
    client: TestClient = make_client(apply=True)
    bad_mode = client.post(
        "/api/config/generate-service",
        json={"line": {"mode": "nope", "model_name": "x"}},
    )
    assert bad_mode.status_code == 400
    assert bad_mode.json()["error"]["field_path"] == "line.mode"
    missing_model = client.post(
        "/api/config/generate-service", json={"line": {"mode": "mock", "model_name": "  "}}
    )
    assert missing_model.status_code == 400
    bad_port = client.post(
        "/api/config/generate-service",
        json={"line": {"mode": "mock", "model_name": "x", "vllm_port": 70000}},
    )
    assert bad_port.status_code == 400
    assert not (project.root / "config" / "keys.json").exists()


def test_start_vllm_script_escapes_the_checkpoint_path(
    project: Project, tmp_path: Path, make_client: Any
) -> None:
    client: TestClient = make_client(apply=True)
    # Assembled at runtime so no shell-substitution sample is spelled out.
    marker = tmp_path / "should-never-run"
    substitution = "$(" + "touch " + str(marker) + ")"
    ckpt_root = "ckpts/" + substitution + "`" + "id" + "`" + '"' + "}" + "tail"
    response = client.post(
        "/api/config/generate-service",
        json={
            "line": {
                "name": "default",
                "mode": "vllm",
                "model_name": "local-line",
                "ckpt_root": ckpt_root,
                "vllm_port": 8451,
            }
        },
    )
    assert response.status_code == 200, response.text
    script = (project.root / "scripts" / "start_vllm.sh").read_text(encoding="utf-8")
    default_line = next(
        line for line in script.splitlines() if line.startswith("MODEL_DEFAULT=")
    )
    assert default_line.startswith('MODEL_DEFAULT="') and default_line.endswith('"')
    inner = default_line[len('MODEL_DEFAULT="') : -1]
    assert re.search(r"(?<!\\)\$\(", inner) is None
    assert re.search(r"(?<!\\)`", inner) is None
    assert re.search(r'(?<!\\)"', inner) is None
    assert "\\$(" in inner and "\\`" in inner and '\\"' in inner
    # The default never sits inside a parameter expansion, where a stray ``}``
    # would end it early and expose the rest of the path as shell syntax.
    assert 'MODEL="${1:-$MODEL_DEFAULT}"' in script
    assert "MODEL_DEFAULT=" in script
    assert 'PORT="${2:-8451}"' in script
    # The escaped path must still be valid shell: parse it without running it.
    parsed = subprocess.run(
        ["sh", "-n", str(project.root / "scripts" / "start_vllm.sh")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert parsed.returncode == 0, parsed.stderr
    # Evaluating the assignments must yield the literal path and run nothing.
    model_line = next(
        line
        for line in script.splitlines()
        if line.startswith("MODEL=") and not line.startswith("MODEL_DEFAULT=")
    )
    evaluated = subprocess.run(
        ["sh", "-c", f'set -eu\n{default_line}\n{model_line}\nprintf %s "$MODEL"'],
        capture_output=True,
        text=True,
        check=False,
    )
    assert evaluated.returncode == 0, evaluated.stderr
    assert ckpt_root in evaluated.stdout
    with pytest.raises(OSError):
        marker.stat()
