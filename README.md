# Distill Studio

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Release: v0.1.1](https://img.shields.io/badge/release-v0.1.1-green.svg)](https://github.com/sparklumina/distill-studio/releases/latest)
![Node.js 18+](https://img.shields.io/badge/node-18%2B-3c873a.svg)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab.svg)

**English** | [简体中文](docs/zh/README.md)

**Edge fast-action model distillation, on your own compute, built for agents.**

Distill Studio is a self-hosted distillation workbench: pick a small base model, bring your data,
let a teacher model (cloud, OpenAI-compatible, yours) help grow and label it, train on your own GPU
or a local mock, evaluate with gates, and serve the resulting model behind an OpenAI-compatible
gateway — all visible in one web UI and drivable end-to-end by your coding agent.

- **Local-first**: everything runs on your machine or your server. No account, no telemetry.
- **Bring your own compute & weights**: we ship presets, recipes and download guidance; you
  download weights and run training on your hardware. No cloud model keys are built in.
- **Agent-native**: one MCP server, a JSON CLI, and a skill/AGENTS.md installer cover
  Claude Code, Codex, WorkBuddy, DeepSeek and any harness that can run a command.
- **Two supported flows**: pure SFT (NLU / extraction) and full distillation loop
  (data → render → mix/synthesize → train → eval → gate → report → serve).

<img src="docs/assets/overview.png" width="720" alt="Distill Studio overview page: project status, data versions, runs and gates">

| Report                                                                    | Training                                                                    |
| ------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| <img src="docs/assets/report.png" width="360" alt="Run report page">      | <img src="docs/assets/train.png" width="360" alt="Training progress page"> |

> **Status — v0.1.1 is released.** The CLI, Studio UI and API, inference gateway, pipeline and
> agent interfaces work end to end against the version-1 configuration contract. Each GitHub
> Release carries **five install packages**: three npm tarballs (`distill-studio`,
> `@sparklumina/distill-studio`, `create-distill-studio`) and two Python wheels
> (`distill-studio-server`, `distill-studio-pipeline`). The container image is published on GHCR as
> `ghcr.io/sparklumina/distill-studio:0.1.1` (`linux/amd64`, exact version tag per release). The npm registry and PyPI are **not published yet** — install
> from the Release assets below; the registry commands become equivalent once the packages are
> published (see [`docs/RELEASE.md`](docs/RELEASE.md)).

> **Language note:** the Studio web UI is currently Simplified Chinese only. The CLI, `--json`
> output, REST API and generated reports (`REPORT.md`) are in English.

## Give it to your coding agent

You can paste the following to your coding agent — Claude Code, Codex, WorkBuddy, DeepSeek, or any
agent that runs commands. Install Distill Studio first ([Quickstart](#quickstart), or the
[Docker image](#docker)); then give the agent one of two surfaces:

1. **Install the skill or guidance block** into the harness:

   ```sh
   distill-studio skills install --for claude    # or: codex | workbuddy | deepseek | all
   ```

2. **Or register the MCP server** (`distill-studio mcp`, 16 `ds_*` tools) in the agent's stdio
   MCP settings:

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

Then paste a task prompt:

```text
Using distill-studio, create a toy-nlu project in ./demo, run the mock pipeline
end to end, and tell me the gate verdict and where the report is.
```

The agent reads the skill or calls the MCP tools, runs the non-interactive CLI with `--json`, and
reports the verdict and artifact paths back to you. Four ready prompts (mock loop, config fix,
real training, cloud teacher/judge), per-harness setup and measured evidence are in
[`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md).

## Which file do I download?

Every GitHub Release attaches five install packages. They are the same files on every operating
system — **all five are cross-platform** (macOS Intel and Apple silicon, Linux x86_64 and arm64,
Windows inside WSL2): the Python wheels are pure Python (`py3-none-any`) and the npm tarballs are
plain JavaScript. There are no OS-specific downloads.

| Release file   | Package | What it is | Who needs it |
| --- | --- | --- | --- |
| `distill-studio-0.1.1.tgz` | `distill-studio` | The command-line tool: `init`, `doctor`, `validate`, `data`, `run`, `report`, `serve`, `gateway`, `skills install`, `mcp` | Everyone — it is the entry point for the Quickstart, scripts and coding agents |
| `sparklumina-distill-studio-0.1.1.tgz` | `@sparklumina/distill-studio` | The Studio web UI and the embeddable UI library | Everyone following the Quickstart — `distill-studio serve` hosts the UI automatically when this package is installed (optional only for pure CLI/agent use) |
| `create-distill-studio-0.1.1.tgz` | `create-distill-studio` | The project scaffolder with the four bundled templates (`toy-nlu`, `structured-extract`, `chat-assistant`, `minimal`) | Anyone starting a new project |
| `distill_studio_pipeline-0.1.1-py3-none-any.whl` | `distill-studio-pipeline` | The Python engine: data versions, eight-stage pipeline, training/eval/gate stages, adapters and judges | Everyone — required by every CLI command |
| `distill_studio_server-0.1.1-py3-none-any.whl` | `distill-studio-server` | The Python server: Studio API, inference gateway and supervisor | Everyone following the Quickstart — required for `serve` and `gateway` |
| `Source code (zip)` / `Source code (tar.gz)` | — | Auto-generated snapshots of the repository source, attached by GitHub | Contributors and local Docker builds only — **ignore these for a normal install** |

**Typical user: download all five.** One command fetches them:

```sh
gh release download v0.1.1 -R sparklumina/distill-studio -D ./dist
```

Or download the same files from the
[releases page](https://github.com/sparklumina/distill-studio/releases/latest). The Docker image is
separate: `ghcr.io/sparklumina/distill-studio:0.1.1` is built for `linux/amd64` only — see
[Docker](#docker).

## Quickstart

### Prerequisites

- **Node.js 18+** — for the CLI, the Studio UI and the project scaffolder.
- **Python 3.10+** — for the Python engine and server. **macOS ships Python 3.9**, which is too
  old: check `python3 --version`, and if it reports 3.9, install Python 3.10 or newer first (the
  installer from [python.org](https://www.python.org/downloads/) or `brew install python@3.12`),
  then confirm `python3 --version` again. With the system 3.9, `pip install` stops with
  `requires a different Python: 3.9.6 not in '>=3.10'`.
- **`gh` CLI (optional)** — only the `gh release download` command needs it. Without `gh`,
  download the same five files from the
  [releases page](https://github.com/sparklumina/distill-studio/releases/latest).
- **Docker (optional)** — only for the [Docker](#docker) path.

Five minutes to a passing gate. After the step below, the mock pipeline and the Studio need no
network, no GPU, no model weights and no API key.

> **Network:** installing fetches the packages' declared dependencies once — `yaml` for the CLI;
> `react`, `react-dom` and `react-router-dom` for the Studio UI; `pydantic`, `PyYAML`, `fastapi`,
> `uvicorn`, `httpx` and `distill-studio-pipeline` for the Python wheels. After that, the mock
> pipeline and the Studio run offline.

```sh
# 1. Download the v0.1.1 release assets (three npm tarballs + two Python wheels)
gh release download v0.1.1 -R sparklumina/distill-studio -D ./dist
#    or download the same five files from
#    https://github.com/sparklumina/distill-studio/releases/latest

# 2. Python engine (two wheels, into the interpreter you will use)
python3 -m venv .venv && . .venv/bin/activate
pip install ./dist/distill_studio_pipeline-0.1.1-py3-none-any.whl ./dist/distill_studio_server-0.1.1-py3-none-any.whl

# 3. CLI + Studio UI (two npm tarballs), no sudo
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.1.tgz ./dist/sparklumina-distill-studio-0.1.1.tgz
export PATH="$HOME/.local/bin:$PATH"

# 4. Scaffold a project (the generator itself is offline; it installs nothing)
npx ./dist/create-distill-studio-0.1.1.tgz my-studio --template toy-nlu
cd my-studio

# 5. Validate, freeze data, run the pipeline, read the report, open the Studio
export DISTILL_STUDIO_PYTHON="$PWD/../.venv/bin/python"   # if the venv is not your default python3
distill-studio validate
distill-studio data freeze --name toy-nlu-v1 --source template:toy-nlu
distill-studio run --json
distill-studio report
distill-studio serve        # http://127.0.0.1:8427
```

> **Install options (no sudo required by default).** `--prefix "$HOME/.local"` installs the two
> npm packages under your home directory without administrator rights; adding `$HOME/.local/bin` to
> `PATH` (or `export PATH="$HOME/.local/bin:$PATH"` in your shell profile) puts `distill-studio` on
> your path. If your npm global directory is already user-writable, plain
> `npm install -g ./dist/distill-studio-0.1.1.tgz ./dist/sparklumina-distill-studio-0.1.1.tgz`
> works as well. Prefer another style? Use `sudo npm install -g ...` for a system-wide install, or
> install inside the project:
>
> ```sh
> npm install --prefix .tools ./dist/distill-studio-0.1.1.tgz ./dist/sparklumina-distill-studio-0.1.1.tgz
> export PATH="$PWD/.tools/node_modules/.bin:$PATH"
> ```

What you should see:

- `validate` exits 0 and prints `Configuration is valid: …`.
- `data freeze` writes a content-addressed data version and 6 passing guard checks.
- `run --json` exits 0 with **28/30 heldout rows, pass rate 0.9333** and **gate 1/1** passed.
- `report` writes `work/reports/<run-id>/REPORT.md` and `report.json`.
- `serve` starts the Studio API and UI at <http://127.0.0.1:8427>. The Studio web UI is in
  Simplified Chinese; the CLI, `--json` output, REST API and reports are in English.
- If `pip install` stops with `requires a different Python: 3.9.6 not in '>=3.10'`, your
  `python3` is the macOS system 3.9 — recreate the virtual environment with a Python 3.10+
  interpreter (see [Prerequisites](#prerequisites)).

The tarballs and wheels are the install path until the registries are live. Once the packages are
published on npm and PyPI, the equivalent commands are
`npm create distill-studio@latest my-studio -- --template toy-nlu`,
`pip install distill-studio-server distill-studio-pipeline` and
`npm install -g distill-studio @sparklumina/distill-studio`; the downloaded wheels also install with
`pip install --find-links ./dist distill-studio-server distill-studio-pipeline`.

The generator is offline: it copies a template (toy NLU, structured extraction, chat assistant or
minimal) and never installs anything itself. `distill-studio` is the CLI and
`@sparklumina/distill-studio` supplies the Studio UI; installing both lets `serve` host the UI
automatically. The mock adapter in the toy template completes a full run without a GPU, and its
gate passes on 28 of 30 heldout rows (0.9333). `docs/QUICKSTART.md` has the long form, including
the repository-checkout path. On Windows use WSL2 for the engine and CLI — see
[`docs/FAQ.md`](docs/FAQ.md#windows-and-wsl).

## Pick your scenario

| Scenario | Time | What you need | Start here |
| --- | --- | --- | --- |
| **0. See it work** — mock pipeline, no GPU, no weights | 5–10 min | Node 18+, Python 3.10+ | [`docs/QUICKSTART.md`](docs/QUICKSTART.md) |
| **1. Train on a Mac** — real `sft` on Apple silicon (MPS), slow but real | ~half a day, mostly downloads | Node 18+, Python 3.10+, the `[train]` extra, model weights (1.2–1.5 GB for the smallest preset) | [`docs/TRAINING.md`](docs/TRAINING.md#scenario-1--a-mac-without-an-nvidia-gpu-slow-but-real-training) |
| **2. Train and serve on Linux + NVIDIA** — CUDA SFT, vLLM line, gateway, evaluate the checkpoint | ~half a day | Node 18+, Python 3.10+, an NVIDIA GPU, the `[train]` extra, model weights, vLLM for `mode: vllm` lines | [`docs/TRAINING.md`](docs/TRAINING.md#scenario-2--linux-with-an-nvidia-gpu-train-serve-evaluate) |
| **3. Hand it to a coding agent** — skill/AGENTS.md installer, MCP server, working prompts | 10 min | Node 18+, Python 3.10+, one supported harness | [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md) and [`docs/HARNESSES.md`](docs/HARNESSES.md) |

Every step, expected output and error code is in `docs/TRAINING.md`.
中文用户从 [`docs/zh/README.md`](docs/zh/README.md) 开始。

## Extending Distill Studio

Every layer has a documented extension point — zero-code config, a file in your domain pack, a
Python entry point, or an HTTP/JS interface:

| Extension point | What you can choose | Contract / entry point | Where |
| --- | --- | --- | --- |
| Training adapter | `mock`, `sft`, `command` (zero-code, runs your own argv), or a Python package | `distill_studio.train_adapter` entry point; `command` adapter in YAML | [`docs/EXTENDING.md`](docs/EXTENDING.md#training-adapters), [`docs/ADAPTERS.md`](docs/ADAPTERS.md) |
| Inference adapter | `mock`, `vllm`, `openai_proxy`, or your own factory | `distill_studio.inference_adapter` entry point | [`docs/EXTENDING.md`](docs/EXTENDING.md#inference-adapters) |
| Judge | rule YAML, Python `score(sample, prediction)`, LLM judge | `distill_studio.judge` entry point or `judges/<name>.py` | [`docs/EXTENDING.md`](docs/EXTENDING.md#judges) |
| Validators | `schema`, `dedupe`, `leak_check`, `no_new_facts`, or your own | `distill_studio.validator` entry point | [`docs/EXTENDING.md`](docs/EXTENDING.md#validators) |
| Stage runners | a custom stage id in `distill.yaml` | `distill_studio.stage_runner` entry point | [`docs/EXTENDING.md`](docs/EXTENDING.md#stage-runners) |
| Providers, teacher synthesis, LLM judge, cloud eval | OpenAI-compatible endpoints, `synthesize` stage, `judge.kind: llm`, `eval.target: openai_proxy` | `models.providers[]` in `distill.yaml` | [`docs/CLOUD.md`](docs/CLOUD.md), [`docs/EXTENDING.md`](docs/EXTENDING.md#providers) |
| Domain pack | your data, intents, slots, prompts and judges | `domain/` next to `distill.yaml` | [`docs/EXTENDING.md`](docs/EXTENDING.md#domain-packs), [`docs/CONFIG.md`](docs/CONFIG.md) |
| Studio REST API | any HTTP client, dashboard or script | OpenAPI at `/openapi.json`, interactive docs at `/docs` | [`docs/API.md`](docs/API.md), [`docs/EXTENDING.md`](docs/EXTENDING.md#studio-rest-api) |
| Frontend embed | mount the Studio inside your own page | `import { mount } from '@sparklumina/distill-studio/embed'` — `mount(el, { baseUrl, token, initialPath, theme })` | [`docs/EXTENDING.md`](docs/EXTENDING.md#embedding-the-studio-ui) |
| MCP server | agent tool integration | `distill-studio mcp`, 16 `ds_*` tools, schema in `mcp/tools.json` | [`docs/MCP.md`](docs/MCP.md), [`docs/EXTENDING.md`](docs/EXTENDING.md#mcp-server) |
| CLI scripting | shells, CI and agents | `--json` envelope `{ok, exit_code, command, stage, error, artifacts, next, data}`; exit codes `0` ok, `1` execution failure, `2` config/usage, `3` gate failed, `4` environment gap | [`docs/EXTENDING.md`](docs/EXTENDING.md#cli-json-envelope-and-exit-codes) |

## How it works

A run is a chain of eight stages, each recorded in the project's SQLite lineage database with its
artifacts and content-addressed data versions:

`ingest → synthesize (optional teacher pass) → render → mix → train → eval → gate → report`

- **Data versions** are content-addressed: freezing the same input always yields the same version
  id under `work/data/versions/`.
- **Training** goes through an adapter: `mock` for an offline demo, `sft` for real full-parameter
  SFT on CUDA or Apple MPS, `command` for anything else.
- **Evaluation** scores the heldout split with a rule judge, a Python judge or an LLM judge, and
  shows per-gate metrics in the evaluation dashboard:

  <img src="docs/assets/eval.png" width="720" alt="Evaluation dashboard with gate results and metrics">

- **Gates** compare metrics with thresholds; a failed gate still writes the report and exits `3`.
- **Serving**: `distill-studio serve` hosts the Studio API and UI on `127.0.0.1:8427`;
  `distill-studio gateway` puts a trained model behind an OpenAI-compatible endpoint on
  `127.0.0.1:8440`.

Everything lives in the project directory: `distill.yaml`, `domain/` and `work/`. See
[`docs/CONCEPTS.md`](docs/CONCEPTS.md).

## Docker

A single image serves the Studio API and the built web app from one origin. The image is published
on GHCR as `ghcr.io/sparklumina/distill-studio:0.1.1` (`linux/amd64`; 0.x releases publish only the
exact version tag — there is no `latest`). Pull it and run it against a work directory and a
configuration directory (the host directories must be writable by uid 10001):

```sh
git clone https://github.com/sparklumina/distill-studio.git && cd distill-studio
mkdir -p docker/work docker/config
cp docker/config.example.yaml docker/config/distill.yaml
cp -R templates/toy-nlu/domain docker/config/domain
chown -R 10001:10001 docker/work docker/config
cd docker
docker run --rm -p 127.0.0.1:8427:8427 \
  -v ./work:/work -v ./config:/config \
  ghcr.io/sparklumina/distill-studio:0.1.1
```

The image is `linux/amd64` only. On Apple silicon, Docker Desktop's amd64 emulation runs it, or
build the image natively from the repository (`docker compose -f docker/docker-compose.yml up --build`).
On Windows, use WSL2. See [`docker/README.md`](docker/README.md) for the bind mounts, uid 10001
ownership and environment variables.

## Who it is for

| You are… | Start here |
| --- | --- |
| New to distillation | The [Quickstart](#quickstart) above — the toy demo runs with no GPU, no weights and no API key — or [Docker](#docker) |
| Using an agent harness | The [coding-agent section](#give-it-to-your-coding-agent) and [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md), or `distill-studio skills install --for codex\|claude\|workbuddy\|deepseek\|all` / `distill-studio mcp` — see [`docs/HARNESSES.md`](docs/HARNESSES.md) |
| A power user | Install the engine from the Release wheels (or `pip install distill-studio-server distill-studio-pipeline` once published on PyPI), embed the Studio UI with `@sparklumina/distill-studio/embed`, and read the adapter contracts in [`docs/ADAPTERS.md`](docs/ADAPTERS.md) and [`docs/EXTENDING.md`](docs/EXTENDING.md) |

## Documentation

- [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md) — hand the workbench to your coding agent: harness setup, MCP, ready prompts, measured evidence
- [`docs/QUICKSTART.md`](docs/QUICKSTART.md) — first run, both entry paths, expected numbers
- [`docs/TRAINING.md`](docs/TRAINING.md) — real training on a Mac or Linux+NVIDIA, serving the result, agent setup
- [`docs/zh/AGENT-GUIDE.md`](docs/zh/AGENT-GUIDE.md), [`docs/zh/README.md`](docs/zh/README.md), [`docs/zh/QUICKSTART.md`](docs/zh/QUICKSTART.md), [`docs/zh/TRAINING.md`](docs/zh/TRAINING.md) — the same guides in Simplified Chinese
- [`docs/CONCEPTS.md`](docs/CONCEPTS.md) — project, data version, run, gate and report
- [`docs/CONFIG.md`](docs/CONFIG.md) — every `distill.yaml` key, type and default
- [`docs/API.md`](docs/API.md) — the Studio HTTP API, auth and error envelope
- [`docs/DEPLOY.md`](docs/DEPLOY.md) — long-running services, Docker, CORS and upgrades
- [`docs/FAQ.md`](docs/FAQ.md) — error codes and the shortest fix
- [`docs/MCP.md`](docs/MCP.md) — the agent-facing MCP server
- [`docs/HARNESSES.md`](docs/HARNESSES.md) — installing into Codex, Claude, WorkBuddy, DeepSeek
- [`docs/ADAPTERS.md`](docs/ADAPTERS.md) — training, inference, judge and script contracts
- [`docs/EXTENDING.md`](docs/EXTENDING.md) — writing validator, stage-runner and adapter plugins, embedding the UI, REST API and CLI envelope
- [`docs/CLOUD.md`](docs/CLOUD.md) — teacher, LLM judge and cloud eval targets
- [`docs/RELEASE.md`](docs/RELEASE.md) — release flow, version discipline and the remaining registry setup
- [`docs/PRD.md`](docs/PRD.md) — the full product specification
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — task breakdown and milestones
- [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), [`AGENTS.md`](AGENTS.md) — contributor and agent guides

## License

MIT — see [`LICENSE`](LICENSE).

Contributions are welcome: read [`CONTRIBUTING.md`](CONTRIBUTING.md) and run the checks it lists.

Privacy and security: local-first by default, no telemetry, no built-in API keys; provider keys
are read from the environment variables you name, and the gateway key file stays on your machine.
