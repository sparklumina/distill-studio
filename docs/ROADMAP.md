# Distill Studio — Roadmap & Tasks (v0.1)

Derived from [PRD](PRD.md) v0.1. Tasks R-01…R-14 are executed in dependency order; all are
required for the first release candidate.

> Status: R-01…R-14 are complete; v0.1.3 is publicly released as a GitHub Release
> with the npm tarballs and the Python wheels attached, and the container image
> is published on GHCR. Publication to the npm registry and PyPI remains.

| Task | Owner | Goal | Depends | Main deliverables |
| --- | --- | --- | --- | --- |
| R-01 | engineering | Repo foundation: monorepo skeleton (web/cli/server/pipeline), npm workspaces + Python subpackages, CI (lint/typecheck/test/build), `scripts/desensitize-scan.sh` + gitleaks, changesets, LICENSE (MIT) | — | Buildable skeleton, green CI, scan works and catches injected sample |
| R-02 | engineering | `distill.yaml` v1 schema (pydantic + strict YAML + JSON Schema export), `validate`, CLI skeleton (`--json`, exit codes), `presets/models.yaml` (8 presets) + download guidance | R-01 | Contract code, schema, presets, tests |
| R-03 | engineering | Pipeline core: ingest/render/mix/train/eval/gate/report, SQLite lineage, seals, `mock` + `command` adapters, rule judge, `examples/toy-nlu` (12 intents synthetic); `run --from ingest --to report` all green with mock | R-02 | Pipeline package, toy-nlu, tests, demo log + artifact shas |
| R-04 | engineering | Server core + API: SQLite store, `/api/meta|overview|data|runs|eval|reports|board|health`, OpenAPI, local single-user + optional token, static web hosting, path safety | R-02, R-03 | Server package, API docs, pytest, curl evidence |
| R-05 | engineering | Inference gateway + supervisor (vllm/openai_proxy/mock): auth+scope, `/v1/infer`, `/v1/chat/completions`, `/v1/models`, admin switch/reload/auto-update, keys.json hot-load, supervisor pointer/health/self-heal/orphan cleanup/GPU gate/warmup/rollback | R-02 | Inference module, tests, evidence |
| R-06 | design | Design brief: IA & routes, wizard steps/states, every page layout & states, generic component specs (GateTable/CompareCurves/IterationBar/VersionDiffCard/ConclusionCard/Playground/Paper Workbench style), first-run experience | parallel after R-01; needs R-02 fields + R-04 API draft | `design/BRIEF.md`, component specs, wireframes, checklist |
| R-07 | engineering (+design review) | Frontend: generic Studio pages (data-driven from `/api/meta`), wizard, Playground, generic components, embed lib, npm build + size measurement, no domain hardcoding; vitest + e2e (toy demo) | R-06, R-04 | web package, build artifacts, tests, screenshots, `npm pack` rehearsal |
| R-08 | engineering | Default scripts & recipes: `presets/scripts/{train_sft,train_mock,serve_vllm,serve_gateway,switch_ckpt,auto_update,eval_run}.sh` + Python impl; recipe tiers; `ADAPTERS.md` contracts (training/inference/judge/validator + entry points + JSON Schema) | R-02, R-03, R-05 | Scripts, recipes, ADAPTERS.md, contract tests |
| R-09 | engineering | Experience layer: `create-distill-studio` scaffolding & templates (toy-nlu/structured-extract/chat-assistant/minimal), Dockerfile single image + compose, `--no-install`, one-command start, port/dir generation | R-02, R-04, R-07 | CLI package, templates, Docker, package rehearsal evidence |
| R-10 | maintainer + engineering review | `skills/distill-studio/SKILL.md` (+ references), root `AGENTS.md`, `docs/` (QUICKSTART/CONCEPTS/CONFIG/API/DEPLOY/FAQ/CONTRIBUTING/HARNESSES/MCP/CLOUD), README; self-test in a clean session | interfaces stable after R-02–R-09 | skill, docs, self-test record |
| R-11 | maintainer | Desensitization audit & release rehearsal: scan zero, manual checklist, fresh history, AC-01…AC-21 verified independently (clean-machine toy demo, three personas, command adapter, proxy endpoint, doctor, gate failure, injected scan test, four harness loops AC-15…AC-18, cloud checks AC-19…AC-21), release rehearsal (changesets → npm pack/wheel/docker → unpack and run AC-01) | R-01–R-10, R-13, R-14 | Acceptance report, evidence, rehearsal record |
| R-12 | maintainer | Public release: trial walkthrough of SKILL.md and the npx paths → issues → fixes → public repository, GitHub Release with the offline packages, GHCR image, then npm/PyPI publication and skill publish | R-11 + approval | Trial issue list & fixes, release record |
| R-13 | engineering | Agent-native interface (FR-23…FR-25, mandatory): `distill-studio mcp` (16 tools shared with CLI `--json`), `skills install --for codex|claude|workbuddy|deepseek|all [--project] [--dry-run]`, `agent-setup`, non-interactive CLI, `scripts/verify-harness.sh <harness>` (doctor→init toy→run mock→read report), `docs/HARNESSES.md`, tests + per-harness evidence | R-02, R-03, R-04 | mcp module, installer, verify-harness.sh, HARNESSES.md, tests, evidence |
| R-14 | engineering | Cloud assistance (FR-26…FR-28): `models.providers[]`, `providers check|list`, `synthesize` stage (teacher generate/rewrite/label, validators, budget guard, dry-run/sample), `judge.kind: llm` (contract, retry, cache, token/cost, mock), `eval.target: openai_proxy` (`target_kind=cloud`), error envelope auth/timeout/rate_limit, `docs/CLOUD.md`, `providers/` examples, tests + smoke evidence | R-02, R-03 | providers module, synthesize stage, LLM judge, CLI/MCP tools, tests, CLOUD.md, evidence |

