"""Pydantic v2 models for the ``distill.yaml`` v1 contract.

This module is the single source of truth for the configuration shape. Every
model forbids unknown keys; the JSON Schema exported from these classes is what
editors and agents consume. Field descriptions are part of that public schema,
so keep them accurate.
"""

from __future__ import annotations

import posixpath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

STAGE_IDS: tuple[str, ...] = (
    "ingest",
    "synthesize",
    "render",
    "mix",
    "train",
    "eval",
    "gate",
    "report",
)

PRESET_IDS: tuple[str, ...] = (
    "qwen3.5-0.8b",
    "qwen3-0.6b",
    "qwen3-1.7b",
    "qwen3.5-2b",
    "qwen3.5-4b",
    "minicpm5-1b",
    "lfm2.5-1.2b-instruct",
    "lfm2-700m",
)

StageId = Literal[
    "ingest",
    "synthesize",
    "render",
    "mix",
    "train",
    "eval",
    "gate",
    "report",
]
ProviderRole = Literal["teacher", "judge", "eval_target"]
TrainingAdapter = Literal["mock", "sft", "command"]
LineMode = Literal["mock", "vllm", "openai_proxy"]
EvalTarget = Literal["mock", "local", "openai_proxy", "line"]
JudgeKind = Literal["rule", "llm"]
SynthesizeMode = Literal["variant", "generate", "label"]
VALIDATOR_NAMES: tuple[str, ...] = ("schema", "dedupe", "leak_check", "no_new_facts")
GateOp = Literal[">=", "<=", ">", "<", "==", "!="]


class _Strict(BaseModel):
    """Base model: reject unknown keys everywhere and refuse lax scalar coercion.

    ``strict=True`` keeps the contract honest: ``service.port: "8427"`` and
    ``value: true`` are type errors (``invalid_value``), not silently coerced
    numbers. YAML ints are still valid floats, so ``timeout_s: 120`` works.
    """

    model_config = ConfigDict(extra="forbid", strict=True)


class Paths(_Strict):
    """Filesystem locations used by the project."""

    work_root: str = Field(
        description=(
            "Project work directory (relative paths resolve against the directory "
            "containing distill.yaml; absolute paths are allowed)."
        )
    )
    domain_pack: str = Field(
        default="./domain",
        description="Directory holding the domain pack (tasks, prompts, judge rules).",
    )
    models_dir: str | None = Field(
        default=None,
        description=(
            "Directory holding model weights. Defaults to <work_root>/models when omitted."
        ),
    )

    @model_validator(mode="after")
    def _fill_models_dir(self) -> Paths:
        if self.models_dir is None:
            self.models_dir = posixpath.join(self.work_root, "models")
        return self


class Pricing(_Strict):
    """Optional per-1k-token prices used to estimate provider cost."""

    prompt_per_1k: float = Field(default=0.0, ge=0, description="Price per 1k prompt tokens.")
    completion_per_1k: float = Field(
        default=0.0, ge=0, description="Price per 1k completion tokens."
    )


class Provider(_Strict):
    """A user-owned OpenAI-compatible endpoint used as teacher, judge or eval target."""

    name: str = Field(min_length=1, description="Unique provider name referenced elsewhere.")
    base_url: str = Field(
        min_length=1,
        description="OpenAI-compatible base URL. Use ${ENV} placeholders, never literal secrets.",
    )
    api_key_env: str | None = Field(
        default=None,
        description="Name of the environment variable holding the API key (never the key itself).",
    )
    model: str = Field(min_length=1, description="Model identifier sent to the endpoint.")
    timeout_s: float = Field(default=120.0, gt=0, description="Per-request timeout in seconds.")
    concurrency: int = Field(default=4, ge=1, description="Maximum concurrent requests.")
    roles: list[ProviderRole] = Field(
        min_length=1,
        description="Roles this provider may serve: teacher, judge or eval_target (at least one).",
    )
    pricing: Pricing | None = Field(
        default=None,
        description="Optional token prices; when omitted cost_estimate is null.",
    )


