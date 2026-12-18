# Generic harness

Any harness that can run a shell command and read Markdown can use Distill
Studio. Nothing is installed automatically for this target.

1. Make the CLI available:
   `npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.1.tgz`
   and `export PATH="$HOME/.local/bin:$PATH"` (no sudo; plain `npm install -g`
   works when your npm global directory is user-writable) — from the release
   assets, or `npm install -g distill-studio` once published on npm — or run it
   from the repository with `node packages/cli/bin/distill-studio.js`.
2. Point the harness at the skill text: `skills/distill-studio/SKILL.md` (and
   the `references/` directory next to it) in the Distill Studio repository.
3. If the harness supports MCP over stdio, register this server:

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

4. If it does not support MCP, use the CLI directly. Every command accepts
   `--json` and returns one envelope on stdout; diagnostics go to stderr.
5. Verify the installation with `distill-studio doctor --json` and a mock
   end-to-end run (see `scripts/verify-harness.sh`).

Never give the harness an API key file or a gateway admin key. Provider keys are
read from the environment variable named in `providers.*.api_key_env`; the
gateway admin key stays in `config/keys.json` on the server side.
