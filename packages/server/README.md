# distill-studio-server

Python distribution for the Distill Studio server: the local Studio HTTP API, a
read-only view over the engine-owned lineage database, the engine subprocess
bridge and a thin forwarder to the inference gateway.

```sh
# from the release assets (download the two wheels first):
pip install ./dist/distill_studio_server-0.1.1-py3-none-any.whl ./dist/distill_studio_pipeline-0.1.1-py3-none-any.whl
# or from a repository checkout:
pip install -e ./packages/server -e ./packages/pipeline
distill-studio-server --version
distill-studio-server serve -c ./distill.yaml --port 8427
```

Requires Python 3.10 or newer. Dependencies: FastAPI, uvicorn, httpx, pydantic,
PyYAML and `distill-studio-pipeline`.

## Single-writer contract

The pipeline engine owns the lineage database (`work/state.sqlite`): `projects`,
`data_versions`, `runs`, `stages`, `artifacts`, `seals`, `evals`, `reports`.
The server opens it read-only (`file:...?mode=ro`) and never inserts or updates a
lineage row. Everything that changes lineage data is delegated to the engine CLI
as a subprocess (`data validate`, `data freeze`, `run`, `run --from/--to`).

Studio-only state lives in its own tables inside the same file: `wizard_state`
(the wizard draft) and `server_meta` (the active-run lock and the recent-run
cache). Config generation writes `distill.yaml`, `config/keys.json` and
`scripts/*.sh` directly — those files belong to the server.

## Running

```sh
# Serve the API; configuration writes are refused unless --apply is passed.
python -m distill_studio_server.cli serve -c ./distill.yaml --port 8427

# Same with the installed console script.
distill-studio-server serve -c ./distill.yaml --host 127.0.0.1 --port 8427 --apply

# Forward to the inference gateway (installed by the gateway task).
distill-studio-server gateway --config ./distill.yaml
```

`serve` reads `service.host` and `service.port` from `distill.yaml` when
`--host`/`--port` are omitted. With `--apply`, `POST /api/config/generate-service`
may write generated files; without it the endpoint answers `403 read_only`.
Static hosting serves the first directory that contains `index.html`:
`--static-dir`, `DISTILL_STUDIO_STATIC_DIR`, `service.static_dir` (default
`web/dist`), a CLI-resolved install of `@sparklumina/distill-studio`, then the
built-in auto-detect candidates (cwd `web/dist`, project
`node_modules/@sparklumina/distill-studio/dist`, repository `packages/web/dist`).
When none exists, non-API routes answer a small JSON hint instead of a 404 so the
API is still usable from `curl`.

Interactive docs are at `/docs` and the schema at `/openapi.json`. A vLLM line,
the gateway keys and the Studio pages in front of them are walked through in
[`docs/TRAINING.md`](../../docs/TRAINING.md) (Scenario 2).

## Environment variables

Only names are documented here; never commit a value.

| Variable                     | Effect                                                                  |
| ---------------------------- | ----------------------------------------------------------------------- |
| `DISTILL_API_TOKEN`          | Turns on the shared-secret check for `/api/*` (except `/api/health`).    |
| `DISTILL_STUDIO_ENGINE_CMD`  | Overrides the engine command prefix (JSON array or shell-like string).  |
| `DISTILL_STUDIO_PYTHON`      | Interpreter used for `python -m distill_studio_pipeline.cli`.           |
| `DISTILL_STUDIO_GATEWAY_BASE`| Gateway base URL override (default `http://127.0.0.1:<inference.port>`).|
| `DISTILL_STUDIO_CLI`         | Path to the Node CLI entry used by `GET /api/doctor`.                   |
| `DISTILL_STUDIO_REPO_ROOT`   | Repository root for template and preset discovery.                      |
| `DISTILL_STUDIO_STATIC_DIR`  | Built web app directory; overrides `service.static_dir` and auto-detect. |
| `TEACHER_*`, provider names  | Referenced by `distill.yaml` through `${VAR}` placeholders.             |

`DISTILL_API_TOKEN` is compared with `secrets.compare_digest`; it is never
logged and never echoed in a response. Provider keys are read from the
environment named by `api_key_env` and are never returned by any endpoint —
`GET /api/providers` reports only `key_present`.

## API surface

All routes are under `/api`. Every failure uses the envelope

```json
{"error": {"code": "...", "message": "...", "hint": "...", "field_path": "...", "did_you_mean": "..."}}
```

