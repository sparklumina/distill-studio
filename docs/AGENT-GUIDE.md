# Hand Distill Studio to your coding agent

This guide is for the person driving the workbench through a coding agent — Claude Code, Codex,
WorkBuddy, DeepSeek, or any agent that can run shell commands. It covers the shortest setup, the
four prompts that do most of the work, what the agent actually does on your machine, measured
evidence, and how to self-test.

Per-harness install paths, idempotency rules and the installer troubleshooting table live in
[`docs/HARNESSES.md`](HARNESSES.md); the tool reference lives in [`docs/MCP.md`](MCP.md) and
[`mcp/README.md`](../mcp/README.md). This page links to them and does not repeat them.

## 1. The 30-second version

Two commands install the two halves — the Node CLI and the Python engine; then pick one agent
surface and paste a prompt.

```sh
# 1. Install the CLI and the Python engine (one line; Node.js 18+ and Python 3.10+ required)
curl -fsSL https://raw.githubusercontent.com/sparklumina/distill-studio/main/scripts/install.sh | sh
. "$HOME/.local/share/distill-studio/env.sh"
#    manual alternative, from the v0.1.3 release assets:
#    pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl
#    npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz
#    export PATH="$HOME/.local/bin:$PATH"

# 2. Give the agent one surface
distill-studio skills install --for claude    # or: codex | workbuddy | deepseek | all
# or register the MCP server: distill-studio mcp
```

