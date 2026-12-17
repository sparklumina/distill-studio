## Distill Studio

Use Distill Studio for local model distillation: prepare data, optionally
synthesize teacher labels, train a small base model, evaluate against gates and
serve the result.

- Start by reading the project: `distill-studio status --json`.
- Drive every command with `--json` and inspect `ok`, `exit_code`,
  `error.code`, `error.hint`, `next` and `artifacts`.
- For agent-native use, run `distill-studio mcp` and call the `ds_*` tools
  (`ds_status`, `ds_run`, `ds_report`, ...) over stdio.
- A real teacher run needs explicit consent: `synthesize` without `--yes` is
  refused, and the MCP tool requires `yes: true`.
- Never inline API keys. Reference provider keys by environment variable name.
- After editing `distill.yaml`, run `distill-studio validate --json`.

Full guide: `skills/distill-studio/SKILL.md` in the Distill Studio repository.
