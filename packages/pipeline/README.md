# distill-studio-pipeline

Python distribution for the Distill Studio pipeline: data validation and
freezing, the ingest, render, mix, train, eval, gate and report stages, the
lineage database, the training and judge adapter contracts, and the engine CLI.

The package implements the pipeline end to end with a deterministic mock
training adapter, deterministic rule judges, the mock provider and the
teacher-driven `synthesize` stage. Cloud-assisted paths are opt-in and are
documented in [`docs/CLOUD.md`](../../docs/CLOUD.md): OpenAI-compatible
providers, teacher synthesis, the LLM judge and `eval.target: openai_proxy`.
Keys are read only from the environment variables named in `distill.yaml`.

## Install and test

```sh
# from the release assets (download the wheel first):
pip install ./dist/distill_studio_pipeline-0.1.1-py3-none-any.whl
# or from a repository checkout:
pip install -e ./packages/pipeline
pytest packages/pipeline
ruff check packages/pipeline
```

Requires Python 3.10 or newer. Runtime dependencies: `pydantic>=2.7` and
`PyYAML>=6`. The `sft` training adapter requires `torch` and `transformers`
from the optional `train` extra; `peft` is needed only for LoRA and `trl` is
optional. The extra is declared but never installed by CI, and the adapter
reports `adapter_unavailable` with an install hint when a required library is
missing.

## Engine CLI

```sh
python -m distill_studio_pipeline.cli --help
python -m distill_studio_pipeline.cli validate ./distill.yaml --json
python -m distill_studio_pipeline.cli data validate --source template:toy-nlu
python -m distill_studio_pipeline.cli data freeze --name toy-v1 --source template:toy-nlu
python -m distill_studio_pipeline.cli providers list --json
python -m distill_studio_pipeline.cli providers check --timeout 10
python -m distill_studio_pipeline.cli synthesize --dry-run
python -m distill_studio_pipeline.cli synthesize --yes --sample 2
python -m distill_studio_pipeline.cli data freeze --name synth-v1 --source synth:<run-id>
python -m distill_studio_pipeline.cli run --run-id my-first-run
python -m distill_studio_pipeline.cli eval --run my-first-run
```

`-c/--config` is global and defaults to `<cwd>/distill.yaml`. The `--json`
envelope is `{ok, exit_code, command, stage, error, artifacts, next, data}` and
the exit codes are 0 ok, 1 execution failure, 2 configuration/usage error,
3 gate not passed, 4 environment gap. The envelope `error` has exactly five keys
(`code`, `message`, `hint`, `field_path`, `did_you_mean`); full diagnostics,
including `line` and `column`, stay in `data.errors[]`. The Node CLI dispatches
every engine command here and passes the envelope and exit code through
unchanged.

### Commands

| Command | Behaviour |
| ------- | --------- |
| `validate [path]`, `config check [path]` | Validate a configuration. |
| `data validate [--source …] [--schema <json-or-path>] [--merge <source>]` | Read a source and report every issue; writes nothing and opens no database. Exit 2 when any issue is an error. |
| `data freeze --name <name> [--source …] [--merge <source>]` | Write one content-addressed data version under `data/versions/<id>/`. Ids are `v-` plus the first 14 hex characters of the canonical sha256 over the three splits, so identical input always produces the same id and directory. |
| `synthesize [--dry-run] [--sample N] [--run-id ID] [--yes] [--resume]` | Plan teacher calls; `--dry-run` estimates with zero calls, a real run needs `--yes`. See `docs/CLOUD.md`. |
| `providers list [--name]`, `providers check [--name] [--timeout]` | List configured endpoints and key presence, or send one reachability request per provider. Exit 1 when any provider is unreachable. |
| `run [--from] [--to] [--run-id] [--data-version] [--adapter] [--preset] [--created-by]` | Execute the configured stages, then write the report. With `--run-id` naming an existing run and both `--from` and `--to` supplied, the run is resumed: only that stage range is replayed, other stage rows and artifacts stay, and the run row is updated with the new status, verdict and duration. |
| `train`, `eval`, `gate`, `report` | Re-run one stage against the latest run, or the one named by `--run`. `train --dry-run` prints the plan and writes nothing. |

