# Distill Studio

**English** | [简体中文](docs/zh/README.md)

**Edge fast-action model distillation, on your own compute, built for agents.**

Distill Studio is a self-hosted distillation workbench: pick a small base model, bring your data,
let a teacher model (cloud, OpenAI-compatible, yours) help grow and label it, train on your own GPU
or a local mock, evaluate with gates, and serve the resulting model behind an OpenAI-compatible
gateway — all visible in one web UI and drivable end-to-end by an agent.

- **Local-first**: everything runs on your machine or your server. No account, no telemetry.
- **Bring your own compute & weights**: we ship presets, recipes and download guidance; you
  download weights and run training on your hardware. No cloud model keys are built in.
- **Agent-native**: one MCP server, a JSON CLI, and a skill/AGENTS.md installer cover
  Codex, Claude, WorkBuddy, DeepSeek harnesses and any harness that can run a command.
- **Two supported flows**: pure SFT (NLU / extraction) and full distillation loop
  (data → render → mix/synthesize → train → eval → gate → report → serve).

> Status: v0.1.0 is released. The toy demo, CLI, Studio API, inference gateway
> and agent interfaces work end to end against the version-1 configuration
> contract. The GitHub Release ships the npm tarballs and the Python wheels;
> the npm registry, PyPI and the GHCR image are published once the repository is
> public.

## Quickstart

```sh
npm create distill-studio@latest my-studio -- --template toy-nlu
cd my-studio
python3 -m pip install distill-studio-server distill-studio-pipeline
npm install -g distill-studio @sparklumina/distill-studio
distill-studio validate
distill-studio data freeze --name toy-nlu-v1 --source template:toy-nlu
distill-studio run --json
distill-studio serve
```

The generator is offline: it copies a template (toy NLU, structured extraction,
chat assistant or minimal) and never installs anything itself. `distill-studio`
is the CLI and `@sparklumina/distill-studio` supplies the Studio UI; installing
both lets `serve` host the UI automatically. The mock adapter
in the toy template completes a full run without a GPU, and its gate passes on
28 of 30 heldout rows (0.9333). `docs/QUICKSTART.md` has the long form,
including the repository-checkout path. A single-image Docker setup lives in
[`docker/`](docker/README.md):

```sh
docker compose -f docker/docker-compose.yml up --build
```

## Pick your scenario

| Scenario | Time | Start here |
| --- | --- | --- |
| **0. See it work** — mock pipeline, no GPU, no weights | 5–10 min | [`docs/QUICKSTART.md`](docs/QUICKSTART.md) |
| **1. Train on a Mac** — real `sft` on Apple silicon (MPS), slow but real | ~half a day, mostly downloads | [`docs/TRAINING.md`](docs/TRAINING.md#scenario-1--a-mac-without-an-nvidia-gpu-slow-but-real-training) |
| **2. Train and serve on Linux + NVIDIA** — CUDA SFT, vLLM line, gateway, evaluate the checkpoint | ~half a day | [`docs/TRAINING.md`](docs/TRAINING.md#scenario-2--linux-with-an-nvidia-gpu-train-serve-evaluate) |
| **3. Hand it to a coding agent** — skill/AGENTS.md installer, MCP server, working prompts | 10 min | [`docs/TRAINING.md`](docs/TRAINING.md#scenario-3--connect-your-coding-agent) and [`docs/HARNESSES.md`](docs/HARNESSES.md) |

Scenario 0 needs only Node 18+ and Python 3.10+. Scenarios 1 and 2 add the
training extra, model weights (1.2–1.5 GB for the smallest preset) and a model
download; every step, expected output and error code is in `docs/TRAINING.md`.
中文用户从 [`docs/zh/README.md`](docs/zh/README.md) 开始。

## Who it is for

| You are… | Start here |
| --- | --- |
| New to distillation | `npx create-distill-studio my-studio` (toy demo runs with no GPU) or Docker |
| Using an agent harness | `distill-studio skills install --for codex\|claude\|workbuddy\|deepseek\|all` or `distill-studio mcp` — see `docs/HARNESSES.md` |
| A power user | `pip install distill-studio-server distill-studio-pipeline`, or embed the web UI with `@sparklumina/distill-studio/embed`; adapter contracts in `docs/ADAPTERS.md` |

## Documentation

- `docs/QUICKSTART.md` — first run, both entry paths, expected numbers
- `docs/TRAINING.md` — real training on a Mac or Linux+NVIDIA, serving the result, agent setup
- `docs/zh/` — the same quickstart, training guide and agent guide in Simplified Chinese
- `docs/CONCEPTS.md` — project, data version, run, gate and report
- `docs/CONFIG.md` — every `distill.yaml` key, type and default
- `docs/API.md` — the Studio HTTP API, auth and error envelope
- `docs/DEPLOY.md` — long-running services, Docker, CORS and upgrades
- `docs/FAQ.md` — error codes and the shortest fix
- `docs/MCP.md` — the agent-facing MCP server
- `docs/HARNESSES.md` — installing into Codex, Claude, WorkBuddy, DeepSeek
- `docs/ADAPTERS.md` — training, inference, judge and script contracts
- `docs/EXTENDING.md` — writing validator, stage-runner and adapter plugins
- `docs/CLOUD.md` — teacher, LLM judge and cloud eval targets
- `docs/PRD.md` — the full product specification
- `docs/ROADMAP.md` — task breakdown and milestones
- `docs/DEVELOPMENT.md`, `docs/RELEASE.md` — contributor and release notes

## License

MIT — see `LICENSE`.
