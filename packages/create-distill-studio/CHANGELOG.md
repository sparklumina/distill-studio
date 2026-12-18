# create-distill-studio

## 0.1.3

### Patch Changes

- Add a one-line installer (`scripts/install.sh`), restructure the README (English and Simplified Chinese) around an agent-native distillation loop with a diagram, vertical scenario cards, real extension snippets and a co-creation roadmap, and add a short demo GIF built from a real 0.1.3 run.

## 0.1.2

### Patch Changes

- Fixed evaluation failure counts in the Studio API and UI so only failed samples are reported, added prerequisites and Studio UI language notes to the README, Quickstarts and FAQ, and refreshed the screenshots for 0.1.2.

## 0.1.1

### Patch Changes

- Polish the public documentation: a rewritten README and a standalone coding-agent
  guide in English and Simplified Chinese, a release-file selection table with
  no-sudo install commands, truthful offline and install wording, the published
  container image status, and a no-sudo install hint in the scaffolder's help and
  next steps. Process remarks were removed from public-facing documents.
- 9d29fbe: Complete the npm publishing metadata and refresh the release documentation. Each
  package manifest now carries `repository` (with its own `directory`),
  `homepage` and `bugs`, which npm trusted publishing requires, and the web
  package defaults to public access on publish. The Python distributions gain
  Homepage and Issues links, the package descriptions and module docstrings
  describe the shipped behaviour instead of a placeholder, and the README, roadmap
  and deployment documents no longer describe the repository as unpublished. The
  release guide now documents the verified npm, PyPI and GHCR prerequisites for
  the first public release.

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
