# Deploy — running Distill Studio beyond the demo

For a user who wants a long-running Studio, an OpenAI-compatible endpoint, a
container, or an upgrade path. It assumes the Quickstart worked and the
configuration is valid.

## Local long-running services

Run the Studio API and web app in the foreground:

```sh
distill-studio-server serve -c ./distill.yaml --port 8427
# or, through the Node CLI (same engine):
distill-studio serve -c ./distill.yaml --port 8427
```

`serve` binds `service.host`/`service.port` unless `--host`/`--port` override
them. `--apply` allows the server to write `distill.yaml`, generated scripts and
`inference.keys_path`; without it the wizard validates but cannot save.

The web app is served from `service.static_dir` (`web/dist` by default) when that
directory holds an `index.html`. When it does not, `serve` also tries an
installed `@sparklumina/distill-studio` package (global prefix or the project's
`node_modules`) and a repository `packages/web/dist`. `--static-dir <dir>` and
`DISTILL_STUDIO_STATIC_DIR` override the whole search. If nothing is found, `/`
returns a JSON hint instead of a 404, and the API under `/api` keeps working.

Run the inference gateway separately:

```sh
distill-studio gateway -c ./distill.yaml
# equivalent:
distill-studio-server gateway -c ./distill.yaml
```

The gateway listens on `inference.port` (8440) and exposes
`/v1/models`, `/v1/infer` and `/v1/chat/completions`. Its supervisor control
port (`inference.control_port`, 8443) is always loopback. Admin actions
(switch/reload/auto-update a line) are proxied through the Studio, so a browser
never holds an admin key. See `packages/server/src/distill_studio_server/inference/README.md`
for the full gateway flags and environment variables.

### Keys

Key records live in `inference.keys_path` (`./config/keys.json` by default).
Generate them once, with the server allowed to write:

```sh
distill-studio-gateway -c ./distill.yaml --init-keys
```

The command prints the keys once and writes the file with mode 0600. Scopes are
`infer` (client calls) and `admin` (line switching). Never commit this file.

## Docker

The repository ships one CPU image that serves the web build and the API from
the same origin. Docker is optional and the daemon is not required for the rest
of this guide.

```sh
# from the repository root
docker build -f docker/Dockerfile -t distill-studio:dev .
mkdir -p docker/work docker/config
cp docker/config.example.yaml docker/config/distill.yaml
cp -R templates/toy-nlu/domain docker/config/domain
chown -R 10001:10001 docker/work docker/config
cd docker
docker run --rm -p 127.0.0.1:8427:8427 \
  -v ./work:/work \
  -v ./config:/config \
  distill-studio:dev
```

The image is published on GHCR; substitute the release version for the tag
(`ghcr.io/sparklumina/distill-studio:0.1.2` is the current one):

```sh
docker run -p 8427:8427 \
  -v ./work:/work \
  -v ./config:/config \
  ghcr.io/sparklumina/distill-studio:0.1.2
```

The publish workflow pushes `ghcr.io/sparklumina/distill-studio:<version>` to
GHCR when started with `publish: true`. 0.x releases publish only the exact
version tag (there is no `latest`), and the image is `linux/amd64` only: on
Apple silicon use Docker Desktop's amd64 emulation or build locally from this
repository (`docker build -f docker/Dockerfile -t distill-studio:dev .`); on
Windows use WSL2. The
container runs as uid 10001, never root; `chown` the two bind mounts or add a
compose `user:` override. `/work` is the `paths.work_root` and `/config` holds
`distill.yaml` plus its domain pack. Compose is available at
`docker/docker-compose.yml`:

```sh
docker compose -f docker/docker-compose.yml up --build
```

See `docker/README.md` for the environment variables, the GPU/mock split and the
setup-mode behaviour when no configuration is mounted.

## Linux with an NVIDIA GPU

The full walkthrough, with the expected output of every command, is
`docs/TRAINING.md` (Scenario 2). These are the essentials a deployment needs on
top of the loopback demo above.

**Install the training stack.** The engine is two Python distributions, and real
training needs the extra:

```sh
python3 -m venv .venv && . .venv/bin/activate
# from the release assets (download the two wheels into ./dist first):
pip install --find-links ./dist 'distill-studio-pipeline[train]' distill-studio-server
# or from a repository checkout:
#   pip install -e ./packages/pipeline[train] -e ./packages/server
# or once published on PyPI:
#   pip install distill-studio-server distill-studio-pipeline 'distill-studio-pipeline[train]'
python3 -m pip install vllm        # only for `mode: vllm` lines
```

Use one interpreter for the engine, the trainer and vLLM;
`DISTILL_STUDIO_PYTHON` selects it when it is not the default `python3`.

**Place the weights.** Presets resolve `paths.models_dir/<training.preset>`
(`./work/models/<preset>` by default). On a shared machine put them on a data
volume and set `training.base_model` to that **absolute** path — a relative value
is handed to the trainer as written and resolved against the process's working
directory. `distill-studio models download-guide <preset>` prints the commands;
`doctor --json` reports the `model_weights` item.

**Pin a card.** `export CUDA_VISIBLE_DEVICES=0` before starting anything, so the
trainer and the vLLM worker see the same card as index 0 and other tenants keep
theirs.

