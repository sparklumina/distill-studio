"""Inference adapters: ``mock``, ``openai_proxy`` and ``vllm``.

An adapter turns a validated request into a completion. The gateway app owns
line state (status, pointer, model name); adapters own the wire behaviour.

Plugins can register a factory under the entry-point group
``distill_studio.inference_adapter`` (or call :func:`register_inference_adapter`
before the app is built). A factory receives the line config and returns an
object with ``health()``, ``list_models()``, ``chat(payload)``, ``switch(path)``
plus ``complete(messages, sampling)`` and ``stream(messages, sampling)``.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from importlib import metadata
from typing import Any, Protocol

from . import client, errors
from .config import LineConfig

ENTRY_POINT_GROUP = "distill_studio.inference_adapter"
_WORD_RE = re.compile(r"\S+\s*")


def estimate_tokens(text: str) -> int:
    """Cheap deterministic token estimate: one token per four characters."""
    return max(1, math.ceil(len(text) / 4))


@dataclass(frozen=True)
class Sampling:
    temperature: float
    top_p: float
    max_tokens: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "temperature": self.temperature,
            "top_p": self.top_p,
            "max_tokens": self.max_tokens,
        }


@dataclass
class Completion:
    """A non-streaming completion."""

    content: str
    prompt_tokens: int
    completion_tokens: int
    finish_reason: str = "stop"
    model: str | None = None


@dataclass
class StreamEvent:
    """One streaming delta; the final event carries usage and finish reason."""

    content: str = ""
    finish_reason: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class Adapter(Protocol):
    mode: str

    def health(self) -> dict[str, Any]: ...

    def list_models(self) -> list[dict[str, Any]]: ...

    def chat(self, payload: dict[str, Any]) -> dict[str, Any]: ...

    def switch(self, path: str | None) -> dict[str, Any]: ...

    def complete(self, messages: list[dict[str, str]], sampling: Sampling) -> Completion: ...

    def stream(
        self, messages: list[dict[str, str]], sampling: Sampling
    ) -> Iterator[StreamEvent]: ...


# ------------------------------------------------------------------ registry --


AdapterFactory = Callable[[LineConfig], Adapter]
_REGISTRY: dict[str, AdapterFactory] = {}
_DISCOVERED = False


def register_inference_adapter(name: str, factory: AdapterFactory) -> None:
    """Register an adapter factory under ``name`` (``line.mode`` selects it)."""
    _REGISTRY[name] = factory


def discover_entry_point_adapters() -> None:
    """Load third-party adapters from the documented entry-point group."""
    global _DISCOVERED
    if _DISCOVERED:
        return
    _DISCOVERED = True
    try:
        found = metadata.entry_points()
        if hasattr(found, "select"):
            selected = found.select(group=ENTRY_POINT_GROUP)
        else:  # pragma: no cover - Python 3.9 style mapping
            selected = found.get(ENTRY_POINT_GROUP, [])  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover - metadata failures must not break startup
        return
    for entry in selected:
        try:
            factory = entry.load()
        except Exception:  # pragma: no cover - a broken plugin is skipped
            continue
        if callable(factory):
            _REGISTRY.setdefault(entry.name, factory)


def create_adapter(line: LineConfig) -> Adapter:
    """Build the adapter for ``line.mode`` (plugins included)."""
    discover_entry_point_adapters()
    factory = _REGISTRY.get(line.mode)
    if factory is None:
        raise errors.GatewayError(
            "line_unavailable",
            f"no inference adapter registered for mode '{line.mode}'",
            hint=f"available modes: {', '.join(sorted(_REGISTRY))}",
        )
    return factory(line)


def render_prompt(template: str, query: str) -> str:
    """Render ``prompt_template`` with a literal replace (never ``str.format``)."""
    return template.replace("{query}", query)


def with_system(system_prompt: str, prompt: str) -> str:
    if system_prompt:
        return f"{system_prompt}\n\n{prompt}"
    return prompt


def messages_from_prompt(system_prompt: str, prompt: str) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    return messages


def messages_text(messages: list[dict[str, str]]) -> str:
    return "\n".join(message.get("content", "") for message in messages)


# ---------------------------------------------------------------------- mock --


class MockAdapter:
    """Deterministic, network-free adapter.

    ``/v1/infer`` returns ``{"echo": <input>, "line": <name>, "model": <model>}``
    and reports ``prompt_tokens = ceil(len(prompt_with_system)/4)`` and
    ``completion_tokens = ceil(len(json.dumps(output))/4)``.

    ``/v1/chat/completions`` returns
    ``"mock response from <model> (line <name>): <last user content[:120]>"``.
    """

    mode = "mock"

    def __init__(self, line: LineConfig, *, model_name: str | None = None) -> None:
        self.line = line
        self.model_name = model_name or line.model_name

    # Contract methods -------------------------------------------------------
    def health(self) -> dict[str, Any]:
        return {
            "name": self.line.name,
            "mode": self.mode,
            "status": "online",
            "model": self.model_name,
            "model_name": self.model_name,
            "sha": "mock",
            "ckpt_path": "mock",
            "pointer_source": "initial",
            "detail": None,
            "last_error": None,
            "candidates_count": 0,
        }

    def list_models(self) -> list[dict[str, Any]]:
        return [{"id": self.model_name}]

    def chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        completion = self.complete(payload.get("messages", []), _sampling_of(payload))
        return {"content": completion.content, "finish_reason": completion.finish_reason}

    def switch(self, path: str | None) -> dict[str, Any]:
        if not path:
            raise errors.GatewayError(
                "invalid_value", "a candidate or path is required", field_path="candidate"
            )
        self.model_name = path
        return {"model": self.model_name}

    # Generation -------------------------------------------------------------
    def complete(self, messages: list[dict[str, str]], sampling: Sampling) -> Completion:
        text = self._chat_text(messages)
        prompt_text = messages_text(messages)
        return Completion(
            content=text,
            prompt_tokens=estimate_tokens(prompt_text),
            completion_tokens=estimate_tokens(text),
        )

    def stream(
        self, messages: list[dict[str, str]], sampling: Sampling
    ) -> Iterator[StreamEvent]:
        text = self._chat_text(messages)
        for piece in _WORD_RE.findall(text):
            yield StreamEvent(content=piece)
        yield StreamEvent(
            finish_reason="stop",
            prompt_tokens=estimate_tokens(messages_text(messages)),
            completion_tokens=estimate_tokens(text),
        )

    def infer(self, query: str, sampling: Sampling, system_prompt: str) -> tuple[Any, Completion]:
        """Return the JSON output object and its usage for ``/v1/infer``."""
        rendered = render_prompt(self.line.prompt_template, query)
        prompt = with_system(system_prompt, rendered)
        output = {"echo": query, "line": self.line.name, "model": self.model_name}
        serialized = json.dumps(output)
        completion = Completion(
            content=serialized,
            prompt_tokens=max(1, math.ceil(len(prompt) / 4)),
            completion_tokens=max(1, math.ceil(len(serialized) / 4)),
        )
        return output, completion

    def _chat_text(self, messages: list[dict[str, str]]) -> str:
        last_user = ""
        for message in reversed(messages):
            if message.get("role") == "user":
                last_user = message.get("content", "")
                break
        return (
            f"mock response from {self.model_name} (line {self.line.name}): "
            f"{last_user[:120]}"
        )


# --------------------------------------------------------- OpenAI-compatible --


class _OpenAICompatibleAdapter:
    """Shared forwarding logic for ``openai_proxy`` and ``vllm``."""

    mode = "openai_proxy"

    def __init__(self, line: LineConfig) -> None:
        self.line = line

    def _base_url(self) -> str:
        raise NotImplementedError

    def _upstream_model(self) -> str:
        raise NotImplementedError

    def _headers(self) -> dict[str, str]:
        return client.headers_for(self.line)

    # Contract methods -------------------------------------------------------
    def health(self) -> dict[str, Any]:
        return {
            "name": self.line.name,
            "mode": self.mode,
            "model_name": self.line.model_name,
            "base_url": client.sanitize_base_url(self._base_url()),
        }

    def list_models(self) -> list[dict[str, Any]]:
        return [{"id": self.line.model_name, "upstream_model": self._upstream_model()}]

    def chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        completion = self.complete(payload["messages"], _sampling_of(payload))
        return {"content": completion.content, "finish_reason": completion.finish_reason}

    def switch(self, path: str | None) -> dict[str, Any]:
        raise errors.GatewayError(
            "invalid_value",
            f"{self.mode} lines do not support candidate switching",
            field_path="line",
        )

    # Generation -------------------------------------------------------------
    def complete(self, messages: list[dict[str, str]], sampling: Sampling) -> Completion:
        payload = {
            "model": self._upstream_model(),
            "messages": messages,
            "temperature": sampling.temperature,
            "top_p": sampling.top_p,
            "max_tokens": sampling.max_tokens,
            "stream": False,
        }
        data = client.post_json(
            client.chat_completions_url(self._base_url()),
            payload,
            headers=self._headers(),
            timeout=client.resolve_timeout(self.line),
            line=self.line,
        )
        return completion_from_upstream(data, messages, self._fallback_model())

    def stream(
        self, messages: list[dict[str, str]], sampling: Sampling
    ) -> Iterator[StreamEvent]:
        payload = {
            "model": self._upstream_model(),
            "messages": messages,
            "temperature": sampling.temperature,
            "top_p": sampling.top_p,
            "max_tokens": sampling.max_tokens,
            "stream": True,
        }
        usage = _usage_from_upstream(None)
        pieces: list[str] = []
        for frame in client.stream_chat(
            client.chat_completions_url(self._base_url()),
            payload,
            headers=self._headers(),
            timeout=client.resolve_timeout(self.line),
            line=self.line,
        ):
            frame_usage = frame.get("usage")
            if isinstance(frame_usage, dict):
                usage = _usage_from_upstream(frame_usage)
            for choice in frame.get("choices") or []:
                delta = choice.get("delta") or {}
                piece = delta.get("content")
                if isinstance(piece, str) and piece:
                    pieces.append(piece)
                    yield StreamEvent(content=piece)
        prompt_tokens, completion_tokens = usage
        if prompt_tokens is None:
            prompt_tokens = estimate_tokens(messages_text(messages))
        if completion_tokens is None:
            completion_tokens = estimate_tokens("".join(pieces))
        yield StreamEvent(
            finish_reason="stop",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )

    def _fallback_model(self) -> str:
        return self.line.model_name


def _usage_from_upstream(usage: dict[str, Any] | None) -> tuple[int | None, int | None]:
    if not isinstance(usage, dict):
        return None, None
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    return (
        prompt if isinstance(prompt, int) and not isinstance(prompt, bool) else None,
        completion if isinstance(completion, int) and not isinstance(completion, bool) else None,
    )


def completion_from_upstream(
    data: dict[str, Any],
    messages: list[dict[str, str]],
    fallback_model: str,
) -> Completion:
    """Map an OpenAI-compatible completion body onto :class:`Completion`."""
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise errors.GatewayError(
            "engine_failed", "upstream endpoint returned no completion choices"
        )
    message = choices[0].get("message") or {}
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str):
        content = ""
    finish_reason = choices[0].get("finish_reason")
    prompt_tokens, completion_tokens = _usage_from_upstream(data.get("usage"))
    if prompt_tokens is None:
        prompt_tokens = estimate_tokens(messages_text(messages))
    if completion_tokens is None:
        completion_tokens = estimate_tokens(content)
    model = data.get("model")
    return Completion(
        content=content,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        finish_reason=str(finish_reason or "stop"),
        model=model if isinstance(model, str) and model else fallback_model,
    )


class OpenAIProxyAdapter(_OpenAICompatibleAdapter):
    mode = "openai_proxy"

    def _base_url(self) -> str:
        if not self.line.base_url:
            raise errors.GatewayError(
                "line_unavailable",
                "openai_proxy line has no base_url configured",
                hint=f"set inference.lines.{self.line.name}.base_url",
            )
        return self.line.base_url

    def _upstream_model(self) -> str:
        if not self.line.model:
            raise errors.GatewayError(
                "line_unavailable",
                "openai_proxy line has no model configured",
                hint=f"set inference.lines.{self.line.name}.model",
            )
        return self.line.model

    def configured(self) -> bool:
        return bool(self.line.base_url and self.line.model)


class VllmAdapter(_OpenAICompatibleAdapter):
    """Forwards to the locally supervised vLLM engine."""

    mode = "vllm"

    def _base_url(self) -> str:
        if self.line.vllm_port is None:
            raise errors.GatewayError(
                "line_unavailable",
                "vllm line has no vllm_port configured",
                hint=f"set inference.lines.{self.line.name}.vllm_port",
            )
        return f"http://127.0.0.1:{self.line.vllm_port}"

    def _upstream_model(self) -> str:
        return self.line.model_name

    def _headers(self) -> dict[str, str]:
        return {"Content-Type": "application/json"}


def _sampling_of(payload: dict[str, Any]) -> Sampling:
    defaults = payload.get("_sampling")
    if isinstance(defaults, Sampling):
        return defaults
    return Sampling(
        temperature=float(payload.get("temperature", 0.0)),
        top_p=float(payload.get("top_p", 1.0)),
        max_tokens=int(payload.get("max_tokens", 256)),
    )


def _health_of(adapter: Adapter) -> dict[str, Any]:
    return adapter.health()


register_inference_adapter("mock", MockAdapter)
register_inference_adapter("openai_proxy", OpenAIProxyAdapter)
register_inference_adapter("vllm", VllmAdapter)
