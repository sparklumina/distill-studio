# create-distill-studio

## 0.1.0

### Minor Changes

- bd2a165: Add the project experience layer: four runnable templates (`toy-nlu`,
  `structured-extract`, `chat-assistant`, `minimal`) with domain packs, heldout
  data and mock-runnable configs; `distill-studio init --template <id>` copies a
  full template (keeping `minimal` as the single-file default), rewrites the
  project name and preset, and refuses to overwrite anything; and the new
  `create-distill-studio` scaffold package bundles the same templates for an
  offline `npm create distill-studio` flow. Add a single Docker image and compose
  file that serve the built web app and Python API with a non-root user, a
  loopback-only published port and a stub-free health check, plus a README
  quickstart.

### Patch Changes

- b278644: The CLI package now ships the project templates, the agent skill, the harness
  templates and the default scripts, so `init --template` and `skills install`
  work from an npm install without a repository checkout. The scaffolded template
  READMEs also show the correct install commands: the Python engine packages are
  `distill-studio-server` and `distill-studio-pipeline`, and the CLI is the npm
  package `distill-studio`.
- dee81fb: Correct the install commands printed by `--help` and in the scaffold's `next`
  steps. The Python engine packages are `distill-studio-server` and
  `distill-studio-pipeline`; the CLI is the npm package `distill-studio`, so it
  is installed with `npm install -g distill-studio` (or run with
  `npx distill-studio`) rather than `pip`.
- 9cbddf5: Add a foolproof training guide and a Simplified Chinese mirror. `docs/TRAINING.md`
  walks three scenarios end to end — prepare and read `doctor`, real `sft` on Apple
  silicon with MPS, and Linux + NVIDIA with a vLLM line, gateway and evaluation of
  the checkpoint — and records what each step should print, plus a troubleshooting
  table keyed by error code. `docs/zh/` mirrors the quickstart, the training guide
  and the agent setup in Simplified Chinese, the root README links both languages
  and an entry table for the scenarios, and the template READMEs and mirrors point
  at the new guide.
- 1fd75e2: Host the Studio UI from an independent install: `serve` accepts `--static-dir`,
  finds an installed `@sparklumina/distill-studio` automatically, and falls back to
  a JSON hint only when no built app is available. Model presets now record
  verified licence metadata, and the API docs align the error codes with the
  gateway contract.