If you install manually and have not downloaded the release assets yet, the
one-liner is `gh release download v0.1.3 -R sparklumina/distill-studio -D ./dist`; see the
[README Quickstart](../README.md#quickstart) for the full setup and the offline note.

Then paste one of the prompts in [section 4](#4-prompts-you-can-copy-paste). That is the whole
integration: the agent reads the installed skill (or calls the `ds_*` MCP tools), runs the
non-interactive CLI, and reports the verdict and artifact paths back to you.

## 2. Why it is agent-friendly

- **One non-interactive CLI.** `distill-studio` never prompts when it has enough flags, every
  command accepts `--json`, and stdout carries one envelope:
  `{ok, exit_code, command, stage, error, artifacts, next, data}`. Exit codes are stable:
  `0` ok, `1` execution failure, `2` config/usage, `3` gate not passed, `4` environment gap.
  The full contract is in [`docs/EXTENDING.md`](EXTENDING.md#cli-json-envelope-and-exit-codes).
- **Two surfaces, same commands.** `distill-studio skills install` writes a skill
  (`skills/distill-studio/SKILL.md`) or a marked guidance block into the harness; `distill-studio
mcp` is a JSON-RPC 2.0 stdio server exposing the same workflow as 16 `ds_*` tools (project,
  config, doctor, data, synthesize, train, eval, gate, report, run, status, serve info, gateway
  action). [`AGENTS.md`](../AGENTS.md) is the contract for an agent working inside the repository
  checkout.
- **Offline by default.** The mock pipeline, scaffolding, validation, reporting and the Studio
  need no network, no GPU, no weights and no API key. Real training only starts when the config
  asks for the `sft` adapter and the weights exist on disk.
- **A clear safety boundary.** The workbench never downloads model weights on its own
  (`distill-studio models download-guide` only prints the commands), and never sends a cloud
  request unless the config names a provider and a command explicitly asks for it
  (`synthesize` requires `--yes`, `providers check` is a single explicit call). Provider keys are
  read only from the environment variable named by `api_key_env`, never stored in config,
  artifacts or logs. The gateway admin/infer key lives in `config/keys.json`; an agent should not
  read, print or copy that file. See [`docs/CLOUD.md`](CLOUD.md) for the cloud contract.

## 3. Harness setup

### Install the agent surface

Every harness takes one of two surfaces; both are installed with the same installer.
`--project` targets the current directory instead of your user home; `--dry-run --json` shows
what would be written without writing it. Re-running the installer replaces only its own managed
block or skill and reports `unchanged` when nothing changed.

| Harness         | Skill / guidance command                                                                                           | Where it lands                                                                                                       | MCP                                                                        |
| --------------- | ------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------- |
| Claude Code     | `distill-studio skills install --for claude` (or `--project`)                                                      | `~/.claude/skills/distill-studio/SKILL.md` + `references/`; with `--project`, `<dir>/.claude/skills/distill-studio/` | `.mcp.json` or `--mcp-config`; tools appear as `mcp__distill-studio__ds_*` |
| Codex           | `distill-studio skills install --for codex` (or `--project`)                                                       | marked block in `~/.codex/AGENTS.md`; with `--project`, `<dir>/AGENTS.md`                                            | same `mcpServers` JSON in the harness MCP settings                         |
| WorkBuddy       | `distill-studio skills install --for workbuddy` (or `--project`)                                                   | `~/.workbuddy/skills/` or marked block in `~/.workbuddy/AGENTS.md`                                                   | same `mcpServers` JSON wherever the harness keeps stdio servers            |
| DeepSeek        | `distill-studio skills install --for deepseek` (or `--project`)                                                    | `~/.deepseek/AGENTS.md`, marker `distill-studio:deepseek`                                                            | same `mcpServers` JSON                                                     |
| Any other agent | `distill-studio skills install --for generic` prints wiring; see [`harnesses/generic.md`](../harnesses/generic.md) | point the agent at `skills/distill-studio/SKILL.md`                                                                  | any stdio MCP client                                                       |

`distill-studio skills install --for all` does codex, claude, workbuddy and deepseek in one pass.
A harness directory that does not exist is reported as `manual` with the manual steps and the
command still exits 0. Exact probe order, markers and idempotency rules are in
[`docs/HARNESSES.md`](HARNESSES.md#common-steps).

### Register the MCP server

`distill-studio mcp` is the same configuration for every harness that speaks stdio MCP:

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

Add `"env": {"DISTILL_STUDIO_PYTHON": "/path/to/python3"}` to pin the interpreter the server's
tool calls will use — the same variable the CLI reads. From a repository checkout, set `command`
to the absolute path of `packages/cli/bin/distill-studio.js` and keep `args` as `["mcp"]`.
Claude Code also accepts:

```sh
claude mcp add distill-studio -e DISTILL_STUDIO_PYTHON=/path/to/python3 -- distill-studio mcp
```

Start the server with no extra arguments and keep stdout untouched; it carries JSON-RPC frames
only. Tool reference: [`docs/MCP.md`](MCP.md).

## 4. Prompts you can copy-paste

These are phrased so the agent chooses commands and reads `--json` itself. They work with either
the skill or the MCP server.

### 4.1 Mock loop — create, freeze, run, report

```text
Using distill-studio, create a toy-nlu project in ./demo, freeze the bundled data as
"toy-nlu-v1", run the mock pipeline end to end with `distill-studio run --json`, and
tell me the gate verdict, the pass rate and where the report is. Read REPORT.md and
summarise it for me.
```

Expected: exit 0, 28/30 heldout rows (pass rate 0.9333), gate 1/1 passed,
`work/reports/<run-id>/REPORT.md` and `report.json`.

### 4.2 Validate and fix a configuration

```text
Validate ./distill.yaml with distill-studio. If it is invalid, list every problem
with its JSON path and tell me the exact field to change and why; if it is valid,
run `distill-studio doctor --json` and explain every warn or fail item with the
command that fixes it.
```

Expected: `validate` exits 2 with a precise path on a bad enum or unknown preset, and
`doctor --json` separates `ok` / `warn` / `fail` items with the fix for each.

### 4.3 Real training preparation (download guidance first, dry run, then train)

```text
Switch ./demo to real training with the qwen3-0.6b preset. First run
`distill-studio doctor --json` and `distill-studio models download-guide qwen3-0.6b`
and show me the printed download commands and the [train] extra command — do not
download weights yourself, wait for my confirmation. Update distill.yaml with:
adapter sft, preset qwen3-0.6b, params { epochs: 1, max_len: 256, micro_batch: 1,
global_batch: 4, warmup_steps: 1 }. Validate, run `distill-studio train --dry-run`,
and stop there until I confirm the plan. After I confirm, freeze the toy data and run
`distill-studio run --adapter sft --json`; report steps, final loss and the
checkpoint path from metrics.json.
```

Why the pause: model weights are a 1.2–1.5 GB download for `qwen3-0.6b` and real training takes
minutes to hours on your hardware. The agent should prepare everything and wait. The full
walkthrough, including Apple MPS and Linux + NVIDIA paths, is in [`docs/TRAINING.md`](TRAINING.md).

### 4.4 Cloud teacher synthesis and LLM judge (your own OpenAI-compatible endpoint)

```text
Configure optional cloud assistance in ./demo using my own OpenAI-compatible endpoint:
add a models.providers[] entry named cloud_teacher with base_url ${TEACHER_BASE_URL},
api_key_env TEACHER_API_KEY, model ${TEACHER_MODEL} and roles [teacher, judge]; never
write the key itself anywhere. Set up synthesize with teacher cloud_teacher and
models.judge with provider cloud_teacher, kind llm. Run `distill-studio providers check
--json`, then `distill-studio synthesize --dry-run --sample 2 --json` and show me the
estimated calls, tokens and budget fit before spending anything. Do not run
`synthesize --yes` until I confirm.
```

The key is read from the environment variable named by `api_key_env` when the provider is
used; the config stores only the variable name. `synthesize --dry-run` makes no request and no
write; a real synthesis run requires `--yes`. Contract and validators: [`docs/CLOUD.md`](CLOUD.md).

## 5. What the agent does, step by step

A healthy session looks like this — the agent runs these itself and reports the last two:

1. `distill-studio doctor --json` — checks Python 3.10+, the pipeline package, Node, writable
   work root, ports and (for real training) the weights path. Exit `4` with an `env_*` error
   means the environment gap is the only problem to fix.
2. Install a surface: `distill-studio skills install --for <harness>` (or register the MCP
   server); optionally `distill-studio skills install --for all --dry-run --json` first.
3. Create or adopt a project: `distill-studio init ./demo --template toy-nlu` (or
   `create-distill-studio`), then `distill-studio validate`.
4. Freeze data: `distill-studio data freeze --name <name> --source template:toy-nlu`.
5. Run: `distill-studio run --json` — eight stages `ingest → synthesize (optional) → render →
mix → train → eval → gate → report`. Exit `0` can still carry a gate verdict of `fail`
   (only exit `3` means the gate failed); exit `3` still writes the report; exit `2` means the
   config or arguments are wrong; exit `1` means a stage failed and the envelope's `error` and
   `stage` say where.
6. Report: `distill-studio report` (or `report --json`), then read
   `work/reports/<run-id>/REPORT.md` and `report.json` — the gate verdict, measured values
   against thresholds, failed examples and artifact paths.
7. Optional: `distill-studio serve` for the Studio UI at `http://127.0.0.1:8427`, or
   `distill-studio gateway` for the OpenAI-compatible inference endpoint at
   `http://127.0.0.1:8440`.

Every command returns the same JSON envelope; the `next` field tells the agent the natural next
step. See [`docs/QUICKSTART.md`](QUICKSTART.md) for the commands with expected output.

## 6. Measured evidence

A real headless Claude Code session against Distill Studio is recorded in
[`docs/HARNESSES.md`](HARNESSES.md#live-session-record--2026-12-17) (2026-12-17, macOS, Claude Code
2.1.332, local Anthropic-compatible gateway, Python 3.11 virtualenv). Note the package under test
in that record was the **0.0.1 pre-release tarball** installed into a temporary prefix; the 0.1.x
releases carry the same CLI, skill installer and MCP surfaces, and the scripts below re-run the
check against whatever version you have installed.

- **Result:** the verifier printed **25 PASS rows, 0 FAIL**, `RESULT: PASS`.
- **Session A (skill):** exit 0, **16 turns**, 14 tool calls (`Skill`, `Bash`); created a
  `toy-nlu` project, data version `v-935968af447639`, run `run-20261217-093402`,
  `verdict=pass`, **pass rate 93.3%** (28/30 against the 0.85 threshold), report paths in the
  answer. Two earlier runs of the same session used 14 and 20 turns.
- **Session B (MCP):** exit 0, **19 turns**, 17 tool calls including **7 distinct
  `mcp__distill-studio__ds_*` tools**; same data version, run `run-20261217-093433`,
  `verdict=pass`, 93.3%; a direct `report --json` cross-check also returned exit 0 with
  `verdict=pass`. Two earlier runs used 17 and 15 turns with 9 and 7 distinct `ds_*` tools.
- **Codex, WorkBuddy and DeepSeek:** script-level only. On the test machine Codex and WorkBuddy
  had config directories but no CLI binary, and DeepSeek was absent, so no live session ran for
  them. `scripts/verify-harness.sh all --allow-skip` covered the install plus CLI closed loop:
  three harnesses passed, `deepseek` was skipped as not installed. Live sessions for those
  harnesses remain pending an environment where their CLIs are present.

One honest caveat from the same record: the first session-B attempt used the gateway's default
model, which reported the MCP server as `connected` but exposed no `mcp__*` tools to the model.
Running with `--model sonnet` exposed all 16 tools. Tool visibility is a model/gateway property,
not a server defect, and the MCP verification script fails such a run instead of accepting a
CLI-only fallback.

## 7. Self-test and troubleshooting

### Run the checks yourself

```sh
# Install + idempotency + CLI closed loop, in a throwaway HOME and project; never writes to
# your real harness directories. Prints PASS / FAIL / SKIP per harness.
scripts/verify-harness.sh all --allow-skip

# Optional: a real headless Claude Code session (needs the claude CLI, Node and Python 3.10+
# with the pipeline installed, reachable through DISTILL_STUDIO_PYTHON).
export DISTILL_STUDIO_PYTHON=/path/to/python-with-the-pipeline
scripts/verify-harness-live.sh --live claude --mcp --model sonnet \
  --evidence-dir /tmp/distill-studio-live --keep
```

`verify-harness.sh` accepts `<codex|claude|workbuddy|deepseek|all>` plus `--project-dir`,
`--keep`, `--allow-skip` and `--evidence-dir`. `verify-harness-live.sh` runs nothing without
`--live`, supports only `--live claude` today, and takes `--mcp`, `--timeout <secs>`,
`--evidence-dir <dir>`, `--project-dir <dir>`, `--keep`, `--claude <path>` and `--model <name>`.
Both scripts are in `scripts/` of a repository checkout.

### Common issues

| Symptom                                                           | What it means                                                                                                                      | Fix                                                                                                                                                                                                |
| ----------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| MCP server shows `connected` but the agent sees no `mcp__*` tools | Recent Claude Code defers MCP schemas until the model loads them via `ToolSearch`, or the gateway model does not forward MCP tools | Ask the agent to run `ToolSearch` with `select:ds_status,ds_run,ds_report,...` first; if still none appear, switch the model (the live record used `--model sonnet`)                               |
| Agent asks for permission on every `distill-studio` call          | The harness gates shell commands by default                                                                                        | Grant permission for the project directory only, not globally; the CLI writes only under the project work root                                                                                     |
| `distill-studio init .` fails with `target_not_empty`             | A project-level skill install already created `.claude/` in the directory                                                          | Scaffold into a subdirectory: `distill-studio init ./demo --template toy-nlu`                                                                                                                      |
| `doctor` reports `python` as `fail`, or `env_pipeline_missing`    | The Python 3.10+ interpreter the CLI found does not have the pipeline package                                                      | Install the release wheels into that interpreter, or set `DISTILL_STUDIO_PYTHON` (and the MCP `env` entry) to the right python                                                                     |
| Installer reports `manual` for every target                       | No skill source was found (old CLI or a copied tree)                                                                               | Reinstall `distill-studio` from the release assets, run from a checkout, or set `DISTILL_STUDIO_SOURCE`                                                                                            |
| Agent tries to open `config/keys.json`                            | It is looking for a gateway or provider key                                                                                        | Stop it: provider keys come only from the environment variables named in `distill.yaml`; the gateway key file is for your own service calls and should not be read, printed or shared by the agent |
| Windows paths or MCP not seeing the project                       | An MCP server configured on the Windows side cannot see WSL paths                                                                  | Run the harness and the CLI inside WSL2; use forward slashes in `distill.yaml`                                                                                                                     |

The full installer and harness troubleshooting tables are in
[`docs/HARNESSES.md`](HARNESSES.md#troubleshooting), the error-code lookup is
[`docs/FAQ.md`](FAQ.md), and the environment check is `distill-studio doctor --json`.