Sources are `template:<id>` (a seeded template, for example `toy-nlu`),
`dir:<path>` (every `*.jsonl` file in a directory), `file:<path>` (one
`.jsonl` file), `synth:<run>` (the accepted rows of a synthesis run) and its
alias `teacher:<run>`. Relative paths resolve against the directory holding
`distill.yaml`; every resolved path must stay inside the project directory.
`--merge template:<id>` appends the template seed rows to a synthesis source
before de-duplication; it is only defined for `synth:`/`teacher:` sources.

`data validate --schema` overlays the domain pack's schema fields for that one
validation. The value is inline JSON or a path to a `.json` file (relative paths
resolve against the configuration directory) and accepts either shape:

```sh
# Field map
python -m distill_studio_pipeline.cli data validate \
  --schema '{"fields": {"intent": {"type": "string", "required": true,
                                    "description": "Top-level intent"}}}'

# JSON Schema subset
python -m distill_studio_pipeline.cli data validate --schema schema.json
# {"type": "object", "properties": {"text": {"type": "string"}},
#  "required": ["text"]}
```

Supported field types are `string`, `integer`, `number`, `boolean`, `object`
and `array`. Invalid JSON, a non-object document or an unknown type exits 2 with
`invalid_value` and writes nothing.

## Data

`data validate` reports `{issues[], summary:{total,errors,warnings}, split_counts}`
without side effects. `data freeze` writes
`data/versions/<id>/{corpus,train,heldout}.jsonl`, `manifest.json` and
`checks.json`. `manifest.json` holds
`{version_id, name, sha256, counts:{corpus,train,heldout,removed_duplicates},
source:{type,label?,template_id?,run_id?}, parent_id, created_at,
files:{corpus:{sha256,lines}, train:{…}, heldout:{…}}, format}`; `checks.json`
holds `{items:[{id,label,status,value,threshold,message,details?}],
summary:{pass,warn,fail,skip}}`. A version directory is immutable: re-freezing
identical input only re-verifies it, and later runs read the frozen files.

`data freeze --json` reports the guards twice: `data.guards` is the flat list of
guard items (the same objects as `checks.json#items`) and `data.guards_summary`
holds the `{pass,warn,fail,skip}` counts. `checks.json` and the
`data_versions.guards_json` column keep the `{items, summary}` object shape, so
the database stays compatible; readers accept either shape.

## Stages and artifacts

All paths are relative to `paths.work_root`.

| Stage | Writes |
| ----- | ------ |
| `ingest` | Verifies the frozen data version (or freezes the configured source) and checks the artifact checksums. |
| `synthesize` | `data/synth/<run>/{candidates,accepted,rejected}.jsonl`, `report.json`, `state.json`; freezes accepted rows as a teacher-sourced version. A run whose selected version is already teacher-sourced records a no-op success. |
| `render` | `rendered/<version>/{train.jsonl,manifest.json}` — prompts rendered from the domain pack. |
| `mix` | `mix/<version>/{dataset.jsonl,spec.json}` — the training mixture. |
| `train` | `runs/<run>/{ckpt/,metrics.json,train.log,params.json,train_live.json}` |
| `eval` | `eval/<run>/{predictions.jsonl,summary.json}` |
| `gate` | `gate/<run>/result.json` |
| `report` | `reports/<run>/{REPORT.md,report.json}` |

Per-run files also include `runs/<run>/{dataset.jsonl,manifest.json,state.json}`
and a log per stage at `runs/<run>/logs/<stage>.log`.

