"""Distill Studio inference gateway and vLLM supervisor.

Public entry points:

- ``create_app`` builds the FastAPI application for a parsed config.
- ``load_config`` parses the ``inference`` section of ``distill.yaml``.
- ``Supervisor`` owns vLLM line processes (and the loopback control port).
- ``python -m distill_studio_server.inference`` runs the gateway.

See ``README.md`` in this package for the full HTTP, state-file and
environment-variable contract.
"""

from __future__ import annotations

from .app import GatewayState, create_app
from .config import ConfigError, LoadedConfig, load_config
from .supervisor import ControlServer, Supervisor, SupervisorError

__all__ = [
    "ConfigError",
    "ControlServer",
    "GatewayState",
    "LoadedConfig",
    "Supervisor",
    "SupervisorError",
    "create_app",
    "load_config",
]
