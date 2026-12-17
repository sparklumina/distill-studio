# Configuration reference — `distill.yaml` v1

For a user editing a project configuration. It lists every key the version-1
contract accepts, its type and default. The contract lives in
`packages/pipeline/src/distill_studio_pipeline/config/models.py`; the exported
JSON Schema is `presets/distill.schema.json` (regenerate it with
`distill-studio config check --export-schema [<path>]`). Unknown keys are
rejected, and scalar types are strict (`port: "8427"` is an error, `port: 8427`
is not).

Run `distill-studio validate` after every edit. A `missing_key`, `unknown_key`,
`invalid_value` or `invalid_reference` error carries `field_path`, `hint` and
possibly `did_you_mean`.

## Top level

| Key          | Type    | Required | Default   | Notes                                                                     |
| ------------ | ------- | -------- | --------- | ------------------------------------------------------------------------- |
| `project`    | string  | yes      | —         | Non-empty display name; used for run metadata and the default model name. |
| `version`    | integer | yes      | —         | Must be `1`.                                                              |
| `paths`      | mapping | yes      | —         | Filesystem locations.                                                     |
| `stages`     | list    | yes      | —         | At least one stage, in canonical order.                                   |
| `training`   | mapping | yes      | —         | Training adapter and recipe.                                              |
| `models`     | mapping | no       | see below | Providers, teacher and judge.                                             |
| `gates`      | mapping | no       | `{}`      | Named gate definitions.                                                   |
| `data`       | mapping | no       | see below | Dataset defaults.                                                         |
| `synthesize` | mapping | no       | see below | Teacher-driven synthesis.                                                 |
| `eval`       | mapping | no       | see below | Offline evaluation.                                                       |
| `inference`  | mapping | no       | see below | Gateway and lines.                                                        |
| `service`    | mapping | no       | see below | Studio server.                                                            |

## `paths`

| Key           | Type           | Required | Default              | Notes                                                                               |
| ------------- | -------------- | -------- | -------------------- | ----------------------------------------------------------------------------------- |
| `work_root`   | string         | yes      | —                    | Holds `state.sqlite`, data versions, runs and reports. Relative to the config file. |
| `domain_pack` | string         | no       | `./domain`           | Domain pack directory.                                                              |
| `models_dir`  | string \| null | no       | `<work_root>/models` | Where weights are expected. Nothing is downloaded automatically.                    |

## `stages[]`

| Key       | Type           | Required | Default   | Notes                                                                       |
| --------- | -------------- | -------- | --------- | --------------------------------------------------------------------------- |
| `id`      | enum           | yes      | —         | `ingest`, `synthesize`, `render`, `mix`, `train`, `eval`, `gate`, `report`. |
| `kind`    | enum           | no       | `builtin` | `builtin` or `adapter`.                                                     |
| `adapter` | enum \| null   | no       | `null`    | `mock`, `sft` or `command`; required on an adapter `train` stage.           |
| `teacher` | string \| null | no       | `null`    | Provider name, or `mock`, for this stage.                                   |
| `profile` | string \| null | no       | `null`    | Named profile for the stage.                                                |
| `judge`   | string \| null | no       | `null`    | Judge selector for the stage.                                               |
| `gates`   | list of string | no       | `[]`      | Gate names evaluated by this stage.                                         |
| `params`  | mapping        | no       | `{}`      | Stage-specific parameters.                                                  |

A listed stage must be runnable: the `synthesize` stage requires
`synthesize.enabled: true`, and an adapter `train` stage requires an `adapter`.

## `gates.<name>`

| Key      | Type   | Required | Default  | Notes                             |
| -------- | ------ | -------- | -------- | --------------------------------- |
| `metric` | string | no       | gate key | Metric name to measure.           |
| `op`     | enum   | yes      | —        | `>=`, `<=`, `>`, `<`, `==`, `!=`. |
| `value`  | number | yes      | —        | Threshold.                        |

