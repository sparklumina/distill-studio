# @sparklumina/distill-studio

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

- 798dc27: Train on Apple silicon: `doctor` now detects an Apple MPS GPU (not only
  NVIDIA) and the Wizard labels the `sft` adapter with what the machine can do.
  The pipeline records `device: "mps"` truthfully along with peak MPS memory,
  writes `metrics.json` where the train stage expects it, and its `train` extra
  now installs `accelerate`, which `transformers.Trainer` imports.
- f51ca38: Build the Distill Studio workbench UI on the real Studio API: the application
  shell with navigation, embed sub-navigation and status bar; pages for overview,
  the seven-step wizard, data, training, evaluation, reports, models, playground
  and operations; generic UI primitives (dialog with focus trap, drawer, tabs,
  toasts, badges, tables, empty/error states) and domain components that render
  gate results, metric comparisons, pipeline stages, sample previews and config
  diffs without ever computing a verdict client-side. The embeddable build now
  mounts the same UI with a whitelisted theme override surface, and the package
  gains `exports` for `.` and `./embed`.

### Patch Changes

- e491dfd: Add the repository foundation: buildable monorepo skeleton (web app, embeddable
  entry, CLI, Python server and pipeline), CI with lint/typecheck/test/build plus a
  desensitization and secret scan, and contributor documentation.
- 1fd75e2: Host the Studio UI from an independent install: `serve` accepts `--static-dir`,
  finds an installed `@sparklumina/distill-studio` automatically, and falls back to
  a JSON hint only when no built app is available. Model presets now record
  verified licence metadata, and the API docs align the error codes with the
  gateway contract.
- f55fdcf: Keep dialogs and drawers inside the Studio token scope (including embedded mounts), let evaluation suite chips show their full pass rate, follow the shell container breakpoint in the Playground, translate the report headline numbers, and show the gateway's effective CORS defaults in the operations config view.
- 3fc6b65: Show the navigation drawer contents on narrow viewports and keep the Tab focus loop inside the dialog: the drawer sidebar is no longer hidden by the shell breakpoint rule, hidden or inert links are skipped when trapping focus, and the embed shell keeps its single-column layout with the compact subnav in the first row at every host container width.
- 283d5b3: Fix the Studio interaction issues found in the design review: the Playground
  calls generation through the same-origin proxy so the default CORS setup works,
  the shell and navigation behave correctly at narrow widths, and the Ops, Data,
  Eval, Train, Reports, Overview and Playground pages now expose the deep links,
  states and wording from the design baseline.
