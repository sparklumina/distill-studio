<div align="center">

<h1>Distill Studio</h1>

**Distill a big model's know-how into a small edge model you own. Hand the whole training grind to your coding agent.**

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a> <a href="https://github.com/sparklumina/distill-studio/releases/latest"><img src="https://img.shields.io/badge/release-v0.1.3-green.svg" alt="Release: v0.1.3"></a> <img src="https://img.shields.io/badge/node-18%2B-3c873a.svg" alt="Node.js 18+"> <img src="https://img.shields.io/badge/python-3.10%2B-3776ab.svg" alt="Python 3.10+">
</p>

<p align="center">
  <a href="#quickstart">Quickstart</a> · <a href="#agent-native">Agent-native</a> · <a href="#why-distill-studio">Why Distill Studio</a> · <a href="#contribute">Contribute</a>
</p>

**English** | [简体中文](docs/zh/README.md)

</div>

Distill Studio is a self-hosted, agent-native workbench for distilling edge models: pick a small base model, bring your own data, let a coding agent drive the eight-stage pipeline — optional teacher synthesis, training, evaluation, gates, reports — and put the result behind an OpenAI-compatible gateway. No account, no telemetry.

<img src="docs/assets/agent-demo.gif" width="820" alt="Real 0.1.3 demo: the left terminal shows real CLI and gateway output, the right side shows the Studio evaluation and gate page">

## Why Distill Studio

Hosted APIs are expensive, slow and send your data off-site; generic fine-tuning leaves you with scattered scripts, no shared yardstick and a human babysitting every run. Distill Studio's answer is blunt: **distill the big model's capability into a small edge model you own, hand the tedious loop to your coding agent, and keep 100% of the data, weights and compute.**

| What you care about | Hosted closed API                    | Traditional fine-tuning               | Distill Studio                                                                    |
| ------------------- | ------------------------------------ | ------------------------------------- | --------------------------------------------------------------------------------- |
| Cost                | Pay per call, the bill only grows    | Time sinks into glue scripts and watching dashboards | Distill once, then run on hardware you picked                       |
| Latency             | Every call crosses the network       | No common yardstick, so speed is a guess | A small edge model answers locally; latency is set by your hardware            |
| Offline             | Dead the moment the network is       | Pipeline lives in someone's head      | The mock loop is fully offline; real training only waits for a one-time weight download |
| Data                | Leaves your boundary                 | Local, but the versions are a mess    | Data, weights and compute stay 100% with you                                      |
| Control             | Price changes, rate limits, shutdowns| Scripts on one laptop, nobody to hand it to | MIT-licensed; recipes, gates, reports and lineage are all auditable         |
| Who does the work   | The vendor's black box               | You, watching dashboards             | Your coding agent drives the eight stages, reads the report on a failed gate, tunes and reruns |

- **Local-first**: everything runs on your machine or your server. No account, no telemetry.
- **Bring your own compute & weights**: we ship presets, recipes and download guidance; you download weights and run training on your hardware. No cloud model keys are built in.
- **Agent-native**: one MCP server, a JSON CLI, and a skill/AGENTS.md installer cover Claude Code, Codex, WorkBuddy, DeepSeek and any harness that can run a command.
- **Two supported flows**: pure SFT (NLU / extraction) and the full distillation loop (data → render → mix/synthesize → train → eval → gate → report → serve).

## Agent-native

