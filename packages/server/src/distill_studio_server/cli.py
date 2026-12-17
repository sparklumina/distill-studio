"""Console entry point for the Studio server.

``serve`` runs the FastAPI app with uvicorn; ``gateway`` forwards to the
inference gateway module that ships separately. The CLI never imports the
gateway eagerly so the base install can serve the Studio without it.
"""

from __future__ import annotations

import argparse
import importlib.util
import runpy
import sys
from collections.abc import Sequence

from . import __version__

GATEWAY_MODULE = "distill_studio_server.inference.__main__"
MISSING_GATEWAY_EXIT = 4


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="distill-studio-server",
        description="Distill Studio local server: UI API, engine bridge and gateway forwarder.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve = subparsers.add_parser("serve", help="Serve the Studio HTTP API and static app.")
    serve.add_argument(
        "-c",
        "--config",
        default="distill.yaml",
        help="Path to distill.yaml (default: ./distill.yaml).",
    )
    serve.add_argument("--host", default=None, help="Bind host (default: service.host).")
    serve.add_argument(
        "--port", type=int, default=None, help="Bind port (default: service.port)."
    )
    serve.add_argument(
        "--apply",
        action="store_true",
        help="Allow configuration writes (generate-service, scripts and keys).",
    )
    serve.add_argument(
        "--static-dir",
        default=None,
        help=(
            "Directory containing the built Studio web app (index.html and assets). "
            "Overrides service.static_dir and DISTILL_STUDIO_STATIC_DIR."
        ),
    )
    serve.add_argument(
        "--log-level",
        default="info",
        choices=["critical", "error", "warning", "info", "debug", "trace"],
        help="uvicorn log level.",
    )

    subparsers.add_parser(
        "gateway",
        help="Run the OpenAI-compatible gateway (extra arguments are forwarded).",
    )
    return parser


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .app import create_app

    app = create_app(args.config, apply=args.apply, static_dir=args.static_dir)
    ctx = app.state.ctx
    if not ctx.exists:
        print(
            f"Configuration not found at {ctx.config_path}; "
            "serving in setup mode so the wizard can create it.",
            file=sys.stderr,
        )
    host = args.host or ctx.service_host
    port = args.port or ctx.service_port
    uvicorn.run(app, host=host, port=port, log_level=args.log_level)
    return 0


def _gateway(argv: Sequence[str]) -> int:
    try:
        available = importlib.util.find_spec(GATEWAY_MODULE) is not None
    except ModuleNotFoundError:
        available = False
    if not available:
        print(
            "The inference gateway component is not installed. "
            "Install the package that provides distill_studio_server.inference "
            "(the gateway ships in a separate task) and retry.",
            file=sys.stderr,
        )
        return MISSING_GATEWAY_EXIT
    previous = sys.argv
    sys.argv = ["distill-studio-server gateway", *argv]
    try:
        runpy.run_module(GATEWAY_MODULE, run_name="__main__", alter_sys=True)
    except SystemExit as exc:
        code = exc.code
        if isinstance(code, int):
            return code
        return 0 if code is None else 1
    finally:
        sys.argv = previous
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    # ``argparse.REMAINDER`` cannot take a dash-prefixed first token, and the
    # gateway needs its own flags verbatim, so dispatch it before parsing.
    if args_list and args_list[0] == "gateway":
        return _gateway(args_list[1:])
    parser = _build_parser()
    args = parser.parse_args(args_list)
    if args.command == "serve":
        return _serve(args)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":  # pragma: no cover - exercised via subprocess
    raise SystemExit(main())
