"""FastAPI application factory for the inference gateway.

The app serves the multi-line HTTP contract (``/health``, ``/v1/models``,
``/v1/infer``, ``/v1/chat/completions`` and the ``/v1/admin/*`` endpoints) and
delegates engine lifecycle to an optional :class:`~.supervisor.Supervisor`.
Mock and OpenAI-proxy lines are served in-process; vllm lines are forwarded to
the loopback engine the supervisor owns.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from . import adapters, auth, client, errors, state
from . import config as config_mod
from .config import LineConfig, LoadedConfig

MESSAGES_ROLES = frozenset({"system", "user", "assistant", "tool"})
STREAM_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _now_epoch() -> int:
    return int(time.time())


def _round_ms(started: float) -> float:
    return round(max(0.0, (time.perf_counter() - started) * 1000.0), 2)


@dataclass
class LineRuntime:
    """Mutable runtime view of one line (mock/proxy state lives here)."""

    config: LineConfig
    adapter: Any
    model_name: str
    pointer: state.Pointer | None = None
    pointer_source: str = "initial"
    last_switch_at: str | None = None
    created: int = field(default_factory=_now_epoch)
    lock: threading.Lock = field(default_factory=threading.Lock)
    override_model: bool = False

    @property
    def name(self) -> str:
        return self.config.name

    @property
    def mode(self) -> str:
        return self.config.mode


class GatewayState:
    """Line runtimes plus the optional supervisor, shared by the endpoints."""

    def __init__(
        self,
        config: LoadedConfig,
        *,
        supervisor: Any | None = None,
        supervisor_disabled: bool = False,
    ) -> None:
        self.config = config
        self.supervisor = supervisor
        self.supervisor_disabled = supervisor_disabled
        self.lines: dict[str, LineRuntime] = {}
        self.lock = threading.RLock()
        self.started_at = _now_epoch()
        for line in config.lines:
            self.lines[line.name] = self._build_runtime(line)

    # ----------------------------------------------------------------- build --
    def _build_runtime(self, line: LineConfig) -> LineRuntime:
        adapter = adapters.create_adapter(line)
        model_name = line.model_name
        pointer: state.Pointer | None = None
        pointer_source = "initial"
        if line.mode == "mock":
            pointer = self._read_pointer(line.name)
            if pointer is not None:
                model_name = pointer.model
                pointer_source = pointer.source
        runtime = LineRuntime(
            config=line,
            adapter=adapter,
            model_name=model_name,
            pointer=pointer,
            pointer_source=pointer_source,
            last_switch_at=state.utc_now() if pointer is not None else None,
            override_model=pointer is not None,
        )
        if line.mode == "mock" and hasattr(adapter, "model_name"):
            adapter.model_name = model_name
        return runtime

    def _read_pointer(self, line: str) -> state.Pointer | None:
        try:
            return state.read_pointer(state.pointer_path(self.config.work_root, line))
        except state.StateError:
            return None

    def rebuild(self, config: LoadedConfig) -> None:
        """Replace line runtimes after a config reload, preserving overrides."""
        with self.lock:
            previous = self.lines
            self.config = config
            rebuilt: dict[str, LineRuntime] = {}
            for line in config.lines:
                runtime = self._build_runtime(line)
                old = previous.get(line.name)
                if old is not None and old.override_model and line.mode == "mock":
                    runtime.model_name = old.model_name
                    if hasattr(runtime.adapter, "model_name"):
                        runtime.adapter.model_name = old.model_name
                    runtime.pointer = old.pointer
                    runtime.pointer_source = old.pointer_source
                    runtime.override_model = True
                rebuilt[line.name] = runtime
            self.lines = rebuilt

    # ------------------------------------------------------------- accessors --
    def runtime(self, name: str) -> LineRuntime:
        with self.lock:
            runtime = self.lines.get(name)
        if runtime is None:
            raise errors.GatewayError(
                "invalid_value",
                f"unknown line '{name}'",
                hint=self.line_hint(),
                field_path="line",
            )
        return runtime

    def line_hint(self) -> str:
        return "configured lines: " + (", ".join(self.lines) or "(none)")

    def default_runtime(self) -> LineRuntime:
        with self.lock:
            for runtime in self.lines.values():
                return runtime
        raise errors.GatewayError(
            "invalid_value", "no inference lines are configured", field_path="line"
        )

    # ----------------------------------------------------------- line health --
    def line_status(self, runtime: LineRuntime) -> dict[str, Any]:
        line = runtime.config
        defaults = line.defaults
        entry: dict[str, Any] = {
            "name": line.name,
            "mode": line.mode,
            "status": "unknown",
            "model": runtime.model_name,
            "model_name": runtime.model_name,
            "sha": "",
            "ckpt_path": "",
            "pointer_source": runtime.pointer_source,
            "defaults": {
                "temperature": defaults.temperature,
                "top_p": defaults.top_p,
                "max_tokens": defaults.max_tokens,
                "system_prompt": defaults.system_prompt,
            },
            "gpu": line.gpu,
            "port": line.vllm_port if line.mode == "vllm" else None,
            "base_url": None,
            "detail": None,
            "last_error": None,
            "auto_update": False,
            "last_switch_at": runtime.last_switch_at,
            "candidates_count": 0,
            "active": False,
        }
        if line.mode == "mock":
            entry.update(
                {
                    "status": "online",
                    "sha": "mock",
                    "ckpt_path": "mock",
                    "pointer_source": runtime.pointer_source,
                }
            )
        elif line.mode == "openai_proxy":
            adapter = runtime.adapter
            configured = bool(line.base_url and line.model)
            entry.update(
                {
                    "status": "online" if configured else "error",
                    "model": line.model or runtime.model_name,
                    "sha": "proxy",
                    "ckpt_path": client.sanitize_base_url(line.base_url),
                    "base_url": client.sanitize_base_url(line.base_url),
                    "pointer_source": "initial",
                    "last_error": None if configured else "proxy_not_configured",
                    "detail": None
                    if configured
                    else "set base_url and model on the line",
                }
            )
            if configured and not hasattr(adapter, "configured"):
                entry["detail"] = "adapter has no configuration probe"
        else:  # vllm
            entry.update(self._vllm_status(runtime, entry))
        entry["active"] = entry["status"] == "online"
        return entry

    def _vllm_status(self, runtime: LineRuntime, entry: dict[str, Any]) -> dict[str, Any]:
        line = runtime.config
        pointer = runtime.pointer or self._read_pointer(line.name)
        if pointer is not None:
            entry.update(
                {
                    "model": pointer.model,
                    "model_name": runtime.model_name,
                    "sha": pointer.sha,
                    "ckpt_path": pointer.ckpt_path,
                    "pointer_source": pointer.source,
                }
            )
        if self.supervisor is not None:
            snapshot = self.supervisor.line_snapshot(line.name)
            if snapshot is not None:
                return {
                    "status": snapshot.get("status", "unknown"),
                    "model": snapshot.get("model") or entry["model"],
                    "sha": snapshot.get("sha") or entry["sha"],
                    "ckpt_path": snapshot.get("ckpt_path") or entry["ckpt_path"],
                    "pointer_source": snapshot.get("pointer_source") or entry["pointer_source"],
                    "detail": snapshot.get("detail"),
                    "last_error": snapshot.get("last_error"),
                    "auto_update": bool(snapshot.get("auto_update")),
                    "last_switch_at": snapshot.get("last_switch_at")
                    or runtime.last_switch_at,
                    "candidates_count": int(snapshot.get("candidates_count") or 0),
                }
        persisted: dict[str, Any] = {}
        if self.supervisor_disabled:
            try:
                persisted = state.read_json(
                    state.state_path(self.config.work_root, line.name)
                ) or {}
            except state.StateError:
                persisted = {}
        return {
            "status": str(persisted.get("status") or "unknown"),
            "detail": "supervisor disabled" if self.supervisor_disabled else None,
            "last_error": persisted.get("last_error"),
            "auto_update": bool(
                persisted.get("auto_update")
                or state.read_auto_update(
                    state.auto_update_path(self.config.work_root, line.name)
                )
            ),
            "last_switch_at": persisted.get("last_switch_at") or runtime.last_switch_at,
            "candidates_count": int(persisted.get("candidates_count") or 0),
        }

    def health_document(self, version: str) -> dict[str, Any]:
        with self.lock:
            runtimes = list(self.lines.values())
        return {
            "status": "ok",
            "version": version,
            "lines": [self.line_status(runtime) for runtime in runtimes],
        }

    def models_document(self) -> dict[str, Any]:
        with self.lock:
            runtimes = list(self.lines.values())
        data = []
        for runtime in runtimes:
            status = self.line_status(runtime)
            meta: dict[str, Any] = {
                "sha": status["sha"],
                "ckpt_path": status["ckpt_path"],
                "pointer_source": status["pointer_source"],
                "line": runtime.name,
                "model": status["model"],
            }
            if runtime.mode == "openai_proxy" and runtime.config.model:
                meta["model"] = runtime.config.model
            data.append(
                {
                    "id": runtime.model_name,
                    "object": "model",
                    "created": runtime.created,
                    "owned_by": "distill-studio",
                    "meta": meta,
                }
            )
        return {"object": "list", "data": data}


# --------------------------------------------------------------- validation --


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_body(request: Request) -> dict[str, Any]:
    """Decode the JSON object body or raise ``invalid_value``."""
    body = request.scope.get("_cached_body")
    if body is None:
        raise errors.ValidationFailure(
            "body", "a JSON object body is required"
        ).as_gateway_error()
    try:
        data = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise errors.ValidationFailure(
            "body", "request body is not valid JSON"
        ).as_gateway_error() from exc
    if not isinstance(data, dict):
        raise errors.ValidationFailure(
            "body", "request body must be a JSON object"
        ).as_gateway_error()
    return data


def _validate_sampling(
    data: dict[str, Any],
    defaults: config_mod.LineDefaultsConfig,
    *,
    allow_system_prompt: bool,
) -> tuple[adapters.Sampling, str]:
    temperature = defaults.temperature
    if "temperature" in data and data["temperature"] is not None:
        value = data["temperature"]
        if not _is_number(value) or not 0 <= float(value) <= 2:
            raise errors.ValidationFailure(
                "temperature", "temperature must be a number between 0 and 2"
            ).as_gateway_error()
        temperature = float(value)
    top_p = defaults.top_p
    if "top_p" in data and data["top_p"] is not None:
        value = data["top_p"]
        if not _is_number(value) or not 0 < float(value) <= 1:
            raise errors.ValidationFailure(
                "top_p", "top_p must be a number greater than 0 and at most 1"
            ).as_gateway_error()
        top_p = float(value)
    max_tokens = defaults.max_tokens
    if "max_tokens" in data and data["max_tokens"] is not None:
        value = data["max_tokens"]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise errors.ValidationFailure(
                "max_tokens", "max_tokens must be an integer of at least 1"
            ).as_gateway_error()
        max_tokens = value
    system_prompt = defaults.system_prompt
    if allow_system_prompt and "system_prompt" in data and data["system_prompt"] is not None:
        value = data["system_prompt"]
        if not isinstance(value, str):
            raise errors.ValidationFailure(
                "system_prompt", "system_prompt must be a string"
            ).as_gateway_error()
        system_prompt = value
    return adapters.Sampling(temperature, top_p, max_tokens), system_prompt


def _validate_line(
    gateway: GatewayState, data: dict[str, Any]
) -> LineRuntime:
    name = data.get("line")
    if name is None:
        return gateway.default_runtime()
    if not isinstance(name, str):
        raise errors.ValidationFailure("line", "line must be a string").as_gateway_error()
    return gateway.runtime(name)


def _validate_model(data: dict[str, Any], runtime: LineRuntime) -> None:
    if "model" not in data or data["model"] is None:
        return
    model = data["model"]
    if not isinstance(model, str) or not model:
        raise errors.ValidationFailure(
            "model", "model must be a non-empty string"
        ).as_gateway_error()
    accepted = {runtime.model_name}
    if runtime.config.model:
        accepted.add(runtime.config.model)
    if runtime.config.mode == "vllm" and runtime.pointer is not None:
        accepted.add(runtime.pointer.model)
    if model not in accepted:
        raise errors.ValidationFailure(
            "model",
            f"model '{model}' is not served by line '{runtime.name}'",
            hint="served: " + ", ".join(sorted(accepted)),
        ).as_gateway_error()


def _require_online(runtime: LineRuntime, status: dict[str, Any]) -> None:
    if status["status"] == "online":
        return
    raise errors.GatewayError(
        "line_unavailable",
        f"line '{runtime.name}' is {status['status']}",
        hint="start the line and check the supervisor status on the control port",
    )


# ------------------------------------------------------------------ helpers --


def _sampling_meta(sampling: adapters.Sampling) -> dict[str, Any]:
    return sampling.as_dict()


def _meta(
    runtime: LineRuntime,
    status: dict[str, Any],
    sampling: adapters.Sampling,
    *,
    prompt_tokens: int,
    completion_tokens: int,
    finish_reason: str,
    ttft_ms: float,
    total_ms: float,
    model: str | None = None,
) -> dict[str, Any]:
    return {
        "line": runtime.name,
        "model": model or status["model"],
        "sha": status["sha"],
        "ckpt_path": status["ckpt_path"],
        "pointer_source": status["pointer_source"],
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "finish_reason": finish_reason,
        "sampling": _sampling_meta(sampling),
        "ttft_ms": ttft_ms,
        "total_ms": total_ms,
    }


def _chat_id() -> str:
    return "chatcmpl-" + secrets.token_hex(12)


def _sse(payload: dict[str, Any]) -> str:
    return "data: " + json.dumps(payload, separators=(",", ":")) + "\n\n"


def _sse_done() -> str:
    return "data: [DONE]\n\n"


# ------------------------------------------------------------------- routes --


def create_app(
    config: LoadedConfig,
    *,
    supervisor: Any | None = None,
    supervisor_disabled: bool = False,
    version: str = "0.0.1",
) -> FastAPI:
    """Build the gateway app for ``config``."""
    gateway = GatewayState(
        config, supervisor=supervisor, supervisor_disabled=supervisor_disabled
    )
    key_store = auth.KeyStore(config.keys_path)

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> Any:
        if supervisor is not None:
            supervisor.start()
        try:
            yield
        finally:
            if supervisor is not None:
                supervisor.stop()

    app = FastAPI(
        title="Distill Studio inference gateway",
        version=version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(errors.RequestIdMiddleware)
    app.add_middleware(CORSMiddleware, **config_mod.cors_settings(config.inference))
    errors.install_error_handlers(app)
    app.state.gateway = gateway
    app.state.key_store = key_store
    app.state.version = version

    @app.middleware("http")
    async def _cache_body(request: Request, call_next: Any) -> Any:
        # Read once so both validation and the endpoints see the same bytes.
        if request.method in {"POST", "PUT", "PATCH"}:
            request.scope["_cached_body"] = await request.body()
        return await call_next(request)

    def _auth(request: Request, scope: str) -> auth.AuthContext:
        headers = {
            "authorization": request.headers.get("authorization", ""),
            "x-api-key": request.headers.get("x-api-key", ""),
        }
        # Read app.state so a reload that moves inference.keys_path takes
        # effect for this and every later request.
        store: auth.KeyStore = app.state.key_store
        return store.authenticate(headers, scope)

    def _bridge(callable_: Any) -> Any:
        # Admin operations may block for warmup; run them off the event loop.
        from starlette.concurrency import run_in_threadpool

        return run_in_threadpool(callable_)

    # ----------------------------------------------------------- public ------
    @app.get("/health")
    async def health() -> dict[str, Any]:
        return gateway.health_document(version)

    @app.get("/v1/models")
    async def list_models(request: Request) -> dict[str, Any]:
        _auth(request, "infer")
        return gateway.models_document()

    # --------------------------------------------------------- generation ----
    @app.post("/v1/infer")
    async def infer(request: Request) -> dict[str, Any]:
        _auth(request, "infer")
        started = time.perf_counter()
        data = _parse_body(request)
        runtime = _validate_line(gateway, data)
        _validate_model(data, runtime)
        if "input" not in data or not isinstance(data.get("input"), str):
            raise errors.ValidationFailure("input", "input must be a string").as_gateway_error()
        query = data["input"]
        sampling, system_prompt = _validate_sampling(
            data, runtime.config.defaults, allow_system_prompt=True
        )
        status = gateway.line_status(runtime)
        _require_online(runtime, status)
        if runtime.mode == "mock":
            output, completion = await _bridge(
                lambda: runtime.adapter.infer(query, sampling, system_prompt)
            )
            finish_reason = completion.finish_reason
            model = runtime.model_name
        else:
            prompt = adapters.render_prompt(runtime.config.prompt_template, query)
            messages = adapters.messages_from_prompt(system_prompt, prompt)
            completion = await _bridge(lambda: runtime.adapter.complete(messages, sampling))
            output = completion.content
            finish_reason = completion.finish_reason
            model = completion.model or status["model"]
        total_ms = _round_ms(started)
        return {
            "output": output,
            "meta": _meta(
                runtime,
                status,
                sampling,
                prompt_tokens=completion.prompt_tokens,
                completion_tokens=completion.completion_tokens,
                finish_reason=finish_reason,
                ttft_ms=total_ms,
                total_ms=total_ms,
                model=model,
            ),
        }

    def _validate_messages(data: dict[str, Any]) -> list[dict[str, str]]:
        messages = data.get("messages")
        if not isinstance(messages, list) or not messages:
            raise errors.ValidationFailure(
                "messages", "messages must be a non-empty list"
            ).as_gateway_error()
        cleaned: list[dict[str, str]] = []
        for index, message in enumerate(messages):
            if not isinstance(message, dict):
                raise errors.ValidationFailure(
                    f"messages.{index}", "each message must be an object"
                ).as_gateway_error()
            role = message.get("role")
            content = message.get("content")
            if role not in MESSAGES_ROLES:
                raise errors.ValidationFailure(
                    f"messages.{index}.role", "role must be system, user, assistant or tool"
                ).as_gateway_error()
            if not isinstance(content, str):
                raise errors.ValidationFailure(
                    f"messages.{index}.content", "content must be a string"
                ).as_gateway_error()
            cleaned.append({"role": str(role), "content": content})
        return cleaned

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> Any:
        _auth(request, "infer")
        started = time.perf_counter()
        data = _parse_body(request)
        runtime = _validate_line(gateway, data)
        if "model" not in data or not isinstance(data.get("model"), str) or not data["model"]:
            raise errors.ValidationFailure(
                "model", "model is required and must be a non-empty string"
            ).as_gateway_error()
        _validate_model(data, runtime)
        messages = _validate_messages(data)
        sampling, _system = _validate_sampling(
            data, runtime.config.defaults, allow_system_prompt=False
        )
        stream = data.get("stream", False)
        if stream is not None and not isinstance(stream, bool):
            raise errors.ValidationFailure("stream", "stream must be a boolean").as_gateway_error()
        status = gateway.line_status(runtime)
        _require_online(runtime, status)
        chat_id = _chat_id()
        created = _now_epoch()

        if stream:
            # Pull the first event before opening the response so upstream auth
            # and timeout errors still produce the JSON error envelope.
            events = runtime.adapter.stream(messages, sampling)
            first = await _bridge(lambda: next(events, None))

            request_id = errors.request_id_of(request)

            def frames() -> Iterator[str]:
                first_token_at: float | None = None
                prompt_tokens = 0
                completion_tokens = 0
                content_seen = False

                def emit(event: adapters.StreamEvent) -> Iterator[str]:
                    nonlocal first_token_at, prompt_tokens, completion_tokens, content_seen
                    if event.content:
                        if first_token_at is None:
                            first_token_at = time.perf_counter()
                        content_seen = True
                        yield _sse(
                            {
                                "id": chat_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": runtime.model_name,
                                "choices": [
                                    {
                                        "index": 0,
                                        "delta": {"content": event.content},
                                        "finish_reason": None,
                                    }
                                ],
                            }
                        )
                    if event.finish_reason is not None:
                        prompt_tokens = event.prompt_tokens or 0
                        completion_tokens = event.completion_tokens or 0

                if first is not None:
                    yield from emit(first)
                try:
                    for event in events:
                        yield from emit(event)
                except errors.GatewayError as exc:
                    # A stream that failed mid-flight must not pretend to have
                    # finished: emit the error, close with [DONE], and skip the
                    # finish_reason "stop" usage/meta frame.
                    yield _sse(
                        {
                            "error": {
                                "code": exc.code,
                                "message": exc.message,
                                **({"hint": exc.hint} if exc.hint else {}),
                            },
                            "request_id": request_id,
                        }
                    )
                    yield _sse_done()
                    return
                ttft_ms = (
                    round((first_token_at - started) * 1000.0, 2)
                    if first_token_at is not None
                    else 0.0
                )
                total_ms = _round_ms(started)
                final: dict[str, Any] = {
                    "id": chat_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": runtime.model_name,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": prompt_tokens,
                        "completion_tokens": completion_tokens,
                        "total_tokens": prompt_tokens + completion_tokens,
                    },
                    "meta": _meta(
                        runtime,
                        status,
                        sampling,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        finish_reason="stop",
                        ttft_ms=ttft_ms,
                        total_ms=total_ms,
                    ),
                }
                if not content_seen:
                    final["meta"]["detail"] = "empty_completion"
                yield _sse(final)
                yield _sse_done()

            headers = dict(STREAM_HEADERS)
            headers[errors.REQUEST_ID_HEADER] = request_id
            return StreamingResponse(frames(), media_type="text/event-stream", headers=headers)

        completion = await _bridge(lambda: runtime.adapter.complete(messages, sampling))
        total_ms = _round_ms(started)
        usage = {
            "prompt_tokens": completion.prompt_tokens,
            "completion_tokens": completion.completion_tokens,
            "total_tokens": completion.prompt_tokens + completion.completion_tokens,
        }
        return {
            "id": chat_id,
            "object": "chat.completion",
            "created": created,
            "model": runtime.model_name,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": completion.content},
                    "finish_reason": completion.finish_reason,
                }
            ],
            "usage": usage,
            "meta": _meta(
                runtime,
                status,
                sampling,
                prompt_tokens=completion.prompt_tokens,
                completion_tokens=completion.completion_tokens,
                finish_reason=completion.finish_reason,
                ttft_ms=total_ms,
                total_ms=total_ms,
            ),
        }

    # ------------------------------------------------------------- admin -----
    def _admin_line(data: dict[str, Any]) -> LineRuntime:
        name = data.get("line")
        if not isinstance(name, str) or not name:
            raise errors.ValidationFailure(
                "line", "line is required and must be a non-empty string"
            ).as_gateway_error()
        return gateway.runtime(name)

    @app.post("/v1/admin/switch")
    async def admin_switch(request: Request) -> dict[str, Any]:
        _auth(request, "admin")
        data = _parse_body(request)
        runtime = _admin_line(data)
        path = data.get("path")
        candidate = data.get("candidate")
        if path is not None and not isinstance(path, str):
            raise errors.ValidationFailure("path", "path must be a string").as_gateway_error()
        if candidate is not None and not isinstance(candidate, str):
            raise errors.ValidationFailure(
                "candidate", "candidate must be a string"
            ).as_gateway_error()

        if runtime.mode == "openai_proxy":
            raise errors.ValidationFailure(
                "line", "openai_proxy lines do not support candidate switching"
            ).as_gateway_error()

        if runtime.mode == "mock":
            new_model = candidate or (path.rsplit("/", 1)[-1] if path else "")
            if not new_model:
                raise errors.ValidationFailure(
                    "candidate", "candidate or path is required for a mock switch"
                ).as_gateway_error()
            pointer = state.make_pointer("mock", "mock", "manual", new_model)
            state.atomic_write_json(
                state.pointer_path(gateway.config.work_root, runtime.name), pointer.as_dict()
            )
            with runtime.lock:
                runtime.model_name = new_model
                if hasattr(runtime.adapter, "model_name"):
                    runtime.adapter.model_name = new_model
                runtime.pointer = pointer
                runtime.pointer_source = "manual"
                runtime.last_switch_at = state.utc_now()
                runtime.override_model = True
                runtime.created = _now_epoch()
            return {
                "ok": True,
                "line": runtime.name,
                "model": new_model,
                "sha": "mock",
                "ckpt_path": "mock",
                "pointer_source": "manual",
                "rolled_back": False,
            }

        supervisor = gateway.supervisor
        if supervisor is None:
            raise errors.GatewayError(
                "line_unavailable",
                "the supervisor is disabled; vllm lines cannot be switched",
                hint="restart the gateway without --no-supervisor",
            )

        def _do_switch() -> dict[str, Any]:
            try:
                result = supervisor.switch(runtime.name, path=path, candidate=candidate)
            except Exception as exc:
                raise _rollback_error(exc) from exc
            with runtime.lock:
                runtime.pointer = state.Pointer(
                    ckpt_path=result["ckpt_path"],
                    sha=result["sha"],
                    source=result["pointer_source"],
                    ts=state.utc_now(),
                    model=result["model"],
                )
                runtime.pointer_source = result["pointer_source"]
                runtime.last_switch_at = state.utc_now()
                runtime.created = _now_epoch()
            return result

        return await _bridge(_do_switch)

    @app.post("/v1/admin/reload")
    async def admin_reload(request: Request) -> dict[str, Any]:
        _auth(request, "admin")
        data = _parse_body(request)
        runtime = _admin_line(data)
        fresh = config_mod.load_config(gateway.config.path)
        gateway.rebuild(fresh)
        # CORS middleware cannot be replaced on a running app, so a changed
        # cors_origins needs a restart; the key file path can be swapped here.
        app.state.key_store.repoint(fresh.keys_path)
        runtime = gateway.runtime(runtime.name)
        if runtime.mode == "vllm":
            supervisor = gateway.supervisor
            if supervisor is None:
                raise errors.GatewayError(
                    "line_unavailable",
                    "the supervisor is disabled; vllm lines cannot be reloaded",
                    hint="restart the gateway without --no-supervisor",
                )

            def _do_reload() -> dict[str, Any]:
                try:
                    result = supervisor.reload(runtime.name, fresh)
                except Exception as exc:
                    raise _rollback_error(exc) from exc
                with runtime.lock:
                    runtime.pointer = state.Pointer(
                        ckpt_path=result["ckpt_path"],
                        sha=result["sha"],
                        source=result["pointer_source"],
                        ts=state.utc_now(),
                        model=result["model"],
                    )
                    runtime.pointer_source = result["pointer_source"]
                    runtime.last_switch_at = state.utc_now()
                return result

            return await _bridge(_do_reload)
        status = gateway.line_status(runtime)
        return {
            "ok": True,
            "line": runtime.name,
            "model": status["model"],
            "sha": status["sha"],
            "ckpt_path": status["ckpt_path"],
            "pointer_source": status["pointer_source"],
            "rolled_back": False,
        }

    @app.post("/v1/admin/auto-update")
    async def admin_auto_update(request: Request) -> dict[str, Any]:
        _auth(request, "admin")
        data = _parse_body(request)
        runtime = _admin_line(data)
        enabled = data.get("enabled")
        if not isinstance(enabled, bool):
            raise errors.ValidationFailure(
                "enabled", "enabled is required and must be a boolean"
            ).as_gateway_error()
        path = state.auto_update_path(gateway.config.work_root, runtime.name)
        state.atomic_write_json(path, {"enabled": enabled, "updated_at": state.utc_now()})
        if gateway.supervisor is not None and runtime.mode == "vllm":
            await _bridge(lambda: gateway.supervisor.set_auto_update(runtime.name, enabled))
        return {"ok": True, "line": runtime.name, "auto_update": enabled}

    @app.get("/v1/admin/status")
    async def admin_status(request: Request) -> dict[str, Any]:
        _auth(request, "admin")
        if gateway.supervisor is not None:
            return {"ok": True, "lines": gateway.supervisor.snapshot()}
        return {"ok": True, "lines": []}

    return app


def _rollback_error(exc: Exception) -> errors.GatewayError:
    """Convert a supervisor failure into the right envelope."""
    from .supervisor import SupervisorError, SupervisorValidationError

    if isinstance(exc, SupervisorValidationError):
        return errors.GatewayError(
            "invalid_value",
            exc.message,
            hint=exc.hint,
            field_path=exc.field_path,
        )
    if isinstance(exc, SupervisorError):
        previous = exc.previous
        extra: dict[str, Any] = {"rolled_back": bool(exc.rolled_back)}
        if previous is not None:
            extra["previous"] = {
                "model": previous.model,
                "sha": previous.sha,
                "ckpt_path": previous.ckpt_path,
            }
        return errors.GatewayError(
            "engine_failed", exc.message, hint=exc.hint, extra=extra
        )
    return errors.GatewayError("engine_failed", "the operation failed")


def _never_matched() -> JSONResponse:  # pragma: no cover - documentation helper
    return JSONResponse({}, status_code=500)
