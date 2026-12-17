"""Pytest fixtures for the Studio API tests.

Seed data and the project helper live in :mod:`support` so test modules can
import them without relying on pytest's implicit ``conftest`` import.
"""

from __future__ import annotations

import socket
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from support import Project, seed_populated

from distill_studio_server.app import create_app


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture()
def project(tmp_path: Path) -> Project:
    root = tmp_path / "project"
    root.mkdir()
    instance = Project(root, studio_port=_free_port(), gateway_port=_free_port())
    instance.write_config()
    return instance


@pytest.fixture()
def make_client(project: Project) -> Iterator[Callable[..., TestClient]]:
    """Build TestClients with optional environment overrides and app options."""
    clients: list[TestClient] = []

    def _factory(**kwargs: Any) -> TestClient:
        environ = kwargs.pop("environ", None)
        client_options = {"raise_server_exceptions": kwargs.pop("raise_server_exceptions", False)}
        client = TestClient(
            create_app(project.config_path, environ=environ, **kwargs), **client_options
        )
        clients.append(client)
        return client

    yield _factory
    for client in clients:
        client.close()


@pytest.fixture()
def populated(project: Project) -> Project:
    """A project with two data versions, two runs, an eval and a report."""
    return seed_populated(project)