class TeacherInline(_Strict):
    """Inline teacher endpoint definition used when no named provider is shared."""

    base_url: str = Field(min_length=1, description="OpenAI-compatible base URL.")
    api_key_env: str | None = Field(
        default=None, description="Environment variable name holding the API key."
    )
    model: str = Field(min_length=1, description="Model identifier sent to the endpoint.")


class Judge(_Strict):
    """Judge configuration for evaluation and gating."""

    provider: str | None = Field(
        default=None, description="Provider name (or 'mock') used when kind is llm."
    )
    kind: JudgeKind = Field(
        default="rule", description="Judge implementation: rule-based or an LLM judge."
    )
    prompt_template: str | None = Field(
        default=None,
        description="Path to the LLM judge prompt template; required when kind is llm.",
    )
    temperature: float = Field(default=0.0, ge=0, le=2, description="Sampling temperature.")
    max_tokens: int = Field(
        default=256,
        ge=1,
        description="Maximum tokens the LLM judge may generate per call.",
    )


class Models(_Strict):
    """Cloud provider list plus teacher and judge selection."""

    providers: list[Provider] = Field(
        default_factory=list, description="Named OpenAI-compatible endpoints."
    )
    teacher: str | TeacherInline | None = Field(
        default=None,
        description="Named provider, inline endpoint, or 'mock' used for teacher calls.",
    )
    judge: Judge = Field(default_factory=Judge, description="Judge configuration.")


class Stage(_Strict):
    """One ordered pipeline stage."""

    id: StageId = Field(description="Stage identifier; stages must follow the canonical order.")
    kind: Literal["builtin", "adapter"] = Field(
        default="builtin", description="Whether the stage is built in or supplied by an adapter."
    )
    adapter: TrainingAdapter | None = Field(
        default=None, description="Adapter name; required for an adapter train stage."
    )
    teacher: str | None = Field(
        default=None, description="Provider name (or 'mock') used by this stage."
    )
    profile: str | None = Field(default=None, description="Named profile for this stage.")
    judge: str | None = Field(default=None, description="Judge selector for this stage.")
    gates: list[str] = Field(
        default_factory=list, description="Gate names evaluated by this stage."
    )
    params: dict[str, Any] = Field(
        default_factory=dict, description="Stage-specific parameters passed to the stage."
    )


class Gate(_Strict):
    """A numeric gate applied to a metric."""

    metric: str | None = Field(default=None, description="Metric name; defaults to the gate key.")
    op: GateOp = Field(description="Comparison operator.")
    value: float = Field(description="Numeric threshold the metric is compared with.")


class Data(_Strict):
    """Dataset defaults."""

    format: str = Field(default="jsonl", description="Dataset serialization format.")
    weight_profile: str = Field(
        default="default", description="Mixing weight profile used by the mix stage."
    )


class SynthesizeBudget(_Strict):
    """Hard budget guard for teacher-driven synthesis."""

    max_calls: int = Field(default=200, ge=1, description="Maximum teacher calls per run.")
    max_tokens: int = Field(default=500000, ge=1, description="Maximum generated tokens per run.")
    concurrency: int = Field(default=4, ge=1, description="Maximum concurrent teacher calls.")


