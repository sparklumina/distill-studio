# distill-studio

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

- cc469b3: Add the agent-native surface. `distill-studio mcp` is a JSON-RPC 2.0 MCP server
  over stdio (newline and `Content-Length` framing) exposing 16 `ds_*` tools that
  run the same `--json` command layer as the CLI, with a unified
  `{ok, exit_code, command, message, next, artifact_paths, error, data}` result;
  `synthesize` requires explicit `yes: true`, and `ds_gateway_action` never accepts
  an admin key. `distill-studio skills install --for <codex|claude|workbuddy|
deepseek|all|generic>` and `distill-studio agent-setup` write idempotent marked
  blocks and skill directories while preserving user content. The release also
  ships `skills/distill-studio/` (SKILL.md plus four references),
  `harnesses/` templates, `scripts/verify-harness.sh` and `docs/HARNESSES.md`.
  The installer reads the skill and harness templates from the installed npm
  package, a repository checkout, or `DISTILL_STUDIO_SOURCE`.
- b278644: The CLI package now ships the project templates, the agent skill, the harness
  templates and the default scripts, so `init --template` and `skills install`
  work from an npm install without a repository checkout. The scaffolded template
  READMEs also show the correct install commands: the Python engine packages are
  `distill-studio-server` and `distill-studio-pipeline`, and the CLI is the npm
  package `distill-studio`.
- 771f58e: Add cloud-assist commands to the CLI: `providers list` and `providers check`
  (per-provider key presence and reachability, exit 1 when an endpoint is
  unreachable), `synthesize` (dry-run estimate, `--yes` confirmation, `--sample`,
  `--run-id`, `--resume`) and `data validate/freeze --merge`. The commands forward
  to the pipeline engine, keep the shared JSON envelope and exit codes, and never
  print a key value. The synthesis, LLM judge and `eval.target: openai_proxy`
  behaviour lives in the Python pipeline; see `docs/CLOUD.md`.
- 4599bca: Add the `distill.yaml` v1 workflow to the CLI: `init` (minimal, validation-ready
  project), `validate` and `config check` (dispatched to the Python pipeline
  engine, with `--export-schema`), `models list` and `models download-guide`
  (eight bundled presets, command templates only — nothing is downloaded),
  `doctor` (Node, Python, pipeline package, GPU, disk, ports, weights, vLLM) and a
  `status` skeleton. Every command speaks the same `--json` envelope with stable
  error codes, and the package now ships `presets/models.yaml`.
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
- d78012a: Add the local inference gateway and vLLM supervisor
  (`distill-studio-gateway`): multi-line serving for `mock`, `openai_proxy` and
  `vllm` lines, one error envelope and request id for every `/v1` response,
  API-key files with `infer`/`admin` scopes and hot reload, OpenAI-compatible
  `/v1/models`, `/v1/infer` and streaming `/v1/chat/completions`, and an admin
  API that switches, reloads and auto-follows checkpoints. The supervisor keeps
  each engine in its own process group, reaps escaped children, gates GPU release,
  warms up against the pointer, backs off on crashes and rolls back a failed
  switch.
- a121ccd: Add the pipeline commands to the CLI: `data validate`, `data freeze`, `run`,
  and the single-stage `train`, `eval`, `gate` and `report` commands. Each one
  forwards to the Python engine, keeps the `--json` envelope and exit code
  unchanged (including exit 3 for a failed gate, where the run still completes),
  and prints a short human summary otherwise. `serve` and `gateway` are thin
  forwards to the server package and exit 4 with `env_server_missing` when it is
  not installed, and `status` now reads `work_root/state.sqlite` to list the five
  latest runs and the data-version count.
- 798dc27: Train on Apple silicon: `doctor` now detects an Apple MPS GPU (not only
  NVIDIA) and the Wizard labels the `sft` adapter with what the machine can do.
  The pipeline records `device: "mps"` truthfully along with peak MPS memory,
  writes `metrics.json` where the train stage expects it, and its `train` extra
  now installs `accelerate`, which `transformers.Trainer` imports.
- 7ec6f9e: Add the default scripts and document the adapter contracts. Seven executable
  reference scripts ship in `presets/scripts/` (`train_sft.sh`, `train_mock.sh`,
  `serve_vllm.sh`, `serve_gateway.sh`, `switch_ckpt.sh`, `auto_update.sh`,
  `eval_run.sh`), each a thin wrapper over a `distill_studio_pipeline.scripts`
  module with `--help`, shared exit codes and `--dry-run` where a run would
  change state. The admin wrappers read an `admin`-scope key from the keys file
  and send it only in the `Authorization` header — never to stdout, stderr or a
  dry run. The `sft` adapter now shares its implementation with `train_sft.sh`
  and exports the `TrainContext`/`TrainResult` JSON Schema. `docs/ADAPTERS.md`
  documents training and inference adapters, judges, validators, and every script;
  `presets/README.md` gains the recipe-tier guidance.
