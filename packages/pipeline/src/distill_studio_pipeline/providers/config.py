"""Provider resolution for user-owned OpenAI-compatible endpoints.

A provider is described by ``models.providers[]`` or an inline
``models.teacher``. This module turns those declarations into
:class:`ProviderSpec` values, resolves ``${ENV}`` references, and checks that a
provider actually serves the role it is used for. It never reads a key value
unless the caller is about to make a request.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..config.models import Config, Provider, TeacherInline
from ..errors import PipelineError

ENV_REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

VALID_ROLES = ("teacher", "judge", "eval_target")

PROVIDER_CONFIG_EXAMPLE = """\
Add endpoints under models.providers in distill.yaml, for example:
models:
  providers:
    - name: cloud_teacher
      base_url: https://api.example.com/v1
      api_key_env: TEACHER_API_KEY
      model: example-model
      timeout_s: 60
      concurrency: 4
      roles: [teacher]
  teacher: cloud_teacher"""

TEACHER_EXAMPLE = (
    PROVIDER_CONFIG_EXAMPLE
    + "\nsynthesize:\n  enabled: true\n  teacher: cloud_teacher"
)

JUDGE_EXAMPLE = (
    "Configure a judge endpoint, for example:\n"
    "models:\n"
    "  providers:\n"
    "    - name: cloud_judge\n"
    "      base_url: https://api.example.com/v1\n"
    "      api_key_env: JUDGE_API_KEY\n"
    "      model: example-model\n"
    "      roles: [judge]\n"
    "  judge: {kind: llm, provider: cloud_judge, "
    "prompt_template: judges/llm_default.md}"
)

EVAL_TARGET_EXAMPLE = (
    "Configure an eval-target endpoint, for example:\n"
    "models:\n"
    "  providers:\n"
    "    - name: cloud_eval\n"
    "      base_url: https://api.example.com/v1\n"
    "      api_key_env: EVAL_API_KEY\n"
    "      model: example-model\n"
    "      roles: [eval_target]"
)


class ProviderError(PipelineError):
    """A provider is misconfigured or a call failed with a classified kind."""

    def __init__(
        self,
        kind: str,
        message: str,
        *,
        hint: str = "",
        provider: str | None = None,
        status_code: int | None = None,
        attempts: int | None = None,
        exit_code: int = 1,
        data: dict[str, Any] | None = None,
    ) -> None:
        self.kind = kind
        payload = {"kind": kind, "provider": provider}
        if status_code is not None:
            payload["status_code"] = status_code
        if attempts is not None:
            payload["attempts"] = attempts
        payload.update(data or {})
        code = (
            kind
            if kind in {"invalid_value", "invalid_reference", "env_missing"}
            else f"provider_{kind}"
        )
        super().__init__(
            code,
            message,
            hint=hint,
            exit_code=exit_code,
            field_path="models.providers",
            data=payload,
        )


@dataclass
class ProviderSpec:
    """One resolved provider declaration (without its key value)."""

    name: str
    base_url: str
    model: str
    api_key_env: str | None = None
    timeout_s: float = 120.0
    concurrency: int = 4
    roles: tuple[str, ...] = ("teacher",)
    pricing: dict[str, float] | None = None
    inline: bool = False

    @property
    def mock(self) -> bool:
        """True when this provider is the deterministic offline mock."""
        if self.name == "mock":
            return True
        return self.base_url.strip().lower().startswith("mock://")

    @property
    def key_present(self) -> bool:
        """Whether the configured key variable exists and is non-empty."""
        if self.mock:
            return False
        if not self.api_key_env:
            return True
        return bool(os.environ.get(self.api_key_env, "").strip())


def _spec_from_provider(provider: Provider) -> ProviderSpec:
    return ProviderSpec(
        name=provider.name,
        base_url=provider.base_url,
        model=provider.model,
        api_key_env=provider.api_key_env,
        timeout_s=float(provider.timeout_s),
        concurrency=int(provider.concurrency),
        roles=tuple(provider.roles),
        pricing=(
            {
                "prompt_per_1k": float(provider.pricing.prompt_per_1k),
                "completion_per_1k": float(provider.pricing.completion_per_1k),
            }
            if provider.pricing is not None
            else None
        ),
    )


def provider_specs(config: Config) -> list[ProviderSpec]:
    """Return every declared provider, including an inline teacher."""
    specs = [_spec_from_provider(provider) for provider in config.models.providers]
    teacher = config.models.teacher
    if isinstance(teacher, TeacherInline):
        specs.append(
            ProviderSpec(
                name="teacher",
                base_url=teacher.base_url,
                model=teacher.model,
                api_key_env=teacher.api_key_env,
                timeout_s=120.0,
                concurrency=4,
                roles=("teacher",),
                inline=True,
            )
        )
    return specs


def _mock_spec(role: str) -> ProviderSpec:
    return ProviderSpec(
        name="mock",
        base_url="mock://local",
        model="mock",
        api_key_env=None,
        timeout_s=1.0,
        concurrency=1,
        roles=(role,),
    )


def _default_name(config: Config, role: str) -> str | None:
    if role == "teacher":
        candidate = config.synthesize.teacher
        if candidate:
            return candidate
        if isinstance(config.models.teacher, str):
            return config.models.teacher
    elif role == "judge" and config.models.judge.provider:
        return config.models.judge.provider
    # Fall back to the first provider that explicitly serves the role.
    for spec in provider_specs(config):
        if role in spec.roles:
            return spec.name
    return None


def _role_example(role: str) -> str:
    if role == "judge":
        return JUDGE_EXAMPLE
    if role == "eval_target":
        return EVAL_TARGET_EXAMPLE
    return TEACHER_EXAMPLE


def resolve_provider(
    config: Config,
    role: str,
    name: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> ProviderSpec:
    """Resolve the provider used for *role*.

    ``name`` may be a provider name or ``mock``. When omitted, the role-specific
    default is used: ``synthesize.teacher``/``models.teacher`` for teacher,
    ``models.judge.provider`` for judge, and the first provider whose ``roles``
    include ``eval_target``. Multiple eval targets resolve to the first one in
    configuration order; docs/CLOUD.md records that rule.
    """
    if role not in VALID_ROLES:
        raise ProviderError(
            "invalid_value",
            f"Unknown provider role '{role}'.",
            hint="Use one of: " + ", ".join(VALID_ROLES) + ".",
            exit_code=2,
        )

    selected = name if name is not None else _default_name(config, role)
    if selected is None:
        raise ProviderError(
            "invalid_value",
            f"No provider is configured for the '{role}' role.",
            hint=_role_example(role),
            exit_code=2,
        )
    if selected == "mock":
        return _mock_spec(role)

    specs = provider_specs(config)
    for spec in specs:
        if spec.name == selected:
            if role not in spec.roles:
                raise ProviderError(
                    "invalid_reference",
                    (
                        f"Provider '{selected}' does not serve the '{role}' role "
                        f"(roles: {', '.join(spec.roles)})."
                    ),
                    hint=(
                        f"Add '{role}' to models.providers[i].roles for '{selected}', "
                        "or reference a provider that already serves it."
                    ),
                    provider=selected,
                    exit_code=2,
                )
            return spec

    if role == "teacher" and isinstance(config.models.teacher, TeacherInline):
        # An inline teacher has only one implicit name; accept the documented
        # aliases so a stage teacher: teacher reference keeps working.
        if selected in {"teacher", "inline"}:
            inline = next(spec for spec in specs if spec.inline)
            return inline

    available = ", ".join(spec.name for spec in specs) or "none"
    raise ProviderError(
        "invalid_reference",
        f"Unknown provider '{selected}' for the '{role}' role.",
        hint=f"Defined providers: {available}. Use one of them, or 'mock'.",
        provider=selected,
        exit_code=2,
    )


def resolve_env_reference(
    value: str,
    *,
    env: Mapping[str, str] | None = None,
    field: str,
    provider: str,
) -> str:
    """Resolve ``${NAME}`` references in one configuration value.

    Only variables that actually appear in the value are read. A missing
    variable produces a readable error with a copy-paste configuration example
    instead of a crash or an empty URL.
    """
    environ = os.environ if env is None else env
    missing: list[str] = []

    def substitute(match: re.Match[str]) -> str:
        variable = match.group(1)
        found = environ.get(variable)
        if not found:
            missing.append(variable)
            return match.group(0)
        return found

    resolved = ENV_REFERENCE.sub(substitute, value)
    if missing:
        variables = ", ".join(sorted(set(missing)))
        name = missing[0]
        raise ProviderError(
            "env_missing",
            (
                f"Environment variable {variables} referenced by {field} of provider "
                f"'{provider}' is not set."
            ),
            hint=(
                f"Set it before running, for example:\n  export {name}=<value>\n"
                "Keep the reference in distill.yaml (never paste a secret):\n"
                "models:\n"
                "  providers:\n"
                f"    - name: {provider}\n"
                f"      base_url: ${{{name}}}\n"
                "      api_key_env: PROVIDER_API_KEY\n"
                "      model: <model-id>"
            ),
            provider=provider,
            exit_code=2,
        )
    return resolved


def api_key(spec: ProviderSpec, env: Mapping[str, str] | None = None) -> str | None:
    """Return the key value for one request, or None when none is needed.

    The value is never stored on the spec, logged, or placed in an error. A
    configured-but-missing variable is an auth error with a fix hint.
    """
    if spec.mock or not spec.api_key_env:
        return None
    environ = os.environ if env is None else env
    value = environ.get(spec.api_key_env, "")
    if not value.strip():
        raise ProviderError(
            "auth",
            f"No API key in environment variable {spec.api_key_env} for provider '{spec.name}'.",
            hint=(
                f"Set the variable before running, for example:\n"
                f"  export {spec.api_key_env}=<value>\n"
                "Keep only the variable name in distill.yaml (api_key_env); never paste "
                "the key itself."
            ),
            provider=spec.name,
            exit_code=2,
        )
    return value


def list_providers(
    config: Config, *, env: Mapping[str, str] | None = None
) -> list[dict[str, Any]]:
    """Describe configured providers for ``providers list``.

    ``base_url``/``model`` stay in their configured reference form so an
    environment value can never leak; ``key_present`` is a boolean.
    """
    environ = os.environ if env is None else env
    rows: list[dict[str, Any]] = []
    for spec in provider_specs(config):
        if spec.mock:
            key_present = False
        elif spec.api_key_env:
            key_present = bool(environ.get(spec.api_key_env, "").strip())
        else:
            key_present = True
        rows.append(
            {
                "name": spec.name,
                "base_url": spec.base_url,
                "model": spec.model,
                "api_key_env": spec.api_key_env,
                "key_present": key_present,
                "roles": list(spec.roles),
                "timeout_s": spec.timeout_s,
                "concurrency": spec.concurrency,
                "mock": spec.mock,
                "inline": spec.inline,
            }
        )
    return rows


def check_providers(
    config: Config,
    *,
    env: Mapping[str, str] | None = None,
    name: str | None = None,
    timeout: float = 10.0,
    sleep: Any = None,
    max_retries: int = 2,
) -> dict[str, Any]:
    """Send one lightweight request per provider and classify the outcome."""
    from .client import ProviderClient

    environ = os.environ if env is None else env
    specs = provider_specs(config)
    if not specs:
        raise ProviderError(
            "invalid_value",
            "No OpenAI-compatible providers are configured.",
            hint=PROVIDER_CONFIG_EXAMPLE,
            exit_code=2,
        )
    if name is not None:
        specs = [spec for spec in specs if spec.name == name]
        if not specs:
            available = ", ".join(spec.name for spec in provider_specs(config))
            raise ProviderError(
                "invalid_reference",
                f"Unknown provider '{name}'.",
                hint=f"Defined providers: {available}.",
                exit_code=2,
            )

    results: list[dict[str, Any]] = []
    for spec in specs:
        key_present = False if spec.mock else (
            bool(environ.get(spec.api_key_env, "").strip()) if spec.api_key_env else True
        )
        if spec.mock:
            results.append(
                {
                    "name": spec.name,
                    "key_present": False,
                    "reachable": True,
                    "latency_ms": 0.0,
                    "model_echo": spec.model,
                    "mock": True,
                }
            )
            continue
        if not key_present:
            results.append(
                {
                    "name": spec.name,
                    "key_present": False,
                    "reachable": False,
                    "error": {
                        "kind": "auth",
                        "message": (
                            f"No API key in environment variable {spec.api_key_env} "
                            f"for provider '{spec.name}'."
                        ),
                        "hint": (
                            f"Set {spec.api_key_env} in the environment, then re-run "
                            "`distill-studio providers check`."
                        ),
                    },
                }
            )
            continue
        client = ProviderClient(
            spec,
            env=environ,
            timeout_s=timeout,
            sleep=sleep,
            max_retries=max_retries,
        )
        try:
            response = client.chat(
                [{"role": "user", "content": "Reply with the single word: ok"}],
                temperature=0.0,
                max_tokens=1,
            )
        except ProviderError as exc:
            results.append(
                {
                    "name": spec.name,
                    "key_present": True,
                    "reachable": False,
                    "error": {
                        "kind": exc.kind,
                        "message": exc.message,
                        "hint": exc.hint,
                    },
                }
            )
            continue
        results.append(
            {
                "name": spec.name,
                "key_present": True,
                "reachable": True,
                "latency_ms": response["latency_ms"],
                "model_echo": response.get("model"),
                "mock": False,
            }
        )

    unreachable = [row["name"] for row in results if not row["reachable"]]
    return {"results": results, "reachable": not unreachable, "unreachable": unreachable}
