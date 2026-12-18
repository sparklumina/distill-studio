# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Repository foundation (`0.0.1`): monorepo skeleton with the web app and
  embeddable entry, the `distill-studio` CLI, the Python server and pipeline
  distributions, CI (node, python, desensitization scan, secret scan),
  changesets, `AGENTS.md` and contributor documentation.
- `scripts/desensitize-scan.sh`: working-tree and commit-message scanner with a
  base64-encoded pattern list and a self-test.

## [0.1.3] - 2026-12-18

Patch release focused on first impressions and one-line installation.

### Added

- **One-line installer (`scripts/install.sh`).** A POSIX `sh` script for
  `curl -fsSL https://raw.githubusercontent.com/sparklumina/distill-studio/main/scripts/install.sh | sh`.
  It checks for `curl` (or `wget`), `tar`, Node.js 18+ with npm, and Python
  3.10+, and prints a clear error with upgrade instructions when Python 3.9 is
  the only interpreter found, or when Node.js or npm is missing. It downloads
  the five release assets straight from the GitHub Release for the pinned
  version (no GitHub API call), creates or reuses a Python virtual environment
  at `$HOME/.local/share/distill-studio/venv`, installs both Python wheels into
  it, installs the CLI and Studio UI npm tarballs under `$HOME/.local` without
  sudo, writes `$HOME/.local/share/distill-studio/env.sh` (which puts both the
  CLI and the virtual environment's console scripts, such as
  `distill-studio-gateway`, on `PATH`) and prints the next steps. It never
  edits shell profile or rc files, is safe to re-run, and
  accepts `--version <x.y.z>`, `--from-dir <dir>` (local assets for offline
  installs) and `--help`.
- **Real demo GIF (`docs/assets/agent-demo.gif`).** A short clip built from a
  real 0.1.3 run: the terminal shows real CLI and OpenAI-compatible gateway
  output for the `toy-nlu` mock demo, and the right side shows the Studio web
  UI evaluation and gate page reporting a passing gate.
- **README (English and Simplified Chinese) restructured** around a centered
  hero with a slogan, minimal badges and anchor navigation, followed by a
  three-column comparison ("Why Distill Studio"), a live Mermaid flowchart of
  the agent-driven loop (ingest, synthesize, render, mix, train, eval, gate,
  report, then serve or the gateway), a minimal three-step Quickstart, four
  vertical scenario cards mapped to the real templates and presets, three real
  extension snippets (custom Python judge, command training adapter,
  embedding), a "Contribute" section and a roadmap checklist. Package details,
  the status notes, the download-selection table and troubleshooting moved
  into a folded `<details>` block inside Quickstart instead of the first
  screen.
- **Community roadmap.** `docs/ROADMAP.md` gains a checked/unchecked community
  checklist that mirrors the README, alongside the existing task and milestone
  tables.
- **Installer documentation.** `docs/QUICKSTART.md` and
  `docs/zh/QUICKSTART.md` add the one-line installer as the recommended path
  first, `docs/FAQ.md` adds installer troubleshooting entries (Python 3.9 only,
  missing Node.js or npm, changing the version or uninstalling), and the agent
  guides mention the one-line install.

### Changed

- **Release docs.** `docs/RELEASE.md` notes that the `VERSION` constant in
  `scripts/install.sh` and the README one-line install command must be bumped
  with every release, since the installer is not a version-discovery unit.
- **Version strings aligned to 0.1.3** across the READMEs, guides, template
  READMEs and their byte-identical mirrors, the scaffolder help and next
  steps, and the release documentation.

## [0.1.2] - 2026-12-18

Patch release with an evaluation fix, clearer first-run documentation and refreshed screenshots.

### Fixed

- **Evaluation failure counts.** The evaluation detail endpoint (`GET /api/eval/runs/<run>`)
  reported every prediction row as a failure, so the toy demo (28 passing, 2 failing samples)
  showed 30 failures in the Studio UI. `failure_summary` and `failures` now count only rows whose
  status is `fail`, matching the `/failures` endpoint's default (`only_fail=true`);
  `/failures?only_fail=false` still returns every row.

### Added

- **Prerequisites and troubleshooting.** The English and Chinese README and Quickstart now list
  Node.js 18+, Python 3.10+ (macOS ships Python 3.9, which needs an upgrade first), the optional
  `gh` CLI with the releases-page fallback, and optional Docker. The FAQ explains the Python 3.9
  `pip` error and a missing `gh` command.
- **Studio UI language note.** The English README and Quickstart state that the Studio web UI is
  currently Simplified Chinese only, while the CLI, `--json` output, REST API and reports are in
  English.

### Changed

- Refreshed the README screenshots from a 0.1.2 build: the overview shows service version 0.1.2
  and the evaluation page shows 2 failed samples for the toy demo instead of 30.