`predictions.jsonl` rows are
`{id, row, input:{query?,messages?,raw?}, predicted, reference, reason,
status:"pass"|"fail", score?, suite, meta?}`. `summary.json` is
`{run_id, status, verdict, verdict_reason, target, target_kind, model,
suites:[{id,name,total,passed,failed,metrics:[{id,label,value,percent?}]}],
gates:[GateResult], delta_pp, comparable, baseline_run_id, completed_at}`.
Cloud targets add `provider` and `latency_ms:{mean,total}`; an LLM judge adds
`judge:{kind,provider,model,calls,cached,prompt_tokens,completion_tokens,
cost_estimate,parse_errors,judge_sha}`.
`GateResult` is `{id, label, group, metric, op, value, unit, passed, total, rate,
status, missing, measured, delta_pp, comparable, reason, suite, failure_count}`.

`REPORT.md` is plain Markdown: numbers are pre-formatted strings (`"93.3%"`,
`"1/1"`, `"28/30"`), raw HTML is stripped, and `report.json` repeats the same
content as data.

## Gate semantics

- Every configured gate compares an eval metric with `op` in
  `>=, <=, >, <, ==, !=`; `metric` defaults to the gate name.
- A gate that passes is `pass`; a measured gate that misses is `fail`; a
  blocking gate whose metric was not measured is `fail` with
  `measured: false` and a reason saying so.
- The verdict is `pass` when every blocking gate passes, `fail` when any
  measured blocking gate fails, and `partial` when nothing measured can decide.
- A failed gate still completes the run: the `gate` stage is recorded as
  `succeeded`, the run verdict is `fail`, the report is written and marked
  "NOT PASSED", and the CLI exits 3.

## Training adapters

`training.adapter` (or `run --adapter`) selects one of:

- `mock` — deterministic placeholder checkpoint (`ckpt/config.json`,
  `ckpt/mock_weights.json`) and synthetic `metrics.json`
  (`{status, steps, epochs, loss:[…], train_tokens, duration_s, peak_mem_gb}`)
  with a monotonic loss curve. Always succeeds.
- `command` — runs the configured `command` argv. The command is executed
  directly with an argv list (never through a shell) after substituting the
  documented placeholders. It must write `metrics.json` into the run directory;
  a non-zero exit maps to `adapter_failed` (exit 1, stderr tail copied into
  `train.log`) and a missing or malformed `metrics.json` maps to
  `adapter_contract`.
- `sft` — the real full-parameter reference. It requires `torch` and
  `transformers`; `peft` is used only with `--lora`/`params.lora`, and `trl` is
  optional. It reports `adapter_unavailable` with an install hint when a
  required library is absent. The adapter and `presets/scripts/train_sft.sh`
  share one implementation (`scripts/train_sft.py`), so the two cannot drift.
  Install the training stack with `pip install 'distill-studio-pipeline[train]'`;
  [`docs/TRAINING.md`](../../docs/TRAINING.md) covers the weights and a full run.

### Default scripts

`distill_studio_pipeline.scripts` holds the Python modules behind the seven
reference scripts in `presets/scripts/`:

| Module | Script | Purpose |
| ------ | ------ | ------- |
| `scripts.train_sft` | `train_sft.sh` | Full-parameter SFT on the rendered dataset. |
| `scripts.train_mock` | `train_mock.sh` | No-GPU demo that calls the `mock` adapter. |
| `scripts.serve_vllm` | `serve_vllm.sh` | Start (or print) one vLLM line. |
| `scripts.serve_gateway` | `serve_gateway.sh` | Start the gateway and supervisor. |
| `scripts.admin` | `switch_ckpt.sh`, `auto_update.sh` | Call the admin API. |
| `scripts.eval_run` | `eval_run.sh` | Evaluate an existing run with a judge/target plan. |

Run any of them with `--help`. `scripts.common` defines the shared exit codes
(0 ok, 1 execution failure, 2 usage/configuration, 3 gate, 4 environment gap),
argv parsing, recipe resolution, estimates, and the stable JSON Schema export
for `TrainContext`/`TrainResult` (`train_sft --print-schema`). The complete
contract — argv, environment, output files and adapter semantics — is in
[`docs/ADAPTERS.md`](../../docs/ADAPTERS.md).

## Judges