**Serve the checkpoint.** A vLLM line needs `vllm_port` and `ckpt_root`; the
gateway accepts a run directory when it holds a nested `ckpt/`, which is exactly
what training writes:

```yaml
inference:
  port: 8440
  lines:
    - name: local
      mode: vllm
      model_name: toy-nlu-sft
      gpu: 0
      vllm_port: 8000
      ckpt_root: ./work/runs
      vllm_args: { gpu_memory_utilization: 0.5, max_model_len: 1024 }
```

**Plan the ports.** 8427 is the Studio, 8440 the gateway, 8443 the supervisor
control port. 8443 is loopback-only by design and a leftover gateway that still
owns it makes the next start exit with `Address already in use`; stop that
process rather than moving the port. The `distill-studio` wrapper forwards only
`--apply`, `--port` and `--host`, so `--init-keys`, `--control-port` and
`--no-supervisor` go through `distill-studio-gateway`, `distill-studio-server
gateway` or `presets/scripts/serve_gateway.sh`.

**Keys.** Create `inference.keys_path` once with
`distill-studio-gateway -c ./distill.yaml --init-keys` (mode 0600, printed once).
Clients get the `infer` key through their environment
(`Authorization: Bearer $DISTILL_INFER_KEY`); the `admin` key stays on the
server, behind the Studio proxy. Never commit the key file, and delete the shell
history line if you pasted a key by hand.

**Evaluate what you serve.** `eval.target: line` scores the checkpoint through the
running gateway, using the first configured line and the first `infer` key from
`inference.keys_path`; `eval.target: local` loads `work/runs/<run-id>/ckpt` (or
`training.base_model`) in-process with the `[train]` extra and no vLLM. A missing
dependency or key file is `target_unavailable` (exit 4); a run with no real
checkpoint is `target_unavailable` (exit 2); a gateway that is not running turns
each question into a failed prediction and ends with
`provider_consecutive_errors` (exit 1). `docs/TRAINING.md` has the per-scenario
detail and the troubleshooting table.

## Reverse proxy and embedded UI

The Studio is meant to run behind a same-origin reverse proxy, or embedded in a
host page. Browser calls from another origin need that origin in
`inference.cors_origins`:

```yaml
inference:
  cors_origins:
    - http://localhost:8427
    - https://studio.example.com
```

The default is `["http://127.0.0.1:8427", "http://localhost:8427"]`. The list is
applied to the gateway **and** to the Studio app's CORS middleware. After
editing it, restart `serve` and `gateway`; CORS is read at startup. A reverse
proxy should forward `/api/*`, `/docs`, `/openapi.json` and static assets to the
Studio, and optionally `/v1/*` to the gateway. Because the gateway and API bind
loopback by default, the proxy is also the only host that needs to reach them.
The Playground itself uses the Studio's same-origin generation proxy, so it
needs no extra origin entry.

For the embed build, run `npm run build:lib` at the repository root and follow
the web package's export map. The embed reads the API from its own origin unless
configured otherwise.

## Upgrade and roll back

Versions are one number across npm, PyPI and the image; see `docs/RELEASE.md`
for the version flow and the publish gates.

```sh
# from the release assets for <version> (download them into ./dist first):
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-<version>.tgz ./dist/sparklumina-distill-studio-<version>.tgz
export PATH="$HOME/.local/bin:$PATH"
pip install ./dist/distill_studio_pipeline-<version>-py3-none-any.whl ./dist/distill_studio_server-<version>-py3-none-any.whl
# once the packages are published on npm and PyPI:
npm install -g distill-studio@<version>
pip install --upgrade distill-studio-server distill-studio-pipeline
```

`--prefix "$HOME/.local"` needs no administrator rights; plain
`npm install -g` works when your npm global directory is user-writable, and
`sudo npm install -g` is the system-wide alternative. Installing the release
assets fetches the declared dependencies once (`yaml`, `react`, `react-dom`,
`react-router-dom`, `pydantic`, `PyYAML`, `fastapi`, `uvicorn`, `httpx`);
after that the mock flow and Studio run offline.

The npm packages, Python distributions and container image from one release
always carry the same version (`node scripts/release/sync-versions.mjs check`).
To roll back, install the previous version explicitly; project data under
`work_root` stays compatible within the version-1 configuration contract.
Never edit versions by hand; the release tooling owns them.

## Security baseline

- Keep `service.host` and the gateway on loopback unless a trusted proxy fronts
  them. The supervisor control port is loopback-only by design.
- Set `DISTILL_API_TOKEN` before exposing the Studio beyond a single user.
- Keep `inference.keys_path` and any provider key out of version control.
  Provider keys are referenced by environment variable name (`api_key_env`),
  never inlined.
- Give browser clients an `infer` key, not the `admin` key; admin actions go
  through the Studio proxy.
- Restrict reverse-proxy routes to the paths above rather than forwarding every
  path to the API.

## Related

- `docs/TRAINING.md` — real training, serving and evaluating, step by step.
- `docs/API.md` — route reference.
- `docs/CONFIG.md` — `service.*` and `inference.*` keys.
- `docs/RELEASE.md` — release, publish and rollback.
- `docker/README.md` — container details.
