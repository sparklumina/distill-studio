# Using Distill Studio from a coding harness

Distill Studio is designed to be driven by an agent. This page covers the four
harnesses we support directly — Codex, Claude, WorkBuddy and DeepSeek — plus a
generic path for anything else.

The integration has two halves:

1. **The CLI** — `distill-studio`, available on `PATH` after
   `npm install -g --prefix "$HOME/.local" ./dist/distill-studio-<version>.tgz`
   plus `export PATH="$HOME/.local/bin:$PATH"` (from the release assets; no
   sudo; `npm install -g distill-studio` once published on npm), or as
   `node packages/cli/bin/distill-studio.js` in a repository checkout. Every
   command accepts `--json` and returns one envelope on stdout.
2. **The agent surface** — a short guidance block and/or a skill file that tells
   the harness when and how to use the CLI, and optionally the MCP server
   (`distill-studio mcp`).

## Common steps

```sh
# 1. Install the CLI (pick one)
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.1.tgz   # release asset; no sudo
export PATH="$HOME/.local/bin:$PATH"   # plain `npm install -g` works if your global dir is user-writable
node packages/cli/bin/distill-studio.js --version   # repository checkout

# 2. Point it at Python 3.10+ with the pipeline package, if it is not the default
export DISTILL_STUDIO_PYTHON=/path/to/python3
# release assets: pip install ./dist/distill_studio_pipeline-0.1.1-py3-none-any.whl ./dist/distill_studio_server-0.1.1-py3-none-any.whl
# or from a checkout:
python3 -m pip install -e ./packages/pipeline
python3 -m pip install -e ./packages/server

# 3. Check the environment
distill-studio doctor --json
```

The installer commands below read `skills/distill-studio/` and `harnesses/` from
the first place that has them: `DISTILL_STUDIO_SOURCE`, the installed npm
package (which bundles both trees), the repository checkout containing the
package, then a parent-directory walk-up from the current directory. When none
is found they report every target as `manual` with the steps instead of failing.

Both installers accept:

| Option            | Meaning                                                                                                            |
| ----------------- | ------------------------------------------------------------------------------------------------------------------ |
| `--for <harness>` | `codex`, `claude`, `workbuddy`, `deepseek`, `all`, or `generic` (`skills install` only).                           |
| `--project`       | Install into the current project instead of the user home.                                                         |
| `--dry-run`       | Print the paths and planned actions; write nothing.                                                                |
| `--json`          | Print `{ok, harness, targets:[{path, action, dry_run}]}`. `action` is `create`, `update`, `unchanged` or `manual`. |

Re-running an install replaces only the marked block and reports `unchanged`
when nothing changed. A target is reported `manual` (never overwritten) when the
file was written by someone else.

```sh
distill-studio skills install --for claude --project --dry-run --json
```

## Codex

```sh
distill-studio skills install --for codex
```

- Writes `~/.codex/AGENTS.md`; with `--project`, `<cwd>/AGENTS.md`.
- Content: the block in `harnesses/codex/AGENTS.block.md`, delimited by
  `<!-- distill-studio:begin -->` and `<!-- distill-studio:end -->`.
- If `~/.codex` does not exist the target is `manual`; create the directory and
  re-run, or copy the block into an AGENTS.md by hand.
- Codex reads a project `AGENTS.md` automatically, so `--project` is enough when
  you only work in one repository.

## Claude

```sh
distill-studio skills install --for claude            # user-level
distill-studio skills install --for claude --project  # project-level
```

- Writes `~/.claude/skills/distill-studio/SKILL.md` and `references/*.md`; with
  `--project`, `<cwd>/.claude/skills/distill-studio/`.
- The skill body comes from `skills/distill-studio/SKILL.md`; the installed copy
  ends with a `distill-studio:managed` marker so later runs can refresh it.
- An existing `SKILL.md` without that marker belongs to someone else: the target
  is `manual` and nothing — including `references/` — is written.
- The skill directory makes the working directory non-empty, and the full
  project templates refuse a non-empty target. Scaffold into a subdirectory
  (`distill-studio init ./demo --template toy-nlu`) instead of `init .`.
