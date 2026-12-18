# distill-studio (CLI)

Command line interface for Distill Studio: validate a `distill.yaml`, freeze a
data version, run the pipeline stages, check the local environment, browse the
bundled model presets and see the download commands for their weights. Every
command is non-interactive — nothing prompts, nothing reads stdin — so humans,
scripts and agents drive it the same way.

## Usage

Install it from the release assets with
`npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz`
followed by `export PATH="$HOME/.local/bin:$PATH"` — no administrator rights
needed; plain `npm install -g` works when your npm global directory is
user-writable — or with `npm install -g distill-studio` once the package is
published on npm. Installing fetches the declared dependencies (`yaml` and, for
`@sparklumina/distill-studio`, `react`, `react-dom`, `react-router-dom`) once;
after that the CLI runs offline. Inside this repository the `npx --no-install`
form below uses the workspace copy.

```sh
npx --no-install distill-studio --version
npx --no-install distill-studio --help
npx --no-install distill-studio validate ./distill.yaml --json
npx --no-install distill-studio data freeze --name toy-v1 --source template:toy-nlu
npx --no-install distill-studio run --run-id first-run
```

Global options may appear anywhere in argv:

| Option              | Meaning                                                          |
| ------------------- | ---------------------------------------------------------------- |
| `--json`            | print exactly one JSON envelope on stdout; logs go to stderr     |
| `-c, --config PATH` | configuration file (default: `<cwd>/distill.yaml`)               |
| `-v, --version`     | print the version and exit                                       |
| `-h, --help`        | print help and exit                                               |

## Commands

| Command                                                                         | Engine | What it does |
| ------------------------------------------------------------------------------- | ------ | ------------ |
| `init [dir] [--template <id>] [--preset <id>] [--dry-run]`                      | Node   | Write a project. `minimal` (the default) writes one `distill.yaml`; the other three copy a full template and rewrite the project name and preset. Nothing existing is ever touched (`file_exists`). |
| `validate [path]`                                                               | Python | Validate a configuration file or a project directory. |
| `config check [path] [--export-schema [<path>]]`                                 | Python | Validate, and optionally write the JSON Schema. |
| `data validate [--source <source>] [--schema <json-or-path>]`                      | Python | Read a data source and report every issue; writes nothing. `--schema` overlays the domain pack's field contract for this check. |
| `data freeze --name <name> [--source <source>] [--include-warnings] [--ignore-errors]` | Python | Freeze one content-addressed data version under the work root. |
| `run [--from] [--to] [--run-id] [--data-version] [--adapter] [--preset] [--created-by]` | Python | Execute the configured stages and write the report. With an existing `--run-id` and both `--from` and `--to`, resume that run over the named stage range. |
| `train [--run <id>] [--adapter] [--preset] [--data-version] [--dry-run]`          | Python | Run (or plan) the training stage against the latest or named run. |
| `eval [--run <id>] [--target <target>] [--data-version <id>]`                    | Python | Run the evaluation stage. |
| `gate [--run <id>]`                                                             | Python | Re-evaluate the gates for a run. |
| `report [--run <id>]`                                                           | Python | Rebuild `REPORT.md` and `report.json`. |
| `serve [--apply] [--port <port>] [--static-dir <dir>] [-c config]`               | Python | Hand the command to `distill_studio_server.cli serve`. Without `--static-dir`, the CLI finds an installed `@sparklumina/distill-studio` and lets the server host its `dist/`. |
| `gateway [--apply] [--port <port>] [-c config]`                                  | Python | Hand the command to `distill_studio_server.cli gateway`. |
| `mcp`                                                                            | Node   | JSON-RPC 2.0 MCP server over stdio with 16 `ds_*` tools. See `mcp/README.md`. |
| `skills install --for <codex\|claude\|workbuddy\|deepseek\|all\|generic> [--project] [--dry-run]` | Node   | Install the skill/guidance block for a harness. Idempotent; never overwrites foreign files. |
| `agent-setup --for <codex\|claude\|workbuddy\|deepseek\|all> [--project] [--dry-run]` | Node   | Convenience entry: `--for all` writes the Codex block and the Claude skill. |
| `models list`                                                                   | Node   | List the eight bundled model presets. |
| `models download-guide <id> [-c config]`                                         | Node   | Print download commands for one preset; prints and checks only. |
| `doctor [-c config]`                                                            | Node   | Environment self-check with a copy-paste fix per item. |
| `status [-c config]`                                                            | Node   | Project summary; reads `work_root/state.sqlite` when the pipeline has run. |