- 45f18ff: Add the Distill Studio server HTTP API: FastAPI app, read-only lineage store,
  engine bridge, wizard/config endpoints and static hosting.

### Patch Changes

- ff18442: Fix agent-facing setup friction found by running a real headless Claude Code
  session against the installed package. The skill now scaffolds a full template
  into a subdirectory (`init ./demo --template toy-nlu`), because a project-level
  skill install leaves `.claude/` in the working directory and the full templates
  refuse a non-empty target. The `ds_project_init` schema now advertises all four
  templates instead of claiming that only `minimal` exists. The Claude Code MCP
  wiring (`--mcp-config` or a project `.mcp.json`, `mcp__distill-studio__ds_*`
  tool names, deferred schemas and the gateway model caveat) is documented in
  `docs/MCP.md` and `docs/HARNESSES.md`. Add `scripts/verify-harness-live.sh`, an
  opt-in verifier that runs a real headless session through the skill path and,
  with `--mcp`, through the MCP server, asserting the project, data version,
  report, gate result and distinct `ds_*` calls.
- 9c6f838: Implement the `local` and `line` evaluation targets. `eval.target: local` loads
  this run's checkpoint (or `training.base_model`) in-process with transformers and
  reports `target_kind: local`; `eval.target: line` calls the local inference
  gateway's `/v1/chat/completions` on the first configured line with the first
  `infer`-scope key from `inference.keys_path` and reports `target_kind: line` plus
  `latency_ms`. Both keep the existing summary, report and lineage contract, treat
  a single failed question as a failed prediction, honour
  `eval.max_consecutive_errors`, and exit 4 with a readable hint when the target is
  unavailable (no `infer` key, or torch/transformers not installed). The eval key
  is only sent in the `Authorization` header and is redacted from every message.
- cace68f: Add validator and stage-runner plugins to the pipeline. `synthesize.validators`
  is now a list of names: the four built-ins are fixed, and any other name
  resolves to `<domain-pack>/validators/<name>.py` or the
  `distill_studio.validator` entry point. A canonical stage id can be replaced by
  `<domain-pack>/runners/<stage_id>.py` or a `distill_studio.stage_runner` entry
  point. `config check` resolves validator names without importing plugin code
  and warns about plugin-backed stages. The bundled skill reference and
  `docs/EXTENDING.md` document both contracts, with an installable example under
  `examples/plugins`.
- 9cbddf5: Add a foolproof training guide and a Simplified Chinese mirror. `docs/TRAINING.md`
  walks three scenarios end to end — prepare and read `doctor`, real `sft` on Apple
  silicon with MPS, and Linux + NVIDIA with a vLLM line, gateway and evaluation of
  the checkpoint — and records what each step should print, plus a troubleshooting
  table keyed by error code. `docs/zh/` mirrors the quickstart, the training guide
  and the agent setup in Simplified Chinese, the root README links both languages
  and an entry table for the scenarios, and the template READMEs and mirrors point
  at the new guide.
- e491dfd: Add the repository foundation: buildable monorepo skeleton (web app, embeddable
  entry, CLI, Python server and pipeline), CI with lint/typecheck/test/build plus a
  desensitization and secret scan, and contributor documentation.
- 1fd75e2: Host the Studio UI from an independent install: `serve` accepts `--static-dir`,
  finds an installed `@sparklumina/distill-studio` automatically, and falls back to
  a JSON hint only when no built app is available. Model presets now record
  verified licence metadata, and the API docs align the error codes with the
  gateway contract.
- b54d01d: `run --adapter sft` now exits 0 through the Node CLI and prints one JSON
  envelope. The training loop sent `transformers`' per-step log and the LoRA
  trainable-parameter report to stdout, which the CLI reserves for its envelope, so
  a successful training run ended with `engine_failed` and exit 1. The training
  body now writes that output to stderr, where the human-readable summary already
  lives. The training guide (English and Chinese), the deployment guide and the
  adapter reference describe the behaviour of this release: `sft` runs cleanly
  through the CLI, and `eval.target: local` and `eval.target: line` are implemented
  with their prerequisites and error codes.
