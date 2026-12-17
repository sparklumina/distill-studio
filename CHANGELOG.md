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