class Synthesize(_Strict):
    """Teacher-driven data augmentation settings."""

    enabled: bool = Field(default=False, description="Turn synthesize on for runs.")
    tasks_source: str = Field(default="domain", description="Where the task table comes from.")
    modes: list[SynthesizeMode] = Field(
        default_factory=lambda: ["variant"],
        description="Synthesis modes: variant, generate or label.",
    )
    rounds: int = Field(default=1, ge=1, description="Number of synthesis rounds.")
    per_task: int = Field(default=2, ge=1, description="Candidates generated per task.")
    sample: int | None = Field(
        default=None, ge=1, description="Only use the first N tasks; null means all tasks."
    )
    budget: SynthesizeBudget = Field(
        default_factory=SynthesizeBudget, description="Budget guard for teacher calls."
    )
    validators: list[str] = Field(
        default_factory=lambda: list(VALIDATOR_NAMES),
        description=(
            "Validators applied to candidate samples, in order. Built-in names are "
            "schema, dedupe, leak_check and no_new_facts; a plugin name resolves to "
            "validators/<name>.py in the domain pack or the distill_studio.validator "
            "entry point."
        ),
    )
    teacher: str | None = Field(
        default=None, description="Provider name (or 'mock') used for synthesis."
    )
    out_mode: Literal["candidates"] = Field(
        default="candidates", description="Output mode; candidates are validated downstream."
    )


class TrainingParams(_Strict):
    """Training recipe overrides; unset values fall back to the preset recipe."""

    epochs: int | None = Field(default=None, ge=1, description="Number of epochs.")
    lr: float | None = Field(default=None, gt=0, description="Peak learning rate.")
    min_lr: float | None = Field(default=None, ge=0, description="Minimum learning rate.")
    warmup_steps: int | None = Field(default=None, ge=0, description="Warmup steps.")
    global_batch: int | None = Field(default=None, ge=1, description="Global batch size.")
    micro_batch: int | None = Field(default=None, ge=1, description="Per-device micro batch size.")
    max_len: int | None = Field(default=None, ge=1, description="Maximum sequence length.")
    seed: int | None = Field(default=None, description="Random seed.")
    full_length_mode: bool | None = Field(
        default=None, description="Train on full-length packed sequences."
    )


class Training(_Strict):
    """Training adapter selection and recipe overrides."""

    adapter: TrainingAdapter = Field(
        description="Training adapter: mock, supervised fine-tuning or a custom command."
    )
    preset: str | None = Field(
        default=None, description="Model preset id whose default recipe is used."
    )
    base_model: str | None = Field(
        default=None, description="Base model path or id; defaults to models_dir/<preset>."
    )
    command: list[str] = Field(
        default_factory=list, description="Command argv; required when adapter is command."
    )
    params: TrainingParams | None = Field(
        default=None, description="Recipe overrides applied on top of the preset."
    )
    env: dict[str, str] = Field(
        default_factory=dict, description="Extra environment variables passed to the adapter."
    )


class EvalParams(_Strict):
    """Generation parameters used during evaluation."""

    temperature: float = Field(default=0.0, ge=0, le=2, description="Sampling temperature.")
    max_tokens: int = Field(default=256, ge=1, description="Maximum generated tokens.")


class Eval(_Strict):
    """Offline evaluation settings."""

    target: EvalTarget = Field(
        default="mock", description="Evaluation target: mock, local, openai_proxy or line."
    )
    prompt_template_from: str = Field(
        default="domain", description="Where the evaluation prompt template comes from."
    )
    params: EvalParams = Field(
        default_factory=EvalParams, description="Generation parameters for evaluation."
    )
    max_consecutive_errors: int = Field(
        default=5,
        ge=1,
        description=(
            "Stop a cloud evaluation after this many consecutive provider errors; "
            "predictions collected so far are kept."
        ),
    )


class LineDefaults(_Strict):
    """Default generation parameters for an inference line."""

    temperature: float = Field(default=0.0, ge=0, le=2, description="Sampling temperature.")
    top_p: float = Field(default=1.0, ge=0, le=1, description="Nucleus sampling probability.")
    max_tokens: int = Field(default=256, ge=1, description="Maximum generated tokens.")
    system_prompt: str = Field(default="", description="System prompt prepended to requests.")