Template discovery checks `DISTILL_STUDIO_TEMPLATES_DIR`, then the bundled
`presets/templates/` copies, then a repository's `templates/` (found through
`DISTILL_STUDIO_REPO_ROOT` or by walking up from the package). Full templates
require a new or empty target and copy `domain/`, test data, README and
`.gitignore`; `--preset` rewrites only `training.preset`. `--dry-run` lists
every path without writing. The bundled copies store `.gitignore` as `gitignore`
(npm never publishes dotfiles) and rename it while copying.

Engine commands are dispatched to `python -m distill_studio_pipeline.cli` so the
Python package is the single source of truth; the envelope and exit code pass
through unchanged. The interpreter is resolved from `DISTILL_STUDIO_PYTHON`,
then `python3`, then `python`.

`run` forwards `--from`, `--to`, `--run-id`, `--data-version`, `--adapter`,
`--preset` and `--created-by` verbatim. When `--run-id` names an existing run
and both bounds are present, the engine replays only that stage range, keeps
the other stage rows and artifacts, and updates the run row before returning
the usual exit code (0 success, 3 gate not passed, 1 execution failure). Without
both bounds the existing id is still refused with `file_exists`.

`status` asks the engine to validate the configuration, and only falls back to
a Node-side structural check when no usable interpreter is available. When
`work_root/state.sqlite` exists, `status` reads it read-only (in a short-lived
child process, because `node:sqlite` is still flagged as experimental) and
reports `state_store: "sqlite"` with the five latest runs
(`{id, status, verdict, started_at, data_version}`) and the data-version count.
Without the database it keeps `state_store: "unavailable"` and `runs: []`.

`serve` and `gateway` are thin forwards to the server package. The CLI checks that
`distill_studio_server` is importable and exits 4 with `env_server_missing` when
it is not, pointing at `pip install distill-studio-server` (or
`pip install -e ./packages/server`). Otherwise it runs
`python -m distill_studio_server.cli <mode> --config <path> [--apply]` with the
child's stdio attached and exits with its status.

## `--json` envelope

Every command emits exactly one object on stdout:

```json
{
  "ok": true,
  "exit_code": 0,
  "command": "validate",
  "stage": null,
  "error": null,
  "artifacts": [],
  "next": [],
  "data": {}
}
```

`error` is either `null` or an object with exactly five keys:

```json
{
  "code": "missing_key",
  "message": "Missing required key 'project'.",
  "hint": "Add the required key `project` with a valid value.",
  "field_path": "project",
  "did_you_mean": null
}
```

`data.errors[]` carries the full list when a configuration has several problems,
including `line` and `column` for YAML-level errors; `error` repeats the first
entry projected onto the five keys above (the line number stays in `message`).
`artifacts[]` lists files the command wrote and `next[]` holds suggested
follow-up commands.

## Exit codes

| Code | Meaning                     |
| ---- | --------------------------- |
| 0    | success                     |
| 1    | execution failed            |
| 2    | usage / configuration error |
| 3    | gate not passed             |
| 4    | environment gap             |

A gate failure is not an execution failure: the run completes, every stage is
recorded, the report is written and marked not passed, and the command exits 3.

## Error codes

