"""The OpenAI-compatible provider client (stdlib only).

Requests are sent with :mod:`urllib`; there is no import-time network access.
The key is read from the configured environment variable at call time and is
only placed in the ``Authorization`` header. Error messages, hints and data are
redacted before they reach a caller, so a key value can never appear in a log,
artifact, report or traceback produced by this module.

Retry policy: at most two retries, only for network errors, timeouts and 429
responses, with exponential backoff and a capped ``Retry-After``. 401/403/400
and any other protocol error are reported immediately.
"""

from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Any

from ..util import redact_secrets
from .config import ProviderError, ProviderSpec, api_key, resolve_env_reference

RETRYABLE = {"network", "timeout", "rate_limit"}
DEFAULT_MAX_RETRY_AFTER = 30.0
USER_AGENT = "distill-studio-pipeline/0.0.1"


def chat_completions_url(base_url: str) -> str:
    """Join a configured base URL with the chat-completions path.

    - a base that already ends with ``/v1`` gets ``/chat/completions``;
    - a base with any other path (for example ``/openai``) is treated as the
      OpenAI-compatible prefix and gets ``/chat/completions``;
    - a bare host gets the conventional ``/v1/chat/completions``.
    """
    base = base_url.strip().rstrip("/")
    path = urllib.parse.urlparse(base).path
    if base.lower().endswith("/v1"):
        return base + "/chat/completions"
    if path and path != "/":
        return base + "/chat/completions"
    return base + "/v1/chat/completions"


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _mock_completion(messages: Sequence[dict[str, str]]) -> dict[str, Any]:
    """Deterministic offline teacher response used by CI and dry runs."""
    prompt = "\n".join(str(message.get("content", "")) for message in messages)
    text = "mock response"
    if "MOCK_TASK_JSON:" in prompt:
        raw = prompt.split("MOCK_TASK_JSON:", 1)[1].splitlines()[0].strip()
        try:
            task = json.loads(raw)
        except ValueError:
            task = {}
        if isinstance(task, dict):
            text = _mock_teacher_text(task)
    prompt_tokens = _estimate_tokens(prompt)
    completion_tokens = _estimate_tokens(text)
    return {
        "text": text,
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
        "model": "mock",
        "raw": {"mock": True},
        "latency_ms": 0.0,
        "cost_estimate": None,
    }


def _mock_teacher_text(task: dict[str, Any]) -> str:
    mode = str(task.get("mode", "generate"))
    intent = str(task.get("intent", "chitchat"))
    index = int(task.get("sample_index", 0) or 0)
    seed = task.get("seed") if isinstance(task.get("seed"), dict) else {}
    suffixes = ["please", "now", "thanks", "when you can", "as soon as possible"]
    suffix = suffixes[index % len(suffixes)]
    if mode in {"variant", "label"} and isinstance(seed.get("text"), str):
        text = str(seed["text"]).rstrip() + " " + suffix
        slots = seed.get("slots") if isinstance(seed.get("slots"), dict) else {}
    else:
        text = f"{intent.replace('_', ' ')} request {suffix}"
        slots = {}
        seed_slots = seed.get("slots") if isinstance(seed.get("slots"), dict) else {}
        for name in task.get("slots") or []:
            slots[str(name)] = str(seed_slots.get(str(name), "sample"))
    return json.dumps({"text": text, "intent": intent, "slots": slots}, sort_keys=True)


