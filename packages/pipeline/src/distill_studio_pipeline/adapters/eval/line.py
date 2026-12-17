"""Evaluate through the project's local inference gateway (``eval.target: line``).

The gateway is a loopback FastAPI service owned by ``distill-studio-server``
(``distill-studio gateway``). It exposes an OpenAI-compatible
``POST /v1/chat/completions`` that accepts an optional ``line`` selector, so the
pipeline can score whatever checkpoint a vLLM line serves without loading
weights in its own process.

The infer key is read from ``inference.keys_path`` at call time, sent only in
the ``Authorization`` header, and redacted out of every message this module
produces. A missing key file or a file with no ``infer``-scoped key is a
``target_unavailable`` error: the gateway cannot be called and the hint names
the two commands that create a key file.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...config.models import Config
from ...errors import PipelineError
from ...providers import ProviderError
from ...util import redact_secrets

TARGET_UNAVAILABLE = "target_unavailable"
DEFAULT_LINE = "default"
DEFAULT_TIMEOUT_S = 120.0
USER_AGENT = "distill-studio-pipeline/0.0.1"

KEY_HINT = (
    "Create a key file with `distill-studio gateway --init-keys` (or "
    "`serve_gateway.sh --init-keys`), keep mode 0600, and re-run."
)

# Gateway error codes -> provider error kinds. The gateway's public table lives
# in packages/server/src/distill_studio_server/inference/errors.py.
CODE_KINDS: dict[str, str] = {
    "unauthorized": "auth",
    "forbidden": "auth",
    "upstream_auth": "auth",
    "rate_limited": "rate_limit",
    "upstream_timeout": "timeout",
    "line_unavailable": "unavailable",
    "engine_failed": "unknown",
    "invalid_value": "invalid_response",
    "not_found": "invalid_response",
}


def resolve_line(config: Config) -> tuple[str, str]:
    """Return ``(line name, served model name)`` for the eval target.

    The first configured line is used. The pipeline config model fills a mock
    line named ``default`` when ``inference.lines`` is omitted, which is the
    same line the gateway selects when a request carries no ``line`` field.
    """
    lines = list(config.inference.lines or [])
    if lines:
        return lines[0].name, lines[0].model_name
    return DEFAULT_LINE, config.project


def keys_path(config_dir: Path, config: Config) -> Path:
    """Resolve ``inference.keys_path`` against the directory holding the config."""
    candidate = Path(config.inference.keys_path)
    if not candidate.is_absolute():
        candidate = config_dir / candidate
    return candidate


def load_infer_key(path: Path) -> str:
    """Return the first ``infer``-scoped key in *path*.

    The value is returned to the caller only; this function never logs it.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise PipelineError(
            TARGET_UNAVAILABLE,
            f"The inference key file does not exist: {path}",
            hint=KEY_HINT,
            exit_code=4,
            field_path="inference.keys_path",
        ) from exc
    except OSError as exc:
        raise PipelineError(
            TARGET_UNAVAILABLE,
            f"Cannot read the inference key file {path}: {exc.strerror or exc}",
            hint=KEY_HINT,
            exit_code=4,
            field_path="inference.keys_path",
        ) from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise PipelineError(
            TARGET_UNAVAILABLE,
            f"The inference key file is not valid JSON: {path}",
            hint=KEY_HINT,
            exit_code=4,
            field_path="inference.keys_path",
        ) from exc
    entries = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        raise PipelineError(
            TARGET_UNAVAILABLE,
            f"The inference key file has no 'keys' list: {path}",
            hint=KEY_HINT,
            exit_code=4,
            field_path="inference.keys_path",
        )
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        value = entry.get("key")
        scopes = entry.get("scopes")
        if isinstance(value, str) and value and isinstance(scopes, list) and "infer" in scopes:
            return value
    raise PipelineError(
        TARGET_UNAVAILABLE,
        f"No inference key with the 'infer' scope exists in {path}.",
        hint=KEY_HINT,
        exit_code=4,
        field_path="inference.keys_path",
    )


def _status_kind(status: int) -> str:
    if status in {401, 403}:
        return "auth"
    if status == 429:
        return "rate_limit"
    if status == 504:
        return "timeout"
    if status == 503:
        return "unavailable"
    if 400 <= status < 500:
        return "invalid_response"
    return "unknown"