Hand the whole workbench to your coding agent — you state the goal, it runs the loop. Install Distill Studio first ([Quickstart](#quickstart), or the [Docker image](#docker)); then give the agent one of two surfaces:

1. **Install the skill or guidance block** into the harness:

   ```sh
   distill-studio skills install --for claude    # or: codex | workbuddy | deepseek | all
   ```

2. **Or register the MCP server** (`distill-studio mcp`, 16 `ds_*` tools) in the agent's stdio MCP settings:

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

The agent reads the skill or calls the MCP tools, runs the non-interactive CLI with `--json`, and reports the verdict and artifact paths back to you. When a gate fails, it reads `REPORT.md` and the failing samples, changes config, data or the judge, and reruns until the gate passes — then puts the model behind the gateway:

```mermaid
flowchart LR
    H["You: one request"] --> A["Coding agent"]
    A --> P["8-stage pipeline"]
    P --> G{"Gate passed?"}
    G -->|"No: read the report, tune, rerun"| P
    G -->|"Yes"| W["OpenAI-compatible gateway<br/>distill-studio gateway :8440"]
    A -.->|"skills install / MCP ds_* / CLI --json"| P
```

`ingest → synthesize (optional teacher pass) → render → mix → train → eval → gate → report → serve / gateway`

Evaluation dashboard and gates, training progress and lineage:

| Evaluation dashboard and gates                                                                  | Training progress and lineage                                                       |
| ----------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| <img src="docs/assets/eval.png" width="480" alt="Evaluation dashboard with gate results and metrics"> | <img src="docs/assets/train.png" width="480" alt="Training progress and lineage"> |

Both flows are supported: vertical SFT straight on your own data, or teacher-model synthesis and LLM judging through a cloud or local endpoint. Four ready prompts (mock loop, config fix, real training, cloud teacher/judge), per-harness setup and the measured Claude Code live-session record are in [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md).

## Quickstart

The only prerequisites are **Node.js 18+** and **Python 3.10+** — the installer checks both and tells you what to install if something is missing. The mock loop below needs no GPU, no model weights and no API key, and takes five minutes to a passing gate.

```sh
# 1. One-line install: fetch the v0.1.3 release assets, create a Python venv, install the CLI and Studio UI
curl -fsSL https://raw.githubusercontent.com/sparklumina/distill-studio/main/scripts/install.sh | sh
. "$HOME/.local/share/distill-studio/env.sh"   # the env file the installer wrote (or export the two variables yourself)

# 2. Create a project → freeze data → run the pipeline → read the report
distill-studio init my-studio --template toy-nlu && cd my-studio
distill-studio data freeze --name toy-nlu-v1 --source template:toy-nlu
distill-studio run --json
distill-studio report

# 3. Open the Studio and the OpenAI-compatible gateway
distill-studio serve      # Studio: http://127.0.0.1:8427
distill-studio gateway    # OpenAI-compatible gateway: http://127.0.0.1:8440
```

The mock adapter hits 28 of 30 heldout rows (93.3%), the gate passes 1/1, and `report` writes `work/reports/<run-id>/REPORT.md`. `gateway` serves a `mock` inference line whose model name is `toy-nlu`; it needs the key file even for that line — without it every `/v1/*` call returns 401 — so create it once with `distill-studio-gateway -c ./distill.yaml --init-keys` (on `PATH` after sourcing `env.sh`; printed once, never commit it) and have clients send `Authorization: Bearer <infer key>`.

> **Network:** installing fetches the packages' declared dependencies once — `yaml` for the CLI;
> `react`, `react-dom` and `react-router-dom` for the Studio UI; `pydantic`, `PyYAML`, `fastapi`,
> `uvicorn`, `httpx` and `distill-studio-pipeline` for the Python wheels. After that, the mock
> pipeline and the Studio run offline.

<details>
<summary>📦 Expand: what's in each package / FAQ</summary>

**What the installer does.** `scripts/install.sh` checks for `curl` (or `wget`), `tar`, Node.js 18+, npm and Python 3.10+, downloads the five v0.1.3 release assets straight into `~/.local/share/distill-studio/dist` (no GitHub API call), creates a Python virtual environment at `~/.local/share/distill-studio/venv` and installs both wheels into it, installs the CLI and Studio UI with `npm install -g --prefix "$HOME/.local"` (no sudo), writes `~/.local/share/distill-studio/env.sh` and prints the next steps. It never edits your shell profile and can be re-run. Options: `--version <x.y.z>` for another release, `--from-dir <dir>` to install from five assets you already downloaded, `--help`. Environment overrides: `DISTILL_STUDIO_VERSION`, `DISTILL_STUDIO_BASE_URL`, `DISTILL_STUDIO_HOME`, `DISTILL_STUDIO_PREFIX`, `DISTILL_STUDIO_PYTHON`.

**Which file do I download?** Every GitHub Release attaches five install packages. They are the same files on every operating system — **all five are cross-platform** (macOS Intel and Apple silicon, Linux x86_64 and arm64, Windows inside WSL2): the Python wheels are pure Python (`py3-none-any`) and the npm tarballs are plain JavaScript. There are no OS-specific downloads.

| Release file | Package | What it is | Who needs it |
| --- | --- | --- | --- |
| `distill-studio-0.1.3.tgz` | `distill-studio` | The command-line tool: `init`, `doctor`, `validate`, `data`, `run`, `report`, `serve`, `gateway`, `skills install`, `mcp` | Everyone — it is the entry point for the Quickstart, scripts and coding agents |
| `sparklumina-distill-studio-0.1.3.tgz` | `@sparklumina/distill-studio` | The Studio web UI and the embeddable UI library | Everyone following the Quickstart — `distill-studio serve` hosts the UI automatically when this package is installed (optional only for pure CLI/agent use) |
| `create-distill-studio-0.1.3.tgz` | `create-distill-studio` | The project scaffolder with the four bundled templates (`toy-nlu`, `structured-extract`, `chat-assistant`, `minimal`) | Anyone starting a new project |
| `distill_studio_pipeline-0.1.3-py3-none-any.whl` | `distill-studio-pipeline` | The Python engine: data versions, eight-stage pipeline, training/eval/gate stages, adapters and judges | Everyone — required by every CLI command |
| `distill_studio_server-0.1.3-py3-none-any.whl` | `distill-studio-server` | The Python server: Studio API, inference gateway and supervisor | Everyone following the Quickstart — required for `serve` and `gateway` |
| `Source code (zip)` / `Source code (tar.gz)` | — | Auto-generated snapshots of the repository source, attached by GitHub | Contributors and local Docker builds only — **ignore these for a normal install** |

**Status — v0.1.3 is released.** The toy demo, CLI, Studio UI and API, inference gateway, pipeline and agent interfaces work end to end against the version-1 configuration contract. The container image is published on GHCR as `ghcr.io/sparklumina/distill-studio:0.1.3` (`linux/amd64`; exact version tag per release). The npm registry and PyPI are **not published yet** — install from the Release assets or `scripts/install.sh`; the registry commands become equivalent once the packages are published (see [`docs/RELEASE.md`](docs/RELEASE.md)).

**Manual download and install (without the script).** The typical user downloads all five:

```sh
gh release download v0.1.3 -R sparklumina/distill-studio -D ./dist
# or download the same five files from
# https://github.com/sparklumina/distill-studio/releases/latest
```

The `gh` CLI is optional — only `gh release download` needs it. The Docker image is a separate path (`ghcr.io/sparklumina/distill-studio:0.1.3`, `linux/amd64` only) — see [Docker](#docker).

Manual install (no sudo):

```sh
# 1. Python engine (two wheels, into the interpreter you will use)
python3 -m venv .venv && . .venv/bin/activate
pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl

# 2. CLI + Studio UI (two npm tarballs), no sudo
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz
export PATH="$HOME/.local/bin:$PATH"

# 3. Scaffold a project (the generator itself is offline; it installs nothing)
npx ./dist/create-distill-studio-0.1.3.tgz my-studio --template toy-nlu
cd my-studio

# 4. Validate, freeze data, run the pipeline, read the report, open the Studio
export DISTILL_STUDIO_PYTHON="$PWD/../.venv/bin/python"   # if the venv is not your default python3
distill-studio validate
distill-studio data freeze --name toy-nlu-v1 --source template:toy-nlu
distill-studio run --json
distill-studio report
distill-studio serve        # http://127.0.0.1:8427
```

**macOS ships Python 3.9.** That is too old: check `python3 --version`, and if it reports 3.9, install Python 3.10 or newer first (the installer from [python.org](https://www.python.org/downloads/) or `brew install python@3.12`), then confirm `python3 --version` again. With the system 3.9, `pip install` stops with `requires a different Python: 3.9.6 not in '>=3.10'`; `scripts/install.sh` detects this case, prints the fix and exits non-zero. You can also point the installer at an interpreter with `DISTILL_STUDIO_PYTHON=/path/to/python3.10`.

**Other install options (no sudo required by default).** `--prefix "$HOME/.local"` installs the two npm packages under your home directory without administrator rights; adding `$HOME/.local/bin` to `PATH` puts `distill-studio` on your path. If your npm global directory is already user-writable, plain `npm install -g ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz` works as well. For a system-wide install use `sudo npm install -g ...`, or install inside the project:

```sh
npm install --prefix .tools ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz
export PATH="$PWD/.tools/node_modules/.bin:$PATH"
```

**`gh` CLI (optional)** is only needed for `gh release download`; **Docker (optional)** is only for the [Docker](#docker) path; on Windows, run the engine and CLI inside WSL2 — see [`docs/FAQ.md`](docs/FAQ.md#windows-and-wsl).

**Language note:** the Studio web UI is currently Simplified Chinese only. The CLI, `--json` output, REST API and generated reports (`REPORT.md`) are in English.

**What you should see:**

- `validate` exits 0 and prints `Configuration is valid: …`.
- `data freeze` writes a content-addressed data version and 6 passing guard checks.
- `run --json` exits 0 with **28/30 heldout rows, pass rate 0.9333** and **gate 1/1** passed.
- `report` writes `work/reports/<run-id>/REPORT.md` and `report.json`.
- `serve` starts the Studio API and UI at <http://127.0.0.1:8427>.

**Tarballs and the registry.** The tarballs and wheels are the install path until the registries are live. Once the packages are published on npm and PyPI, the equivalent commands are `npm create distill-studio@latest my-studio -- --template toy-nlu`, `pip install distill-studio-server distill-studio-pipeline` and `npm install -g distill-studio @sparklumina/distill-studio`; the downloaded wheels also install with `pip install --find-links ./dist distill-studio-server distill-studio-pipeline`.

The generator is offline: it copies a template (toy NLU, structured extraction, chat assistant or minimal) and never installs anything itself. `distill-studio` is the CLI and `@sparklumina/distill-studio` supplies the Studio UI; installing both lets `serve` host the UI automatically. The mock adapter in the toy template completes a full run without a GPU, and its gate passes on 28 of 30 heldout rows (0.9333). `docs/QUICKSTART.md` has the long form, including the repository-checkout path; template notes are in [`templates/README.md`](templates/README.md).

</details>

## Vertical scenarios

When a hosted API is too expensive, too slow, or your data cannot leave the building, distil your own fast-action edge model on hardware you control. The four cards below map to templates and presets that really exist in this repository — one `init` and you are going:

| Scenario | The one-line value | Template · preset | Start here |
| --- | --- | --- | --- |
| **Smart-home / wearable edge NLU** | 12 intents with slots; swap `domain/` for your own intent table and distil a dedicated edge NLU model | `toy-nlu` · `qwen3.5-0.8b` (`qwen3-0.6b` when memory is tighter) | `distill-studio init home-nlu --template toy-nlu --preset qwen3.5-0.8b` · [template notes](templates/toy-nlu/README.md) |
| **Private-data JSON extraction** | Six fields from invoices / orders (`order_id`, `date`, `currency`, `total`, `vendor`, `status`); data stays local | `structured-extract` · `qwen3.5-0.8b` | `distill-studio init extract --template structured-extract --preset qwen3.5-0.8b` · [template notes](templates/structured-extract/README.md) |
| **Lightweight vertical support** | Three intents `answer` / `tool_call` / `unsupported` plus tool and argument slots; bring your FAQ and tools to a small edge model | `chat-assistant` · `qwen3.5-2b` | `distill-studio init support --template chat-assistant --preset qwen3.5-2b` · [template notes](templates/chat-assistant/README.md) |
| **Edge-device intent routing** | A minimal starter with one `note` intent, or grow intents on `toy-nlu`; route requests to the right device or service | `minimal` starter or `toy-nlu` extension · `qwen3-1.7b` / `qwen3.5-2b` | `distill-studio init router --template minimal --preset qwen3-1.7b` · [template notes](templates/minimal/README.md) |

`distill-studio init --template minimal` writes only `distill.yaml`; for a runnable starter with one `note` intent and a few seed rows, run `npx "file:$HOME/.local/share/distill-studio/dist/create-distill-studio-0.1.3.tgz" router --template minimal --preset qwen3-1.7b` (in a manual install with the assets in `./dist`, `npx ./dist/create-distill-studio-0.1.3.tgz router --template minimal --preset qwen3-1.7b` is equivalent), or start from `toy-nlu` and change the intents. There are 8 presets from 0.6B to 4B; the list and download commands are in [`presets/README.md`](presets/README.md). The mock loop takes five minutes; real SFT time depends on your hardware and preset — steps are in [`docs/TRAINING.md`](docs/TRAINING.md).

### Real code: three extension points

**Custom Python judge** — write `score(sample, prediction)` in `domain/judges/strict.py`, then select it for the eval stage in `distill.yaml`:

```python
import json


def score(sample, prediction):
    try:
        payload = json.loads(prediction)
    except ValueError:
        return {"passed": False, "score": 0.0, "reason": "not JSON"}
    ok = payload.get("intent") == sample.get("intent")
    return {"passed": ok, "score": 1.0 if ok else 0.0, "reason": "intent match"}
```

```yaml
stages:
  - { id: eval, kind: builtin, judge: strict }
```

Keep `judges/strict.yaml` as well: the pack loader validates that the default judge has a YAML file even when a `.py` of the same name overrides it at run time.

**Zero-code training adapter** — plug in the training script you already have: the argv list is executed directly (never a shell) with the working directory set to `work/runs/<run-id>`; the script must exit 0, leave `<out>` non-empty and write `metrics.json` with at least `status`. Use an absolute script path:

```yaml
training:
  adapter: command
  command: [python3, /absolute/path/to/train_stub.py, --out, '{out}']
```

**Embed the Studio in your own page** — one `mount()` call; the `token` stays in memory only and `initialPath` accepts same-document paths only:

```js
import { mount } from '@sparklumina/distill-studio/embed';

const handle = mount(document.getElementById('studio'), {
  baseUrl: 'http://127.0.0.1:8427',
  token: 'optional-bearer-token', // memory only, never persisted
  initialPath: '/eval',
  theme: { accent: '#8a5a3b', radius: '10px' },
});
handle.unmount();
```

Contracts and full examples are in [`docs/EXTENDING.md`](docs/EXTENDING.md): [training adapters](docs/EXTENDING.md#training-adapters), [judges](docs/EXTENDING.md#judges) and [embedding the Studio UI](docs/EXTENDING.md#embedding-the-studio-ui).

<details>
<summary>🧩 Expand: every extension point / pick your scenario</summary>

**Extension points at a glance.** Every layer has a documented extension point — zero-code config, a file in your domain pack, a Python entry point, or an HTTP/JS interface:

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

**Pick your scenario.**

| Scenario | Time | What you need | Start here |
| --- | --- | --- | --- |
| **0. See it work** — mock pipeline, no GPU, no weights | 5–10 min | Node 18+, Python 3.10+ | [`docs/QUICKSTART.md`](docs/QUICKSTART.md) |
| **1. Train on a Mac** — real `sft` on Apple silicon (MPS), slow but real | ~half a day, mostly downloads | Node 18+, Python 3.10+, the `[train]` extra, model weights (1.2–1.5 GB for the smallest preset) | [`docs/TRAINING.md`](docs/TRAINING.md#scenario-1--a-mac-without-an-nvidia-gpu-slow-but-real-training) |
| **2. Train and serve on Linux + NVIDIA** — CUDA SFT, vLLM line, gateway, evaluate the checkpoint | ~half a day | Node 18+, Python 3.10+, an NVIDIA GPU, the `[train]` extra, model weights, vLLM for `mode: vllm` lines | [`docs/TRAINING.md`](docs/TRAINING.md#scenario-2--linux-with-an-nvidia-gpu-train-serve-evaluate) |
| **3. Hand it to a coding agent** — skill/AGENTS.md installer, MCP server, working prompts | 10 min | Node 18+, Python 3.10+, one supported harness | [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md) and [`docs/HARNESSES.md`](docs/HARNESSES.md) |

Every step, expected output and error code is in `docs/TRAINING.md`.
中文用户从 [`docs/zh/README.md`](docs/zh/README.md) 开始。

</details>

## Contribute

Lowering the barrier to training small models takes a community. Every layer has a public contract, and issues and pull requests are welcome — read [`CONTRIBUTING.md`](CONTRIBUTING.md), run the checks it lists, and claim a direction on [`docs/ROADMAP.md`](docs/ROADMAP.md).

**What we would love to build with you:**

- **Vertical Domain Packs**: sanitized templates and judges for smart hardware, support, healthcare, finance, developer tools and more.
- **More edge / inference adapters**: SGLang, MLX, llama.cpp, Ollama, and LoRA / QLoRA training adapters.
- **New edge model presets**: add a base model you have verified to [`presets/models.yaml`](presets/models.yaml).
- **Multilingual UI and comparison tools**: an English web UI, and clearer model / version / recipe comparisons.
- **Agent playbooks**: the prompts and practices you use with Claude Code, Codex or DeepSeek to run the distillation loop (add them to [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md) or [`docs/HARNESSES.md`](docs/HARNESSES.md)).

**Roadmap**

- [x] Eight-stage pipeline with gates and reports
- [x] Studio web UI and REST API
- [x] OpenAI-compatible gateway and supervisor
- [x] MCP server (16 `ds_*` tools) and `skills install`
- [x] Four project templates: `toy-nlu`, `structured-extract`, `chat-assistant`, `minimal`
- [x] Eight edge model presets (0.6B–4B)
- [x] Docker image (GHCR, `linux/amd64`)
- [x] Claude Code live session passed on both surfaces (skill and MCP, 25 PASS / 0 FAIL; record in [`docs/HARNESSES.md`](docs/HARNESSES.md#live-session-record--2026-12-17))
- [ ] Publication to the npm registry and PyPI
- [ ] More vertical Domain Packs
- [ ] SGLang / MLX / llama.cpp / Ollama inference adapters
- [ ] LoRA / QLoRA training adapter
- [ ] English web UI
- [ ] Measured comparison data and charts for real edge small models (0.5B / 1.5B / 3B class) on vertical tasks (no measured numbers exist yet and none are invented)
- [ ] Codex / WorkBuddy / DeepSeek live sessions (script-level verification only so far)

## How it works

A run is a chain of eight stages, each recorded in the project's SQLite lineage database with its artifacts and content-addressed data versions:

`ingest → synthesize (optional teacher pass) → render → mix → train → eval → gate → report`

- **Data versions** are content-addressed: freezing the same input always yields the same version id under `work/data/versions/`.
- **Training** goes through an adapter: `mock` for an offline demo, `sft` for real full-parameter SFT on CUDA or Apple MPS, `command` for anything else.
- **Evaluation** scores the heldout split with a rule judge, a Python judge or an LLM judge, and shows per-gate metrics in the evaluation dashboard (screenshot above under [Agent-native](#agent-native)).
- **Gates** compare metrics with thresholds; a failed gate still writes the report and exits `3`.
- **Serving**: `distill-studio serve` hosts the Studio API and UI on `127.0.0.1:8427`; `distill-studio gateway` puts a trained model behind an OpenAI-compatible endpoint on `127.0.0.1:8440`.

Everything lives in the project directory: `distill.yaml`, `domain/` and `work/`. See [`docs/CONCEPTS.md`](docs/CONCEPTS.md).

## Docker

A single image serves the Studio API and the built web app from one origin. The image is published on GHCR as `ghcr.io/sparklumina/distill-studio:0.1.3` (`linux/amd64`; 0.x releases publish only the exact version tag — there is no `latest`). Pull it and run it against a work directory and a configuration directory (the host directories must be writable by uid 10001):

```sh
git clone https://github.com/sparklumina/distill-studio.git && cd distill-studio
mkdir -p docker/work docker/config
cp docker/config.example.yaml docker/config/distill.yaml
cp -R templates/toy-nlu/domain docker/config/domain
chown -R 10001:10001 docker/work docker/config
cd docker
docker run --rm -p 127.0.0.1:8427:8427 \
  -v ./work:/work -v ./config:/config \
  ghcr.io/sparklumina/distill-studio:0.1.3
```

The image is `linux/amd64` only. On Apple silicon, Docker Desktop's amd64 emulation runs it, or build the image natively from the repository (`docker compose -f docker/docker-compose.yml up --build`). On Windows, use WSL2. See [`docker/README.md`](docker/README.md) for the bind mounts, uid 10001 ownership and environment variables.

## Who it is for

| You are… | Start here |
| --- | --- |
| New to distillation | The [Quickstart](#quickstart) above — the toy demo runs with no GPU, no weights and no API key — or [Docker](#docker) |
| Using an agent harness | [Agent-native](#agent-native) and [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md), or `distill-studio skills install --for codex\|claude\|workbuddy\|deepseek\|all` / `distill-studio mcp` — see [`docs/HARNESSES.md`](docs/HARNESSES.md) |
| A power user | Install the engine from the Release wheels (or `pip install distill-studio-server distill-studio-pipeline` once published on PyPI), embed the Studio UI with `@sparklumina/distill-studio/embed`, and read the adapter contracts in [`docs/ADAPTERS.md`](docs/ADAPTERS.md) and [`docs/EXTENDING.md`](docs/EXTENDING.md) |

## Documentation

- [`docs/AGENT-GUIDE.md`](docs/AGENT-GUIDE.md) — hand the workbench to your coding agent: harness setup, MCP, ready prompts, measured evidence
- [`docs/QUICKSTART.md`](docs/QUICKSTART.md) — first run, every entry path, expected numbers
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
- [`docs/ROADMAP.md`](docs/ROADMAP.md) — task breakdown, milestones and the community roadmap
- [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md), [`CONTRIBUTING.md`](CONTRIBUTING.md), [`AGENTS.md`](AGENTS.md) — contributor and agent guides

## License

MIT — see [`LICENSE`](LICENSE).

Contributions are welcome: read [`CONTRIBUTING.md`](CONTRIBUTING.md) and run the checks it lists.

Privacy and security: local-first by default, no telemetry, no built-in API keys; provider keys are read from the environment variables you name, and the gateway key file stays on your machine.
