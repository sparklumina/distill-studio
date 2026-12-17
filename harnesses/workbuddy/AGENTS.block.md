## Distill Studio (WorkBuddy)

When the user asks about local model distillation, use the Distill Studio CLI
and skill rather than guessing at training code.

- Read state first: `distill-studio status --json`.
- Use `--json` on every command; relay `next` and `error.hint` to the user.
- The MCP server `distill-studio mcp` exposes 16 tools: `ds_project_init`,
  `ds_config_validate`, `ds_doctor`, `ds_models_list`, `ds_providers_check`,
  `ds_synthesize`, `ds_data_validate`, `ds_data_freeze`, `ds_train`, `ds_eval`,
  `ds_gate`, `ds_report`, `ds_run`, `ds_status`, `ds_serve_info` and
  `ds_gateway_action`.
- Never pass or store provider keys or gateway admin keys; the server-side
  `keys.json` holds them.
- The full skill text is installed as `SKILL.md` next to this block when the
  WorkBuddy skills directory exists.
