"""Security behaviour: auth, path traversal, body caps, static hosting, errors."""

from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient
from support import Project


def _token() -> str:
    # Built from fragments so no literal token shape appears in the repository.
    return "tok" + "-" + "fixture" + "-" + "1234567890"


def test_api_token_is_required_when_configured(project: Project, make_client: Any) -> None:
    client: TestClient = make_client(environ={"DISTILL_API_TOKEN": _token()})
    unauthenticated = client.get("/api/meta")
    assert unauthenticated.status_code == 401
    body = unauthenticated.json()
    assert body["error"]["code"] == "unauthorized"
    assert "hint" in body["error"]
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/meta", headers={"X-API-Token": _token()}).status_code == 200
    bearer = {"Authorization": "Bearer " + _token()}
    assert client.get("/api/meta", headers=bearer).status_code == 200
    wrong = client.get("/api/meta", headers={"Authorization": "Bearer " + "nope"})
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "unauthorized"


def test_meta_reports_the_token_requirement(project: Project, make_client: Any) -> None:
    client: TestClient = make_client(environ={"DISTILL_API_TOKEN": _token()})
    meta = client.get("/api/meta", headers={"X-API-Token": _token()}).json()
    assert meta["capabilities"]["api_token_required"] is True
    health = client.get("/api/health").json()
    assert health["api_token_required"] is True


def test_path_parameters_reject_traversal(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    for path in (
        "/api/runs/..%2f..%2fetc%2fpasswd",
        "/api/runs/%2e%2e",
        "/api/data/versions/..%2Fsecret",
        "/api/reports/a%2Fb",
        "/api/eval/runs/bad%20id",
    ):
        response = client.get(path)
        assert response.status_code in (400, 404), path
        body = response.json()
        assert "error" in body
        assert "passwd" not in json.dumps(body)


def test_service_log_targets_are_validated(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    body = client.get("/api/service/logs?target=studio").json()
    assert body["target"] == "studio"
    assert set(body["available_targets"]) >= {"studio", "gateway", "supervisor"}
    assert "run:run-20261212-020202" in body["available_targets"]
    unknown = client.get("/api/service/logs?target=nope")
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "invalid_value"
    traversal = client.get("/api/service/logs?target=run:..%2f..%2fetc")
    assert traversal.status_code == 400


def test_service_logs_read_run_log_files(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    body = client.get("/api/service/logs?target=run:run-20261212-020202&tail=2").json()
    assert body["available"] is True
    assert [line["level"] for line in body["lines"]] == ["warn", "error"]


def test_oversized_body_is_rejected(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    payload = {"raw": "x" * (11 * 1024 * 1024)}
    response = client.post("/api/config/validate", json=payload)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_unhandled_errors_do_not_leak_a_traceback(
    populated: Project, make_client: Any, monkeypatch: Any
) -> None:
    from distill_studio_server import app as app_module

    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("sensitive internal detail")

    monkeypatch.setattr(app_module, "build_overview", _boom)
    client: TestClient = make_client()
    response = client.get("/api/overview")
    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert "sensitive internal detail" not in json.dumps(body)
    assert "Traceback" not in json.dumps(body)


def test_invalid_body_uses_the_validation_envelope(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    response = client.post("/api/config/validate", json={"raw": 5})
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_value"
    assert error["field_path"] == "raw"


def test_static_hosting_falls_back_to_a_json_hint(populated: Project, make_client: Any) -> None:
    client: TestClient = make_client()
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["api"] == "/api/meta"
    assert "--static-dir" in body["message"]
    assert "@sparklumina/distill-studio" in body["message"]
    assert "npm run build" in body["message"]


def test_static_hosting_serves_the_app_and_spa_fallback(
    populated: Project, make_client: Any
) -> None:
    static = populated.root / "web" / "dist"
    static.mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html><title>studio</title>", encoding="utf-8")
    (static / "assets").mkdir()
    (static / "assets" / "app.js").write_text("console.log('ok')\n", encoding="utf-8")
    client: TestClient = make_client()
    index = client.get("/")
    assert index.status_code == 200
    assert "studio" in index.text
    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert "console.log" in asset.text
    spa = client.get("/train")
    assert spa.status_code == 200
    assert "studio" in spa.text
    assert client.get("/api/nowhere").status_code == 404


def test_static_hosting_rejects_traversal(populated: Project, make_client: Any) -> None:
    static = populated.root / "web" / "dist"
    static.mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html><title>studio</title>", encoding="utf-8")
    (populated.root / "secret.txt").write_text("private\n", encoding="utf-8")
    client: TestClient = make_client()
    response = client.get("/..%2f..%2fsecret.txt")
    assert response.status_code in (200, 404)
    assert "private" not in response.text


def test_cors_origins_are_limited_to_the_configured_origin(
    populated: Project, make_client: Any
) -> None:
    client: TestClient = make_client()
    origin = f"http://localhost:{populated.studio_port}"
    allowed = client.get("/api/meta", headers={"Origin": origin})
    assert allowed.headers.get("access-control-allow-origin") == origin
    denied = client.get("/api/meta", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in denied.headers


def test_cors_preflight_is_not_blocked_by_auth(project: Project, make_client: Any) -> None:
    client: TestClient = make_client(environ={"DISTILL_API_TOKEN": _token()})
    origin = f"http://localhost:{project.studio_port}"
    response = client.options(
        "/api/meta",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code in (200, 204)
    assert response.headers.get("access-control-allow-origin") == origin