with `hint`, `field_path` and `did_you_mean` present only when meaningful.
Some failures add a sibling key next to `error`, never inside it: `data`
(`409 run_in_progress` carries `data.run_id`), `errors[]` (validation and
`POST /api/config/raw`), `summary`/`issues` (`data_invalid`) and `detail`
(a short engine log tail).

| Group      | Routes                                                                                          |
| ---------- | ----------------------------------------------------------------------------------------------- |
| System     | `GET /api/health`, `GET /api/meta`, `GET /api/overview`, `GET /api/doctor`, `GET /api/service/logs` |
| Data       | `GET /api/data/versions`, `GET /api/data/versions/{id}[/guards\|/samples\|/diff]`, `POST /api/data/validate`, `POST /api/data/versions` |
| Runs       | `GET/POST /api/runs`, `GET /api/runs/{id}[/stages/{stage}\|/artifacts\|/logs]`, `POST /api/runs/{id}/stages/{stage}/run`, `POST /api/runs/{id}/cancel` |
| Evaluation | `GET /api/eval/runs[/{id}[/failures]]`, `GET /api/board`                                        |
| Reports    | `GET /api/reports[/{id}[/export?format=md]]`                                                    |
| Wizard     | `GET/PUT /api/wizard`, `POST /api/wizard/command-check`                                         |
| Models     | `GET /api/models/templates`, `GET /api/models/presets`, `GET /api/models/presets/{id}/download-guide` |
| Config     | `GET /api/config`, `POST /api/config/validate`, `POST /api/config/raw`, `GET /api/config/generate-preview`, `POST /api/config/generate-service` |
| Providers  | `GET /api/providers`, `POST /api/providers/check`                                               |
| Inference  | `GET /api/inference/lines`, `GET /api/inference/lines/{name}/candidates`, `POST /api/inference/lines/{name}/switch\|/reload\|/auto-update` |

### Behaviour that is worth knowing

- **Runs.** `POST /api/runs` allocates `run-YYYYMMDD-HHMMSS` (a numeric suffix on
  collision), spawns the engine in a background thread and answers immediately
  with `status: "running"`. At most one run is active: a second request answers
  `409 run_in_progress` with `data.run_id`. Run status always comes back from
  the engine-owned `runs` table; before the engine inserts its row, the server
  serves an in-memory "pending" view, so the response's `stages: []` means
  "not recorded yet" rather than "no stages" — `GET /api/runs/{id}` returns the
  real stage list once the engine commits its rows.

  The optional stage window is expressed two ways. `stages` is the documented
  form: a list of configured stage ids in pipeline order, mapped to
  `run --from stages[0] --to stages[-1]`; an unknown id, a repeated id, or an
  out-of-order pair answers `400 invalid_value` with `field_path: "stages"`.
  `from`/`to` are the lower-level extension for the same window and are passed
  through as `--from`/`--to`; combining them with `stages` is allowed only when
  they agree with the list's first and last entry, otherwise the request is a
  `400 invalid_value` conflict on `stages`. `POST /api/runs/{id}/cancel` only
  signals a run this process started — the engine still owns the final status —
  and answers `409 run_not_running` or `501 not_implemented` otherwise.
- **Stage re-runs.** `POST /api/runs/{id}/stages/{stage}/run` checks every
  earlier configured stage and answers `409 stage_not_ready` with
  `data.stage` naming the first one that is missing or not `succeeded`/
  `skipped`. A passing check spawns `run --from <stage> --to <stage>`.
- **Data validation.** `POST /api/data/validate` writes uploaded content to
  `work/tmp/uploads/<upload_id>.jsonl` (never a data version) and returns the
  engine's `summary`, `issues`, `preview` and `schema_fields` with
  `valid = summary.errors == 0`. Invalid rows are not an HTTP error: they come
  back as `valid: false`. `POST /api/data/versions` freezes through the engine;
  dropping error rows needs both `ignore_errors` and `ignore_errors_ack`.
- **Configuration writes.** `POST /api/config/raw` compares `expected_sha`
  against `sha256` of the current file bytes and answers `409 config_changed`
  with the current `sha` on mismatch; invalid text answers `400 invalid_value`
  with `errors[]` and writes nothing. A successful write keeps a
  `distill.yaml.bak.<UTC>` copy and requires a server restart for `service`
  settings to take effect (`reload_required: true`).
