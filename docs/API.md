# Studio HTTP API

For a user integrating with the running Studio server, writing a script, or
debugging the web app. It covers the routes the FastAPI app registers, the
shared error envelope, authentication and the equivalent CLI/MCP envelope.

Start the server with `distill-studio serve` or `distill-studio-server serve`;
the default address is <http://127.0.0.1:8427> (`service.host` /
`service.port`). The routes below are the implementation in
`packages/server/src/distill_studio_server/app.py`. FastAPI also serves
interactive docs at `/docs` and the schema at `/openapi.json`.

## Conventions

- Every `/api/*` response is JSON, except the Markdown export and the two
  inference proxy routes, which return the gateway's response verbatim. Errors
  use the envelope in [Errors](#errors).
- Request bodies are JSON objects. Upload-style routes
  (`POST /api/data/validate`, `POST /api/data/versions`) accept bodies up to
  50 MB; the inference proxy accepts up to 8 MB; other API bodies are capped at
  10 MB. A larger body returns HTTP 413 with `payload_too_large`.
- Path components (`version_id`, `run_id`, `stage`, `report_id`, `name`) are
  validated before use and can never escape their root.
- Static files are served last: unknown non-API paths return `index.html` when a
  built app is found (`service.static_dir`, `--static-dir` /
  `DISTILL_STUDIO_STATIC_DIR`, an installed `@sparklumina/distill-studio`, or a
  repository `packages/web/dist`), and an informational JSON object when none
  is.

## Authentication

The default deployment is single-user and loopback-only, with no token. Setting
`DISTILL_API_TOKEN` in the server environment enables a static shared-secret
check for `/api/*` except `/api/health`:

```sh
curl -H "Authorization: Bearer $DISTILL_API_TOKEN" http://127.0.0.1:8427/api/meta
curl -H "X-API-Token: $DISTILL_API_TOKEN" http://127.0.0.1:8427/api/meta
```

A missing or wrong token returns HTTP 401 with `error.code: "unauthorized"`.
The comparison is constant-time and the token is never returned or logged.

## Health and meta

| Method | Path            | Purpose                                                                                                                          |
| ------ | --------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| GET    | `/api/health`   | Status, version, config validity, work-root writability, state-store status and a short gateway probe. Never requires the token. |
| GET    | `/api/meta`     | UI metadata: project, capabilities, templates and presets, wizard state.                                                         |
| GET    | `/api/overview` | Dashboard aggregate: latest runs, counts and gate summaries.                                                                     |

## Data

| Method | Path                                                | Purpose                                                                                |
| ------ | --------------------------------------------------- | -------------------------------------------------------------------------------------- |
| GET    | `/api/data/versions`                                | List frozen data versions.                                                             |
| GET    | `/api/data/versions/{version_id}`                   | One version's manifest.                                                                |
| GET    | `/api/data/versions/{version_id}/guards`            | Guard items and `{pass, warn, fail, skip}` summary.                                    |
| GET    | `/api/data/versions/{version_id}/samples`           | Paged samples: `split` (`train`, `heldout`, `corpus`), `offset`, `limit` (≤ 500), `q`. |
| GET    | `/api/data/versions/{version_id}/diff?against=<id>` | Compare two versions.                                                                  |
| POST   | `/api/data/validate`                                | Validate a source without writing.                                                     |
| POST   | `/api/data/versions`                                | Freeze a source into a content-addressed version.                                      |

## Runs

| Method | Path                                    | Purpose                                                          |
| ------ | --------------------------------------- | ---------------------------------------------------------------- |
| GET    | `/api/runs`                             | List runs, including an in-flight run's lite record.             |
| POST   | `/api/runs`                             | Start a run from a JSON body; returns the run id and stage plan. |
| GET    | `/api/runs/{run_id}`                    | Run detail with stage rows.                                      |
| GET    | `/api/runs/{run_id}/stages/{stage}`     | One stage record plus a short log tail.                          |
| GET    | `/api/runs/{run_id}/artifacts`          | Artifact paths written by the run.                               |
| GET    | `/api/runs/{run_id}/logs`               | Paged log lines; optional `stage`, `tail` (≤ 2000).              |
| POST   | `/api/runs/{run_id}/stages/{stage}/run` | Re-run one stage.                                                |
| POST   | `/api/runs/{run_id}/cancel`             | Cancel a run that is still executing.                            |

## Evaluation

| Method | Path                               | Purpose                                                                                     |
| ------ | ---------------------------------- | ------------------------------------------------------------------------------------------- |
| GET    | `/api/eval/runs`                   | List evaluation records.                                                                    |
| GET    | `/api/eval/runs/{run_id}`          | One evaluation summary.                                                                     |
| GET    | `/api/eval/runs/{run_id}/failures` | Paged failed examples; `suite`, `only_fail` (default true), `offset`, `limit` (≤ 200), `q`. |

## Board and reports

| Method | Path                                        | Purpose                                                     |
| ------ | ------------------------------------------- | ----------------------------------------------------------- |
| GET    | `/api/board`                                | Cross-run comparison board.                                 |
| GET    | `/api/reports`                              | List reports.                                               |
| GET    | `/api/reports/{report_id}`                  | Report detail, including Markdown.                          |
| GET    | `/api/reports/{report_id}/export?format=md` | Download the Markdown report. Any other format returns 400. |

## Wizard

| Method | Path                        | Purpose                                      |
| ------ | --------------------------- | -------------------------------------------- |
| GET    | `/api/wizard`               | Current wizard state.                        |
| PUT    | `/api/wizard`               | Update wizard state.                         |
| POST   | `/api/wizard/command-check` | Check a command the wizard may offer to run. |

## Models, providers and doctor

| Method | Path                                             | Purpose                                        |
| ------ | ------------------------------------------------ | ---------------------------------------------- |
| GET    | `/api/models/templates`                          | Bundled project templates.                     |
| GET    | `/api/models/presets`                            | Model presets from the catalogue.              |
| GET    | `/api/models/presets/{preset_id}/download-guide` | Download commands for one preset; prints only. |
| GET    | `/api/providers`                                 | Configured providers without secret values.    |
| POST   | `/api/providers/check`                           | Send one lightweight request per provider.     |
| GET    | `/api/doctor`                                    | Environment self-check with a fix per item.    |

## Configuration

| Method | Path                           | Purpose                                                                                                                                 |
| ------ | ------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------- |
| GET    | `/api/config`                  | Raw text, parsed document, validity, errors and the `sha` used for optimistic writes.                                                   |
| POST   | `/api/config/validate`         | Validate `{"raw": "<yaml>"}` without writing.                                                                                           |
| POST   | `/api/config/raw`              | Write `{"raw": "...", "expected_sha": "<sha>"}`. A stale sha returns 409 `config_changed`; invalid YAML returns 400 and writes nothing. |
| GET    | `/api/config/generate-preview` | Preview generated service/script files.                                                                                                 |
| POST   | `/api/config/generate-service` | Generate service configuration, keys and scripts; requires the server to run with `--apply`.                                            |

## Service logs

| Method | Path                | Purpose                                                                                    |
| ------ | ------------------- | ------------------------------------------------------------------------------------------ |
| GET    | `/api/service/logs` | Log lines for `target` = `studio`, `gateway`, `supervisor` or `run:<id>`; `tail` (≤ 2000). |

## Inference lines

| Method | Path                                      | Purpose                                                 |
| ------ | ----------------------------------------- | ------------------------------------------------------- |
| GET    | `/api/inference/lines`                    | Configured lines merged with gateway health and models. |
| GET    | `/api/inference/lines/{name}/candidates`  | Checkpoint candidates under the line's `ckpt_root`.     |
| POST   | `/api/inference/lines/{name}/switch`      | Switch to `candidate` or `path`.                        |
| POST   | `/api/inference/lines/{name}/reload`      | Reload the line.                                        |
| POST   | `/api/inference/lines/{name}/auto-update` | Toggle auto-update with `{"enabled": true               | false}`. |

The browser never holds an admin key: these four admin actions go through the
Studio proxy, which reads the key from `inference.keys_path` on the server. If
the gateway is down the proxy returns 503 `engine_failed` with a next step.

### Inference generation proxy

The Playground calls the gateway through the Studio origin, so it does not need
a CORS entry and never holds the gateway's admin key:

| Method | Path                                       | Purpose                                                      |
| ------ | ------------------------------------------ | ------------------------------------------------------------ |
| POST   | `/api/inference/proxy/v1/infer`            | Forward one generation request to the gateway's `/v1/infer`. |
| POST   | `/api/inference/proxy/v1/chat/completions` | Forward one chat request to `/v1/chat/completions`.          |

Only those two paths are forwarded; any other suffix, including `/v1/admin/*`,
returns 404. The request body is forwarded byte for byte together with
`Authorization`, `X-API-Key`, `Content-Type`, `Accept` and `X-Request-Id`; the
caller's inference key passes through untouched and the Studio never logs or
stores it. The gateway's status code, body, `Content-Type` and `X-Request-Id`
come back unchanged. An unreachable gateway returns 502 `gateway_unreachable`;
the default timeout is 120 seconds and `DISTILL_STUDIO_PROXY_TIMEOUT_S`
overrides it.

## Errors

Failures use one envelope:

```json
{
  "error": {
    "code": "invalid_value",
    "message": "Invalid split.",
    "hint": "Use train, heldout or corpus.",
    "field_path": "split",
    "did_you_mean": null
  }
}
```

`hint`, `field_path` and `did_you_mean` are omitted when empty. Studio `/api`
uses `invalid_value` for explicit route checks (400) and for FastAPI request
validation (422, when a required query or path parameter is missing or
malformed). Other statuses keep their default code: `unauthorized` (401),
`not_found` (404), `conflict` (409; specific conflicts such as
`run_in_progress`, `stage_not_ready` and `config_changed` carry their own code),
`payload_too_large` (413), `rate_limit` (429), `internal_error` (500),
`gateway_unreachable` (502) and `engine_failed` (503).

The inference proxy under `/api/inference/proxy/v1/...` does not remap gateway
errors: it returns the gateway's status and envelope verbatim, so a gateway
`401`, `403`, `422` or `500` reaches the caller unchanged.

The inference gateway (`/v1/...`) maps its own errors separately: request
validation is `400 invalid_value`; an upstream `401`/`403` becomes
`502 upstream_auth`; an upstream `422` or `500` becomes `500 engine_failed`.
The full table is in `packages/server/src/distill_studio_server/inference/README.md`.

Engine failures may add `next` or a `data` object next to `error`.

## The CLI and MCP envelope

The CLI with `--json` and every MCP tool return the same object:

```json
{
  "ok": true,
  "exit_code": 0,
  "command": "validate",
  "stage": null,
  "error": null,
  "artifacts": [],
  "next": [],
  "data": {}
}
```

`ok` is true only when `exit_code` is 0. Exit codes are 0 ok, 1 execution
failure, 2 configuration/usage error, 3 gate not passed and 4 environment gap.
The MCP shape uses `message` and `artifact_paths` in place of `stage` and
`artifacts`; see `docs/MCP.md` and `mcp/README.md`. Both are documented in
`docs/CONCEPTS.md` and `docs/QUICKSTART.md`.

## Related

- `docs/DEPLOY.md` — running the server, Docker, reverse proxies and CORS.
- `docs/CONFIG.md` — `service.*`, `inference.*` and the rest of the contract.
- `docs/MCP.md` — the agent-facing JSON-RPC interface.
