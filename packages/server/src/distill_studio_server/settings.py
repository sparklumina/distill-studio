"""Project context: validated configuration plus resolved filesystem locations.

The context is created once per server process from the ``distill.yaml`` path.
Read endpoints keep working even when the configuration is invalid (they use
the lenient raw mapping where possible); write endpoints validate first.
"""

from __future__ import annotations

import os
import posixpath
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from distill_studio_pipeline.config import Config, load_yaml_text, validate_path
from distill_studio_pipeline.config.models import STAGE_IDS
from pydantic import ValidationError

from .util import parse_json

STAGE_LABELS: dict[str, str] = {
    "ingest": "Ingest",
    "synthesize": "Synthesize",
    "render": "Render",
    "mix": "Mix",
    "train": "Train",
    "eval": "Evaluate",
    "gate": "Gate",
    "report": "Report",
}

DEFAULT_SERVICE_HOST = "127.0.0.1"
DEFAULT_SERVICE_PORT = 8427
DEFAULT_GATEWAY_PORT = 8440


def _has_index(path: Path) -> bool:
    return (path / "index.html").is_file()


def _auto_repo_root(start: Path) -> Path | None:
    """Find a repository checkout by walking ancestors of *start*.

    Only the project's ancestors are considered (unlike :func:`find_repo_root`,
    which also looks beside this module) so a project outside a checkout never
    picks up an unrelated build.
    """
    for candidate in [start, *start.parents]:
        if (candidate / "presets" / "models.yaml").is_file() and (
            candidate / "packages" / "web"
        ).is_dir():
            return candidate
    return None


@dataclass(frozen=True)
class StaticDirResolution:
    """The static directory the server will serve and where the choice came from.

    ``source`` is one of ``flag`` (``--static-dir``), ``env``
    (``DISTILL_STUDIO_STATIC_DIR``), ``config`` (``service.static_dir``),
    ``cli`` (a directory the CLI resolved from the installed web package),
    ``cwd``/``project``/``repo`` (built-in auto-detect candidates) or ``none``
    (nothing was found; ``/`` returns the informational JSON hint).
    """

    path: Path
    source: str
    served: bool

    def payload(self) -> dict[str, str | bool]:
        return {"served": self.served, "dir": str(self.path), "source": self.source}