def classify_gateway_error(status: int, body: Any) -> ProviderError:
    """Map one gateway error envelope onto a classified provider error.

    The envelope is ``{"error": {"code", "message", "hint"?}, "request_id"}``;
    a body that is not an envelope falls back to the HTTP status. The caller
    supplies the message so it can redact a key if one appears.
    """
    code = None
    message = ""
    hint = ""
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            raw_code = error.get("code")
            code = raw_code if isinstance(raw_code, str) and raw_code else None
            raw_message = error.get("message")
            if isinstance(raw_message, str):
                message = raw_message
            raw_hint = error.get("hint")
            if isinstance(raw_hint, str):
                hint = raw_hint
    kind = CODE_KINDS.get(code or "", _status_kind(status))
    return ProviderError(
        kind,
        message or f"The inference gateway returned HTTP {status}.",
        hint=hint,
        provider="line",
        status_code=status,
    )


def _decode(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


@dataclass
class LineCompletion:
    """One gateway answer: text, latency and the model the gateway served."""

    text: str
    latency_ms: float
    model: str | None = None


@dataclass
class LineClient:
    """A loopback chat-completions client for one gateway line."""

    base_url: str
    line: str
    model: str
    key: str = field(repr=False)
    timeout_s: float = DEFAULT_TIMEOUT_S

    def _provider_error(
        self,
        kind: str,
        message: str,
        *,
        hint: str = "",
        status_code: int | None = None,
    ) -> ProviderError:
        return ProviderError(
            kind,
            redact_secrets(str(message), [self.key]),
            hint=redact_secrets(str(hint), [self.key]),
            provider=self.line,
            status_code=status_code,
        )

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 256,
    ) -> LineCompletion:
        """Send one chat completion and return the answer text."""
        url = self.base_url.rstrip("/") + "/v1/chat/completions"
        payload = {
            "model": self.model,
            "line": self.line,
            "messages": messages,
            "temperature": float(temperature),
            "max_tokens": int(max_tokens),
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "Authorization": f"Bearer {self.key}",
        }
        started = time.perf_counter()
        try:
            request = urllib.request.Request(url, data=data, headers=headers, method="POST")
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raw = exc.read() if exc.fp is not None else b""
            failure = classify_gateway_error(int(exc.code), _decode(raw))
            raise self._provider_error(
                failure.kind,
                failure.message,
                hint=failure.hint,
                status_code=int(exc.code),
            ) from None
        except TimeoutError as exc:
            raise self._provider_error(
                "timeout",
                f"The inference gateway did not answer within {self.timeout_s}s.",
                hint="Start the gateway and check the line on its control port.",
            ) from exc
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            kind = "timeout" if isinstance(reason, TimeoutError) else "network"
            raise self._provider_error(
                kind,
                f"The inference gateway at {self.base_url} is unreachable: {reason}",
                hint=(
                    "Start it with `distill-studio gateway` (or `serve_gateway.sh`) on "
                    "inference.port, then re-run the eval stage."
                ),
            ) from exc
        except OSError as exc:
            raise self._provider_error(
                "network",
                f"The inference gateway at {self.base_url} is unreachable: {exc}",
                hint="Start the gateway on inference.port and re-run the eval stage.",
            ) from exc

        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        body = _decode(raw)
        if not isinstance(body, dict):
            raise self._provider_error(
                "invalid_response",
                "The inference gateway returned a non-JSON response.",
                hint="Check that inference.port points at the Distill Studio gateway.",
            )
        if isinstance(body.get("error"), dict):
            failure = classify_gateway_error(200, body)
            raise self._provider_error(failure.kind, failure.message, hint=failure.hint)
        choices = body.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise self._provider_error(
                "invalid_response",
                "The inference gateway returned no chat completion choices.",
            )
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise self._provider_error(
                "invalid_response",
                "The inference gateway returned no message content.",
            )
        return LineCompletion(
            text=content,
            latency_ms=latency_ms,
            model=_served_model(body, self.line),
        )


def _served_model(body: dict[str, Any], fallback: str) -> str:
    meta = body.get("meta")
    if isinstance(meta, dict):
        model = meta.get("model")
        if isinstance(model, str) and model:
            return model
    model = body.get("model")
    if isinstance(model, str) and model:
        return model
    return fallback


def gateway_base_url(config: Config) -> str:
    """The loopback URL of the project's gateway (the supervisor binds loopback)."""
    return f"http://127.0.0.1:{int(config.inference.port)}"