```yaml
gates:
  pass_rate: { metric: pass_rate, op: '>=', value: 0.85 }
```

## `data`

| Key              | Type   | Required | Default   | Notes                                |
| ---------------- | ------ | -------- | --------- | ------------------------------------ |
| `format`         | string | no       | `jsonl`   | Dataset serialization format.        |
| `weight_profile` | string | no       | `default` | Mixing weight profile used by `mix`. |

## `synthesize`

| Key            | Type                | Required | Default                                              | Notes                                  |
| -------------- | ------------------- | -------- | ---------------------------------------------------- | -------------------------------------- |
| `enabled`      | boolean             | no       | `false`                                              | Turn the `synthesize` stage on.        |
| `tasks_source` | string              | no       | `domain`                                             | Where the task table comes from.       |
| `modes`        | list of enum        | no       | `["variant"]`                                        | `variant`, `generate`, `label`.        |
| `rounds`       | integer ≥ 1         | no       | `1`                                                  | Synthesis rounds.                      |
| `per_task`     | integer ≥ 1         | no       | `2`                                                  | Candidates per task.                   |
| `sample`       | integer ≥ 1 \| null | no       | `null`                                               | Use the first N tasks; null means all. |
| `validators`   | list of string      | no       | `["schema", "dedupe", "leak_check", "no_new_facts"]` | Applied in order; see EXTENDING.md.    |
| `teacher`      | string \| null      | no       | `null`                                               | Provider name, or `mock`.              |
| `out_mode`     | `"candidates"`      | no       | `candidates`                                         | Candidates are validated downstream.   |
| `budget`       | mapping             | no       | see below                                            | Hard budget guard.                     |

`budget`: `max_calls` 200, `max_tokens` 500000, `concurrency` 4 (all integers
≥ 1).

## `training`

| Key          | Type              | Required | Default | Notes                                           |
| ------------ | ----------------- | -------- | ------- | ----------------------------------------------- |
| `adapter`    | enum              | yes      | —       | `mock`, `sft` or `command`.                     |
| `preset`     | string \| null    | no       | `null`  | Preset id whose default recipe is used.         |
| `base_model` | string \| null    | no       | `null`  | Path or id; defaults to `models_dir/<preset>`.  |
| `command`    | list of string    | no       | `[]`    | Command argv; required when `adapter: command`. |
| `params`     | mapping \| null   | no       | `null`  | Recipe overrides.                               |
| `env`        | mapping of string | no       | `{}`    | Extra environment variables for the adapter.    |

`training.params` accepts `epochs`, `lr`, `min_lr`, `warmup_steps`,
`global_batch`, `micro_batch`, `max_len`, `seed` and `full_length_mode`. Every
field defaults to `null`, which means "use the preset recipe".

## `eval`

| Key                      | Type        | Required | Default  | Notes                                                                                        |
| ------------------------ | ----------- | -------- | -------- | -------------------------------------------------------------------------------------------- |
| `target`                 | enum        | no       | `mock`   | `mock`, `local`, `openai_proxy` or `line`.                                                   |
| `prompt_template_from`   | string      | no       | `domain` | Where the prompt template comes from.                                                        |
| `params.temperature`     | number 0–2  | no       | `0.0`    | Sampling temperature.                                                                        |
| `params.max_tokens`      | integer ≥ 1 | no       | `256`    | Maximum generated tokens.                                                                    |
| `max_consecutive_errors` | integer ≥ 1 | no       | `5`      | Stop an evaluation after this many consecutive provider errors; predictions so far are kept. |

`eval.target` selects where predictions come from:

| Value          | `target_kind` | Behaviour                                                                                                                                                                                            |
| -------------- | ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `mock`         | `mock`        | Deterministic offline answers; the gate path stays exercisable with no model.                                                                                                                        |
| `local`        | `local`       | Loads this run's `runs/<run_id>/ckpt` (or `training.base_model` when the run has none) with `transformers` in-process; greedy at `temperature: 0`. Needs the `train` extra; `mock-base` is an error. |
| `line`         | `line`        | Calls the project's gateway at `http://127.0.0.1:<inference.port>/v1/chat/completions` on the first configured line with the first `infer` key in `inference.keys_path`. Start the gateway first.    |
| `openai_proxy` | `cloud`       | Calls the `eval_target` provider from `models.providers[]`; records latency.                                                                                                                         |