- MCP: Claude Code reads the same `mcpServers` object from `--mcp-config <file>`
  or a project `.mcp.json`; the tools are named
  `mcp__distill-studio__ds_*`. Recent versions may defer them until `ToolSearch`
  loads their schemas. If the server reports `connected` but no `mcp__*` tool
  appears, the gateway model may not forward MCP — `--model sonnet` exposed all
  16 tools in the live run below. See `docs/MCP.md` for the file and command.

## WorkBuddy

```sh
distill-studio skills install --for workbuddy            # user-level
distill-studio skills install --for workbuddy --project  # project-level
```

Probe order (first hit wins):

1. `--project`: `<cwd>/.workbuddy/skills/` → skill directory; else
   `<cwd>/.workbuddy/` → marked block in `<cwd>/.workbuddy/AGENTS.md`.
2. Otherwise `~/.workbuddy/skills/` → skill directory; else `~/.workbuddy/` →
   `~/.workbuddy/AGENTS.md`.
3. Nothing exists → `manual` plus the steps; the command still exits 0.

The block marker is `distill-studio:workbuddy` so it can share an `AGENTS.md`
file with the other harnesses.

## DeepSeek

```sh
distill-studio skills install --for deepseek            # user-level
distill-studio skills install --for deepseek --project  # project-level
```

- Writes `~/.deepseek/AGENTS.md`, or the project `AGENTS.md` with `--project`.
- Marker: `distill-studio:deepseek`.
- When `~/.deepseek` is missing the target is `manual`; the message also
  suggests handing `skills/distill-studio/SKILL.md` to the harness as its tool
  description.

## `skills install --for all` and `agent-setup`

- `skills install --for all` installs codex, claude, workbuddy and deepseek in
  one pass and prints one summary line per target.
- `agent-setup --for all` is the convenience entry for the two harnesses that
  have an obvious single home: the Codex `AGENTS.md` block **and** the Claude
  skill directory. Use `skills install` for WorkBuddy and DeepSeek.
- `agent-setup --for generic` and `skills install --for generic` print wiring
  instructions and write nothing.

## MCP server

`distill-studio mcp` is a JSON-RPC 2.0 server over stdio with 16 `ds_*` tools
(project, config, doctor, data, synthesize, train, eval, gate, report, run,
status, serve info, gateway action). The generic configuration is the same for
every harness that supports stdio MCP servers:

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

From a checkout, use the absolute path to `packages/cli/bin/distill-studio.js`
as `command` and `["mcp"]` as `args`. Several harnesses place this JSON in a
harness-specific settings file; check the harness documentation for the exact
location. Adding `"env": {"DISTILL_STUDIO_PYTHON": "/path/to/python3"}` pins the
interpreter the server's tool calls will use.

The tool list, the unified envelope, the `ds_serve_info` / `ds_gateway_action`
fields and an example dialogue live in `docs/MCP.md`; the complete field
reference and canonical schema are in `mcp/README.md` and `mcp/tools.json`.

## Example prompts

```text
Create a toy distillation project in ./demo and run one mock training pass.
Show me the gate result and the report path.
```

```text
Check my environment, then validate ./distill.yaml and tell me exactly which
field to fix if it is invalid.
```

```text
Freeze the bundled toy data as "toy-v1", run the pipeline from render to report
with the mock adapter, and summarise the failed examples in the report.
```

```text
Ask the running Studio to reload the `default` inference line; if it is not
running, tell me the command to start it.
```

## Self-test

```sh
scripts/verify-harness.sh <codex|claude|workbuddy|deepseek|all> \
  [--project-dir <dir>] [--keep] [--allow-skip] [--evidence-dir <dir>]
```

For every selected harness the script:

1. detects the harness (CLI on `PATH` or its config directory),
2. installs the skill/block into a throwaway `HOME` and verifies the written
   content,
3. repeats the install to prove idempotency,
4. runs the CLI closed loop in a throwaway project: `doctor --json` → `init` →
   `data freeze --source template:toy-nlu` → `run --from render --to report` →
   `report --json`,
5. keeps every JSON payload, the copied report and a `summary.txt` in the
   evidence directory: `<harness>-<timestamp>/` for a single harness, or
   `all-<timestamp>/<harness>/` when several run together. The root defaults to
   `/tmp/distill-studio-verify/` and can be changed with `--evidence-dir` or
   `DISTILL_STUDIO_VERIFY_DIR`.

