# Inference gateway and vLLM supervisor

One FastAPI process that serves every inference line of a project: a `mock`
line for tests, an `openai_proxy` line that forwards to a user-owned endpoint,
and `vllm` lines whose processes this package starts, watches and replaces.
The public surface is an OpenAI-compatible subset plus an admin API for
switching checkpoints.

The gateway has no import-time side effects: no network calls, no process
spawns, no writes outside `paths.work_root`. Configuration is read once at
startup; keys are hot-reloaded from disk.

## Start

```sh
# create the key file (printed once, mode 0600) and exit
distill-studio-gateway -c distill.yaml --init-keys

# serve: gateway on inference.port, supervisor control on inference.control_port
distill-studio-gateway -c distill.yaml
# equivalent module form
python -m distill_studio_server.inference -c distill.yaml
```

Flags:

| Flag | Meaning |
| --- | --- |
| `-c`, `--config` | config path (default `distill.yaml`) |
| `--port` | gateway port override |
| `--control-port` | supervisor control port override |
| `--host` | bind host; default `127.0.0.1` (also `DISTILL_GATEWAY_HOST`) |
| `--init-keys` | write the key file, print the keys once, exit |
| `--apply` | with `--init-keys`: overwrite and back up the existing file |
| `--json` | with `--init-keys`: emit a JSON envelope |
| `--no-supervisor` | do not manage vLLM processes or start the control port |
| `--log-level` | uvicorn log level |

Exit codes: `0` ok, `1` key file could not be written, `2` config or usage
problem. The **control port is always loopback**; `--host` changes the gateway
bind only.

Environment variables:

| Name | Default | Meaning |
| --- | --- | --- |
| `DISTILL_GATEWAY_HOST` | `127.0.0.1` | gateway bind host |
| `DISTILL_GATEWAY_UPSTREAM_TIMEOUT_S` | `60` | upstream timeout for proxy/vllm lines |
| `VLLM_BIN` | `vllm` | engine executable (path or `PATH` name) |
| `VLLM_WARMUP_TIMEOUT_S` | `120` | how long `/v1/models` may take to answer |
| `SUPERVISOR_INTERVAL_S` | `5` | sweep interval |
| `SUPERVISOR_STOP_GRACE_S` | `10` | SIGTERM grace before SIGKILL |
| `SUPERVISOR_ORPHAN_GRACE_S` | `2` | grace for the env-marker orphan scan |
| `SUPERVISOR_GPU_RELEASE_TIMEOUT_S` | `15` | how long the GPU gate waits |

The upstream API key itself is never read from the config: a proxy line names
an environment variable (`api_key_env`) and the value is read per request. It
is sent as `Authorization: Bearer <key>` and never logged or echoed in errors;
failures name the variable, not the value.

## Configuration

Only `project`, `paths.work_root` and `inference` are read; other top-level
sections are ignored, and unknown keys inside `inference` are rejected.
Relative paths resolve against the directory holding the config file.

```yaml
project: demo
paths: { work_root: ./work }
inference:
  port: 8440
  control_port: 8443
  keys_path: ./config/keys.json
  cors_origins: [http://127.0.0.1:8427, http://localhost:8427]
  lines:
    - name: local
      mode: vllm                  # mock | openai_proxy | vllm
      model_name: my-model-v1
      vllm_port: 8000
      ckpt_root: ./ckpts
      gpu: 0
      vllm_args: { dtype: bfloat16, max_model_len: 4096 }
      defaults: { temperature: 0.0, top_p: 1.0, max_tokens: 256, system_prompt: "" }
    - name: teacher
      mode: openai_proxy
      model_name: teacher-v1
      base_url: https://api.example.com/v1
      model: teacher-model
      api_key_env: TEACHER_API_KEY
```

Strict YAML: duplicate keys are an error. `prompt_template` is rendered for
`/v1/infer` with a literal `{query}` replacement (never `str.format`), so a
template containing braces is safe.

## Authentication and scopes

Keys live in `keys_path` as `{"keys": [{"name", "key", "scopes"}]}`. Accepted
headers: `Authorization: Bearer <key>` or `X-API-Key: <key>`. Comparison is
constant time. `--init-keys` writes one `infer` key and one `admin` key with
mode `0600` via a temporary file and an atomic rename; an existing file needs
`--apply`, and the previous file is kept as `<name>.bak-<UTC>`.