`local` and `line` report the same summary/report contract as the other
targets: `target`, `target_kind`, `model` and a `latency_ms` block for `line`.
A gateway answer that fails becomes one failed prediction; a run of
`max_consecutive_errors` failures stops the stage with
`provider_consecutive_errors` and keeps the predictions already written.

## `models`

| Key         | Type                             | Required | Default   | Notes                                                                  |
| ----------- | -------------------------------- | -------- | --------- | ---------------------------------------------------------------------- |
| `providers` | list                             | no       | `[]`      | Named OpenAI-compatible endpoints.                                     |
| `teacher`   | string \| inline mapping \| null | no       | `null`    | Named provider, `mock`, or an inline `{base_url, api_key_env, model}`. |
| `judge`     | mapping                          | no       | see below | Judge configuration.                                                   |

`providers[]`:

| Key           | Type            | Required | Default | Notes                                                                                                  |
| ------------- | --------------- | -------- | ------- | ------------------------------------------------------------------------------------------------------ |
| `name`        | string          | yes      | —       | Unique name referenced elsewhere.                                                                      |
| `base_url`    | string          | yes      | —       | OpenAI-compatible base URL; use `${ENV}` placeholders, never literal secrets.                          |
| `model`       | string          | yes      | —       | Model id sent to the endpoint.                                                                         |
| `api_key_env` | string \| null  | no       | `null`  | Environment variable name holding the key.                                                             |
| `timeout_s`   | number > 0      | no       | `120.0` | Per-request timeout.                                                                                   |
| `concurrency` | integer ≥ 1     | no       | `4`     | Maximum concurrent requests.                                                                           |
| `roles`       | list of enum    | yes      | —       | `teacher`, `judge`, `eval_target`; at least one.                                                       |
| `pricing`     | mapping \| null | no       | `null`  | `prompt_per_1k` and `completion_per_1k`, both `0.0` by default. When omitted, `cost_estimate` is null. |

`models.judge`:

| Key               | Type           | Required | Default | Notes                                                   |
| ----------------- | -------------- | -------- | ------- | ------------------------------------------------------- |
| `provider`        | string \| null | no       | `null`  | Provider name, or `mock`, when `kind: llm`.             |
| `kind`            | enum           | no       | `rule`  | `rule` or `llm`.                                        |
| `prompt_template` | string \| null | no       | `null`  | Path to the LLM judge prompt; required for `kind: llm`. |
| `temperature`     | number 0–2     | no       | `0.0`   | Sampling temperature.                                   |
| `max_tokens`      | integer ≥ 1    | no       | `256`   | Maximum tokens per judge call.                          |

## `inference`

| Key            | Type            | Required | Default                                              | Notes                                                                                            |
| -------------- | --------------- | -------- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| `port`         | integer 1–65535 | no       | `8440`                                               | OpenAI-compatible gateway port.                                                                  |
| `control_port` | integer 1–65535 | no       | `8443`                                               | Supervisor control port.                                                                         |
| `keys_path`    | string          | no       | `./config/keys.json`                                 | Gateway key records; never commit it.                                                            |
| `cors_origins` | list of string  | no       | `["http://127.0.0.1:8427", "http://localhost:8427"]` | Allowed browser origins for the gateway, and for the Studio app's CORS middleware.               |
| `lines`        | list \| null    | no       | one `default` mock line                              | Model lines; when omitted a mock line named `default` with `model_name: <project>` is generated. |

The Studio's same-origin generation proxy uses a 120 second timeout; set
`DISTILL_STUDIO_PROXY_TIMEOUT_S` to a positive number of seconds to override
it. It is an environment variable, not a `distill.yaml` key.

