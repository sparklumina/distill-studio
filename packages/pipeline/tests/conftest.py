"""Shared fixtures for the pipeline test suite."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

VALID_CONFIG = """\
project: toy-studio
version: 1
paths:
  work_root: ./work
  domain_pack: ./domain
  models_dir: ./work/models
models:
  providers:
    - name: cloud_teacher
      base_url: ${TEACHER_BASE_URL}
      api_key_env: TEACHER_API_KEY
      model: ${TEACHER_MODEL}
      timeout_s: 120
      concurrency: 4
      roles: [teacher]
    - name: cloud_judge
      base_url: ${JUDGE_BASE_URL}
      api_key_env: JUDGE_API_KEY
      model: ${JUDGE_MODEL}
      timeout_s: 60
      concurrency: 2
      roles: [judge]
  teacher: cloud_teacher
  judge:
    provider: cloud_judge
    kind: llm
    prompt_template: judges/llm_default.md
    temperature: 0.0
stages:
  - { id: ingest, kind: builtin }
  - { id: synthesize, kind: builtin, teacher: cloud_teacher, profile: default }
  - { id: render, kind: builtin }
  - { id: mix, kind: builtin, profile: default }
  - { id: train, kind: adapter, adapter: sft }
  - { id: eval, kind: builtin, judge: rule }
  - { id: gate, kind: builtin, gates: [pass_rate, format_rate] }
  - { id: report, kind: builtin }
gates:
  pass_rate: { metric: pass_rate, op: ">=", value: 0.85 }
  format_rate: { metric: format_rate, op: ">=", value: 0.98 }
data:
  format: jsonl
synthesize:
  enabled: true
  tasks_source: domain
  modes: [variant]
  rounds: 1
  per_task: 2
  sample: null
  budget: { max_calls: 200, max_tokens: 500000, concurrency: 4 }
  validators: [schema, dedupe, leak_check, no_new_facts]
  teacher: cloud_teacher
  out_mode: candidates
training:
  adapter: sft
  preset: qwen3.5-0.8b
  base_model: ${BASE_MODEL_PATH}
  params: { epochs: 10, lr: 2.0e-5, global_batch: 32, micro_batch: 8, max_len: 1024, seed: 42 }
  env: { DISTILL_TRAIN_EXTRA: "" }
eval:
  target: mock
  prompt_template_from: domain
  params: { temperature: 0.0, max_tokens: 256 }
inference:
  port: 8440
  control_port: 8443
  keys_path: ./config/keys.json
  cors_origins: ["http://localhost:8427"]
  lines:
    - name: default
      mode: mock
      model_name: my-model-v1
      prompt_template: "{query}"
      defaults: { temperature: 0.0, top_p: 1.0, max_tokens: 256, system_prompt: "" }
service:
  host: 127.0.0.1
  port: 8427
  static_dir: web/dist
"""


@pytest.fixture
def valid_config_text() -> str:
    return VALID_CONFIG


@pytest.fixture
def valid_config_file(tmp_path: Path) -> Path:
    path = tmp_path / "distill.yaml"
    path.write_text(VALID_CONFIG, encoding="utf-8")
    return path


def repo_root() -> Path:
    """Return the repository root from this test file's location."""
    return Path(__file__).resolve().parents[3]


TOY_PACK = repo_root() / "examples" / "toy-nlu"


TOY_CONFIG = """\
project: toy-demo
version: 1
paths:
  work_root: ./work
  domain_pack: {domain_pack}
stages:
  - {{ id: ingest, kind: builtin }}
  - {{ id: render, kind: builtin }}
  - {{ id: mix, kind: builtin }}
  - {{ id: train, kind: adapter, adapter: mock }}
  - {{ id: eval, kind: builtin, judge: rule }}
  - {{ id: gate, kind: builtin, gates: [pass_rate] }}
  - {{ id: report, kind: builtin }}
gates:
  pass_rate: {{ metric: pass_rate, op: ">=", value: 0.85 }}
data:
  format: jsonl
training:
  adapter: mock
  preset: qwen3.5-0.8b
  params: {{ epochs: 2, global_batch: 8, max_len: 64, seed: 7 }}
eval:
  target: mock
inference:
  lines:
    - name: default
      mode: mock
      model_name: toy-model
service:
  host: 127.0.0.1
  port: 8427
  static_dir: web/dist
"""


