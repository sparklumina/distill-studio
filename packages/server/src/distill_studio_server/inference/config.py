"""Parse and validate the ``inference`` section of ``distill.yaml``.

The gateway must be installable without the pipeline package, so this module
re-implements just the ``inference`` contract with pydantic (same field names,
defaults and ranges as the pipeline's config models). It is deliberately
tolerant of the other top-level sections: it reads ``project``, ``paths`` and
``inference`` and ignores the rest, while rejecting unknown keys inside
``inference`` and its lines.

Relative paths (``keys_path``, ``ckpt_root``, ``paths.work_root``) resolve
against the directory containing ``distill.yaml``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

LineMode = Literal["mock", "vllm", "openai_proxy"]


class ConfigError(Exception):
    """A configuration problem worth exiting with status 2."""

    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        field_path: str | None = None,
    ) -> None:
        self.message = message
        self.hint = hint
        self.field_path = field_path
        super().__init__(message)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class LineDefaultsConfig(_Strict):
    """Default sampling parameters for one line."""

    temperature: float = Field(default=0.0, ge=0, le=2)
    top_p: float = Field(default=1.0, ge=0, le=1)
    max_tokens: int = Field(default=256, ge=1)
    system_prompt: str = Field(default="")


class LineConfig(_Strict):
    """One inference line."""

    name: str = Field(min_length=1)
    mode: LineMode
    model_name: str = Field(min_length=1)
    prompt_template: str = Field(default="{query}")
    defaults: LineDefaultsConfig = Field(default_factory=LineDefaultsConfig)
    gpu: int | None = Field(default=None, ge=0)
    vllm_port: int | None = Field(default=None, ge=1, le=65535)
    ckpt_root: str | None = Field(default=None)
    vllm_args: dict[str, Any] = Field(default_factory=dict)
    base_url: str | None = Field(default=None)
    api_key_env: str | None = Field(default=None)
    model: str | None = Field(default=None)
    timeout_s: float | None = Field(default=None, gt=0)


class InferenceConfig(_Strict):
    """The ``inference:`` mapping."""

    port: int = Field(default=8440, ge=1, le=65535)
    control_port: int = Field(default=8443, ge=1, le=65535)
    keys_path: str = Field(default="./config/keys.json")
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:8427", "http://localhost:8427"]
    )
    lines: list[LineConfig] | None = Field(default=None)


class LoadedConfig:
    """Parsed config plus the paths it resolves to."""

    def __init__(
        self,
        *,
        path: Path,
        project: str,
        inference: InferenceConfig,
        work_root: Path,
    ) -> None:
        self.path = path
        self.config_dir = path.parent
        self.project = project
        self.inference = inference
        self.work_root = work_root
        self.lines: list[LineConfig] = list(inference.lines or [])

    def line(self, name: str) -> LineConfig:
        for line in self.lines:
            if line.name == name:
                return line
        raise ConfigError(f"unknown line '{name}'", field_path="line")

    def line_names(self) -> list[str]:
        return [line.name for line in self.lines]

    @property
    def keys_path(self) -> Path:
        return _resolve(self.config_dir, self.inference.keys_path)

    def ckpt_root_for(self, line: LineConfig) -> Path | None:
        if line.ckpt_root is None:
            return None
        return _resolve(self.config_dir, line.ckpt_root)

    def with_inference(self, inference: InferenceConfig) -> LoadedConfig:
        return LoadedConfig(
            path=self.path,
            project=self.project,
            inference=inference,
            work_root=self.work_root,
        )


def _resolve(base: Path, value: str) -> Path:
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate
    return Path(candidate).resolve()


class _UniqueKeyLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys (last-wins hides mistakes)."""

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _value_node in getattr(node, "value", []):
            key = self.construct_object(key_node, deep=deep)
            try:
                duplicate = key in seen
            except TypeError:  # unhashable keys are rejected by the base loader
                duplicate = False
            if duplicate:
                line = key_node.start_mark.line + 1
                raise ConfigError(f"duplicate key '{key}' at line {line}")
            try:
                seen.add(key)
            except TypeError:
                pass
        return super().construct_mapping(node, deep=deep)


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise ConfigError(
            f"config file not found: {path}",
            hint="pass -c/--config pointing at a distill.yaml file",
        ) from exc
    except OSError as exc:
        raise ConfigError(f"cannot read config file {path}: {exc.strerror}") from exc
    try:
        data = yaml.load(text, Loader=_UniqueKeyLoader)  # noqa: S506 - safe loader subclass
    except ConfigError:
        raise
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a YAML mapping at the top level")
    return data


def parse_config(path: Path, data: dict[str, Any]) -> LoadedConfig:
    """Validate an already-parsed mapping and resolve its paths."""
    raw_inference = data.get("inference")
    if raw_inference is None:
        raise ConfigError(
            "config has no 'inference' section",
            hint="add an 'inference:' mapping with at least one line",
            field_path="inference",
        )
    if not isinstance(raw_inference, dict):
        raise ConfigError("'inference' must be a mapping", field_path="inference")
    try:
        inference = InferenceConfig.model_validate(raw_inference)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first["loc"])
        raise ConfigError(
            f"invalid inference config at 'inference.{location}': {first['msg']}",
            field_path=f"inference.{location}",
        ) from exc

    project = data.get("project")
    if not isinstance(project, str) or not project.strip():
        raise ConfigError("config has no non-empty 'project' string", field_path="project")

    paths = data.get("paths")
    if not isinstance(paths, dict) or not isinstance(paths.get("work_root"), str):
        raise ConfigError(
            "config has no 'paths.work_root' string",
            hint="add paths: {work_root: ./work}",
            field_path="paths.work_root",
        )
    work_root = _resolve(path.parent, paths["work_root"])

    if not inference.lines:
        inference = inference.model_copy(
            update={
                "lines": [
                    LineConfig(name="default", mode="mock", model_name=project.strip())
                ]
            }
        )
    else:
        names = [line.name for line in inference.lines]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ConfigError(
                f"duplicate line name(s): {', '.join(duplicates)}",
                field_path="inference.lines",
            )
        for line in inference.lines:
            if line.mode == "vllm":
                if line.vllm_port is None:
                    raise ConfigError(
                        f"vllm line '{line.name}' has no vllm_port",
                        hint="set inference.lines[].vllm_port for every vllm line",
                        field_path=f"inference.lines.{line.name}.vllm_port",
                    )
                if line.ckpt_root is None:
                    raise ConfigError(
                        f"vllm line '{line.name}' has no ckpt_root",
                        hint="set inference.lines[].ckpt_root to the checkpoint directory",
                        field_path=f"inference.lines.{line.name}.ckpt_root",
                    )
    return LoadedConfig(
        path=path, project=project.strip(), inference=inference, work_root=work_root
    )


def load_config(path: str | Path) -> LoadedConfig:
    """Load ``distill.yaml`` from ``path`` and validate the inference section."""
    resolved = Path(path).expanduser()
    if not resolved.is_absolute():
        resolved = Path.cwd() / resolved
    resolved = resolved.resolve()
    return parse_config(resolved, _read_yaml(resolved))


def cors_settings(inference: InferenceConfig) -> dict[str, Any]:
    """Return ``CORSMiddleware`` kwargs; credentials are never enabled."""
    return {
        "allow_origins": list(inference.cors_origins),
        "allow_credentials": False,
        "allow_methods": ["GET", "POST", "OPTIONS"],
        "allow_headers": [
            "Authorization",
            "X-API-Key",
            "Content-Type",
            "X-Request-Id",
        ],
        "expose_headers": ["X-Request-Id"],
    }