class ProjectContext:
    """Everything the API needs to know about one project directory."""

    def __init__(
        self,
        config_path: str | os.PathLike[str],
        *,
        apply: bool = False,
        environ: dict[str, str] | None = None,
        static_dir: str | os.PathLike[str] | None = None,
    ) -> None:
        self.apply = apply
        self.environ = dict(os.environ if environ is None else environ)
        self.config_path = Path(config_path).expanduser().resolve()
        self.config_dir = self.config_path.parent
        self.static_dir_override = os.fspath(static_dir) if static_dir else None
        self.exists = False
        self.raw_text = ""
        self.raw: dict[str, Any] = {}
        self.config: Config | None = None
        self.valid = False
        self.errors: list[dict[str, Any]] = []
        self.warnings: list[dict[str, Any]] = []
        self.load_error: str | None = None
        self.reload()

    # ------------------------------------------------------------------ load

    def reload(self) -> None:
        """Re-read the configuration file and recompute derived locations."""
        self.exists = self.config_path.is_file()
        self.raw_text = ""
        self.raw = {}
        self.config = None
        self.valid = False
        self.errors = []
        self.warnings = []
        self.load_error = None

        if not self.exists:
            self.load_error = f"Configuration file not found: {self.config_path}"
            self.errors = [
                {
                    "code": "config_not_found",
                    "message": self.load_error,
                    "hint": "Create distill.yaml or start the server with -c <path>.",
                    "field_path": None,
                    "did_you_mean": None,
                    "line": None,
                    "column": None,
                }
            ]
            return

        try:
            self.raw_text = self.config_path.read_text(encoding="utf-8")
            loaded = load_yaml_text(self.raw_text)
            self.raw = loaded if isinstance(loaded, dict) else {}
        except Exception as exc:  # noqa: BLE001 - reported as a structured error below
            self.load_error = str(exc)
            self.raw = {}
        result = validate_path(self.config_path)
        self.valid = bool(result.ok)
        self.errors = list(result.errors)
        self.warnings = list(result.warnings)
        try:
            self.config = Config.model_validate(self.raw) if self.raw else None
        except ValidationError:
            self.config = None

    # --------------------------------------------------------------- accessors

    @property
    def project_name(self) -> str:
        if self.config is not None:
            return self.config.project
        value = self.raw.get("project")
        return value if isinstance(value, str) and value.strip() else self.config_dir.name

    @property
    def schema_version(self) -> str:
        if self.config is not None:
            return str(self.config.version)
        value = self.raw.get("version", 1)
        return str(value)

    def resolve(self, value: str | None, default: str | None = None) -> Path:
        """Resolve a configured path against the configuration directory."""
        candidate = value if value is not None else default
        if not candidate:
            raise ValueError("A path value is required")
        expanded = os.path.expanduser(self._expand_env(candidate))
        path = Path(expanded)
        return path if path.is_absolute() else (self.config_dir / path).resolve()

    @property
    def work_root(self) -> Path:
        value = self.raw.get("paths", {}).get("work_root") if isinstance(self.raw, dict) else None
        return self.resolve(value if isinstance(value, str) else None, "./work")

    @property
    def domain_pack(self) -> Path:
        value = self.raw.get("paths", {}).get("domain_pack") if isinstance(self.raw, dict) else None
        return self.resolve(value if isinstance(value, str) else None, "./domain")

    @property
    def models_dir(self) -> Path:
        value = self.raw.get("paths", {}).get("models_dir") if isinstance(self.raw, dict) else None
        if isinstance(value, str) and value:
            return self.resolve(value)
        return (self.work_root / "models").resolve()

    @property
    def static_dir(self) -> Path:
        return self.resolve_static_dir().path

    def resolve_static_dir(self) -> StaticDirResolution:
        """Resolve the static directory in the documented order.

        1. an explicit ``--static-dir`` argument;
        2. ``DISTILL_STUDIO_STATIC_DIR``;
        3. the configured ``service.static_dir`` when it holds ``index.html``;
        4. ``DISTILL_STUDIO_RESOLVED_STATIC_DIR`` (set by the Node CLI from an
           installed ``@sparklumina/distill-studio``), then the built-in
           auto-detect candidates (cwd ``web/dist``, project
           ``node_modules/@sparklumina/distill-studio/dist`` and a repository
           ``packages/web/dist``);
        5. otherwise the configured directory is reported with
           ``source="none"`` and ``/`` returns the informational JSON hint.

        Explicit overrides are terminal: a missing ``--static-dir`` or
        ``DISTILL_STUDIO_STATIC_DIR`` is never silently replaced by a different
        directory, so the hint names the path the user asked for.
        """
        if self.static_dir_override is not None:
            path = self._static_path(self.static_dir_override)
            return StaticDirResolution(path, "flag", _has_index(path))
        env_override = self.environ.get("DISTILL_STUDIO_STATIC_DIR")
        if env_override:
            path = self._static_path(env_override)
            return StaticDirResolution(path, "env", _has_index(path))
        configured = self._configured_static_dir()
        if _has_index(configured):
            return StaticDirResolution(configured, "config", True)
        cli_resolved = self.environ.get("DISTILL_STUDIO_RESOLVED_STATIC_DIR")
        if cli_resolved:
            path = self._static_path(cli_resolved)
            if _has_index(path):
                return StaticDirResolution(path, "cli", True)
        for candidate, source in self._auto_static_candidates():
            if _has_index(candidate):
                return StaticDirResolution(candidate, source, True)
        return StaticDirResolution(configured, "none", False)

    def _configured_static_dir(self) -> Path:
        if self.config is not None:
            return self.resolve(self.config.service.static_dir)
        value = self._service_raw().get("static_dir")
        return self.resolve(value if isinstance(value, str) else None, "web/dist")

    def _auto_static_candidates(self) -> list[tuple[Path, str]]:
        candidates: list[tuple[Path, str]] = [(Path.cwd() / "web" / "dist", "cwd")]
        candidates.append(
            (
                self.config_dir / "node_modules" / "@sparklumina" / "distill-studio" / "dist",
                "project",
            )
        )
        repo = _auto_repo_root(self.config_dir)
        if repo is not None:
            candidates.append((repo / "packages" / "web" / "dist", "repo"))
        return candidates

    def _static_path(self, value: str) -> Path:
        """Resolve an explicit static path; relative values use the config dir."""
        expanded = os.path.expanduser(self._expand_env(value))
        path = Path(expanded)
        return path if path.is_absolute() else (self.config_dir / path).resolve()

    @property
    def keys_path(self) -> Path:
        if self.config is not None:
            return self.resolve(self.config.inference.keys_path)
        value = self._inference_raw().get("keys_path")
        return self.resolve(value if isinstance(value, str) else None, "./config/keys.json")

    @property
    def uploads_dir(self) -> Path:
        return self.work_root / "tmp" / "uploads"

    @property
    def logs_dir(self) -> Path:
        return self.work_root / "logs"

    @property
    def service_host(self) -> str:
        if self.config is not None:
            return self.config.service.host
        value = self._service_raw().get("host")
        return value if isinstance(value, str) and value else DEFAULT_SERVICE_HOST

    @property
    def service_port(self) -> int:
        if self.config is not None:
            return self.config.service.port
        return _as_int(self._service_raw().get("port"), DEFAULT_SERVICE_PORT)

    @property
    def inference_port(self) -> int:
        if self.config is not None:
            return self.config.inference.port
        return _as_int(self._inference_raw().get("port"), DEFAULT_GATEWAY_PORT)

    @property
    def gateway_base(self) -> str:
        override = self.environ.get("DISTILL_STUDIO_GATEWAY_BASE")
        if override:
            return override.rstrip("/")
        return f"http://127.0.0.1:{self.inference_port}"

    @property
    def api_token_required(self) -> bool:
        return bool(self.environ.get("DISTILL_API_TOKEN"))

    # ------------------------------------------------------------------ shapes

    def stages(self) -> list[dict[str, Any]]:
        """Configured stages in canonical order, shaped as API ``Stage`` objects."""
        raw_stages = self.raw.get("stages") if isinstance(self.raw, dict) else None
        if self.config is not None:
            ids = [stage.id for stage in self.config.stages]
        elif isinstance(raw_stages, list):
            ids = [
                stage.get("id")
                for stage in raw_stages
                if isinstance(stage, dict) and stage.get("id") in STAGE_IDS
            ]
        else:
            ids = []
        seen: list[str] = []
        for stage_id in ids:
            if isinstance(stage_id, str) and stage_id in STAGE_IDS and stage_id not in seen:
                seen.append(stage_id)
        return [
            {
                "id": stage_id,
                "label": STAGE_LABELS.get(stage_id, stage_id.title()),
                "kind": stage_id,
                "enabled": True,
                "order": index + 1,
                "optional": stage_id == "synthesize",
            }
            for index, stage_id in enumerate(seen)
        ]

    def stage_ids(self) -> list[str]:
        return [stage["id"] for stage in self.stages()]

    def line_payloads(self) -> list[dict[str, Any]]:
        """Normalised inference lines with defaults filled in."""
        lines: list[dict[str, Any]] = []
        raw_lines: list[dict[str, Any]] = []
        if self.config is not None and self.config.inference.lines:
            for line in self.config.inference.lines:
                raw_lines.append(line.model_dump(mode="json"))
        elif isinstance(self._inference_raw().get("lines"), list):
            raw_lines = [
                line for line in self._inference_raw()["lines"] if isinstance(line, dict)
            ]
        for index, line in enumerate(raw_lines):
            name = line.get("name")
            if not isinstance(name, str) or not name:
                continue
            lines.append(
                {
                    "name": name,
                    "mode": line.get("mode", "mock"),
                    "model_name": line.get("model_name", self.project_name),
                    "is_default": index == 0,
                    "defaults": _line_defaults(line.get("defaults")),
                    "prompt_template": line.get("prompt_template", "{query}"),
                    "gpu": line.get("gpu"),
                    "vllm_port": line.get("vllm_port"),
                    "ckpt_root": line.get("ckpt_root"),
                    "base_url": line.get("base_url"),
                    "api_key_env": line.get("api_key_env"),
                    "model": line.get("model"),
                    "vllm_args": line.get("vllm_args") or {},
                }
            )
        return lines

    def line(self, name: str) -> dict[str, Any] | None:
        for line in self.line_payloads():
            if line["name"] == name:
                return line
        return None

    def gates(self) -> list[dict[str, Any]]:
        raw_gates = self.raw.get("gates") if isinstance(self.raw, dict) else None
        if self.config is not None:
            items = self.config.gates
            return [
                {
                    "id": key,
                    "metric": gate.metric or key,
                    "op": gate.op,
                    "value": gate.value,
                }
                for key, gate in items.items()
            ]
        result: list[dict[str, Any]] = []
        if isinstance(raw_gates, dict):
            for key, gate in raw_gates.items():
                if not isinstance(key, str):
                    continue
                if isinstance(gate, dict):
                    result.append(
                        {
                            "id": key,
                            "metric": gate.get("metric", key),
                            "op": gate.get("op", ">="),
                            "value": gate.get("value"),
                        }
                    )
        return result

    def providers(self) -> list[dict[str, Any]]:
        raw_models = self.raw.get("models") if isinstance(self.raw, dict) else None
        raw_providers = raw_models.get("providers") if isinstance(raw_models, dict) else None
        providers: list[dict[str, Any]] = []
        if isinstance(raw_providers, list):
            for item in raw_providers:
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    providers.append(item)
        return providers

    def synthesize_enabled(self) -> bool:
        if "synthesize" in self.stage_ids():
            return True
        if self.config is not None:
            return bool(self.config.synthesize.enabled)
        value = self.raw.get("synthesize") if isinstance(self.raw, dict) else None
        return bool(isinstance(value, dict) and value.get("enabled"))

    def has_service_config(self) -> bool:
        """Whether the file itself declares the ``inference.lines`` and ``service`` sections."""
        if not isinstance(self.raw, dict):
            return False
        inference = self.raw.get("inference")
        service = self.raw.get("service")
        return (
            isinstance(inference, dict)
            and isinstance(inference.get("lines"), list)
            and bool(inference.get("lines"))
            and isinstance(service, dict)
            and bool(service)
        )

    # -------------------------------------------------------------- internals

    def _service_raw(self) -> dict[str, Any]:
        value = self.raw.get("service") if isinstance(self.raw, dict) else None
        return value if isinstance(value, dict) else {}

    def _inference_raw(self) -> dict[str, Any]:
        value = self.raw.get("inference") if isinstance(self.raw, dict) else None
        return value if isinstance(value, dict) else {}

    def _expand_env(self, value: str) -> str:
        """Expand ``${NAME}`` placeholders that resolve to absolute paths.

        Plain ``${ENV}`` markers are preserved when the variable is unset so the
        display keeps the reference instead of inventing a value.
        """
        marker = value.strip()
        if marker.startswith("${") and marker.endswith("}"):
            name = marker[2:-1]
            return self.environ.get(name, ".")
        return value


