# FAQ and troubleshooting

For a user who hit a wall and wants the shortest path out. Each answer names the
real error code or command, so you can search the source or the JSON output.

## Setup and environment

### `pip install` says `requires a different Python: 3.9.6 not in '>=3.10'`

macOS's system `python3` is 3.9, which is older than the engine's minimum. Install Python 3.10 or
newer (the installer from [python.org](https://www.python.org/downloads/) or
`brew install python@3.12`), confirm `python3 --version`, then create the virtual environment with
that interpreter:

```sh
python3 --version                      # must report 3.10 or newer
python3 -m venv .venv && . .venv/bin/activate
pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl
```

If several Python versions are installed, call the newer one explicitly (for example
`python3.12 -m venv .venv`) or point the CLI at it with `DISTILL_STUDIO_PYTHON`.

### `scripts/install.sh` says `Python 3.10 or newer is required` (only Python 3.9 was found)

The one-line installer (`scripts/install.sh`) looks for a Python 3.10+ interpreter in this
order: `DISTILL_STUDIO_PYTHON` if you set it, then `python3.13 python3.12 python3.11 python3.10
python3 python`, `/opt/homebrew/bin/python3`, `/usr/local/bin/python3` and
`$HOME/.pyenv/shims/python3`. macOS's system `python3` is 3.9, so if nothing newer is installed the
script stops with a non-zero exit and prints:

```text
install.sh: Found Python 3.9.6 at /usr/bin/python3, but Distill Studio needs Python 3.10 or newer.
install.sh: Install Python 3.10+ from https://www.python.org/downloads/ or run 'brew install python@3.12',
install.sh: then confirm 'python3 --version' reports 3.10 or newer and re-run this installer.
install.sh: To pin a specific interpreter: export DISTILL_STUDIO_PYTHON=/path/to/python3.10
```

Install Python 3.10+ (the installer from [python.org](https://www.python.org/downloads/) or
`brew install python@3.12`), confirm `python3 --version`, and re-run the same one-liner. To use a
specific interpreter without changing `PATH`, run the script with `DISTILL_STUDIO_PYTHON` set, for
example `curl -fsSL …/scripts/install.sh | DISTILL_STUDIO_PYTHON=/opt/homebrew/bin/python3.12 sh`.

### `scripts/install.sh` says Node.js 18 or newer (or npm) is required

The CLI and Studio UI are Node packages, so the installer checks `node` and `npm` before
downloading anything. If `node` is missing, older than 18, or `npm` is not on `PATH`, the script
prints the same requirement and exits non-zero without touching anything. Install Node.js 18+
from [nodejs.org](https://nodejs.org/) (npm ships with it), confirm `node -v`, and re-run the
one-liner.

### How do I change the version or uninstall what `scripts/install.sh` installed?

The installer keeps everything under two directories and writes one env file; it does not edit
your shell profile. To change versions, run it again with `--version <x.y.z>` (or
`DISTILL_STUDIO_VERSION=<x.y.z>`): assets are cached by version under
`~/.local/share/distill-studio/dist`, the virtual environment at
`~/.local/share/distill-studio/venv` is reused, and the npm packages are reinstalled under
`~/.local`. To uninstall, remove `~/.local/share/distill-studio`, `~/.local/bin/distill-studio`,
and the `@sparklumina/distill-studio` package under `~/.local/lib/node_modules`, and drop the two
exports written in `~/.local/share/distill-studio/env.sh` from your shell. If you used
`DISTILL_STUDIO_HOME` or `DISTILL_STUDIO_PREFIX`, remove those paths instead. Project data in
your own `my-studio/work/` is untouched.

### `gh: command not found`

Only the `gh release download` command needs the GitHub CLI, and `gh` is optional. Either install
it from [cli.github.com](https://cli.github.com/) or skip it and download the release files
manually into `./dist/`: the three npm tarballs (`distill-studio`, `sparklumina-distill-studio`,
`create-distill-studio`) and the two Python wheels (`distill_studio_pipeline`,
`distill_studio_server`) from the
[releases page](https://github.com/sparklumina/distill-studio/releases/latest), then continue the
Quickstart from step 2.

### The CLI says `env_python_missing`

No Python 3.10+ interpreter was found (or `DISTILL_STUDIO_PYTHON` points at
something unusable). Install Python 3.10 or newer, or point the CLI at an
interpreter:

```sh
export DISTILL_STUDIO_PYTHON=/path/to/venv/bin/python
```

### The CLI says `env_pipeline_missing`

Python works, but that interpreter cannot import `distill_studio_pipeline`.
Install the engine into the same interpreter:

```sh
pip install ./dist/distill_studio_pipeline-*.whl ./dist/distill_studio_server-*.whl   # release assets
# or, once published on PyPI: pip install distill-studio-pipeline distill-studio-server
# or from a checkout: pip install -e ./packages/pipeline
```

`distill-studio doctor --json` shows which item failed and prints a fix.

### `template_not_found`

The template id was valid but no template directory was on disk. Reinstall the
CLI from the release tarball (`npm install -g --prefix "$HOME/.local"
./dist/distill-studio-<version>.tgz` followed by
`export PATH="$HOME/.local/bin:$PATH"` — no sudo; plain `npm install -g` also
works when your npm global directory is user-writable —
or `npm install -g distill-studio@latest` once published on npm), or run inside
a repository checkout. A truly unknown id reports `unsupported_template` and
lists the four valid ids: `toy-nlu`, `structured-extract`, `chat-assistant`,
`minimal`.

### `skills install` reports `manual` for everything

The installer found no skill source root. The npm package now bundles
`skills/` and `harnesses/`, so reinstall the current package; otherwise run
from a checkout or set `DISTILL_STUDIO_SOURCE`:

```sh
DISTILL_STUDIO_SOURCE=/path/to/distill-studio distill-studio skills install --for all
```

A single target can still be `manual` for a different reason: the harness
directory does not exist, or the target file belongs to someone else. Create
`~/.codex`, `~/.claude`, `~/.deepseek` or `~/.workbuddy/skills/` and re-run, or
use `--project`.

### Docker: the daemon is not running

The release rehearsal reports Docker as skipped when `docker info` does not
answer in 10 seconds; that is not a failure. Start Docker Desktop (or your
daemon) and re-run, or pass `--skip-docker`.

### Windows and WSL

Run the Python engine and the CLI inside WSL2. Paths in `distill.yaml` use
forward slashes; `DISTILL_STUDIO_PYTHON` must resolve to the Linux interpreter.
An MCP server configured on the Windows side cannot see WSL paths, so configure
the harness inside WSL.

## Studio and gateway

### The Playground cannot connect, or the browser reports a CORS error

The Studio or gateway is not reachable on the configured origin, or the origin
is not allowed. The Playground already calls the gateway through the Studio's
same-origin proxy, so a CORS error there usually means the Studio server itself
is unreachable. For a browser page or embed that calls the gateway directly,
add its origin to `inference.cors_origins`, restart `serve` and `gateway`, and
confirm the port with `distill-studio status` or the Studio `/api/health`. See
`docs/DEPLOY.md`.

### The gateway returns 401 `unauthorized`

No API key or an unknown key was sent. Clients send
`Authorization: Bearer <key>` with an `infer` key from
`inference.keys_path`. Generate keys once with
`distill-studio-gateway -c ./distill.yaml --init-keys` (prints them once), and
never commit the file. The mock line needs the key file too, and the command is
on `PATH` once you have sourced `~/.local/share/distill-studio/env.sh` from the
one-line installer; the model name the default line serves is `toy-nlu`.

### The gateway returns 403 `forbidden`

The key is valid but lacks the required scope. Client inference needs `infer`;
switching or reloading a line needs `admin`, and admin calls normally go
through the Studio proxy, which holds the admin key server-side.

### The Studio reports `studio_unreachable`

The MCP tool `ds_gateway_action` could not reach `service.host:service.port`.
Start `distill-studio serve` (or `distill-studio-server serve`) and retry;
`ds_serve_info` shows which port is closed.

### An evaluation needs a provider key

Judge or eval targets that use a cloud provider need the environment variable
named by `api_key_env` on that provider. The key is read from the process
environment at call time; it is never stored in `distill.yaml`. Set it before
starting the server or running the command, for example
`export OPENAI_API_KEY=...` when `api_key_env: OPENAI_API_KEY`.

### Studio and CLI at the same time

Only the pipeline writes `work_root/state.sqlite`. Running a Studio-initiated
run and a CLI `run` against the same project at the same instant is not
supported; wait for one to finish. Reading state from both is fine — `status`,
`/api/health` and `/api/overview` are read-only.

## Data, training and gates

### A run stops at `synthesize`

The stage is listed but `synthesize.enabled` is false (the default). Either
enable teacher synthesis or start after it:

```sh
distill-studio run --from render --to report --json
```

### The mock adapter is not real training

`adapter: mock` writes deterministic predictions and metrics with no GPU, no
weights and no network. It proves the configuration, data, judge and gates; it
does not improve a model. Real training needs `adapter: sft`, the weights under
`paths.models_dir` and a machine with the training extras (`torch` and the
training stack) installed. A mock result is always labelled `mock` in the run
and the report.

### Can a Mac without an NVIDIA GPU train?

Yes, slowly. On Apple silicon `distill-studio doctor` reports
`Apple GPU (MPS): real training available (slow)` when the interpreter it found
can import `torch` with Metal support. Install the training extra into that
interpreter (`pip install 'distill-studio-pipeline[train]'`), set
`training.adapter: sft` with a small preset, and the run trains on MPS and
records `device: "mps"` in `metrics.json`. Expect a small model with a short
`max_len` to be the practical ceiling; `training.adapter: mock` remains the
choice for demos and CI.

The full recipe — weights, disk headroom, reading `metrics.json` and the
error-code table — is in `docs/TRAINING.md` (Scenario 1).

### A gate failed (exit code 3)

Exit 3 means the run completed and at least one gate did not pass. Read
`data.gate.gates` or `REPORT.md`, fix the data or training, then re-run. Do not
lower a threshold to make a gate green unless that is the explicit intent.
`status: not_measured` usually means the metric name does not match the eval
summary or eval did not run.

### A data version will not freeze

Errors block a freeze; warnings do not. `data validate` prints the same issues
without writing. Fix the cited rows (`data_invalid`), or pass
`--include-warnings`/`--ignore-errors` only when the trade-off is understood.

## Reading the output

### Where is the report?

`work_root/reports/<run-id>/REPORT.md` and `report.json`. CLI `report --json`
lists both absolute paths in `artifacts` (MCP: `artifact_paths`).

### The CLI printed JSON but the exit code is non-zero

`--json` always prints one envelope. `exit_code` inside it matches the process
exit code: 0 ok, 1 execution failure, 2 config/usage, 3 gate failed,
4 environment gap. Parse the envelope rather than scraping stderr.

### How do I upgrade or roll back?

Until the registries are published, re-run the one-line installer with the version you want
(`curl -fsSL …/scripts/install.sh | sh -s -- --version <version>`, or set
`DISTILL_STUDIO_VERSION=<version>`), or download the release assets for that version from the
release page and install them explicitly:

```sh
gh release download v<version> -R sparklumina/distill-studio -D ./dist
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-<version>.tgz ./dist/sparklumina-distill-studio-<version>.tgz
export PATH="$HOME/.local/bin:$PATH"
pip install ./dist/distill_studio_server-<version>-py3-none-any.whl ./dist/distill_studio_pipeline-<version>-py3-none-any.whl
```

`--prefix "$HOME/.local"` needs no administrator rights; if your npm global
directory is user-writable, plain `npm install -g` works too, or use
`sudo npm install -g` for a system-wide install.

Once published on npm and PyPI, the explicit-version commands are:

```sh
npm install -g distill-studio@<version>
pip install distill-studio-server==<version> distill-studio-pipeline==<version>
```

All release surfaces share one version number; see `docs/RELEASE.md` for the
rollback rules. Project data stays compatible within the version-1
configuration contract.

## Related

- `docs/QUICKSTART.md` — the happy path.
- `docs/TRAINING.md` — real training on a Mac or Linux+NVIDIA, serving and evaluating.
- `docs/HARNESSES.md` — harness-specific install failures.
- `docs/API.md` — HTTP status codes and error envelopes.
- `docs/DEPLOY.md` — ports, CORS and keys.