`stages[id=eval].judge` (or `models.judge.kind`) selects how predictions are
scored; an explicit stage selector wins:

- `rule` — deterministic YAML rules under the configured judges directory (the
  toy pack ships `judges/toy_nlu.yaml`). Rules extract the first JSON object
  from the prediction and compare named fields with a per-field kind (`exact`,
  `set`, `slot_map`, `regex`, `contains`); `pass_when` is `all_fields_match`.
- `llm` — the configured provider judge. It renders
  `models.judge.prompt_template` with `{query}`, `{prediction}` and
  `{reference}`, requires `{passed, score, reason}`, retries one parse failure,
  then records `parse_error`, and caches verdicts under `cache/judge/`.
  `models.judge.provider: mock` keeps this path offline and deterministic.
- a judge name — `judges/<name>.yaml`, a `judges/<name>.py` plugin exposing
  `score(sample, prediction)`, or an installed plugin registered under the
  `distill_studio.judge` entry-point group.
- an explicit `.py` file path — the same plugin contract.

`report.json` repeats the judge counters (`judge_calls`, `judge_tokens`,
`judge_cost_estimate`, `judge_parse_errors`) and adds a `judge_tokens` card to
`numbers[]`. See `docs/CLOUD.md` for templates, caching and selector priority.

## Domain packs

`paths.domain_pack` points at a directory with `domain.yaml` (id, name,
description, intents and slots), optional `templates.yaml`, `seeds/*.jsonl`,
`gold/heldout.jsonl` and `judges/*.yaml`. The validator checks the referenced
files exist, that seeds and gold rows use known intents and slots, that judge
references resolve, and that the pack carries no secret-shaped literals.
`examples/toy-nlu` is a complete neutral pack used by the tests and demos.

## Lineage database

`<work_root>/state.sqlite` is written only by this package; the Studio server
opens it read-only. Tables: `projects`, `data_versions`, `runs`, `stages`,
`artifacts`, `seals`, `evals`, `reports`, with a unique index on
`seals(artifact_path, sha256)`. Every stage completion — its row, its artifacts
and its seals — is committed in one transaction. Seals are append-only and
idempotent: sealing the same path and digest twice records it once. Without
`--run-id` a run is named `run-<YYYYMMDD>-<HHMMSS>` from the UTC clock, with a
`-2`, `-3`, … suffix when that id is already taken. A new run row is written as
`queued` before it flips to `running`. An explicit id is unique unless both
`--from` and `--to` are given: that pair resumes the existing run, replays only
the named stage range, keeps the other stage rows and artifacts, and updates the
run row status, verdict and duration before exiting with the usual gate or
execution code (0 success, 3 gate not passed, 1 execution failure). Without both
bounds an existing id fails with `file_exists` and leaves the first run
untouched. `runs.status` is `queued`, `running`, `succeeded` or `failed`;
`stages.status` adds `skipped` for stages a build does not implement.

## Configuration contract (`distill_studio_pipeline.config`)

```python
from distill_studio_pipeline.config import validate_path, export_json_schema_text

result = validate_path("distill.yaml")   # file or project directory
if not result.ok:
    print(result.error)                  # {code, message, hint, field_path, did_you_mean}

print(export_json_schema_text())         # deterministic JSON Schema 2020-12
```

- `models.Config` — pydantic v2 models for every `distill.yaml` v1 key; all
  models reject unknown keys, and strict validation refuses lax scalar coercion.
- `loader.load_yaml_text` / `load_yaml_file` — strict YAML: duplicate keys,
  anchors, aliases, merge keys, multi-document input and non-mapping roots are
  rejected. `${ENV}` stays a literal string; no environment variable is read.
- `validate.validate_path` — semantic checks returning every error plus
  warnings such as `domain_pack_missing`.
- `schema.export_json_schema` / `export_json_schema_text` — deterministic JSON
  Schema export; `presets/distill.schema.json` is generated from it and a test
  asserts there is no drift.
- `presets.load_presets` — the bundled model preset catalogue.
