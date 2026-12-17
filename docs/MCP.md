# MCP — driving Distill Studio from an agent

For an agent user who wants the full workflow as tools instead of shell
commands, and for the person wiring a harness. The canonical tool schema and
the complete field reference live in `mcp/README.md` and `mcp/tools.json`; this
page is the user guide.

## Start the server

```sh
distill-studio mcp
```

The process speaks JSON-RPC 2.0 over stdio and prints only protocol frames on
stdout; diagnostics go to stderr. It imports no Python at startup and makes no
network calls until a tool asks it to. Register it in any harness that supports
stdio MCP servers:

```json
{
  "mcpServers": {
    "distill-studio": {
      "command": "distill-studio",
      "args": ["mcp"],
      "env": { "DISTILL_STUDIO_PYTHON": "/path/to/python" }
    }
  }
}
```

From a checkout, use the absolute path to `packages/cli/bin/distill-studio.js`
as `command`. Per-harness placement for Codex, Claude, WorkBuddy and DeepSeek is
in `docs/HARNESSES.md`.

### Claude Code

Claude Code accepts the same `mcpServers` object in a file passed with
`--mcp-config`, or in a project `.mcp.json` (it reports the server as
`connected`, `source: project`). A headless session can therefore be as short
as:

```sh
cat > mcp.json <<'EOF'
{
  "mcpServers": {
    "distill-studio": {
      "command": "distill-studio",
      "args": ["mcp"],
      "env": { "DISTILL_STUDIO_PYTHON": "/path/to/python" }
    }
  }
}
EOF
claude --mcp-config "$PWD/mcp.json" -p 'Create a toy project and run it.'
```

The tools appear as `mcp__distill-studio__ds_*`. Recent Claude Code versions
may defer them: `ToolSearch` with
`select:ds_status,ds_run,ds_report,...` loads their schemas before the first
call, and that is normal.

Tool visibility also depends on the model, not only on the MCP client. A local
gateway that routes one model alias to an agent runtime without MCP support can
show a connected server while exposing no `mcp__*` tools to that model. In the
live verification for this repository the default model did exactly that;
running the same session with `--model sonnet` exposed all 16 `ds_*` tools. If
a session says the server is connected but its tool list has no `mcp__*`
entries, switch models before concluding the server is broken.

`scripts/verify-harness-live.sh --live claude --mcp` exercises this path and
fails unless the transcript contains at least two distinct `ds_*` calls, so a
silent fallback to the CLI cannot pass.

## Transport

- JSON-RPC 2.0 over stdio, newline-delimited JSON or LSP-style
  `Content-Length` frames; a response uses the request's framing.
- Methods: `initialize`, `notifications/initialized`, `ping`, `tools/list`,
  `tools/call`.
- Errors use the JSON-RPC codes `-32700` (parse), `-32600` (invalid request),
  `-32601` (method not found) and `-32602` (invalid params: unknown tool,
  unknown or missing argument, wrong type, value outside an enum).
- `tools/call` returns
  `{"content":[{"type":"text","text":"<json>"}],"structuredContent":{...},"isError":<bool>}`;
  the text and structured content are the same envelope.

## Envelope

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

`ok` is true only when `exit_code` is 0. Exit codes are 0 ok, 1 execution
failure, 2 config/usage error, 3 gate not passed and 4 environment gap.
`error`, when not null, is `{code, message, hint, field_path, did_you_mean}`.
Every tool also accepts `cwd` and `config`; unknown arguments are rejected.

## The 16 tools

