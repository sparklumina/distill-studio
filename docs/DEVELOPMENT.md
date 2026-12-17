# Development notes

Quick orientation for contributors; `CONTRIBUTING.md` at the repository root is
the canonical guide and `AGENTS.md` is the agent-facing version.

## Layout

- `packages/web` — React + Vite + TypeScript app and the embeddable library.
- `packages/cli` — `distill-studio` npm CLI (ESM, Node >= 18).
- `packages/server` — Python distribution `distill-studio-server` (src layout).
- `packages/pipeline` — Python distribution `distill-studio-pipeline` (src layout).
- `scripts/` — repository tooling, including the desensitization scanner.
- `docs/` — PRD (`PRD.md`), roadmap (`ROADMAP.md`) and this note.

## Versions

One version number covers the npm packages, the Python distributions and the
container image. Changesets own the bump: merge a `.changeset/` entry with the
change, and the release pull request runs `npx changeset version` followed by
`node scripts/release/sync-versions.mjs sync --from-changesets`;
`node scripts/release/sync-versions.mjs check` fails on drift. Never edit a
version literal by hand. `docs/RELEASE.md` describes the full flow, including
the local rehearsal and the guarded publish workflows.

## Python conventions

- Floor is Python 3.10; type hints everywhere, `from __future__ import annotations`.
- `ruff check` with the config in each `pyproject.toml` (`E`, `F`, `I`, `B`, `UP`).
- `pytest` for tests; each distribution owns a `tests/` directory.
- Plugin discovery (validators and stage runners) lives in
  `distill_studio_pipeline/plugins.py`; the contracts are in `docs/EXTENDING.md`.

## TypeScript conventions

- TypeScript in strict mode; no `any` unless justified in a comment.
- ESLint flat config at the repository root; Prettier for formatting.
- Vitest for unit tests.

## Pipeline engine

`packages/pipeline` owns pipeline behaviour; `packages/cli` only parses argv and
forwards. The engine is reachable as `python -m distill_studio_pipeline.cli` and
every command speaks the same `--json` envelope
(`{ok, exit_code, command, stage, error, artifacts, next, data}`) with exit
codes 0 ok, 1 execution failure, 2 configuration/usage error, 3 gate not passed
and 4 environment gap. `run` writes a SQLite lineage database at
`<paths.work_root>/state.sqlite`; only the pipeline writes it and the server
reads it. Point `DISTILL_STUDIO_PYTHON` at the interpreter with the package
installed to run the Node CLI against a local checkout.

Two envelope details are easy to get wrong when reading engine output:

- `data freeze --json` reports `data.guards` as a flat list of guard items and
  `data.guards_summary` as `{pass, warn, fail, skip}`. The on-disk
  `checks.json` and the `data_versions.guards_json` column keep the
  `{items, summary}` object shape, and readers accept either shape.
- `run --run-id <existing> --from <a> --to <b>` resumes that run: only the named
  stage range is replayed, the other stage rows and artifacts stay, and the run
  row is updated with the new status, verdict and duration. Without both bounds
  an existing id is still refused with `file_exists` (exit 2).

## Studio inference proxy

The Playground talks to the inference gateway through the Studio server, not
cross-origin: `POST /api/inference/proxy/v1/infer` and
`POST /api/inference/proxy/v1/chat/completions` forward to the matching
gateway path with the request body and credential headers unchanged. The
allowlist is exact, so `/v1/admin/*` and paths that normalise outside the two
entries are never proxied. Status codes, JSON envelopes and `X-Request-Id`
come back untouched; an unreachable gateway is `502 gateway_unreachable`.
`DISTILL_STUDIO_PROXY_TIMEOUT_S` overrides the 120 second default.

The gateway's own `inference.cors_origins` defaults to
`http://127.0.0.1:8427` and `http://localhost:8427`, the local Studio origins.
