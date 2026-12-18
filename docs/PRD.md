# Distill Studio — Product Requirements Document (v0.1)

- Date: 2026-12-16
- Status: approved for v0.1 implementation; v0.1.3 released
- Related: [`docs/ROADMAP.md`](ROADMAP.md) — task breakdown and milestones; `docs/QUICKSTART.md`, `docs/CONCEPTS.md`, `docs/CONFIG.md`, `docs/API.md`, `docs/DEPLOY.md`, `docs/FAQ.md`, `docs/MCP.md`, `docs/HARNESSES.md`, `docs/ADAPTERS.md`, `docs/CLOUD.md` — user-facing documentation shipped with this version

---

## 1. Positioning

**Distill Studio is a local-compute, fast automated distillation and training platform for edge fast-action models, built to be driven directly by agents.**

- **Edge fast-action models**: small open models (0.6B–4B) tuned for on-device, low-latency decision/NLU tasks.
- **Localized compute**: the user brings the machine, GPU and base-model weights. Distill Studio never hosts training compute and never ships cloud-model keys.
- **Fast automated output**: pick a preset, bring data, let a teacher model help grow it, run the pipeline (`ingest → synthesize → render → mix → train → eval → gate → report`), then serve the result — the whole flow is visible in one web UI.
- **Agent-native (mandatory)**: Codex, Claude, WorkBuddy, DeepSeek harnesses and any harness that can run a command can drive the full flow through MCP, a JSON CLI, and a skill/AGENTS.md installer.

### 1.1 Goals for v0.1