@pytest.fixture
def toy_pack() -> Path:
    return TOY_PACK


@pytest.fixture
def toy_project(tmp_path: Path) -> Path:
    """Write a distill.yaml pointing at the repository toy-nlu domain pack."""
    path = tmp_path / "distill.yaml"
    path.write_text(TOY_CONFIG.format(domain_pack=TOY_PACK), encoding="utf-8")
    return path


def make_domain_pack(
    root: Path,
    *,
    include_templates: bool = True,
    judge_name: str = "toy_nlu",
    intents: dict[str, dict[str, Any]] | None = None,
) -> Path:
    """Write a minimal, valid domain pack for tests and return its directory."""
    root.mkdir(parents=True, exist_ok=True)
    intent_map = intents or {
        "greet": {"slots": ["target"]},
        "leave": {"slots": []},
    }
    lines = [
        "id: test-pack",
        "name: Test pack",
        "prompt_template: templates.prompt",
        "judge: " + judge_name,
        "eval_suite: test-heldout",
        "intents:",
    ]
    for name, definition in intent_map.items():
        lines.append(f"  {name}:")
        slots = definition.get("slots", [])
        if slots:
            lines.append("    slots:")
            for slot in slots:
                lines.append(f"      - {slot}")
        else:
            lines.append("    slots: []")
    lines.extend(
        [
            "schema:",
            "  required: [text, intent, slots]",
            "  fields:",
            "    text: {type: string, required: true}",
            "    intent: {type: string, required: true}",
            "    slots: {type: object, required: true}",
        ]
    )
    (root / "domain.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if include_templates:
        (root / "templates.yaml").write_text(
            "chat:\n"
            "  - {role: system, content: 'Reply with JSON {intent, slots}.'}\n"
            '  - {role: user, content: "{text}"}\n'
            '  - {role: assistant, content: "{answer}"}\n'
            'prompt_template: "{text}"\n'
            "eval:\n"
            '  prompt_template: "{text}"\n'
            "inference:\n"
            '  prompt_template: "{text}"\n',
            encoding="utf-8",
        )
    judges = root / "judges"
    judges.mkdir(parents=True, exist_ok=True)
    (judges / f"{judge_name}.yaml").write_text(
        "name: " + judge_name + "\n"
        "extract: first_json\n"
        "fields:\n"
        "  intent: {kind: exact}\n"
        "  slots: {kind: slot_map}\n",
        encoding="utf-8",
    )
    return root


CHAT_COMPLETION = {
    "id": "chatcmpl-test",
    "object": "chat.completion",
    "model": "mock-model",
    "choices": [
        {
            "index": 0,
            "message": {"role": "assistant", "content": '{"intent": "chitchat", "slots": {}}'},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
}


def chat_completion(text: str, *, prompt_tokens: int = 11, completion_tokens: int = 7) -> dict:
    """Build a minimal OpenAI-compatible chat completion payload."""
    payload = json.loads(json.dumps(CHAT_COMPLETION))
    payload["choices"][0]["message"]["content"] = text
    payload["usage"] = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }
    return payload


class ProviderServer:
    """A loopback OpenAI-compatible HTTP server that records every request."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.responder: Any = None
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802 - http.server API
                self._serve()

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                self._serve()

            def _serve(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else None
                except ValueError:
                    body = raw.decode("utf-8", "replace")
                request = {
                    "method": self.command,
                    "path": self.path,
                    "headers": dict(self.headers),
                    "body": body,
                    "raw_body": raw.decode("utf-8", "replace"),
                }
                owner.requests.append(request)
                if owner.responder is None:
                    status, payload, headers = 200, CHAT_COMPLETION, {}
                else:
                    status, payload, headers = owner.responder(request)
                if isinstance(payload, str):
                    data = payload.encode("utf-8")
                    content_type = "text/plain"
                else:
                    data = json.dumps(payload).encode("utf-8")
                    content_type = "application/json"
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                for name, value in (headers or {}).items():
                    self.send_header(name, str(value))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args: Any) -> None:
                return

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    @property
    def calls(self) -> int:
        return len(self.requests)

    def last_json(self) -> Any:
        return self.requests[-1]["body"] if self.requests else None

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


@pytest.fixture
def provider_server() -> ProviderServer:
    server = ProviderServer()
    try:
        yield server
    finally:
        server.close()
