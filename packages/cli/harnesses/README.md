# Harness templates

These files are the single source the installer reads. `distill-studio skills
install` and `distill-studio agent-setup` never keep a second copy, and a test
asserts that the installed content matches the files here and under
`skills/distill-studio/`.

| Harness | Source | Install target |
| --- | --- | --- |
| codex | `codex/AGENTS.block.md` | `~/.codex/AGENTS.md`, or `<project>/AGENTS.md` with `--project` |
| claude | `skills/distill-studio/SKILL.md` + `references/` | `~/.claude/skills/distill-studio/`, or `<project>/.claude/skills/distill-studio/` |
| workbuddy | `workbuddy/AGENTS.block.md` + the skill | `~/.workbuddy/skills/distill-studio/SKILL.md` when that directory exists, otherwise `~/.workbuddy/AGENTS.md` |
| deepseek | `deepseek/AGENTS.block.md` | `~/.deepseek/AGENTS.md`, or `<project>/AGENTS.md` with `--project` |
| generic | `generic.md` | printed instructions only |

## Marked blocks

Markdown targets are written as a marked block:

```md
<!-- distill-studio:begin -->
...
<!-- distill-studio:end -->
```

Running the installer again replaces only that block, so user content outside it
is preserved. WorkBuddy and DeepSeek use a harness-qualified marker
(`distill-studio:workbuddy`, `distill-studio:deepseek`) so they can coexist in a
shared project `AGENTS.md`.

## Probing

The installer probes directories; it never creates a missing harness home. When
a directory is absent the target is reported as `manual` with steps to copy the
content, and the command still exits 0.

## MCP

The MCP server is the same for every harness: `distill-studio mcp` over stdio.
See `mcp/README.md` for the tool list and `docs/HARNESSES.md` for examples.
