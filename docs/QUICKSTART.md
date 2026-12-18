# Quickstart — first run in 5–10 minutes

For a new user who wants a working distillation report before reading anything
else. After the one-time install, every command below runs offline with the
built-in mock adapter and mock eval target; no GPU, weights or API keys are
needed.

**This page is the five-minute mock version.** When you want real training on
your own hardware — Apple silicon, Linux with an NVIDIA GPU, serving the result
behind the gateway and evaluating it — follow `docs/TRAINING.md` instead; it
starts from the same install and adds the training extra, the weights and the
model download.

## Prerequisites

- **Node.js 18+** — for the CLI, the Studio UI and the project scaffolder.
- **Python 3.10+** — for the Python engine and server. **macOS ships Python 3.9**, which is too
  old: check `python3 --version`, and if it reports 3.9, install Python 3.10 or newer first (the
  installer from [python.org](https://www.python.org/downloads/) or `brew install python@3.12`),
  then confirm `python3 --version` again. With the system 3.9, `pip install` stops with
  `requires a different Python: 3.9.6 not in '>=3.10'`.
- **`gh` CLI (optional)** — only the `gh release download` command needs it. Without `gh`,
  download the same five files from the
  [releases page](https://github.com/sparklumina/distill-studio/releases/latest).
- **Docker (optional)** — only for the Docker path.

There are three ways in: the one-line installer (fastest), manual install from
the release assets, or work inside a repository checkout. Pick one; paths A and
B are the same steps the installer automates.

## 1. Install and create a project

### Path 0 — the one-line installer (recommended)

With Node.js 18+ and Python 3.10+ on your `PATH`:

```sh
curl -fsSL https://raw.githubusercontent.com/sparklumina/distill-studio/main/scripts/install.sh | sh
. "$HOME/.local/share/distill-studio/env.sh"
distill-studio init my-studio --template toy-nlu
cd my-studio
```

The script downloads the five v0.1.3 release assets into
`~/.local/share/distill-studio/dist`, creates a Python virtual environment at
`~/.local/share/distill-studio/venv`, installs both wheels and the two npm
packages (`npm install -g --prefix "$HOME/.local"`, no sudo), writes
`~/.local/share/distill-studio/env.sh` and prints the next steps. It never
edits your shell profile, and it stops with a clear message (non-zero exit) if
Node.js 18+, npm or Python 3.10+ is missing — macOS ships Python 3.9, see
[Prerequisites](#prerequisites) and [`docs/FAQ.md`](FAQ.md). Options and
environment overrides are in `scripts/install.sh --help`. Then continue with
[section 3](#3-run-the-toy-pipeline); steps 1 and 2 below are the manual
equivalent.

### Path A — from the release assets (manual)

Each GitHub Release ships three npm tarballs and two Python wheels. Download
them once; installing fetches the packages' declared dependencies once, and
after that the mock flow runs offline:

```sh
gh release download v0.1.3 -R sparklumina/distill-studio -D ./dist
# or download the same five files from
# https://github.com/sparklumina/distill-studio/releases/latest
```

Scaffold a project from the scaffolder tarball:

```sh
npx ./dist/create-distill-studio-0.1.3.tgz my-studio --template toy-nlu
cd my-studio
```

`create-distill-studio` copies a self-contained project — `distill.yaml`, a
`domain/` pack, a README and `.gitignore` — and installs nothing. The other
templates are `structured-extract`, `chat-assistant` and `minimal`; pass
`--template <id>`. Exit code 0 prints `Created 12 file(s)` for `toy-nlu`.

Once the packages are published on npm,
`npm create distill-studio@latest my-studio -- --template toy-nlu` is the
equivalent one-liner.

### Path B — from a repository checkout

```sh
git clone https://github.com/sparklumina/distill-studio.git
cd distill-studio
python3 -m venv .venv
. .venv/bin/activate
pip install -e ./packages/server -e ./packages/pipeline
node packages/cli/bin/distill-studio.js init my-studio --template toy-nlu
cd my-studio
```

Use `distill-studio` in place of `node packages/cli/bin/distill-studio.js` if
you installed the CLI globally.

## 2. Install the Python engine and the CLI

The Python engine ships as two packages and the CLI and Studio UI are separate
npm packages. Until the registries are published, install them from the release
assets downloaded in step 1 (from the project directory `my-studio`, the
downloaded `dist/` is `../dist`):

```sh
pip install ../dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ../dist/distill_studio_server-0.1.3-py3-none-any.whl
npm install -g --prefix "$HOME/.local" ../dist/distill-studio-0.1.3.tgz ../dist/sparklumina-distill-studio-0.1.3.tgz
export PATH="$HOME/.local/bin:$PATH"
# if your npm global directory is user-writable, plain `npm install -g` works too;
# system-wide installs can use `sudo npm install -g`.
# equivalent, once published on PyPI and npm:
#   pip install distill-studio-server distill-studio-pipeline
#   npm install -g distill-studio @sparklumina/distill-studio
```

`--prefix "$HOME/.local"` installs the two npm packages under your home
directory without administrator rights. Installing them fetches their declared
dependencies (`yaml`; `react`, `react-dom`, `react-router-dom`) once from the
registry; the Python wheels pull `pydantic`, `PyYAML`, `fastapi`, `uvicorn` and
`httpx`. After that, the mock pipeline and the Studio need no network.

`pip install --find-links ../dist distill-studio-server distill-studio-pipeline`
installs the same two wheels. Installing both npm packages lets
`distill-studio serve` find and host the Studio UI automatically, whether they
are installed globally or under the project's `node_modules`. Without the web
package, `serve` still starts the API and `/` returns a JSON hint that names the
install command.

Inside the repository checkout, `pip install -e ../packages/server -e
../packages/pipeline` replaces the first line. If the engine is installed in a
virtual environment, point the CLI at that interpreter:

```sh
export DISTILL_STUDIO_PYTHON="$PWD/../.venv/bin/python"
```

Confirm the setup. Exit code 0 means every required item is `ok`; `gpu`,
`model_weights` and `vllm` may be `warn` for this mock demo.

```sh
distill-studio doctor --json
```

## 3. Run the toy pipeline

From the project directory:

```sh
distill-studio validate
```

Exit code 0 prints `Configuration is valid: <path>`. A configuration error exits
2 and names the field to fix.

```sh
distill-studio data freeze --name toy-v1 --source template:toy-nlu
```

Exit code 0 freezes the bundled data as a content-addressed version. The JSON
payload names the version, for example `v-935968af447639`, and a guard summary
with 6 passing checks.

```sh
distill-studio run --adapter mock
```

Exit code 0 means the run finished and every gate passed. The toy NLU data
scores 28 of 30 heldout samples, a pass rate of 0.9333, against the `pass_rate`
gate (`>= 0.85`). Exit code 3 would mean the run finished but a gate failed.

```sh
distill-studio report
```

Exit code 0 rebuilds `work/reports/<run-id>/REPORT.md` and `report.json`. The
Markdown report starts with the verdict, then numbers, the gate table and failed
examples.

All of the above accept `--json` and print one envelope:

```json
{
  "ok": true,
  "exit_code": 0,
  "command": "run",
  "stage": null,
  "error": null,
  "artifacts": ["reports/run-.../REPORT.md", "..."],
  "next": ["..."],
  "data": { "run_id": "run-...", "verdict": "pass" }
}
```

## 4. Open the Studio (optional)

```sh
distill-studio serve
```

The Studio API and UI listen on <http://127.0.0.1:8427> by default
(`service.host` / `service.port`). The command is a long-running foreground
process, not a `--json` command. `distill-studio gateway` starts the
OpenAI-compatible endpoint on `inference.port` (8440). The Studio web UI is
currently Simplified Chinese only; the CLI, `--json` output, REST API and
generated reports are in English.

`serve` hosts the UI automatically when it finds an installed
`@sparklumina/distill-studio`, `service.static_dir` with an `index.html`, or a
repository `packages/web/dist`. Use `--static-dir <dir>` or
`DISTILL_STUDIO_STATIC_DIR` to point at a custom build. In a repository checkout,
run `npm run build` once and the built app is found without editing the config.

## Where to go next

The mock run above proves the toolchain. Pick the next scenario from
`docs/TRAINING.md`:

| Scenario                             | What you do                                               | Where                                                                                |
| ------------------------------------ | --------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| 0. Prepare the machine               | install, `doctor`, first mock run                         | `docs/TRAINING.md#scenario-0--prepare-the-machine-and-see-the-whole-picture`         |
| 1. Train on a Mac                    | real `sft` on Apple silicon (MPS), checkpoint and metrics | `docs/TRAINING.md#scenario-1--a-mac-without-an-nvidia-gpu-slow-but-real-training`    |
| 2. Train and serve on Linux + NVIDIA | CUDA SFT, vLLM line, gateway, evaluate the checkpoint     | `docs/TRAINING.md#scenario-2--linux-with-an-nvidia-gpu-train-serve-evaluate`         |
| 3. Connect an agent                  | skill/AGENTS.md installer, MCP server, prompts            | `docs/AGENT-GUIDE.md` (and `docs/TRAINING.md#scenario-3--connect-your-coding-agent`) |

- `docs/AGENT-GUIDE.md` — hand the workbench to a coding agent: harness setup, MCP, prompts.
- `docs/CONCEPTS.md` — how a run, a data version and a gate fit together.
- `docs/CONFIG.md` — every `distill.yaml` key with its default.
- `docs/API.md` — the Studio HTTP API and the CLI/MCP envelope.
- `docs/HARNESSES.md` and `docs/MCP.md` — drive the same flow from an agent.
- `docs/FAQ.md` — common setup failures and their fixes.
