"""Command line entry point for the inference gateway.

``python -m distill_studio_server.inference -c distill.yaml`` and the console
script ``distill-studio-gateway`` are equivalent. ``--init-keys`` only creates
the key file and exits; without it the gateway binds ``inference.port`` (or
``--port``) on loopback and, unless ``--no-supervisor`` is given, starts the
loopback-only supervisor control server on ``inference.control_port``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence

from .. import __version__
from . import config as config_mod
from . import errors, keys

DEFAULT_HOST = "127.0.0.1"
HOST_ENV = "DISTILL_GATEWAY_HOST"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="distill-studio-gateway",
        description=(
            "Serve the Distill Studio inference gateway (mock / openai_proxy / vllm "
            "lines) and supervise local vLLM processes."
        ),
    )
    parser.add_argument(
        "-c",
        "--config",
        default="distill.yaml",
        help="path to distill.yaml (default: ./distill.yaml)",
    )
    parser.add_argument("--port", type=int, default=None, help="gateway port override")
    parser.add_argument(
        "--control-port", type=int, default=None, help="supervisor control port override"
    )
    parser.add_argument(
        "--host",
        default=None,
        help=(
            "bind host; defaults to 127.0.0.1 and may be overridden with "
            f"{HOST_ENV}. The control port is always loopback."
        ),
    )
    parser.add_argument(
        "--init-keys",
        action="store_true",
        help="create the key file named by inference.keys_path, print the keys once, exit",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="with --init-keys, overwrite an existing key file (the old one is backed up)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON (used with --init-keys)",
    )
    parser.add_argument(
        "--no-supervisor",
        action="store_true",
        help="do not manage vLLM processes or start the control server",
    )
    parser.add_argument(
        "--log-level", default="info", help="uvicorn log level (default: info)"
    )
    return parser


def _print_error(message: str, hint: str | None = None) -> None:
    print(f"error: {message}", file=sys.stderr)
    if hint:
        print(f"hint: {hint}", file=sys.stderr)


def _init_keys(loaded: config_mod.LoadedConfig, *, apply: bool, as_json: bool) -> int:
    result = keys.generate_keys(loaded.keys_path, apply=apply)
    if as_json:
        print(json.dumps({"ok": True, "data": result.as_dict()}, separators=(",", ":")))
        return 0
    if not result.created:
        print(f"key file already exists: {result.keys_path}")
        if result.message:
            print(result.message)
        if result.hint:
            print(f"hint: {result.hint}")
        return 0
    print(f"wrote keys to {result.keys_path} (mode 0600)")
    if result.backup_path is not None:
        print(f"backed up the previous file to {result.backup_path}")
    print("store these now; they are printed only once:")
    for item in result.keys:
        scopes = ",".join(item.scopes)
        print(f"  {item.name}: {item.key} (fingerprint {item.fingerprint}; scopes {scopes})")
    return 0


def _run_gateway(
    loaded: config_mod.LoadedConfig,
    *,
    host: str,
    port: int,
    control_port: int | None,
    no_supervisor: bool,
    log_level: str,
) -> int:
    import uvicorn

    from .app import create_app
    from .supervisor import Supervisor

    supervisor: Supervisor | None = None
    if not no_supervisor:
        supervisor = Supervisor(loaded)
    app = create_app(
        loaded, supervisor=supervisor, supervisor_disabled=no_supervisor, version=__version__
    )
    server = uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, log_level=log_level, access_log=False)
    )
    control = None
    try:
        if supervisor is not None:
            supervisor.set_shutdown_callback(lambda: setattr(server, "should_exit", True))
            if control_port is not None:
                control = supervisor.start_control(control_port)
        server.run()
    finally:
        if supervisor is not None:
            supervisor.stop()
        if control is not None:
            control.stop()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI; return the process exit code."""
    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        loaded = config_mod.load_config(args.config)
    except config_mod.ConfigError as exc:
        _print_error(exc.message, exc.hint)
        return 2
    if args.init_keys:
        try:
            return _init_keys(loaded, apply=args.apply, as_json=args.json)
        except OSError as exc:
            _print_error(f"could not write the key file: {exc.strerror or exc}")
            return 1
    host = args.host or os.environ.get(HOST_ENV) or DEFAULT_HOST
    port = args.port or loaded.inference.port
    control_port = args.control_port or loaded.inference.control_port
    try:
        return _run_gateway(
            loaded,
            host=host,
            port=port,
            control_port=None if args.no_supervisor else control_port,
            no_supervisor=args.no_supervisor,
            log_level=args.log_level,
        )
    except errors.GatewayError as exc:
        _print_error(exc.message, exc.hint)
        return 2
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":  # pragma: no cover - direct module execution
    raise SystemExit(main())