| Code                   | Emitted by | Meaning |
| ---------------------- | ---------- | ------- |
| `usage_error`          | both       | Unknown command, subcommand, option or extra argument. |
| `config_not_found`     | both       | The configuration path does not exist. |
| `config_unreadable`    | Python     | The file exists but cannot be read. |
| `file_exists`          | Node       | `init` refused to overwrite existing project files. |
| `unknown_preset`       | Node       | A preset id is not in the bundled catalogue. |
| `unsupported_template` | Node       | The template id is not `toy-nlu`, `structured-extract`, `chat-assistant` or `minimal`. |
| `target_not_empty`     | Node       | Template `init` refused a non-empty target directory. |
| `target_not_directory` | Node       | Template `init` refused a file or symbolic-link target. |
| `template_not_found`   | Node       | The template id is valid but no template directory is on disk. |
| `missing_key`          | Python     | A required key is absent, or a mode needs a key it was not given. |
| `unknown_key`          | Python     | A key is not part of the contract; `did_you_mean` suggests the nearest field. |
| `duplicate_key`        | both       | A YAML mapping key or a stage/provider/line name repeats. YAML hits carry `line`. |
| `invalid_value`        | Python     | Type, enum or numeric-range violation. |
| `path_out_of_bounds`   | Python     | A relative path normalises outside the config directory, or is empty / contains NUL. Absolute paths are allowed. |
| `invalid_reference`    | Python     | A teacher, judge, stage, gate or preset reference does not resolve. |
| `secret_literal`       | Python     | A provider key or bearer token literal appears in the file. Use `${ENV}` or `api_key_env`. |
| `yaml_syntax_error`    | Python     | The YAML cannot be parsed; `line`/`column` are reported. |
| `yaml_empty`           | Python     | The file holds no document. |
| `yaml_multi_document`  | Python     | More than one YAML document. |
| `yaml_root_not_mapping`| Python     | The document root is not a mapping. |
| `yaml_alias_not_allowed` | Python   | Anchors, aliases or merge keys were used. |
| `engine_failed`        | Node       | The Python engine crashed or did not print a JSON envelope. |
| `env_python_missing`   | Node       | No Python 3.10+ interpreter was found (or `DISTILL_STUDIO_PYTHON` is unusable). |
| `env_pipeline_missing` | Node       | Python works but `distill_studio_pipeline` is not importable. |
| `env_server_missing`   | Node       | `serve`/`gateway`: `distill_studio_server` is not importable, or the server could not start. |

Pipeline commands add the engine's own codes on top of these: `file_exists` for
a reused run id or data version name, `stage_not_ready` when a single-stage
command has no earlier run to reuse, `adapter_unavailable` / `adapter_contract`
/ `adapter_failed` for the training adapters, `data_invalid` for unusable input
rows, and `judge_invalid` for a malformed judge definition.

## Agent integration

### MCP server

`distill-studio mcp` speaks JSON-RPC 2.0 over stdio (newline-delimited JSON or
`Content-Length` frames) and exposes 16 `ds_*` tools: project init, config
validation, doctor, model list, provider check, data validate/freeze,
synthesize, train, eval, gate, report, run, status, serve info and gateway
action. Each tool runs the same command layer as the CLI with `--json` and
returns the unified envelope:

```json
{
  "ok": true,
  "exit_code": 0,
  "command": "status",
  "message": "Project demo (work root: /path/work).",
  "next": [],
  "artifact_paths": [],
  "error": null,
  "data": {}
}
```

`ds_synthesize` refuses a real run unless `yes: true` is passed;
`ds_gateway_action` never accepts an admin key (the Studio proxy holds it) and
returns `studio_unreachable` with next steps when the API is not running.
stdout carries only protocol frames. The canonical tool schema is
`mcp/tools.json` at the repository root; this package ships a byte-identical
copy at `src/mcp/tools.json`, and tests assert both the copy and `tools/list`
match. Details: `mcp/README.md`.

### Harness installers

```sh
distill-studio skills install --for claude --project
distill-studio skills install --for codex --dry-run --json
distill-studio skills install --for all
distill-studio agent-setup --for all
```

`--json` prints `{ok, harness, targets:[{path, action, dry_run}]}` where
`action` is `create`, `update`, `unchanged` or `manual`. Marked blocks
(`<!-- distill-studio:begin -->` … `<!-- distill-studio:end -->`) are replaced in
place, so user content outside them survives and a second run reports
`unchanged`. Missing harness directories and foreign skill files produce
`manual` (exit 0), never an overwrite and never a failure. The installer reads
`skills/distill-studio/` and `harnesses/` from `DISTILL_STUDIO_SOURCE`, the
installed package (which bundles both trees), the repository checkout containing
it, or a parent of the current directory — in that order. When no source is
found every target is `manual`. See `docs/HARNESSES.md`.

## Model presets

`presets/models.yaml` inside this package is a byte-identical copy of the
repository catalogue; a test fails if the two drift. Weights are never bundled
and never downloaded by the CLI. The end-to-end walkthrough, from the download
command to a served checkpoint, is [`docs/TRAINING.md`](../../docs/TRAINING.md).

## Test

```sh
npm test
```

Runs Node's built-in test runner over `test/*.test.js`. Tests are hermetic: they
use temporary directories and stub interpreters. Integration tests that need a
real Python engine look for `DISTILL_STUDIO_PYTHON` (or `python3`/`python` with
`distill_studio_pipeline` importable) and skip when none is available.
