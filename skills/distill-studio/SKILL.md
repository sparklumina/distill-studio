---
name: distill-studio
description: Use when the user wants to create, configure, train, evaluate, gate, report on or serve a small distilled language model with Distill Studio. Covers the distill-studio CLI, the local Studio app and the distill-studio MCP server.
---

# Distill Studio

Distill Studio is a local-first workbench for distilling a small base model from
your own data, optionally with a teacher endpoint, evaluating it against gates,
and serving it behind an OpenAI-compatible gateway.

Use this skill when the user asks to:

- create or inspect a distillation project (`distill.yaml`);
- prepare, validate or freeze training data;
- synthesize teacher data, then train, evaluate, gate and report;
- diagnose a broken environment (`doctor`, `validate`);
- start the Studio UI or the inference gateway and inspect a line;
- automate any of the above from an agent (CLI `--json` or MCP tools).

If the task is only about editing a web app or an unrelated Python package,
do not use this skill.

## Mental model

| Thing | Meaning |
| --- | --- |
| Project | A directory with `distill.yaml`; everything else is relative to it. |
| Work root | `paths.work_root` (default `./work`): state database, data versions, runs, models. |
| Data version | A frozen, content-addressed snapshot of validated data. |
| Run | One execution of the configured stages; identified by a run id. |
| Gate | A metric compared with an operator and threshold; the run verdict is `pass`, `fail` or `partial` (a gate whose metric was never measured fails with `measured: false` and makes the verdict `partial`). |
| Report | `work/reports/<run>/REPORT.md` plus `report.json`. |

The Python pipeline package owns the behaviour; the Node CLI forwards engine
commands and preserves the JSON envelope.

## Standard flow

Work from the project directory. Read the current state before changing it.

1. **Inspect.** `distill-studio status --json` (MCP: `ds_status`).
2. **Create** (only when the project does not exist).
   `distill-studio init ./demo --template toy-nlu --preset qwen3.5-0.8b`
   (`ds_project_init` with `template: "toy-nlu"`). `toy-nlu`,
   `structured-extract` and `chat-assistant` copy a domain pack, stages and a
   README, so the next commands work without hand-editing; `minimal` writes
   only `distill.yaml` and leaves `paths.domain_pack` for you to create.
   `init` refuses an existing `distill.yaml`. The full templates also refuse a
   non-empty target directory: after `skills install --project` the working
   directory already contains `.claude/`, so create a subdirectory
   (`init ./demo`) or install the skill at user level instead of scaffolding
   into the directory that holds it.
3. **Configure.** Edit `distill.yaml`, then validate:
   `distill-studio validate --json` (`ds_config_validate`).
   Check the machine: `distill-studio doctor --json` (`ds_doctor`).
4. **Data.** Start from a bundled example or a directory:
   `distill-studio data validate --source template:toy-nlu --json`
   (`ds_data_validate`), then
   `distill-studio data freeze --name toy --source template:toy-nlu --json`
   (`ds_data_freeze`).
   Errors block a freeze; warnings do not.
5. **Teacher data (optional).** Both commands need
   `synthesize.enabled: true`; otherwise the engine returns `invalid_value`.
   `distill-studio synthesize --dry-run --json` estimates calls and tokens.
   A real run needs explicit consent: `distill-studio synthesize --yes --json`
   (MCP: `ds_synthesize` with `yes: true`). Providers can be checked first with
   `distill-studio providers check --json` (`ds_providers_check`).
6. **Train.** `distill-studio train --dry-run --json` shows the plan. A
   standalone `distill-studio train --json` (`ds_train`) needs the `render` and
   `mix` outputs; on a fresh project run the full chain (step 9) or
   `distill-studio run --from render --to mix --json` first. The `mock` adapter
   needs no GPU.
7. **Evaluate and gate.**
   `distill-studio eval --json` (`ds_eval`), `distill-studio gate --json`
   (`ds_gate`).
8. **Report.** `distill-studio report --json` (`ds_report`). Read
   `REPORT.md`/`report.json` under the work root.
9. **Run the whole chain.**
   `distill-studio run --created-by agent --json` (`ds_run`). To re-run a stage
   range, pass `--from <stage> --to <stage>` with an existing `--run-id`.
   When the project does not use the teacher, the `synthesize` stage should be
   disabled; start at `render`: `run --from render --to report`.
10. **Serve.**
    `distill-studio serve` runs the Studio API and UI;
    `distill-studio gateway` runs the OpenAI-compatible endpoint.
    These are long-running foreground commands, not `--json` commands.
    Use `distill-studio mcp` (MCP: `ds_serve_info`, `ds_gateway_action`) to
    inspect ports and ask the running Studio to switch or reload a line.

Exit codes: `0` ok, `1` execution failure, `2` config/usage error, `3` gate
failed, `4` environment gap. Treat `3` as a result, not a crash.

## Editing distill.yaml

- Read the file before editing and change the smallest set of keys.
- Keep `paths`, `stages`, `gates`, `training`, `eval` and `inference` coherent:
  a stage that is listed must be able to run.
- Presets must come from `distill-studio models list --json`
  (`distill-studio models download-guide <id>` prints download commands; it
  never downloads anything).
- Do not add secrets. Reference provider keys by environment variable name in
  `api_key_env`; never inline a key.
- Run `distill-studio validate --json` after every edit. On `invalid_value`,
  inspect `error.field_path`, `error.hint` and `error.did_you_mean`.
- The Studio app can write `distill.yaml` through its wizard; if the user is in
  the UI, prefer that path over hand edits.

## Handling failures

- `config_not_found`: confirm the working directory or pass `-c <path>`.
- `target_not_empty`: a full template (`toy-nlu`, `structured-extract`,
  `chat-assistant`) copies into a new or empty directory only. Scaffold a
  subdirectory, or switch to `--template minimal` and create the domain pack
  yourself.
- `invalid_value` / `missing_key`: fix the cited field, then re-validate.
- `env_python_missing` / `env_pipeline_missing`: install Python 3.10+ and the
  pipeline package, or set `DISTILL_STUDIO_PYTHON`. `distill-studio doctor`
  prints the exact command.
- `domain_pack_invalid`: point `paths.domain_pack` at a valid domain pack.
- Gate failure (exit 3): read `data.gate.gates`, identify the failed metric,
  then improve data or training. Do not lower a threshold to make a gate pass
  unless the user explicitly asks.
- `studio_unreachable` / gateway unreachable: start `serve` or `gateway`, then
  retry; `ds_serve_info` reports which port is closed.

Always relay `next` steps from the envelope. They are written for agents.

## Safety

- Never print, paste or commit API keys, tokens or admin keys.
- Never pass an admin key to the MCP tools; the Studio proxy reads it from its
  own `keys.json` on the server side.
- Do not delete a work root, a data version or a run unless the user asks
  explicitly and the target was just inspected.
- Do not start long-running servers in a loop; start once and report the URL.
- Prefer `--dry-run` before anything that can call a paid provider or train for
  a long time.

## References

- `references/config-reference.md` — the configuration keys that matter.
- `references/adapters.md` — mock, SFT and command adapters.
- `references/gate-troubleshooting.md` — reading gate and report output.
- `references/model-presets.md` — choosing a base model.
- Repository docs: `docs/QUICKSTART.md` (first run), `docs/CONFIG.md` (every
  key), `docs/HARNESSES.md` (installing this skill per harness) and
  `docs/MCP.md` (the MCP server), plus `docs/PRD.md` and `docs/ROADMAP.md`.
