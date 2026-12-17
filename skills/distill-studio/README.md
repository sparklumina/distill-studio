# Distill Studio skill

This directory contains the agent skill for Distill Studio.

- `SKILL.md` — the skill body: triggers, standard flow, config-edit rules,
  failure handling and safety.
- `references/config-reference.md` — the `distill.yaml` keys that matter.
- `references/adapters.md` — mock, SFT and command adapters; eval targets.
- `references/gate-troubleshooting.md` — reading gate output and reports.
- `references/model-presets.md` — choosing a base model.

`SKILL.md` and these references are the single source used by
`distill-studio skills install --for claude` (and by the WorkBuddy target when
its skills directory exists). Other harnesses receive a short guidance block
from `harnesses/` that points back here.

User-facing documentation lives in `docs/`: `QUICKSTART.md` (first run),
`CONFIG.md` (every configuration key), `HARNESSES.md` (per-harness install and
troubleshooting) and `MCP.md` (the MCP server).

Install it with:

```sh
distill-studio skills install --for claude           # ~/.claude/skills/distill-studio
distill-studio skills install --for claude --project # <cwd>/.claude/skills/distill-studio
distill-studio agent-setup --for all                 # codex block + claude skill
```

The installer is idempotent: a second run reports `unchanged`. For Claude and
WorkBuddy the skill directory is managed as a whole — `SKILL.md` is regenerated
from this source and the references are copied alongside it, with a managed
marker at the end of `SKILL.md`. The begin/end marked block is used only for
harness files such as `AGENTS.md`, where user content outside the block is
preserved. The installer reports `manual` instead of overwriting a skill file
that was written by someone else.