## [0.1.1] - 2026-12-18

Patch release focused on documentation and first-run experience; runtime
behaviour is unchanged.

### Changed

- **README rewritten** (English and Simplified Chinese): one-line positioning,
  four highlights, screenshots, a status block, a "which file do I download?"
  table for the five cross-platform install packages, a five-minute no-sudo
  Quickstart and a highlight block for handing the workbench to a coding agent.
- **New coding-agent guide** (`docs/AGENT-GUIDE.md`, `docs/zh/AGENT-GUIDE.md`):
  why the workbench is agent-friendly, harness setup for Claude Code, Codex,
  WorkBuddy, DeepSeek and any agent that runs commands, the MCP server JSON,
  copy-paste prompts for the mock loop, configuration fixes, real training
  preparation and an OpenAI-compatible teacher/judge, the measured live session
  record, and troubleshooting.
- **Consistent install and offline wording across the docs**: every install
  path shows the no-sudo `--prefix "$HOME/.local"` form (with `sudo` and
  project-level alternatives), and the offline statements say that installation
  fetches the declared dependencies once while the mock flow, Studio and
  templates then run offline.
- **Release status updated**: the container image is published on GHCR
  (`ghcr.io/sparklumina/distill-studio:0.1.1`, `linux/amd64`, exact version
  tag), the GitHub Release carries the five install packages, and the npm
  registry and PyPI remain unpublished until their trusted-publishing setup is
  completed. Version strings, template READMEs and their byte-identical mirrors
  are aligned to 0.1.1.
- **Scaffolder help and next steps** name the current release assets and show
  the no-sudo install command.

## [0.1.0] - 2026-12-17

First public release. Everything needed to go from data to a served model runs
locally against the version-1 configuration contract, and every step is drivable
from the CLI, the Studio UI or an agent.

### Added

- **Studio UI and API.** A React application shell with overview, a seven-step
  wizard, data, training, evaluation, reports, models, playground and operations
  pages, generic primitives (dialog, drawer, tabs, toasts, tables, empty/error
  states) and components that render gate results, metric comparisons, pipeline
  stages and config diffs without computing a verdict in the browser. The same
  UI ships as an embeddable build with a whitelisted theme surface. The Python
  server exposes the run, data, training, evaluation, report, model, gateway and
  operations endpoints behind a same-origin proxy.
- **CLI and pipeline.** `distill-studio init`, `validate`, `config check`,
  `doctor`, `data freeze`, `run`, `train`, `eval`, `gate`, `report`, `serve`,
  `gateway`, `status`, `models` and the agent commands share one `--json`
  envelope with stable exit codes. The pipeline implements the eight-stage flow
  (ingest, synthesize, render, mix, train, eval, gate, report) over frozen data
  versions, with lineage, resumable runs and per-run artifacts.
- **Model presets.** Eight base-model presets with recipes, download guidance
  and licence metadata verified against the public model cards; weights are
  never bundled or downloaded automatically.
- **Training adapters.** `sft` (transformers `Trainer`, full parameters or LoRA,
  CUDA, Apple MPS and CPU), `mock` for demos and CI, and `command` for your own
  trainer; each writes `metrics.json`, a checkpoint and a run log. `run
--adapter sft` completes in one run and exits 0 through the CLI.
- **Inference gateway.** An OpenAI-compatible `/v1/chat/completions` and
  `/v1/models` behind loopback, with scoped `infer` and `admin` keys, a
  supervisor, health reporting and a vLLM-backed `line` mode that serves a
  trained checkpoint.
- **Evaluation targets.** `mock`, `local` (in-process transformers checkpoint),
  `line` (through the running gateway) and `openai_proxy` (any OpenAI-compatible
  provider), with gates, a comparison against the previous run and a readable
  report.
- **Agent interface.** `distill-studio mcp` serves 16 tools over JSON-RPC 2.0 on
  stdio; `skills install` and `agent-setup` write idempotent marked blocks and
  skill directories for Codex, Claude, WorkBuddy, DeepSeek and any harness that
  can run a command; `scripts/verify-harness.sh` proves each installer in a
  throwaway home.
- **Extension surface.** Domain-pack validators and stage runners, training,
  inference and judge adapters, and judge plugins load from a pack or an entry
  point without patching the pipeline.
- **Guides.** English and Chinese documentation with three end-to-end scenarios
  (mock walkthrough, Mac with MPS, Linux with CUDA and vLLM), plus the
  quickstart, concepts, configuration, API, deployment, MCP, harness, adapter
  and FAQ references.

### Fixed

- `run --adapter sft` no longer ends with `engine_failed`: the trainer's step
  log and the LoRA parameter report go to stderr, so the CLI envelope on stdout
  parses and the command exits 0.