class ProviderClient:
    """One provider endpoint with a semaphore and a bounded retry loop."""

    def __init__(
        self,
        spec: ProviderSpec,
        *,
        env: Mapping[str, str] | None = None,
        timeout_s: float | None = None,
        sleep: Any = None,
        max_retries: int = 2,
        max_retry_after: float = DEFAULT_MAX_RETRY_AFTER,
    ) -> None:
        self.spec = spec
        self.env = os.environ if env is None else env
        self.timeout_s = float(timeout_s if timeout_s is not None else spec.timeout_s)
        self._sleep = sleep if sleep is not None else time.sleep
        self.max_retries = max(0, int(max_retries))
        self.max_retry_after = max(0.0, float(max_retry_after))
        self._semaphore = threading.BoundedSemaphore(max(1, int(spec.concurrency)))

    # -- helpers --------------------------------------------------------
    def _resolved(self) -> tuple[str, str]:
        base_url = resolve_env_reference(
            self.spec.base_url, env=self.env, field="base_url", provider=self.spec.name
        )
        model = resolve_env_reference(
            self.spec.model, env=self.env, field="model", provider=self.spec.name
        )
        return base_url, model

    def _cost(self, usage: Mapping[str, Any]) -> float | None:
        pricing = self.spec.pricing
        if not pricing:
            return None
        prompt = float(usage.get("prompt_tokens") or 0)
        completion = float(usage.get("completion_tokens") or 0)
        return round(
            (prompt * float(pricing.get("prompt_per_1k", 0.0))
             + completion * float(pricing.get("completion_per_1k", 0.0)))
            / 1000.0,
            8,
        )

    def _message_from_body(self, raw: bytes, key: str | None) -> str:
        text = raw.decode("utf-8", "replace").strip()
        try:
            payload = json.loads(text)
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict) and isinstance(error.get("message"), str):
                text = error["message"]
            elif isinstance(error, str):
                text = error
        return redact_secrets(text[:400], secrets=[key] if key else [])

    def _delay(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                seconds = float(retry_after)
            except (TypeError, ValueError):
                seconds = None
            if seconds is not None and seconds >= 0:
                return min(seconds, self.max_retry_after)
        return min(0.5 * (2 ** attempt), self.max_retry_after)

    # -- public API -----------------------------------------------------
    def chat(
        self,
        messages: Sequence[dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 256,
        **extra: Any,
    ) -> dict[str, Any]:
        """Send one chat completion and return text, usage, latency and cost."""
        if self.spec.mock:
            return _mock_completion(messages)

        base_url, model = self._resolved()
        key = api_key(self.spec, self.env)
        url = chat_completions_url(base_url)
        payload: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
        }
        for name, value in extra.items():
            payload[name] = value
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if key:
            headers["Authorization"] = f"Bearer {key}"

        attempt = 0
        while True:
            attempt += 1
            started = time.perf_counter()
            try:
                with self._semaphore:
                    request = urllib.request.Request(
                        url, data=data, headers=headers, method="POST"
                    )
                    with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                        raw = response.read()
            except urllib.error.HTTPError as exc:
                raw = exc.read() if exc.fp is not None else b""
                message = self._message_from_body(raw, key)
                status = int(exc.code)
                if status in {401, 403}:
                    kind = "auth"
                    hint = (
                        f"Check that {self.spec.api_key_env or 'the API key'} is set and "
                        "valid, and that it belongs to this endpoint."
                    )
                elif status == 429:
                    kind = "rate_limit"
                    hint = "The endpoint is rate limiting; lower budget.concurrency or retry later."
                elif 400 <= status < 500:
                    kind = "invalid_response"
                    hint = "Check base_url, model and that the endpoint is OpenAI-compatible."
                else:
                    kind = "unknown"
                    hint = "The endpoint returned a server error; retry later."
                if kind in RETRYABLE and attempt <= self.max_retries:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    self._sleep(self._delay(attempt - 1, retry_after))
                    continue
                raise ProviderError(
                    kind,
                    f"Provider '{self.spec.name}' returned HTTP {status}: {message}",
                    hint=hint,
                    provider=self.spec.name,
                    status_code=status,
                    attempts=attempt,
                ) from None
            except TimeoutError as exc:
                kind = "timeout"
                if attempt <= self.max_retries:
                    self._sleep(self._delay(attempt - 1, None))
                    continue
                raise ProviderError(
                    kind,
                    f"Provider '{self.spec.name}' timed out after {self.timeout_s}s.",
                    hint=(
                        "Increase timeout_s for this provider, or check that the endpoint "
                        "is reachable and not overloaded."
                    ),
                    provider=self.spec.name,
                    attempts=attempt,
                ) from exc
            except urllib.error.URLError as exc:
                reason = getattr(exc, "reason", exc)
                kind = (
                    "timeout"
                    if isinstance(reason, (socket.timeout, TimeoutError))
                    else "network"
                )
                if attempt <= self.max_retries:
                    self._sleep(self._delay(attempt - 1, None))
                    continue
                detail = redact_secrets(str(reason), [key] if key else [])
                raise ProviderError(
                    kind,
                    f"Provider '{self.spec.name}' is unreachable: {detail}",
                    hint=(
                        "Check base_url, network access and that the endpoint is running; "
                        "the request was not retried indefinitely."
                    ),
                    provider=self.spec.name,
                    attempts=attempt,
                ) from exc
            except OSError as exc:
                if attempt <= self.max_retries:
                    self._sleep(self._delay(attempt - 1, None))
                    continue
                raise ProviderError(
                    "network",
                    f"Provider '{self.spec.name}' is unreachable: {exc}",
                    hint="Check base_url and network access.",
                    provider=self.spec.name,
                    attempts=attempt,
                ) from exc

            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise ProviderError(
                    "invalid_response",
                    f"Provider '{self.spec.name}' returned a non-JSON response.",
                    hint="Check base_url; it must be an OpenAI-compatible endpoint.",
                    provider=self.spec.name,
                    attempts=attempt,
                ) from exc
            parsed = self._parse_completion(body)
            if parsed is None:
                raise ProviderError(
                    "invalid_response",
                    f"Provider '{self.spec.name}' returned an unexpected chat completion.",
                    hint="Check model and base_url; the response had no message content.",
                    provider=self.spec.name,
                    attempts=attempt,
                )
            text, usage, response_model = parsed
            return {
                "text": text,
                "usage": usage,
                "model": response_model or model,
                "raw": body,
                "latency_ms": elapsed_ms,
                "cost_estimate": self._cost(usage),
            }

    def complete(self, prompt: str, **kwargs: Any) -> dict[str, Any]:
        """Convenience wrapper: one user message with the prompt."""
        return self.chat([{"role": "user", "content": prompt}], **kwargs)

    @staticmethod
    def _parse_completion(body: Any) -> tuple[str, dict[str, int], str | None] | None:
        if not isinstance(body, dict):
            return None
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return None
        choice = choices[0]
        content: Any = None
        message = choice.get("message")
        if isinstance(message, dict):
            content = message.get("content")
        if not isinstance(content, str):
            content = choice.get("text")
        if not isinstance(content, str):
            return None
        usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        total = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
        model = body.get("model") if isinstance(body.get("model"), str) else None
        return (
            content,
            {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total,
            },
            model,
        )
