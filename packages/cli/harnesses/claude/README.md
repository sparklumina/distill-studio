# Claude harness

Claude-compatible harnesses load skills from a directory. This harness uses the
repository skill as the single source; there is no second copy here.

- Source: `skills/distill-studio/SKILL.md` plus `skills/distill-studio/references/`.
- User install: `~/.claude/skills/distill-studio/SKILL.md`.
- Project install: `<project>/.claude/skills/distill-studio/SKILL.md`.

`distill-studio skills install --for claude [--project]` copies `SKILL.md`
verbatim, appends a managed marker at the end of the file, and copies every
reference next to it:

```text
<!-- distill-studio:managed (regenerate with: distill-studio skills install --for claude) -->
```

A repeat install regenerates the whole skill file from the repository source
(so edits inside it are replaced) and reports `unchanged` when nothing moved.
The skill file is managed as a whole; begin/end markers are used only for
`AGENTS.md` blocks. It never overwrites a skill file that lacks the managed
marker: that target is reported as `manual` and left untouched.

MCP wiring is the same for every harness:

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