Output lines are `PASS`, `FAIL` or `SKIP` (with `未安装：<missing>` when the
harness is absent, plus the manual steps). The exit code is 0 when at least one
harness passed, or when everything was skipped and `--allow-skip` was given;
otherwise it is 1 (2 for usage errors).

The script never writes to the real harness directories: installs go into a
temporary `HOME`, and projects into `--project-dir` or a `mktemp` directory.
Without `--project-dir`, that throwaway project base is deleted at the end
unless `--keep` is passed; `--keep` preserves it for inspection. Evidence is
always kept.

## Live session verification

`scripts/verify-harness-live.sh` is the opt-in counterpart: it runs a real
headless Claude Code session instead of replaying CLI steps, and runs nothing
without `--live`.

```sh
export DISTILL_STUDIO_PYTHON=/path/to/python-with-the-pipeline
scripts/verify-harness-live.sh --live claude --mcp --model sonnet \
  --evidence-dir /tmp/distill-studio-live --keep
```

Session A installs the skill with `--project` into a throwaway workspace and
asks, in natural language, for a toy-nlu project, a mock run and the gate
result. Session B (`--mcp`) points `--mcp-config` at `distill-studio mcp` and
asks for the same workflow through `ds_*` tools. The script asserts exit 0,
`distill.yaml`, a frozen data version, `work/reports/<run>/report.json` with
`verdict: pass` and the pass-rate gate, an answer that names the gate and states
93.3%, at least two distinct `mcp__distill-studio__ds_*` calls in B, and a
direct CLI `report --json` cross-check. Evidence (`summary.txt`, transcripts,
prompts, MCP config, copied reports) stays under the evidence root; the
throwaway project base is removed unless `--keep`.

The sessions use the user's Claude credentials; nothing is written to
`~/.claude` — the skill is project-local and the workspace is temporary. A
gateway whose default model does not forward MCP tools will show the server as
`connected` but expose no `mcp__*` tools; pass `--model sonnet` (as the live
record below did) or another model that surfaces them. The B assertion fails
rather than accepting a CLI-only run.

### Live session record — 2026-12-17

Run on macOS with Claude Code 2.1.332 pointing at a local Anthropic-compatible
gateway, `distill-studio` 0.0.1 installed from a packed tarball into a temporary
prefix, and the pipeline/server wheels installed in a Python 3.11 virtualenv:

```sh
DISTILL_STUDIO_PYTHON=/path/to/python-with-the-pipeline \
PATH=/path/to/temp-prefix/bin:$PATH \
  scripts/verify-harness-live.sh --live claude --mcp --model sonnet \
    --evidence-dir /tmp/distill-studio-live \
    --project-dir /tmp/distill-studio-live-base --keep
```

The package under test was a pre-release 0.0.1 build packed before the first
public release; the current release runs the same code paths and the recorded
numbers are unchanged.

The prompts are the ones the script writes (`prompt-a.txt`, `prompt-b.txt`):
scaffold a toy-nlu project, run it with mock training and report the gate
verdict, the pass rate and the report paths; session B adds "do the whole
workflow through the registered `ds_*` tools rather than the command line".

| Session   | Exit | Turns | Tool calls                                                 | Result                                                                                                                                                           |
| --------- | ---- | ----- | ---------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A (skill) | 0    | 16    | 14 (`Skill`, `Bash`)                                       | `toy-nlu` project, data version `v-935968af447639`, `run-20261217-093402`; `verdict=pass`, pass rate 93.3% (28/30 vs threshold 0.85); report paths in the answer |
| B (MCP)   | 0    | 19    | 17, including 7 distinct `mcp__distill-studio__ds_*` tools | `toy-nlu` project, same data version, `run-20261217-093433`; `verdict=pass`, pass rate 93.3%; direct `report --json` cross-check also rc 0, `verdict=pass`       |

The verifier printed 25 `PASS` rows and 0 `FAIL`, then `RESULT: PASS`. Two
earlier runs produced the same outcome; in those, session A used 14 and 20 turns
and session B used 17 and 15 turns with 9 and 7 distinct `ds_*` tools. Both
transcripts show the agent reading the installed skill first. Session A
scaffolded into `./toy-nlu` because project-level skill installation had already
created `.claude/` in the workspace. Session B called `ToolSearch` to load the
deferred MCP schemas, then ran `ds_status` → `ds_project_init` →
`ds_config_validate` → `ds_doctor` → `ds_data_validate` → `ds_data_freeze` →
`ds_run` and read the report artifacts; its shell commands were `ls` listings,
never the CLI.