1. **Standalone repository**: `sparklumina/distill-studio`, fresh git history, one generic codebase; no proprietary business assets, vocabulary, thresholds, paths or internal identifiers.
2. **Complete and easy to use**: first-run wizard, 8 model presets (Qwen series + small edge models) with weight-download guidance (weights are never bundled), data templates, environment doctor, one-click training/eval/serve, full monitoring and reports in the UI.
3. **Desensitized and generic**: every business concept is a configurable Domain Pack; config in `distill.yaml`.
4. **Compute/weights decoupled**: default training, inference and serving scripts for the preset models; adapter contracts and plugin interfaces for users' own scripts and services.
5. **Three user entry points**: one-command toy demo for newcomers; skill/AGENTS.md + MCP + JSON CLI for agent users; npm/PyPI packages, OpenAPI, adapters for power users.
6. **Release engineering**: GitHub Actions CI (with desensitization scan), changesets, GitHub Release, npm provenance, PyPI trusted publishing, GHCR image; skill maintained in-repo, tested end to end before each release, published together with the public release.
7. **Agent-native (mandatory)**: MCP stdio server (`distill-studio mcp`), JSON CLI with stable exit codes, `distill-studio skills install --for codex|claude|workbuddy|deepseek|all` and `agent-setup`, repo-root `AGENTS.md`, `docs/HARNESSES.md` and `scripts/verify-harness.sh`. First release must pass the full loop on Codex, Claude, WorkBuddy and DeepSeek harnesses (AC-15…AC-18).
8. **Cloud-model assistance (user's own OpenAI-compatible endpoint)**: one Provider config covers four roles — teacher (data synthesis/rewrite/labeling), judge (LLM judge for eval/gates), eval target (student-vs-cloud comparison), and optional L2/L3 data recipes. Budget guards, caching, no key ever persisted; acceptance AC-19…AC-21.

### 1.2 Non-goals for v0.1

- No training machines, GPU capacity, cloud-model credits or API keys are provided; no account or billing.
- No migration of proprietary business lines, data, rulers, thresholds or board harnesses.
- Full L2 RFT / L3 DAgger self-training loops are deferred to v0.2 (interfaces and docs reserved); v0.1 ships teacher-driven synthesis and LLM judge.
- No multi-tenant admin/annotation platform, no SaaS, no model quantization/export (hooks reserved).

---

## 2. Users and scenarios

| Persona | Scenario | Path | Entry |
| --- | --- | --- | --- |
| Newcomer | "See what distillation looks like" | one command → Studio with toy data → click train/eval → gates & report → Playground → wizard to connect a real model | `npx create-distill-studio my-studio` or `docker run`; 5-minute demo |
| Agent user | "Let Codex / Claude / WorkBuddy / DeepSeek harness set it up, run it, iterate" | install skill/AGENTS.md for the harness (or read repo `AGENTS.md`); agent drives via `distill-studio mcp` or `distill-studio --json` CLI; a harness needs only command execution, AGENTS.md reading, or MCP | `skills install --for <harness>|all`, `distill-studio mcp`, `docs/HARNESSES.md` |
| Power user | "I have my own training cluster / model service / judge" | install Python packages or embed the web UI; implement training/inference/judge adapters or use only one layer | npm `@sparklumina/distill-studio` (+ `./embed`), PyPI `distill-studio-server`, `distill-studio-pipeline`, Docker, OpenAPI |

Core loop: `create-distill-studio` → wizard (template + model preset → weight download guidance → import data → doctor → generate service config → run first round) → train → eval → gate → report → serve → Playground → iterate (compare runs on the same ruler).

---

## 3. Functional requirements

| ID | Feature | Description | Priority |
| --- | --- | --- | --- |
| FR-01 | Monorepo & release engineering | npm workspaces + Python subpackages; CI (lint/typecheck/test/build/desensitize-scan); changesets; release workflows | P0 |
| FR-02 | `distill.yaml` v1 config contract | Strict YAML; project/paths/models/stages/gates/data/synthesize/training/eval/inference/service; `config check` + JSON Schema export | P0 |
| FR-03 | Domain Pack | `tasks.yaml`, prompt templates, judge/validator plugins, mix profiles; `examples/toy-nlu` complete example | P0 |
| FR-04 | Generic pipeline | ingest → synthesize (optional) → render → mix → train → eval → gate → report; immutable artifacts with sha/seal/lineage; CLI per stage; `--json` | P0 |
| FR-05 | Training adapters | `sft` (full-param SFT via HF Transformers/TRL, optional extra), `mock` (no-GPU demo), `command` (user command template); unified contract + `metrics.json`; plugin interface | P0 |
| FR-06 | Default train/infer/serve scripts | Default scripts for preset models (train, vLLM serve, gateway, switch/reload); replaceable by user scripts; documented spec | P0 |
| FR-07 | Model presets + download guidance | 8 presets (id, HF/ModelScope repo, params, recommended use, default recipe, chat template); `models list`, `models download-guide`; never auto-download weights | P0 |
| FR-08 | Environment doctor | Python, GPU/VRAM, disk, deps, port occupancy, endpoint reachability, weights present, vLLM availability; copy-paste fix commands | P0 |
| FR-09 | First-run wizard (web) | Template/model → download guidance → data import → doctor → service config → first run; skippable via CLI | P0 |
| FR-10 | Server API + storage | SQLite: run/stage/artifact/seal/lineage; `/api/meta|overview|data|runs|eval|reports|board|health`; OpenAPI `/docs` | P0 |
| FR-11 | Generic Studio UI | Overview / Data / Training / Eval & Gates / Reports / Board & Trends / Serving / Config / Playground / Wizard; generic components (`GateTable`, `CompareCurves`, `IterationBar`, `VersionDiffCard`, `ConclusionCard`, `AsyncPanel`, …) | P0 |
| FR-12 | Inference gateway + supervisor | Multi-line gateway (Bearer/X-API-Key + scope; `/v1/infer`, OpenAI-compatible `/v1/chat/completions`, `/v1/models`, admin switch/reload/auto-update); supervisor (vLLM lifecycle, pointer, self-heal, orphan cleanup, GPU gate, warmup, rollback); `line.mode: vllm / openai_proxy / mock` | P0 |
| FR-13 | Playground | Lines tab, status cards, chat/single-turn, parameter recall/restore, Formatted/Raw, TTFT/total/model/sha, key in memory + sessionStorage only | P0 |
| FR-14 | npm packages | `@sparklumina/distill-studio` app + `./embed` library; CLI `distill-studio`, `create-distill-studio` | P0 |
| FR-15 | PyPI packages | `distill-studio-server`, `distill-studio-pipeline` (separate pyproject, Python ≥3.10, lean deps) | P0 |
| FR-16 | Docker one-click | Single image (server + web dist); compose with optional vllm and work volume; configurable ports | P0 |
| FR-17 | CLI & machine interface | `init/validate/doctor/models/data/train/eval/gate/report/run/serve/gateway/status/...`, all `--json`, stable exit codes | P0 |
| FR-18 | Skill & AGENTS.md | `skills/distill-studio/SKILL.md` + repo-root `AGENTS.md`; maintained in-repo; tested first; published with release | P0 |
| FR-19 | Docs | README, QUICKSTART, CONCEPTS, CONFIG, ADAPTERS, API, DEPLOY, FAQ, HARNESSES, MCP, CLOUD, CONTRIBUTING | P0 |
| FR-20 | Desensitization & compliance | Blacklist scan script (CI-required job), gitleaks, fresh git history, manual audit checklist, MIT license | P0 |
| FR-21 | Release mechanism | CI → changesets version PR → tag `vX.Y.Z` → GitHub Release → npm `--provenance`, PyPI trusted publishing, GHCR image | P0 |
| FR-22 | Three-persona acceptance | Clean machine, no GPU, `npx create-distill-studio` toy demo; agent drives full flow from SKILL.md; power user replaces training adapter and inference endpoint | P0 |
| FR-23 | Agent-native interface (harness-agnostic) | `distill-studio mcp` (MCP stdio server, tools listed in §9.1); `skills install` / `agent-setup`; all commands `--json --yes` non-interactive; loopback-only defaults, no telemetry | P0 (mandatory) |
| FR-24 | Harness adapters & installer | **Codex** (`~/.codex/AGENTS.md` or project `AGENTS.md` marked block), **Claude** (`~/.claude/skills/distill-studio/SKILL.md` or project `.claude/skills/`), **WorkBuddy** (probe its skill/AGENTS convention, print manual fallback), **DeepSeek harness** (prompt guidance block + CLI JSON / MCP when supported); idempotent, `--dry-run --json`, never overwrites user content | P0 (mandatory) |
| FR-25 | Harness docs & verification | `docs/HARNESSES.md` per-harness steps, example prompt, self-test, troubleshooting; `scripts/verify-harness.sh <harness>` runs the loop and records evidence | P0 (mandatory) |
| FR-26 | Cloud Provider config | `models.providers[]` (OpenAI-compatible, vendor-neutral; name/base_url/api_key_env/model/timeout/concurrency/roles); `providers check|list`; key only from env, never printed or persisted | P0 |
| FR-27 | Teacher-driven data synthesis | `synthesize` stage: tasks + seed samples → teacher generates/rewrites (variant)/labels candidates → validators (schema, dedupe, leak_check, no_new_facts) → accepted/rejected/report; `--dry-run` estimate, `--sample N`, `budget {max_calls, max_tokens, concurrency}` stop-and-keep; lineage `source=teacher`; mock teacher for CI | P0 |
| FR-28 | LLM judge & cloud eval target | `judge.kind: llm` with template + JSON contract `{passed, score, reason}`, retry once on parse failure then score 0, cache by (sample_sha, judge_sha, model), token/cost accounting in report, mock judge for CI; `eval.target: openai_proxy` (`target_kind=cloud`) for same-ruler comparison | P0 |

---

## 4. Core concepts

| Term | Meaning |
| --- | --- |
| **Project** | One `distill.yaml` + work directory = one distillation effort |
| **Domain Pack** | Task definitions, prompt templates, judge/validator plugins, mix profiles |
| **Data Version** | Frozen immutable snapshot (corpus/train/heldout + sha + checks) |
| **Stage / Run** | One pipeline step and one execution record |
| **Seal** | Content sha sealing of stage artifacts for reproducibility/audit |
| **Gate** | User-defined pass condition (e.g. `pass_rate >= 0.85`), shown item-by-item |
| **Model Line** | A serving line (model name, endpoint/vLLM port, defaults, ckpt root, prompt template) |
| **Provider** | A user's OpenAI-compatible cloud endpoint (base_url + model + key env), usable as teacher / judge / eval target |
| **Adapter** | Replaceable implementation: training adapter, inference adapter, judge |

---

## 5. Repository layout

```
distill-studio/
├─ packages/
│  ├─ web/          # @sparklumina/distill-studio → npm (app + ./embed + styles)
│  ├─ cli/          # distill-studio / create-distill-studio → npm
│  ├─ server/       # distill-studio-server → PyPI (FastAPI + core + inference gateway/supervisor)
│  └─ pipeline/     # distill-studio-pipeline → PyPI (stages + adapters + presets + plugins)
├─ examples/toy-nlu/         # toy domain pack (12 neutral intents, synthetic)
├─ templates/                # create-distill-studio templates (toy-nlu / structured-extract / chat-assistant / minimal)
├─ presets/                  # models.yaml + default scripts
├─ providers/                # cloud provider example configs (placeholders, no keys)
├─ mcp/                      # MCP server implementation + tool schemas
├─ harnesses/                # codex / claude / workbuddy / deepseek install templates & self-test
├─ skills/distill-studio/    # SKILL.md (+ references, scripts)
├─ scripts/                  # desensitize-scan.sh, verify-harness.sh, release helpers
├─ docs/                     # all documentation
├─ docker/                   # Dockerfile + docker-compose.yml
├─ .github/workflows/        # ci / release / publish-npm / publish-pypi / docker
└─ AGENTS.md · README.md · LICENSE (MIT) · CHANGELOG.md · changesets
```

Default ports (all configurable, loopback only): Studio 8427, gateway 8440, supervisor control 8443 (loopback), vLLM lines from 8441.

---

## 6. Model presets

8 presets (id / display / params / HF repo / use): `qwen3.5-0.8b` (0.8B, edge default), `qwen3-0.6b`, `qwen3-1.7b`, `qwen3.5-2b` (2B, main edge base), `qwen3.5-4b` (larger/teacher reference), `minicpm5-1b`, `lfm2.5-1.2b-instruct`, `lfm2-700m`. Weight repositories are verified online before release and recorded in `presets/models.yaml`; weights are never bundled — only metadata and download guidance (`models download-guide <id>`, `models pull <id> --yes`).

Default recipes (starting points, overridable in `distill.yaml`): 0.6B–0.8B: 10 ep / lr 2e-5→5e-6 / warmup 20 / gbs 32 / max_len 1024; 1.7B–2B: 3–5 ep / lr 1e-5 / gbs 32 / max_len 2048; 4B: 2 ep / lr 1e-5 / gbs 32 / max_len 4096.

---

## 7. `distill.yaml` v1 (excerpt)

```yaml
project: my-studio
version: 1
paths: { work_root: ./work, domain_pack: ./domain, models_dir: ./work/models }
models:
  providers:
    - name: cloud_teacher
      base_url: ${TEACHER_BASE_URL}
      api_key_env: TEACHER_API_KEY
      model: ${TEACHER_MODEL}
      timeout_s: 120
      concurrency: 4
      roles: [teacher]            # teacher | judge | eval_target
  teacher: cloud_teacher
  judge: { provider: cloud_judge, kind: llm, prompt_template: judges/llm_default.md, temperature: 0.0 }
stages:
  - { id: ingest,     kind: builtin }
  - { id: synthesize, kind: builtin, teacher: cloud_teacher, profile: default }  # optional
  - { id: render,     kind: builtin }
  - { id: mix,        kind: builtin, profile: default }
  - { id: train,      kind: adapter, adapter: sft }
  - { id: eval,       kind: builtin, judge: rule }
  - { id: gate,       kind: builtin, gates: [pass_rate, format_rate] }
  - { id: report,     kind: builtin }
gates:
  pass_rate:   { metric: pass_rate,   op: ">=", value: 0.85 }
  format_rate: { metric: format_rate, op: ">=", value: 0.98 }
synthesize:
  enabled: false
  modes: [variant]               # variant | generate | label
  rounds: 1
  per_task: 2
  sample: null
  budget: { max_calls: 200, max_tokens: 500000, concurrency: 4 }
  validators: [schema, dedupe, leak_check, no_new_facts]
training:
  adapter: sft                   # mock | sft | command
  preset: qwen3.5-0.8b
  base_model: ${BASE_MODEL_PATH}
  params: { epochs: 10, lr: 2.0e-5, global_batch: 32, micro_batch: 8, max_len: 1024, seed: 42 }
eval:
  target: mock                   # mock | local | openai_proxy | line
  params: { temperature: 0.0, max_tokens: 256 }
inference:
  port: 8440
  lines:
    - name: default
      mode: mock                 # mock | vllm | openai_proxy
      model_name: my-model-v1
      defaults: { temperature: 0.0, top_p: 1.0, max_tokens: 256, system_prompt: "" }
service: { host: 127.0.0.1, port: 8427, static_dir: web/dist }
```

Rules: strict YAML (no duplicate keys/aliases); relative paths resolve from the config file; secrets only via `${ENV}`; `config check` exports JSON Schema; unknown keys error with nearest-key suggestion.

---

## 8. Adapter contracts

- **Training** (`sft | mock | command` or entry point): command form `<cmd> --dataset <jsonl> --manifest <manifest.json> --base-model <path|id> --out <ckpt_dir> [--params <params.json>]`; exit 0; outputs ckpt + `metrics.json` `{status, steps, epochs, loss[], train_tokens, duration_s, peak_mem_gb}`; non-zero = failure, keep the scene. Python: `register(name, fn)` or entry point `distill_studio.train_adapter` with `TrainContext -> TrainResult`.
- **Inference line**: `vllm` (supervisor-managed), `openai_proxy` (forward to user base_url; keeps auth/error envelope/meta), `mock`; plugin via `distill_studio.inference_adapter`.
- **Judges**: rule YAML, Python `score(sample, prediction) -> {passed, score, details}`, or LLM judge (`models.judge`, template + JSON parse contract `{passed, score, reason}`, retry once, parse failure → score 0 + `parse_error`, cache by sha, token/cost in report, mock for CI).
- **Synthesize**: `tasks.yaml` + seed samples → teacher candidates → validators (schema/dedupe/leak_check/no_new_facts) → `data/synth/<run>/{candidates,accepted,rejected}.jsonl + report.json`; budget guard stops and keeps partial output; accepted samples enter `ingest` as a new Data Version with lineage `source=teacher`.
- **Frontend embed**: `@sparklumina/distill-studio/embed` → `mount(el, {baseUrl, token?, initialPath?, theme?}) -> {unmount}`.

---

## 9. CLI, MCP, skill & harnesses

### 9.1 CLI and MCP

```
distill-studio init|validate|doctor|models|providers|data|synthesize|train|eval|gate|report|run|serve|gateway|status
distill-studio mcp
distill-studio skills install --for <codex|claude|workbuddy|deepseek|all> [--project] [--dry-run]
distill-studio agent-setup --for <codex|claude|workbuddy|deepseek|all>
```

Exit codes: 0 ok; 1 execution failed; 2 config/usage error; 3 gate not passed; 4 environment gap. `--json` emits stable schema `{ok, error, stage, artifacts[], next}`; no command prompts interactively (`--yes` for confirmations).

MCP tools (stdio, no network; shared implementation with CLI): `ds_project_init`, `ds_config_validate`, `ds_doctor`, `ds_models_list`, `ds_providers_check`, `ds_synthesize`, `ds_data_validate`, `ds_data_freeze`, `ds_train`, `ds_eval`, `ds_gate`, `ds_report`, `ds_run`, `ds_status`, `ds_serve_info`, `ds_gateway_action` (16).

### 9.2 Per-harness adaptation (mandatory)

- **Codex**: `AGENTS.md` guidance block (project or `~/.codex/AGENTS.md`) installed by `skills install --for codex`; drives the CLI.
- **Claude (Claude Code / CodeClaw-like)**: `~/.claude/skills/distill-studio/SKILL.md` (or project `.claude/skills/` with `--project`); CLI or MCP.
- **WorkBuddy**: probe skill/AGENTS convention; print manual steps if not found; CLI JSON or MCP.
- **DeepSeek harness**: prompt guidance block / hand the skill file as tool instructions; CLI JSON; MCP when supported.
- **Unknown harness**: `agent-setup --for generic` prints the integration snippet (shell / AGENTS.md / MCP — any one suffices).
- Installer is idempotent (replaces marked block), `--dry-run --json` preview, never overwrites user content, never silently edits global config.

---

## 10. Acceptance

| ID | Check | Expected |
| --- | --- | --- |
| AC-01 | Clean macOS/Linux without GPU: `npx create-distill-studio demo --template toy-nlu` (or local tarball) | Project created, dependencies installed, Studio on 8427, toy data loaded |
| AC-02 | Wizard "first run" (mock train + mock eval) | 7 stages pass; all pages show real data; artifacts hashed; < 60s |
| AC-03 | `validate` / `config check` on missing/duplicate/unknown keys and out-of-root paths | exit 2 with field path + fix hint; valid config exit 0 |
| AC-04 | Install server/pipeline in a clean venv; install npm packages | No internal dependencies; imports and starts; tests pass |
| AC-05 | OpenAI-compatible endpoint via local mock HTTP: `line.mode: openai_proxy` + `/v1/infer`, `/v1/chat/completions`, auth 401/403/422/500, `meta` | Contract matches; key from env/keys.json only; logs never contain key |
| AC-06 | `training.adapter: command` pointing at a test script (fake ckpt + metrics.json) | Train succeeds, loss curve shown; non-zero script fails the stage with stderr tail |
| AC-07 | `line.mode: vllm` (or mock subprocess): switch ckpt, kill self-heal, warmup | Atomic pointer switch, `/v1/models` root check, rollback on failure |
| AC-08 | Playground: query (key in memory only), parameter changes, restore defaults, Formatted/Raw, 401 focuses key input | Responses match gateway; defaults come from `/health` |
| AC-09 | Gate with unreachable threshold | gate stage fails (exit 3); GateTable highlights failing items with delta; report marks not passed; failed samples browsable |
| AC-10 | Three personas: newcomer README path; fresh agent with only `skills/distill-studio/SKILL.md` completes init→edit gate→eval→read result; power user implements custom training adapter via plugin/command and embeds UI via npm embed | All three succeed without reading source; evidence recorded |
| AC-11 | `scripts/desensitize-scan.sh` over full repo incl. commit messages | 0 hits; injecting a blacklisted word fails; `gitleaks` clean |
| AC-12 | Release rehearsal (no public registry): `changeset version` → pack npm tarball, wheel, docker image → install and run AC-01 | Contents complete, versions consistent, changelog generated |
| AC-13 | `doctor` with missing Python / no GPU / port busy / no weights | Clear status + copy-paste fix; suggests mock mode without GPU |
| AC-14 | `models list --json` and `models download-guide <id>` | 8 presets complete; no auto-download; guidance points to public HF/ModelScope repos |
| AC-15 | **Codex harness**: `skills install --for codex`, new session asked in natural language to init toy project → mock run → read gate report | Completes without reading source; evidence = session log + `verify-harness.sh codex` |
| AC-16 | **Claude harness**: `skills install --for claude`, new session does init→edit gate→eval→read result; MCP tools callable | Completes; MCP returns structured results; evidence recorded |
| AC-17 | **WorkBuddy harness**: per `docs/HARNESSES.md`, same loop | Completes; installer probe/fallback and write locations verifiable |
| AC-18 | **DeepSeek harness**: per `docs/HARNESSES.md`, same loop (CLI JSON; MCP if supported) | Completes; `--json` output and exit codes consumed correctly |
| AC-19 | **Cloud provider & teacher synthesis**: mock OpenAI-compatible teacher (`providers check`, `synthesize --sample 3`); real endpoint smoke test when a key is available | `providers check` never prints key; synth artifacts + report; budget stop keeps partial output; validators filter; accepted samples enter ingest with `source=teacher` |
| AC-20 | **LLM judge & cloud eval target**: `judges/llm_demo` on toy samples (mock judge and real judge when available); `eval.target: openai_proxy` | Parse contract honored; retry/score-0 on parse failure; cache avoids repeat calls; report records judge tokens/cost; `target_kind=cloud` |
| AC-21 | **Cloud safety**: key only from env; logs/artifacts/report/SQLite/skill docs contain no key; missing provider gives readable error with example; auth/timeout errors are explicit and do not retry forever | grep clean; error envelope has `error.kind` (auth/timeout/rate_limit) and fix hint |

---

## 11. Non-functional requirements

- **Privacy**: telemetry off by default; data sent only to endpoints the user explicitly configures; secrets only in env or 600-permission `keys.json`; loopback-only defaults.
- **Performance**: Studio first paint < 2s locally; API list < 300ms; mock demo full loop < 60s; training log streaming ≤ 2s refresh.
- **Portability**: macOS/Linux; Python ≥ 3.10 (3.11/3.12 preferred); Node ≥ 18; runs without CUDA (mock/proxy).
- **Robustness**: every failure gives a readable reason, log path and fix suggestion; gate failure non-zero exit; path traversal rejected.
- **License**: MIT. No proprietary copyright headers in any file.

---

## 12. Open questions (non-blocking for development)

1. npm account/scope (`sparklumina` scope vs unscoped `distill-studio` / `create-distill-studio`) and trusted-publishing setup for the first npm publish.
2. PyPI project names and pending trusted publishers for `distill-studio-server` and `distill-studio-pipeline`.
3. Live agent sessions for harnesses whose CLI binaries are not present on the verification machine.