The file is hot-reloaded on `(mtime_ns, size)`. A corrupt or partial file keeps
the last good key set (and records `last_error`); a deleted file means zero
keys. Deleting the file therefore locks the gateway rather than opening it.

- `infer` scope: `/v1/models`, `/v1/infer`, `/v1/chat/completions`.
- `admin` scope: `/v1/admin/*`.
- `/health` needs no key (it exposes no secrets or prompts).

## HTTP contract

Every `/v1` response carries `X-Request-Id`. A caller-supplied id is echoed
only when it matches `^[A-Za-z0-9._-]{1,64}$`; otherwise a fresh
`req-<16 hex>` is returned.

Errors always use one envelope:

```json
{"error": {"code": "invalid_value", "message": "...", "hint": "...", "field_path": "line"},
 "request_id": "req-0123456789abcdef"}
```

| Code | HTTP | When |
| --- | --- | --- |
| `invalid_value` | 400 | bad JSON, bad field, unknown line, unknown model, traversal attempt, 405 |
| `unauthorized` | 401 | missing, unknown or non-ASCII key |
| `forbidden` | 403 | key lacks the scope |
| `not_found` | 404 | unknown path |
| `rate_limited` | 429 | the upstream answered 429 |
| `engine_failed` | 500 | engine/upstream 5xx, rollback failure |
| `upstream_auth` | 502 | upstream rejected the credential, or `api_key_env` is unset |
| `line_unavailable` | 503 | the line is not online, or no supervisor for a vllm switch |
| `upstream_timeout` | 504 | upstream did not answer inside the timeout |

`/health` → `{"status": "ok", "version", "lines": [...]}`. Each line reports
`name`, `mode`, `status`, `model`, `model_name`, `sha`, `ckpt_path`,
`pointer_source`, `gpu`, `port`, `base_url` (credentials stripped), `detail`,
`last_error`, `auto_update`, `last_switch_at`, `candidates_count`, `active`.

`GET /v1/models` → OpenAI-shaped `{"object": "list", "data": [{"id", "meta"}]}`.

`POST /v1/infer` takes `{"line"?, "input", "model"?, ...sampling}` and returns
`{"output", "meta"}`; `output` is a string for proxy/vllm lines and a JSON
object for a `mock` line. `meta` carries `line`, `model`, `sha`, `ckpt_path`,
`pointer_source`, `prompt_tokens`, `completion_tokens`, `finish_reason`,
`sampling`, `ttft_ms`, `total_ms`.

`POST /v1/chat/completions` takes `{"line"?, "model", "messages", "stream"?,
...sampling}` and answers with a chat completion object (plus the same `meta`).
With `stream: true` it emits SSE chunks, one final chunk carrying `usage` and
`meta`, then `data: [DONE]`. The first upstream event is pulled before the
response opens, so an authentication or timeout failure still arrives as a
JSON error envelope. A failure after the stream started ends the stream
instead of faking completion: the last frame is `{"error": {...},
"request_id": ...}`, followed by `data: [DONE]`, with no `finish_reason:
"stop"` usage/meta frame.

Admin endpoints (scope `admin`):

- `POST /v1/admin/switch` `{"line", "path"|"candidate"}` — switch a vllm line
  to a checkpoint inside its `ckpt_root` and roll back on failure. A rejected
  path is `400 invalid_value` with `field_path: "path"`; a failed engine is
  `500 engine_failed` with `rolled_back` and `previous`.
- `POST /v1/admin/reload` `{"line"}` — re-read the config, restart from the
  pointer, and repoint the key store at the new `inference.keys_path`. Changed
  `cors_origins` still need a restart: the CORS middleware cannot be swapped on
  a running app.
- `POST /v1/admin/auto-update` `{"line", "enabled"}` — follow the newest
  candidate.
- `GET /v1/admin/status` — the supervisor snapshot.

CORS uses `inference.cors_origins`; `allow_credentials` is always `false`, so a
wildcard origin cannot be combined with cookies. The default origins are the
two addresses a local Studio session is served from:

```yaml
cors_origins: [http://127.0.0.1:8427, http://localhost:8427]
```

## Same-origin proxy for the Studio browser app

The Playground does not call the gateway cross-origin. The Studio server owns
two passthrough routes and the browser uses them with its own origin:

| Studio route | Forwards to |
| --- | --- |
| `POST /api/inference/proxy/v1/infer` | `POST /v1/infer` |
| `POST /api/inference/proxy/v1/chat/completions` | `POST /v1/chat/completions` |

Rules the proxy keeps:

- Only those two exact paths exist. `/v1/admin/*`, `/v1/models` and any
  path that normalises elsewhere (`../admin`) are never forwarded; they answer
  `404`/`405` from the Studio app itself.
- The request body is forwarded byte-for-byte. Only `Authorization`,
  `X-API-Key`, `Content-Type`, `Accept` and `X-Request-Id` are passed on;
  Studio cookies and other headers stay behind.
- The gateway's status code, JSON body and `X-Request-Id` come back unchanged,
  so a `401`/`403`/`422`/`500` envelope reaches the browser exactly as the
  gateway produced it.
- An unreachable gateway becomes `502 gateway_unreachable` with a hint that
  names the gateway, not the key. The request timeout defaults to 120 seconds
  and can be changed with `DISTILL_STUDIO_PROXY_TIMEOUT_S`.
- The Studio authorizer still runs first when `DISTILL_API_TOKEN` is set. The
  Studio token and the gateway key are different credentials: keep the Studio
  token on a header the proxy does not forward (`X-API-Token` works) and send
  the infer key as `Authorization: Bearer <key>` or `X-API-Key`. When no Studio
  token is configured — the default — only the infer key is required. Neither
  value is logged.

Direct cross-origin calls still work when the page is served from one of the
default origins; the bundled UI uses the proxy by default.

## Checkpoints, pointer and state files

Per line, under `<work_root>/inference/<line>/`:

- `pointer.json` — `{"ckpt_path", "sha", "source", "ts", "model"}` where
  `source` is `initial`, `manual` or `auto-update`. It is the single source of
  truth for what the line should serve; the gateway and the supervisor both
  follow it.
- `state.json` — the supervisor's last view (status, pid, pgid, pointer,
  restart count, backoff, `last_error`, `auto_update`, `detail`).
- `auto-update.json` — `{"enabled": bool, "updated_at"}`.
- `vllm.log` — stdout/stderr of the engine, appended.

All JSON writes go through a temporary file in the same directory and
`os.replace`, so a reader never sees a partial document.

Candidate scan (`ckpt_root`): immediate subdirectories only; names starting
with `.` or looking temporary (`*.tmp`, `*.part`, `tmp-*`, `*-tmp`) are
skipped; a subdirectory counts as `<subdir>/ckpt` when that nested directory
is a usable checkpoint, else `<subdir>` itself. A usable checkpoint has
`config.json` plus at least one weight file. Symlinks resolving outside
`ckpt_root` are rejected. Ordering is by directory mtime descending, then name.

`POST /v1/admin/switch` accepts a candidate name (`run-123`), a nested relative
path (`run-123/ckpt`) or an absolute path inside `ckpt_root`. Every form is
resolved to the directory that actually holds the files, so the response (and
`pointer.json`) carry that directory in `ckpt_path` and its fingerprint in
`sha`. Names and paths resolving outside `ckpt_root`, including through a
symlink or `..`, are rejected with `400 invalid_value`.

`sha` is a fingerprint, not a weight hash: sha256 over the sorted
`relative/path\0size` of every visible file, plus the bytes of `config.json`.
It is stable for a moved directory and changes when files are added, removed
or resized. Timestamps and a `sha.txt` shipped beside the weights are ignored,
so the value is directly comparable with the studio API's candidates listing:
`GET /api/inference/lines/{name}/candidates` reports the same `sha` and the
actual checkpoint `path`, and marks `is_current` by that sha or by
`/health.ckpt_path`. When the gateway is unreachable every candidate reports
`is_current: false`.

## Supervisor behaviour

One worker thread per gateway process. Each vllm line is launched as
`vllm serve <ckpt> --port <vllm_port> --host 127.0.0.1 --served-model-name
<model_name>` plus `vllm_args` (snake_case keys become kebab-case flags, booleans
become bare flags, lists repeat the flag). Port, host and served model name are
reserved and cannot be overridden by `vllm_args`. `gpu` sets
`CUDA_VISIBLE_DEVICES`.

- **Process group.** Every engine starts with `start_new_session=True`; stop
  signals the group (SIGTERM, grace, then SIGKILL), so a shell wrapper cannot
  leave the real engine behind.
- **Pointer containment.** Before every launch the pointer's `ckpt_path` is
  resolved (symlinks included) and must be `ckpt_root` itself or inside it.
  `pointer.json` is operator-writable, so a path outside the root sets status
  `error` with `last_error: pointer_outside_ckpt_root` and no child is started.
