# Docker

One image serves the built web app and the Python API from the same origin. The
image is published on GHCR as `ghcr.io/sparklumina/distill-studio:0.1.2`
(`linux/amd64`; 0.x releases publish only the exact version tag — there is no
`latest`). The publish workflow pushes
`ghcr.io/sparklumina/distill-studio:<version>` when the workflow is started with
`publish: true`. The local build is `distill-studio:dev`.

## Build and run locally

From the repository root, build the image:

```sh
docker build -f docker/Dockerfile -t distill-studio:dev .
```

Create the two mounted directories, seed the configuration and starter domain
pack, and make them writable by the container's non-root user (uid 10001):

```sh
mkdir -p docker/work docker/config
cp docker/config.example.yaml docker/config/distill.yaml
cp -R templates/toy-nlu/domain docker/config/domain
chown -R 10001:10001 docker/work docker/config
```

Then run it, using paths relative to the `docker/` directory:

```sh
cd docker
docker run --rm -p 127.0.0.1:8427:8427 \
  -v ./work:/work \
  -v ./config:/config \
  distill-studio:dev
```

Open <http://127.0.0.1:8427/>. The image starts:

```sh
distill-studio-server serve -c /config/distill.yaml --host 0.0.0.0 --port 8427
```

The example configuration is a mock-adapter starter; replace it with your
project's `distill.yaml` and add your own `domain/` directory when you have data
to train on.

## Registry-style usage

The published image is pulled directly (create and chown `./work` and `./config`
as in the local steps — uid 10001 — before starting it):

```sh
docker run --rm -p 127.0.0.1:8427:8427 \
  -v ./work:/work \
  -v ./config:/config \
  ghcr.io/sparklumina/distill-studio:0.1.2
```

Substitute the release version for other tags; 0.x releases publish only the
exact version tag. The image is `linux/amd64` only: on Apple silicon run it
with Docker Desktop's amd64 emulation, or build locally from the repository
with the steps above (`docker compose -f docker/docker-compose.yml up --build`
builds natively). On Windows, use WSL2.

## Compose

```sh
mkdir -p docker/work docker/config
cp docker/config.example.yaml docker/config/distill.yaml
cp -R templates/toy-nlu/domain docker/config/domain
chown -R 10001:10001 docker/work docker/config
docker compose -f docker/docker-compose.yml up --build
```

The compose file mounts `./work` and `./config` (relative to
`docker/docker-compose.yml`) at `/work` and `/config`, binds the published port
to loopback only, and sets `DISTILL_STUDIO_CONFIG=/config/distill.yaml`. If you
cannot chown the host directories, add a compose override that runs the service
as your host uid:gid; `/work` and `/config` are then writable by that user.

## Ports and volumes

| Path / port | Purpose |
| --- | --- |
| `8427` | HTTP API and web app inside the container and published on the host. |
| `/work` | Pipeline outputs: runs, reports, checkpoints and `state.sqlite`. Set by `paths.work_root: /work`. |
| `/config` | `distill.yaml` plus the `domain/` pack it references; mounted read-write for `--apply` setup writes. |

The process runs as uid 10001 (`app`), never root. Bind mounts keep the host's
ownership, so `chown -R 10001:10001 work config` (or a matching `user:` override)
is required before the container can write there.

## GPU and mock modes

The default image is CPU-only. GPU inference is not bundled: configure an
inference line that points at an external vLLM or OpenAI-compatible gateway, for
example under `inference.lines` in `distill.yaml`, and run that gateway outside
the container. GPU training dependencies are not bundled either.

The bundled example uses the mock training adapter and the mock inference line.
That configuration validates, freezes, runs and serves end to end without a GPU
or network access, which is the right first check before adding real models.

## Environment

| Variable                   | Default               | Purpose                                          |
| -------------------------- | --------------------- | ------------------------------------------------ |
| `DISTILL_STUDIO_CONFIG`    | `/config/distill.yaml` | Configuration file to serve                     |
| `DISTILL_STUDIO_HOST`      | `0.0.0.0`             | Bind address inside the container                |
| `DISTILL_STUDIO_PORT`      | `8427`                | Bind port inside the container                   |
| `DISTILL_STUDIO_LOG_LEVEL` | `info`                | `critical`, `error`, `warning`, `info`, `debug`  |
| `DISTILL_STUDIO_APPLY`     | `0`                   | `1` allows configuration writes (setup mode)     |

`HEALTHCHECK` probes `/api/health` with Python's standard library, so the image
does not need `curl`. Arguments are passed through by the entrypoint:

```sh
# start the server (the default command)
docker run --rm -p 127.0.0.1:8427:8427 -v ./work:/work -v ./config:/config distill-studio:dev serve

# run another installed command
docker run --rm distill-studio:dev distill-studio-server --version
```

With no configuration mounted the server starts in setup mode and prints a hint
about seeding `/config/distill.yaml` from `/app/config.example.yaml`. Set
`DISTILL_STUDIO_APPLY=1` only when the container may write the configuration
and generated scripts.

## Why `Dockerfile.dockerignore`

The build context is the repository root (`docker build -f docker/Dockerfile .`
and compose `context: ..`). BuildKit automatically loads a file named
`<Dockerfile>.dockerignore` next to the Dockerfile for that context, so
`docker/Dockerfile.dockerignore` excludes the repository's unrelated trees. A
`docker/.dockerignore` would not be read for a repo-root context; there is
deliberately no second ignore file.

## Files

| File                      | Purpose                                                |
| ------------------------- | ------------------------------------------------------ |
| `Dockerfile`              | Multi-stage Node build + Python runtime, non-root user |
| `Dockerfile.dockerignore` | Build context filter, auto-loaded by BuildKit          |
| `docker-compose.yml`      | Single service, loopback binding, `./work` and `./config` binds |
| `entrypoint.sh`           | Environment defaults, setup hint and pass-through      |
| `config.example.yaml`     | Mock starter with `/work` paths and `/app/web/dist` static dir |