class Line(_Strict):
    """One inference model line exposed by the gateway."""

    name: str = Field(
        min_length=1, description="Unique line name clients use to select the model."
    )
    mode: LineMode = Field(description="Serving mode: mock, vllm or openai_proxy.")
    model_name: str = Field(min_length=1, description="Model name exposed to clients.")
    prompt_template: str = Field(
        default="{query}", description="Prompt template applied to incoming queries."
    )
    defaults: LineDefaults = Field(
        default_factory=LineDefaults, description="Default generation parameters."
    )
    gpu: int | None = Field(default=None, ge=0, description="GPU index used by vLLM.")
    vllm_port: int | None = Field(
        default=None, ge=1, le=65535, description="Port the vLLM worker listens on."
    )
    ckpt_root: str | None = Field(
        default=None, description="Checkpoint root; required for vllm lines."
    )
    vllm_args: dict[str, Any] = Field(
        default_factory=dict, description="Additional vLLM engine arguments."
    )
    base_url: str | None = Field(
        default=None, description="Upstream base URL; required for openai_proxy lines."
    )
    api_key_env: str | None = Field(
        default=None, description="Environment variable name holding the upstream API key."
    )
    model: str | None = Field(
        default=None, description="Upstream model id; required for openai_proxy lines."
    )
    timeout_s: float | None = Field(
        default=None,
        gt=0,
        description=(
            "Per-line upstream timeout in seconds (openai_proxy/vllm forwarding); "
            "overrides the gateway default."
        ),
    )


class Inference(_Strict):
    """Inference gateway settings and model lines."""

    port: int = Field(default=8440, ge=1, le=65535, description="Gateway listen port.")
    control_port: int = Field(
        default=8443, ge=1, le=65535, description="Supervisor control port."
    )
    keys_path: str = Field(
        default="./config/keys.json", description="Path to the inference API keys file."
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:8427", "http://localhost:8427"],
        description="Allowed CORS origins for the gateway.",
    )
    lines: list[Line] | None = Field(
        default=None, description="Inference lines; defaults to one mock line for the project."
    )


class Service(_Strict):
    """Studio server settings."""

    host: str = Field(default="127.0.0.1", description="Studio bind host.")
    port: int = Field(default=8427, ge=1, le=65535, description="Studio listen port.")
    static_dir: str = Field(default="web/dist", description="Directory holding the built web app.")


class Config(_Strict):
    """Root of ``distill.yaml`` version 1."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        title="Distill Studio distill.yaml v1",
        json_schema_extra={
            "$comment": "Generated from packages/pipeline pydantic models; do not edit by hand."
        },
    )

    project: str = Field(description="Project name; used for run metadata and default model name.")
    version: Literal[1] = Field(description="Configuration schema version; must be 1.")
    paths: Paths = Field(description="Filesystem locations used by the project.")
    models: Models = Field(
        default_factory=Models, description="Cloud providers, teacher and judge settings."
    )
    stages: list[Stage] = Field(
        min_length=1, description="Ordered pipeline stages; a subsequence of the canonical order."
    )
    gates: dict[str, Gate] = Field(
        default_factory=dict, description="Named numeric gates referenced by the gate stage."
    )
    data: Data = Field(default_factory=Data, description="Dataset defaults.")
    synthesize: Synthesize = Field(
        default_factory=Synthesize, description="Teacher-driven data augmentation settings."
    )
    training: Training = Field(description="Training adapter selection and recipe overrides.")
    eval: Eval = Field(default_factory=Eval, description="Offline evaluation settings.")
    inference: Inference = Field(
        default_factory=Inference, description="Inference gateway settings and model lines."
    )
    service: Service = Field(default_factory=Service, description="Studio server settings.")

    @field_validator("project")
    @classmethod
    def _project_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("project must be a non-empty string")
        return value

    @model_validator(mode="after")
    def _fill_default_inference_line(self) -> Config:
        if not self.inference.lines:
            self.inference.lines = [
                Line(name="default", mode="mock", model_name=self.project)
            ]
        return self