Two friction points surfaced and were fixed in this change. Scaffolding `init .`
with a full template failed with `target_not_empty` after a project-level skill
install, so the skill now scaffolds a subdirectory. `ds_project_init` still
described `minimal` as the only template, so an MCP-only agent would not try
`toy-nlu`; the schema now lists all four templates and a test asserts it.

The first session-B attempt used the gateway's default model and failed the MCP
assertion: the server reported `connected` and the init event listed all 16
tools, but the model saw none and made zero `ds_*` calls. Re-running with
`--model sonnet` exposed every tool. This is a model/gateway property, not a
server defect; the script keeps failing such a run instead of accepting CLI-only
work. A manual run before the script settled, with a differently worded prompt,
behaved the same way (17 turns, 9 distinct `ds_*` tools, same gate result).

`codex` and `workbuddy` have configuration directories on this machine but no
CLI binary, and `deepseek` is absent, so none of the three had a live session.
`scripts/verify-harness.sh all --allow-skip` covered them at script level:
3 harnesses passed the install and CLI closed loop, and `deepseek` skipped as
not installed. Live sessions for those harnesses remain pending an environment
where their CLIs are present.

The evidence directory (`summary.txt`, `summary.rows`, both transcripts, both
answers, prompts, MCP config, copied reports) stays outside the repository and
is not committed.

## Troubleshooting

| Symptom                                          | Cause                                                                             | Fix                                                                                                                        |
| ------------------------------------------------ | --------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `doctor` reports `python` as `fail`              | No Python 3.10+ on `PATH`.                                                        | Install Python, or set `DISTILL_STUDIO_PYTHON`.                                                                            |
| `env_pipeline_missing`                           | Python works but the pipeline package is not installed for it.                    | Install the Release wheel `./dist/distill_studio_pipeline-*.whl`, or `pip install -e ./packages/pipeline` from a checkout. |
| `env_server_missing` from `serve`/`gateway`      | The server package is not importable.                                             | Install the Release wheel `./dist/distill_studio_server-*.whl`, or `pip install -e ./packages/server` from a checkout.     |
| Install prints `manual` everywhere               | No skill source was found (old CLI version, or a copied tree).                    | Reinstall `distill-studio`, run from the checkout, or set `DISTILL_STUDIO_SOURCE`.                                         |
| Installer refuses an existing skill              | The file was not written by Distill Studio.                                       | Merge it by hand, or install with `--project` elsewhere.                                                                   |
| `ds_gateway_action` returns `studio_unreachable` | The Studio API is not running.                                                    | `distill-studio serve`, then retry.                                                                                        |
| `run` stops at `synthesize`                      | The `minimal` template lists the stage but teacher synthesis is disabled.         | Run with `--from render --to report`, or enable `synthesize` in the config.                                                |
| MCP client shows no tools                        | The server was started with extra arguments, or stdout was consumed by a wrapper. | Start `distill-studio mcp` with no arguments and keep stdout untouched.                                                    |

Permissions: an agent that runs shell commands may need approval for
`distill-studio` itself. Grant it for the project directory rather than
globally; the CLI writes only under the project work root.

### Windows and WSL

- Use WSL2 for the pipeline; the Python packages, `doctor`'s port probing and
  `df`-based disk checks assume a POSIX environment.
- Install Node and Python **inside** WSL, not only on Windows, so
  `DISTILL_STUDIO_PYTHON` resolves to the Linux interpreter.
- Paths in `distill.yaml` use forward slashes; `./work` works in WSL even when
  the project lives on `/mnt/c`.
- An MCP server configured on the Windows side cannot see WSL paths. Configure
  the harness inside WSL, or run the CLI from the WSL terminal.

## Generic harness

See `harnesses/generic.md`. In short: give the harness the CLI on `PATH`, point
it at `skills/distill-studio/SKILL.md`, and register `distill-studio mcp` if it
supports stdio MCP. If it does not, the CLI's `--json` envelope is the whole
interface.
