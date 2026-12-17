"""Static hosting: explicit flags, environment overrides, config and auto-detect.

The resolution order is documented in ``docs/CONFIG.md``:

1. an explicit ``--static-dir`` argument;
2. ``DISTILL_STUDIO_STATIC_DIR``;
3. the configured ``service.static_dir`` when it exists with ``index.html``;
4. a CLI-resolved install (``DISTILL_STUDIO_RESOLVED_STATIC_DIR``) and the
   built-in auto-detect candidates;
5. the informational JSON hint.

These tests isolate auto-detect from the repository checkout so they pass
whether or not ``packages/web/dist`` exists locally.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from support import Project

from distill_studio_server import settings as settings_module


def _write_dist(directory: Path, marker: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "index.html").write_text(
        f'<!doctype html><div id="root"></div><meta name="marker" content="{marker}">',
        encoding="utf-8",
    )
    assets = directory / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "app.js").write_text(f"console.log('{marker}')\n", encoding="utf-8")
    return directory


def _isolate_auto_detect(monkeypatch: Any, tmp_path: Path) -> Path:
    """Point cwd somewhere empty and make the repo-root probe fail."""
    empty = tmp_path / "empty-cwd"
    empty.mkdir()
    monkeypatch.chdir(empty)
    monkeypatch.setattr(settings_module, "_auto_repo_root", lambda start: None)
    return empty


def _served(client: TestClient) -> dict[str, Any]:
    body = client.get("/api/meta").json()
    return body["web"]


def test_explicit_static_dir_is_served(project: Project, make_client: Any, tmp_path: Path) -> None:
    static = _write_dist(tmp_path / "flag-dist", "flag")
    client = make_client(static_dir=str(static))

    index = client.get("/")
    assert index.status_code == 200
    assert index.headers["content-type"].startswith("text/html")
    assert 'content="flag"' in index.text
    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert "flag" in asset.text

    web = _served(client)
    assert web == {"served": True, "dir": str(static.resolve()), "source": "flag"}


def test_environment_static_dir_is_served(
    project: Project, make_client: Any, tmp_path: Path
) -> None:
    static = _write_dist(tmp_path / "env-dist", "env")
    client = make_client(environ={"DISTILL_STUDIO_STATIC_DIR": str(static)})

    index = client.get("/")
    assert index.status_code == 200
    assert 'content="env"' in index.text
    assert _served(client)["source"] == "env"


def test_explicit_flag_beats_environment_and_config(
    project: Project, make_client: Any, tmp_path: Path
) -> None:
    _write_dist(project.root / "web" / "dist", "config")
    env_static = _write_dist(tmp_path / "env-dist", "env")
    flag_static = _write_dist(tmp_path / "flag-dist", "flag")
    client = make_client(
        static_dir=str(flag_static), environ={"DISTILL_STUDIO_STATIC_DIR": str(env_static)}
    )

    assert 'content="flag"' in client.get("/").text
    assert _served(client)["source"] == "flag"


def test_environment_beats_config_and_cli_resolution(
    project: Project, make_client: Any, tmp_path: Path
) -> None:
    _write_dist(project.root / "web" / "dist", "config")
    env_static = _write_dist(tmp_path / "env-dist", "env")
    cli_static = _write_dist(tmp_path / "cli-dist", "cli")
    client = make_client(
        environ={
            "DISTILL_STUDIO_STATIC_DIR": str(env_static),
            "DISTILL_STUDIO_RESOLVED_STATIC_DIR": str(cli_static),
        }
    )

    assert 'content="env"' in client.get("/").text
    assert _served(client)["source"] == "env"


def test_existing_config_static_dir_beats_cli_resolution(
    project: Project, make_client: Any, tmp_path: Path
) -> None:
    _write_dist(project.root / "web" / "dist", "config")
    cli_static = _write_dist(tmp_path / "cli-dist", "cli")
    client = make_client(environ={"DISTILL_STUDIO_RESOLVED_STATIC_DIR": str(cli_static)})

    assert 'content="config"' in client.get("/").text
    assert _served(client)["source"] == "config"


def test_missing_config_static_dir_falls_through_to_cli_resolution(
    project: Project, make_client: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    cli_static = _write_dist(tmp_path / "cli-dist", "cli")
    _isolate_auto_detect(monkeypatch, tmp_path)
    client = make_client(environ={"DISTILL_STUDIO_RESOLVED_STATIC_DIR": str(cli_static)})

    assert 'content="cli"' in client.get("/").text
    assert _served(client)["source"] == "cli"


def test_auto_detect_finds_cwd_web_dist(
    project: Project, make_client: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    static = _write_dist(cwd / "web" / "dist", "cwd")
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(settings_module, "_auto_repo_root", lambda start: None)
    client = make_client()

    assert 'content="cwd"' in client.get("/").text
    assert _served(client) == {"served": True, "dir": str(static.resolve()), "source": "cwd"}


def test_auto_detect_finds_project_node_modules_dist(
    project: Project, make_client: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    _isolate_auto_detect(monkeypatch, tmp_path)
    static = _write_dist(
        project.root / "node_modules" / "@sparklumina" / "distill-studio" / "dist", "project"
    )
    client = make_client()

    assert 'content="project"' in client.get("/").text
    assert _served(client)["source"] == "project"
    assert _served(client)["dir"] == str(static.resolve())


def test_auto_detect_finds_the_repository_build(
    project: Project, make_client: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    fake_repo = tmp_path / "repo"
    static = _write_dist(fake_repo / "packages" / "web" / "dist", "repo")
    (fake_repo / "presets").mkdir(parents=True)
    (fake_repo / "presets" / "models.yaml").write_text("version: 1\n", encoding="utf-8")
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.chdir(empty)
    monkeypatch.setattr(settings_module, "_auto_repo_root", lambda start: fake_repo)
    client = make_client()

    assert 'content="repo"' in client.get("/").text
    assert _served(client)["source"] == "repo"
    assert _served(client)["dir"] == str(static.resolve())


def test_missing_static_dir_returns_the_informational_hint(
    project: Project, make_client: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    _isolate_auto_detect(monkeypatch, tmp_path)
    client = make_client()

    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert "@sparklumina/distill-studio" in body["message"]
    assert "--static-dir" in body["message"]
    assert "npm run build" in body["message"]
    assert body["static_dir"] == str((project.root / "web" / "dist").resolve())
    assert body["api"] == "/api/meta"
    assert body["docs"] == "/docs"
    assert _served(client) == {
        "served": False,
        "dir": str((project.root / "web" / "dist").resolve()),
        "source": "none",
    }


def test_explicit_missing_static_dir_is_honoured_and_reported(
    project: Project, make_client: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    # Auto-detect would succeed, but an explicit override must not fall through
    # to it: the user asked for one directory and the hint reports that one.
    _write_dist(project.root / "node_modules" / "@sparklumina" / "distill-studio" / "dist", "auto")
    missing = tmp_path / "absent-dist"
    client = make_client(environ={"DISTILL_STUDIO_STATIC_DIR": str(missing)})

    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["static_dir"] == str(missing.resolve())
    assert _served(client)["served"] is False
    assert _served(client)["source"] == "env"


def test_explicit_missing_flag_is_honoured_over_environment(
    project: Project, make_client: Any, tmp_path: Path
) -> None:
    env_static = _write_dist(tmp_path / "env-dist", "env")
    missing = tmp_path / "absent-flag-dist"
    client = make_client(
        static_dir=str(missing), environ={"DISTILL_STUDIO_STATIC_DIR": str(env_static)}
    )

    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["static_dir"] == str(missing.resolve())
    assert _served(client) == {"served": False, "dir": str(missing.resolve()), "source": "flag"}


def test_api_routes_keep_priority_and_static_keeps_the_spa_fallback(
    project: Project, make_client: Any, tmp_path: Path
) -> None:
    static = _write_dist(tmp_path / "flag-dist", "flag")
    (static / "secret.txt").write_text("private\n", encoding="utf-8")
    client = make_client(static_dir=str(static))

    assert client.get("/api/meta").json()["project"]["name"] == "sample-studio"
    assert client.get("/api/nowhere").status_code == 404
    spa = client.get("/train")
    assert spa.status_code == 200
    assert 'content="flag"' in spa.text
    traversal = client.get("/..%2f..%2fsecret.txt")
    assert traversal.status_code in (200, 404)
    assert "private" not in traversal.text


def test_serve_parser_accepts_static_dir() -> None:
    from distill_studio_server.cli import _build_parser

    parser = _build_parser()
    args = parser.parse_args(["serve", "--static-dir", "/tmp/custom-dist"])
    assert args.static_dir == "/tmp/custom-dist"
    default = parser.parse_args(["serve"])
    assert default.static_dir is None