- **Warmup.** The line is `online` only after `/v1/models` answers with a
  `root` whose realpath equals the pointer's checkpoint. A mismatch is
  `root_mismatch` and the line stays in `error`. Warmup polls the child, so an
  engine that dies at startup fails immediately instead of waiting out the
  timeout.
- **Orphans.** After the group is gone, a scan looks for processes carrying
  `DISTILL_LINE=<line>` and `DISTILL_SUPERVISOR_PID=<pid>` in their
  environment (Linux `/proc`, macOS `ps eww`) and reaps them with the same
  SIGTERM/SIGKILL escalation. A `DISTILL_LINE` match is enough. The
  supervisor-pid marker is only honoured for a true orphan, meaning the parent
  is gone (`ppid == 1` or the parent is absent from the process table): lines
  share one supervisor, so a live engine child of another line carries the same
  supervisor pid and must survive. PIDs of lines owned by another gateway
  process are excluded, and a live PID is only treated as ours when a marker
  matches, so a recycled PID can never be killed.
- **GPU gate.** With `gpu` set, the supervisor waits until no process of the
  stopped line holds a GPU context (`nvidia-smi` compute apps) before the next
  launch. Missing `nvidia-smi` is recorded as `gpu_gate=nvidia_smi_unavailable`
  and does not block; a timeout is `gpu_gate=gpu_release_timeout` and sets
  `last_error`.
- **Self-heal.** An unexpected exit bumps `restart_count`, sets
  `last_error: process_exited` and restarts after an exponential backoff that
  doubles from 1 s and saturates at 60 s on every path. A successful start
  resets the backoff.
- **Auto-update.** When enabled, the sweep switches to the newest candidate
  only; it never compares "first different", so two recent checkpoints cannot
  cause a flip-flop. A failed switch restores the previous pointer and
  relaunches the previous checkpoint immediately, exactly like a manual
  rollback; only if that relaunch also fails does the line stay in `error`
  (`auto_update_rollback_failed`).
- **Rollback.** A failed manual switch rewrites the previous `pointer.json`
  byte-for-byte and relaunches the previous checkpoint; if that also fails the
  line is `error` with `rollback_failed`.

The control port answers `GET /status` (the supervisor snapshot) and
`POST /control/shutdown` (stop the gateway). It has **no authentication** and
is bound to `127.0.0.1` only. Do not proxy it, expose it, or reuse its port for
anything else.

## Adapters

`line.mode` selects a registered adapter factory. Three are built in; a plugin
can register another with the entry-point group
`distill_studio.inference_adapter` (or `register_inference_adapter(name,
factory)` before `create_app`). A factory takes the `LineConfig` and returns an
object with `health()`, `list_models()`, `chat(payload)`, `switch(path)`,
`complete(messages, sampling)` and `stream(messages, sampling)`.

- `mock`: deterministic and network-free. `/v1/infer` returns
  `{"echo": <input>, "line": <name>, "model": <model>}`; chat returns
  `mock response from <model> (line <name>): <last user content[:120]>`;
  streaming yields word chunks. Tokens are estimated as `ceil(len/4)`.
- `openai_proxy`: forwards `messages` and sampling to
  `<base_url>/v1/chat/completions` (a `base_url` already ending in `/v1` is not
  doubled). Upstream 401/403 map to `502 upstream_auth`, 429 to `429
  rate_limited`, other 5xx to `500 engine_failed`. The upstream `usage`
  is passed through in `meta`.
- `vllm`: the same forwarding code against `http://127.0.0.1:<vllm_port>`,
  with the pointer's model as the upstream model.

Timeout precedence for one request: the line's `timeout_s` (published in the
config schema), then `DISTILL_GATEWAY_UPSTREAM_TIMEOUT_S`, then 60 s.

## Known limitations

- `POST /v1/admin/reload` repoints the key store but cannot replace CORS
  middleware; a changed `inference.cors_origins` needs a gateway restart.
- The `sha` fingerprint tracks names and sizes, not file contents; two
  checkpoints with identical layout and `config.json` are indistinguishable.
- The GPU gate depends on `nvidia-smi`; on other devices it reports
  `nvidia_smi_unavailable` and proceeds.
- The control port is unauthenticated by design for local use.
- Only `mode: vllm` lines are supervised; `mock` and `openai_proxy` cannot be
  switched to a checkpoint.
- `/v1/chat/completions` supports `messages` with string `content` only (no
  multimodal parts, tools or function calling yet).