def _line_defaults(value: Any) -> dict[str, Any]:
    defaults = {
        "temperature": 0.0,
        "top_p": 1.0,
        "max_tokens": 256,
        "system_prompt": "",
    }
    if isinstance(value, dict):
        for key in defaults:
            if key in value:
                defaults[key] = value[key]
    return defaults


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def find_repo_root(start: Path | None = None) -> Path | None:
    """Locate the repository root (used for templates and presets fallbacks)."""
    override = os.environ.get("DISTILL_STUDIO_REPO_ROOT")
    if override:
        candidate = Path(override).expanduser().resolve()
        if candidate.is_dir():
            return candidate
    starts: list[Path] = []
    if start is not None:
        starts.append(start)
    starts.append(Path(__file__).resolve())
    seen: set[Path] = set()
    for origin in starts:
        for candidate in [origin, *origin.parents]:
            if candidate in seen:
                continue
            seen.add(candidate)
            if (candidate / "presets" / "models.yaml").is_file() and (
                candidate / "packages" / "server"
            ).is_dir():
                return candidate
    return None


def config_dir_posix(path: Path) -> str:
    """Best-effort POSIX rendering used for display-only fields."""
    return posixpath.normpath(str(path))


__all__ = [
    "DEFAULT_GATEWAY_PORT",
    "DEFAULT_SERVICE_PORT",
    "ProjectContext",
    "STAGE_IDS",
    "STAGE_LABELS",
    "config_dir_posix",
    "find_repo_root",
    "parse_json",
]
