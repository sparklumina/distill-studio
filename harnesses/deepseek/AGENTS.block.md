## Distill Studio (DeepSeek)

Use Distill Studio when the task is to build, train, evaluate or serve a small
distilled model.

- Inspect first: `distill-studio status --json`.
- Every command supports `--json`; the envelope has `ok`, `exit_code`,
  `command`, `error`, `next`, `artifacts` and `data`.
- Prefer the MCP tools when the harness supports MCP: run `distill-studio mcp`
  and use the `ds_*` tools.
- Teacher synthesis needs explicit confirmation; never add `--yes` on your own.
- Never paste API keys into prompts or config files.

The full skill text is `skills/distill-studio/SKILL.md` in the Distill Studio
repository; copy it into this harness if the harness supports skill files.