| Tool                 | CLI equivalent    | Purpose                                                    |
| -------------------- | ----------------- | ---------------------------------------------------------- |
| `ds_project_init`    | `init`            | Write a project configuration; refuses to overwrite.       |
| `ds_config_validate` | `validate`        | Validate config and domain pack.                           |
| `ds_doctor`          | `doctor`          | Environment self-check with a fix per item.                |
| `ds_models_list`     | `models list`     | List bundled presets.                                      |
| `ds_providers_check` | `providers check` | Probe configured providers.                                |
| `ds_synthesize`      | `synthesize`      | Teacher synthesis; refuses a real run without `yes: true`. |
| `ds_data_validate`   | `data validate`   | Read a source and report issues, writing nothing.          |
| `ds_data_freeze`     | `data freeze`     | Freeze a content-addressed data version.                   |
| `ds_train`           | `train`           | Plan (`dry_run`) or run the training stage.                |
| `ds_eval`            | `eval`            | Run the evaluation stage.                                  |
| `ds_gate`            | `gate`            | Re-evaluate gates for a run.                               |
| `ds_report`          | `report`          | Rebuild `REPORT.md` and `report.json`.                     |
| `ds_run`             | `run`             | Run the pipeline; `created_by` defaults to `agent`.        |
| `ds_status`          | `status`          | Read-only project summary.                                 |
| `ds_serve_info`      | —                 | Read-only service and port reachability summary.           |
| `ds_gateway_action`  | —                 | Ask the Studio to switch, reload or auto-update a line.    |

The tools share the CLI command layer, so a change in behaviour does not fork
between the two surfaces.

## `ds_serve_info`

Read-only; starts nothing. Probes `service.host:service.port` and the gateway
over loopback with a short timeout.

| Field                                                                                                      | Meaning                            |
| ---------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| `config_path`, `config_found`, `project`                                                                   | Resolved configuration.            |
| `work_root`, `work_root_path`, `work_root_exists`                                                          | Work root state.                   |
| `state_store`, `data_versions`, `latest_runs`                                                              | Lineage summary (up to five runs). |
| `service.host`, `service.port`, `service.base_url`, `service.reachable`, `service.health`, `service.error` | Studio reachability.               |
| `gateway.base_url`, `gateway.reachable`, `gateway.health`, `gateway.error`                                 | Gateway reachability.              |

A missing or unreadable config returns `config_not_found`/`invalid_value` with
exit 2 rather than a partial summary.

## `ds_gateway_action`

Arguments: `action` (`switch`, `reload`, `auto-update`), `line`, plus
`candidate` or `path` for `switch` and `enabled` for `auto-update`.

- It never accepts an admin key; an `admin_key` argument is rejected by schema
  validation. The Studio proxy reads the key from its own `keys.json`.
- Requests go to the Studio API, not the gateway:
  `POST /api/inference/lines/<line>/{switch|reload|auto-update}`.
- `DISTILL_API_TOKEN`, when set in the server environment, is sent as a bearer
  token so a protected Studio accepts the call.

Success `data` carries `action`, `line`, `request_url`, `studio_status` and the
gateway body. Failures use `invalid_arguments` (2), `config_not_found` (2),
`studio_unreachable` (4) or the forwarded gateway code.

## Example dialogue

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
      ← ok=true, data.verdict="pass", artifact_paths=[.../REPORT.md, .../report.json]

agent → ds_report {"cwd": "demo"}
      ← ok=true, artifact_paths=[.../REPORT.md, .../report.json]

agent → ds_serve_info {"cwd": "demo"}
      ← ok=true, data.service.reachable=false, data.gateway.reachable=false

agent → ds_gateway_action {"cwd": "demo", "action": "reload", "line": "default"}
      ← ok=false, exit_code=4, error.code=studio_unreachable, next=["distill-studio serve"]
```

The `--from render` bound is deliberate: teacher synthesis is off by default, so
a run from `ingest` stops at `synthesize`. Start at `render` when the teacher is
not used.

## Where to look next

- `mcp/README.md` — the complete tool and field reference.
- `mcp/tools.json` — the canonical schema; the CLI ships a byte-identical copy
  and a test fails if the two drift.
- `docs/HARNESSES.md` — installing the skill and guidance block per harness.
- `docs/API.md` — the Studio routes the gateway tools call.