## Milestones

| Milestone | Tasks | Estimate |
| --- | --- | --- |
| M1 Foundation | R-01, R-02, R-03 | 3–4 person-days |
| M2 Serving & cloud | R-04, R-05, R-14 | 5–7 person-days |
| M3 Frontend | R-06, R-07 (parallel with M1/M2) | 4–5 person-days |
| M4 Scripts, experience, agents | R-08, R-09, R-13, R-10 | 4–5 person-days |
| M5 Acceptance & release prep | R-11, R-12 | 1–2 person-days + trial window |

Calendar estimate to first release candidate: ~9–11 working days with parallel tracks.
Publishing to npm and PyPI (and syncing the published skill) follows the release checklist in docs/RELEASE.md.

## Community roadmap

Checked items are done and verified in this repository; open items are directions you can claim — open an
issue or a pull request (see [`CONTRIBUTING.md`](../CONTRIBUTING.md)) and say which one you are taking.
The same checklist appears in the README under "Contribute" / "参与共创".

- [x] Eight-stage pipeline with gates and reports
- [x] Studio web UI and REST API
- [x] OpenAI-compatible gateway and supervisor
- [x] MCP server (16 `ds_*` tools) and `skills install`
- [x] Four project templates: `toy-nlu`, `structured-extract`, `chat-assistant`, `minimal`
- [x] Eight edge model presets (0.6B–4B)
- [x] Docker image (GHCR, `linux/amd64`)
- [x] Claude Code live session passed on both surfaces (skill and MCP, 25 PASS / 0 FAIL; see
      [`HARNESSES.md`](HARNESSES.md#live-session-record--2026-12-17))
- [ ] Publication to the npm registry and PyPI
- [ ] More vertical Domain Packs (sanitized templates and judges for smart hardware, support, healthcare, finance, developer tools)
- [ ] SGLang / MLX / llama.cpp / Ollama inference adapters
- [ ] LoRA / QLoRA training adapter
- [ ] English web UI and more visual comparison tools
- [ ] Measured comparison data and charts for real edge small models (0.5B / 1.5B / 3B class) on vertical tasks
- [ ] Codex / WorkBuddy / DeepSeek live sessions (script-level verification only so far)
