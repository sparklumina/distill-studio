# Distill Studio MCP server

`distill-studio mcp` is a Model Context Protocol server over stdio. It is a pure
Node process: no external network, no Python import at startup, and stdout
carries only JSON-RPC 2.0 frames. The only network activity is loopback
health/action traffic from `ds_serve_info` and `ds_gateway_action` to the local
Studio and gateway ports. Diagnostics, if any, go to stderr.

```sh
distill-studio mcp        # or: node packages/cli/bin/distill-studio.js mcp
```

## Transport and protocol

- JSON-RPC 2.0 over stdio.
- Two framings are accepted: newline-delimited JSON, and LSP-style
  `Content-Length: <bytes>\r\n\r\n<json>`. A response uses the framing of its
  request.
- Methods: `initialize`, `notifications/initialized`, `ping`, `tools/list`,
  `tools/call`.
- Errors: `-32700` parse error, `-32600` invalid request, `-32601` method not
  found, `-32602` invalid params (unknown tool, unknown or missing argument,
  wrong type, value outside an enum).
- `tools/call` returns
  `{"content":[{"type":"text","text":"<json envelope>"}],"structuredContent":{...},"isError":<bool>}`
  where the text content and `structuredContent` are the same unified envelope.

## Unified envelope

Every tool result is one object:

```json
{
  "ok": true,
  "exit_code": 0,
  "command": "status",
  "message": "Project demo (work root: /path/work).",
  "next": ["Run `distill-studio run` to add another run."],
  "artifact_paths": [],
  "error": null,
  "data": {}
}
```

| Field | Meaning |
| --- | --- |
| `ok` | `true` only when `exit_code` is 0 (a gate failure is `exit_code: 3`). |
| `exit_code` | The CLI exit code: 0 ok, 1 failed, 2 config/usage, 3 gate failed, 4 environment gap. |
| `command` | The CLI command that produced the result (`init`, `run`, `serve_info`, ...). |
| `message` | One-line human summary. On failure it is `"<code>: <message>"`. |
| `next` | Suggested follow-up commands, safe to show to a user. |
| `artifact_paths` | Absolute paths written by the command. |
| `error` | `null`, or `{code, message, hint, field_path, did_you_mean}`. |
| `data` | The command payload; shape follows the CLI `--json` output. |