`inference.lines[]`:

| Key                      | Type                    | Required | Default   | Notes                                                     |
| ------------------------ | ----------------------- | -------- | --------- | --------------------------------------------------------- |
| `name`                   | string                  | yes      | —         | Line name clients select.                                 |
| `mode`                   | enum                    | yes      | —         | `mock`, `vllm` or `openai_proxy`.                         |
| `model_name`             | string                  | yes      | —         | Model name exposed to clients.                            |
| `prompt_template`        | string                  | no       | `{query}` | Applied to incoming queries.                              |
| `defaults.temperature`   | number 0–2              | no       | `0.0`     | Sampling temperature.                                     |
| `defaults.top_p`         | number 0–1              | no       | `1.0`     | Nucleus sampling.                                         |
| `defaults.max_tokens`    | integer ≥ 1             | no       | `256`     | Maximum generated tokens.                                 |
| `defaults.system_prompt` | string                  | no       | `""`      | Prepended to requests.                                    |
| `gpu`                    | integer ≥ 0 \| null     | no       | `null`    | GPU index used by vLLM.                                   |
| `vllm_port`              | integer 1–65535 \| null | no       | `null`    | Port the vLLM worker listens on.                          |
| `ckpt_root`              | string \| null          | no       | `null`    | Checkpoint root; required for `vllm` lines.               |
| `vllm_args`              | mapping                 | no       | `{}`      | Extra vLLM engine arguments.                              |
| `base_url`               | string \| null          | no       | `null`    | Upstream URL; required for `openai_proxy` lines.          |
| `api_key_env`            | string \| null          | no       | `null`    | Upstream key environment variable.                        |
| `model`                  | string \| null          | no       | `null`    | Upstream model id; required for `openai_proxy` lines.     |
| `timeout_s`              | number > 0 \| null      | no       | `null`    | Per-line upstream timeout; overrides the gateway default. |

## `service`

| Key          | Type            | Required | Default     | Notes                    |
| ------------ | --------------- | -------- | ----------- | ------------------------ |
| `host`       | string          | no       | `127.0.0.1` | Studio bind host.        |
| `port`       | integer 1–65535 | no       | `8427`      | Studio listen port.      |
| `static_dir` | string          | no       | `web/dist`  | Built web app directory. |

`static_dir` is only used when it exists and contains `index.html`. The server
resolves the directory in this order: `--static-dir <dir>`, then
`DISTILL_STUDIO_STATIC_DIR`, then the configured `service.static_dir`, then a
CLI-resolved install of `@sparklumina/distill-studio` and the built-in
auto-detect candidates (cwd `web/dist`, project
`node_modules/@sparklumina/distill-studio/dist`, repository `packages/web/dist`),
and finally the informational JSON hint at `/`. Relative explicit paths resolve
against the configuration directory. The CLI's own auto-detection uses
`DISTILL_STUDIO_RESOLVED_STATIC_DIR`, an internal variable below the
configured-path priority, so it never overrides a `service.static_dir` that
exists.

## A complete toy example

```yaml
project: toy-nlu
version: 1
paths:
  work_root: ./work
  domain_pack: ./domain
stages:
  - { id: ingest, kind: builtin }
  - { id: render, kind: builtin }
  - { id: mix, kind: builtin }
  - { id: train, kind: adapter, adapter: mock }
  - { id: eval, kind: builtin, judge: rule }
  - { id: gate, kind: builtin, gates: [pass_rate] }
  - { id: report, kind: builtin }
gates:
  pass_rate: { metric: pass_rate, op: '>=', value: 0.85 }
training:
  adapter: mock
  preset: qwen3.5-0.8b
eval:
  target: mock
```

## Related

- `docs/CONCEPTS.md` — how the keys map onto a run.
- `skills/distill-studio/references/config-reference.md` — the short agent
  version of this page.
- `presets/distill.schema.json` — the exported JSON Schema.
