"""OpenAI-compatible cloud providers: resolution, client and checks.

A provider is declared in ``distill.yaml`` under ``models.providers[]`` and the
key is read at call time from the environment variable named by
``api_key_env``. Nothing in this package writes a key value anywhere.
"""

from __future__ import annotations

from .client import ProviderClient, chat_completions_url
from .config import (
    EVAL_TARGET_EXAMPLE,
    JUDGE_EXAMPLE,
    TEACHER_EXAMPLE,
    VALID_ROLES,
    ProviderError,
    ProviderSpec,
    api_key,
    check_providers,
    list_providers,
    provider_specs,
    resolve_env_reference,
    resolve_provider,
)

__all__ = [
    "EVAL_TARGET_EXAMPLE",
    "JUDGE_EXAMPLE",
    "TEACHER_EXAMPLE",
    "VALID_ROLES",
    "ProviderClient",
    "ProviderError",
    "ProviderSpec",
    "api_key",
    "chat_completions_url",
    "check_providers",
    "list_providers",
    "provider_specs",
    "resolve_env_reference",
    "resolve_provider",
]