`optional` tool arguments mirror the CLI flags. Every tool also accepts `cwd`
(a directory to run in, default the server's working directory) and `config`
(a `distill.yaml` path relative to `cwd`). Unknown arguments are rejected, so
no undeclared field can reach a command.

## Tools

The canonical schema is `mcp/tools.json`. The CLI package ships a
byte-identical copy at `packages/cli/src/mcp/tools.json` (the npm tarball
contains `src/` but not `mcp/`); a test fails if the two drift, exactly like the
preset catalogue. `tools/list` returns the packaged file verbatim, and
`packages/cli/test/mcp.test.js` asserts both the copy and the response match the
canonical file.

| Tool | CLI | Purpose |
| --- | --- | --- |
| `ds_project_init` | `init` | Write `distill.yaml`; refuses to overwrite. |
| `ds_config_validate` | `validate` | Validate config and domain pack. |
| `ds_doctor` | `doctor` | Environment self-check with a fix per item. |
| `ds_models_list` | `models list` | List bundled presets. |
| `ds_providers_check` | `providers check` | Probe each configured provider. |
| `ds_synthesize` | `synthesize` | Teacher synthesis; requires `yes: true` unless `dry_run`. |
| `ds_data_validate` | `data validate` | Read a source, report issues, write nothing. |
| `ds_data_freeze` | `data freeze` | Freeze a content-addressed data version. |
| `ds_train` | `train` | Plan (`dry_run`) or run the training stage. |
| `ds_eval` | `eval` | Run the evaluation stage. |
| `ds_gate` | `gate` | Re-evaluate gates. |
| `ds_report` | `report` | Rebuild `REPORT.md` and `report.json`. |
| `ds_run` | `run` | Run the pipeline; `created_by` defaults to `agent`. |
| `ds_status` | `status` | Read-only project summary. |
| `ds_serve_info` | — | Read-only service/port/reachability summary. |
| `ds_gateway_action` | — | Ask the Studio to switch, reload or auto-update a line. |

The CLI is the implementation: each tool builds an argv and calls the same
`run(argv, io)` entry point with `--json`, then normalises the envelope. The
`ds_serve_info` and `ds_gateway_action` tools have no CLI counterpart; they read
the config and call the local Studio API over loopback.

### `ds_synthesize` confirmation

A non-dry-run call without `yes: true` is refused before anything runs:

```json
{"ok": false, "exit_code": 2,
 "error": {"code": "confirmation_required", "message": "Refusing a real synthesis run without explicit consent.", "hint": "Set `yes: true` to allow teacher calls, or use `dry_run: true` to estimate first.", "field_path": null, "did_you_mean": null},
 "next": ["Call `ds_synthesize` with `dry_run: true` to estimate calls and tokens.", "..."]}
```

## `ds_serve_info` fields

Read-only; starts nothing. Both probes run against loopback with a short
timeout (`timeout_s`, default 0.75, clamped to 0.1–5).

| Field | Type | Meaning |
| --- | --- | --- |
| `config_path` | string | Absolute configuration path. |
| `config_found` | boolean | Always `true` on success. |
| `project` | string \| null | `project` from the config. |
| `work_root` / `work_root_path` / `work_root_exists` | string / string / boolean | Configured work root. |
| `state_store` | `"sqlite"` \| `"unavailable"` | Whether `work_root/state.sqlite` is readable. |
| `data_versions` | integer | Frozen data versions (0 when unavailable). |
| `latest_runs` | array | Up to five `{id, status, verdict, started_at, data_version}`. |
| `service.host` / `service.port` / `service.base_url` | string / integer / string | Studio API location. |
| `service.reachable` | boolean | `GET /api/health` answered 200. |
| `service.health` | object \| null | The health payload when reachable. |
| `service.error` | string \| null | Transport error code (`ECONNREFUSED`, `timeout`, ...). |
| `gateway.base_url` | string | `http://127.0.0.1:<inference.port>`. |
| `gateway.reachable` | boolean | `GET /health` on the gateway answered 200. |
| `gateway.health` | object \| null | The gateway health payload. |
| `gateway.error` | string \| null | Transport error code. |

A missing or unreadable config returns `config_not_found` / `invalid_value`
with `exit_code: 2` instead of a partial summary.

## `ds_gateway_action` fields and rules

Arguments: `action` (`switch` \| `reload` \| `auto-update`), `line`, plus
`candidate` for `switch` and `enabled` for `auto-update`.

- The tool **never accepts or stores an admin key**. Any `admin_key` argument is
  rejected by schema validation (`-32602`). The Studio proxy reads the key from
  its own `keys.json`; the MCP process never sees it.
- Requests go to the Studio API, not the gateway:
  `POST /api/inference/lines/<line>/{switch|reload|auto-update}`.
- If `DISTILL_API_TOKEN` is set in the server environment, it is sent as a
  bearer token so a protected Studio accepts the call.

Success `data`:

| Field | Meaning |
| --- | --- |
| `action` | `switch`, `reload` or `auto-update`. |
| `line` | Line name. |
| `request_url` | The Studio URL that was called. |
| `studio_status` | HTTP status from the Studio. |
| `gateway` | The gateway's response body (line state after the action). |

Failures:

| Code | `exit_code` | When |
| --- | --- | --- |
| `invalid_arguments` | 2 | `switch` without `candidate`/`path`, `auto-update` without `enabled`, invalid line name. |
| `config_not_found` | 2 | No `distill.yaml` at the resolved path. |
| `studio_unreachable` | 4 | Connection refused or timeout; `next` suggests `distill-studio serve`. |
| gateway error code | 2/4/1 | The Studio forwarded a gateway error (400/404 → 2, 503 → 4, otherwise 1). |

## Example dialogue flow

```text
user: Set up a toy distillation demo in ./demo and show me the report.

agent → ds_status {"cwd": "demo"}
      ← ok=false, error.code=config_not_found, next=["distill-studio init"]

agent → ds_project_init {"cwd": "demo"}
      ← ok=true, artifact_paths=["/abs/demo/distill.yaml"]

agent → ds_config_validate {"cwd": "demo"}
      ← ok=true

agent → ds_doctor {"cwd": "demo"}
      ← ok=true, data.items[].status

agent → ds_data_freeze {"cwd": "demo", "name": "toy", "source": "template:toy-nlu"}
      ← ok=true, data.id=<data version>

agent → ds_run {"cwd": "demo", "from": "render", "to": "report", "created_by": "agent"}
      ← ok=true, data.verdict="pass", artifact_paths=[.../report.json, .../REPORT.md]

agent → ds_report {"cwd": "demo"}
      ← ok=true, artifact_paths=[.../REPORT.md, .../report.json]

agent → ds_serve_info {"cwd": "demo"}
      ← ok=true, data.service.reachable=false, data.gateway.reachable=false

agent → ds_gateway_action {"cwd": "demo", "action": "reload", "line": "default"}
      ← ok=false, exit_code=4, error.code=studio_unreachable, next=["distill-studio serve"]
```

The `--from render` bound is deliberate: the `minimal` template lists the
`synthesize` stage but teacher synthesis is disabled by default, so a full run
from `ingest` stops there. Start at `render` when the teacher is not used.

## Wiring a harness

The same JSON works for any harness that supports stdio MCP servers:

```json
{
  "mcpServers": {
    "distill-studio": {
      "command": "distill-studio",
      "args": ["mcp"]
    }
  }
}
```

Use `packages/cli/bin/distill-studio.js` as `command` with `"args": ["mcp"]` when
running from a checkout. Per-harness steps live in `docs/HARNESSES.md`; the
installer (`distill-studio skills install`, `distill-studio agent-setup`) writes
the skill and guidance blocks.

## Tests

```sh
npm test --workspace distill-studio
```

`packages/cli/test/mcp.test.js` spawns the real binary and covers handshake,
`tools/list` parity with `tools.json`, both framings, stdout purity, argument
validation, the synthesis guard, unreachable-Studio handling, and a mock
end-to-end run when a pipeline interpreter is available.