- **Generated keys.** `POST /api/config/generate-service` writes
  `config/keys.json` (mode `0600`, format `{"version": 1, "keys": [...]}` with
  `infer` and `admin` scopes) and returns the plaintext once, with
  `keys_shown_once: true`. If the file already exists it is kept and only
  fingerprints (first 12 hex of `sha256(key)`) are returned. No later read ever
  returns a plaintext key and nothing logs one. Generated `scripts/start_vllm.sh`
  and `scripts/serve.sh` escape every path and model name for a double-quoted
  shell context (`\`, `"`, `$`, `` ` ``); the vLLM default model is assigned on
  its own line before any `${1:-...}` expansion so a `}` in a path cannot close
  the expansion early, and `vllm_port`/`gpu` are only ever emitted as integers.
- **Command check.** `POST /api/wizard/command-check` runs the supplied argv
  directly (never a shell) inside a fresh temporary directory with
  `{dataset}`, `{manifest}`, `{base_model}`, `{out}` and `{params}` substituted,
  a 15 s timeout, and reports `exit_code`, `checks.metrics_schema`,
  `checks.ckpt_dir`, `missing[]` and `log_tail`. Nothing is written to
  `work_root`.
- **Candidate checkpoints.** `GET /api/inference/lines/{name}/candidates` scans
  the line's `ckpt_root` (resolved against the configuration directory) with the
  same rules as the gateway: immediate subdirectories only, names starting with
  `.` or looking temporary are skipped, and a directory qualifies when it has a
  nested `ckpt/` or a checkpoint marker. `path` is the directory that actually
  holds the files (`<run>/ckpt` when that nested directory is a usable
  checkpoint, else `<run>`), `sha` is the gateway's checkpoint fingerprint of
  that same directory (sha256 over the sorted `relative\0size` manifest plus the
  bytes of `config.json`; timestamps and `sha.txt` never take part), and
  `note`/`available` report a missing `config.json` or missing weights.
  `is_current` is true when the fingerprint matches the sha in the gateway's
  `/health` entry for the line, or when the resolved directory is the one in
  `/health.ckpt_path`; when the gateway is unreachable every item is false.
  Switching accepts a plain candidate name, a path relative to `ckpt_root`
  (`run/ckpt` works) or an absolute path inside `ckpt_root`, resolves it to the
  same actual checkpoint, and the response's `sha`/`ckpt_path` describe that
  directory.
- **Gateway proxying.** The browser never holds an admin key:
  `switch`/`reload`/`auto-update` read `keys.json` server-side and call the
  gateway with `Authorization: Bearer <admin>`. An unreachable gateway answers
  `503 engine_failed`; missing keys answer `409 keys_missing`.
- **Logs.** `GET /api/service/logs?target=studio|gateway|supervisor|run:<id>`
  reads the in-process ring buffer (falling back to `work/logs/studio.log`),
  `work/logs/<target>.log` or `work/inference/logs/<target>.log`, and
  `work/runs/<id>/logs/*.log`. A line's `level` comes from a bracketed marker
  such as `[warn]` or a keyword hint; the timestamp prefix is stripped into
  `ts`.

### Limits and safety

- Path parameters must match `^[A-Za-z0-9._-]+$`; any file access goes through
  `safe_join`, which rejects absolute paths, `..` segments and symlinks that
  escape the configured root.
- Request bodies are capped at 10 MB, or 50 MB for the two data endpoints
  (enforced on `Content-Length` and while streaming).
- No subprocess uses `shell=True`. The engine, the Node CLI and the
  command-check command are all invoked with an argv list.
- Only loopback origins listed in `inference.cors_origins` are allowed. The
  static host never serves outside `service.static_dir`, and an unknown `/api`
  path answers a fixed 404 envelope that does not echo the requested path.
- Unhandled exceptions are logged server-side and answered as
  `500 internal_error` without a traceback or internal detail.

## Tests

```sh
python -m pytest packages/server
ruff check packages/server packages/pipeline
```

The suite builds a temporary project with a hand-written lineage database and a
fake engine (`DISTILL_STUDIO_ENGINE_CMD`), so it never touches the network: the
provider probe and the inference proxy are exercised against `127.0.0.1` test
servers. Real engine commands (`data validate|freeze`, `run`) require the
pipeline package to implement them; where it does not yet, the tests use the
fake engine and the endpoint answers a structured `engine_failed` envelope.

## Not implemented yet

- `POST /api/runs/{id}/cancel` cannot stop a run started by another process.
- The gateway itself (`distill_studio_server.inference`) ships separately;
  `distill-studio-server gateway` exits 4 with a hint until it is installed.
- Live log streaming over SSE is out of scope for v0.1; `.logs` endpoints poll.
