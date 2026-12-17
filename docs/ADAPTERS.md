# Adapter and script contracts

This document is the contract for everything that plugs into Distill Studio and
for the default scripts in `presets/scripts/`. It describes the code in this
repository as it is today; every extension point documented here has a loader —
training and inference adapters, judges, validators and stage runners, each
through a domain-pack file or an entry point. Prefer the code when the two
disagree, and update this file with any contract change. For a task-oriented
walkthrough with runnable examples, see [`EXTENDING.md`](EXTENDING.md).

Contents:

1. [Training adapters](#1-training-adapters)
2. [Inference adapters](#2-inference-adapters)
3. [Judges](#3-judges)
4. [Validators and stage runners](#4-validators-and-stage-runners)
5. [Default scripts](#5-default-scripts)
6. [Worked examples](#6-worked-examples)

Versions: the configuration contract is `distill.yaml` version 1; the training
adapter input/output models are exported as JSON Schema (see below). Both are
additive-only within a minor release.

## 1. Training adapters

A training adapter turns a prepared dataset into a checkpoint and a metrics
file. The train stage copies the dataset, writes `manifest.json` and
`params.json`, builds a `TrainContext`, and calls the adapter selected by
`training.adapter` (or `--adapter`).

### Discovery

```python
from distill_studio_pipeline.adapters.train import register, available, get

register("my-trainer", my_function)   # name -> callable[TrainContext, TrainResult]
```

Third-party distributions can register through the entry-point group
`distill_studio.train_adapter`; the entry point name is the adapter name and the
loaded object must be callable with a `TrainContext`. Built-ins are `mock`,
`command` and `sft`; `get(name)` loads the built-ins and entry points on demand
and raises `unknown_adapter` (exit 2) with the available names when the name is
not registered. `available()` lists the names registered at that moment.
`EXTENDING.md` shows the packaging side of the same entry-point mechanism.

### `TrainContext`

| Field           | Type             | Meaning                                                                      |
| --------------- | ---------------- | ---------------------------------------------------------------------------- |
| `run_id`        | `str`            | Lineage run id.                                                              |
| `dataset_path`  | `str`            | Absolute path to the rendered training dataset (JSONL).                      |
| `manifest_path` | `str`            | Absolute path to the dataset manifest.                                       |
| `base_model`    | `str`            | Base model path or preset id.                                                |
| `out_dir`       | `str`            | Directory the adapter writes checkpoints into.                               |
| `metrics_path`  | `str`            | Where the adapter **must** write `metrics.json` (inside the run directory).  |
| `log_path`      | `str`            | Log file for the adapter's output.                                           |
| `params_path`   | `str`            | JSON file holding the resolved training recipe.                              |
| `params`        | `dict`           | The resolved recipe (preset `default_recipe` merged with `training.params`). |
| `sample_count`  | `int`            | Number of training samples.                                                  |
| `env`           | `dict[str, str]` | Extra environment variables for child processes.                             |

`TrainContext` forbids unknown keys.

### `TrainResult`

| Field        | Type    | Meaning                                |
| ------------ | ------- | -------------------------------------- |
| `status`     | `str`   | `"ok"` on success.                     |
| `metrics`    | `dict`  | The metrics written to `metrics.json`. |
| `ckpt_dir`   | `str`   | Directory holding the checkpoint.      |
| `log_path`   | `str`   | Log file the adapter wrote.            |
| `duration_s` | `float` | Wall-clock duration.                   |

### JSON Schema export

The schemas live next to the models in
`packages/pipeline/src/distill_studio_pipeline/adapters/train/__init__.py`.
Export them without importing heavy dependencies:

```sh
python -m distill_studio_pipeline.scripts.train_sft --print-schema
```

The output is one JSON object with `TrainContext` and `TrainResult` schemas,
sorted keys and a stable shape; tests assert two calls are byte-identical.
`train_mock.sh --print-schema` emits the same document.

### Built-in `command` adapter

`training.command` is an argv list (or one string split with `shlex`, never
executed through a shell). Placeholders `{dataset}`, `{manifest}`,
`{base_model}`, `{out}` and `{params}` are replaced literally in every token.
After expansion the adapter **also appends**:

```text
--dataset <dataset> --manifest <manifest> --base-model <base_model> --out <out> --params <params>
```

so a script must accept either form (repeated flags are normal; last value
wins) and the five-flag suffix. The process runs with:

- working directory = the parent of `out` (the run directory);
- environment = the current environment, then `training.env`, then
  `DISTILL_RUN_ID=<run_id>` if unset.

Contract after exit:

- exit code 0;
- `<out>` exists and is not empty;
- `<run_dir>/metrics.json` (the path in `TrainContext.metrics_path`) is valid
  JSON and contains at least `status`. The adapter adds defaults for `adapter`,
  `duration_s` and `created_at`.

A non-zero exit is `adapter_failed` (engine exit 1, with the last 4 KiB of the
log in `data.stderr_tail`). Exit 0 with missing metrics or an empty output
directory is `adapter_contract` (engine exit 1).

### Dataset and manifest inputs

The rendered dataset is JSONL, one object per line:

```json
{
  "messages": [
    { "role": "system", "content": "..." },
    { "role": "user", "content": "..." },
    { "role": "assistant", "content": "..." }
  ],
  "meta": { "task_id": "toy-1", "intent": "greet" }
}
```

The train stage always writes a manifest of this shape next to the dataset:

```json
{
  "run_id": "...",
  "data_version": "v-...",
  "adapter": "mock",
  "preset": "qwen3.5-0.8b",
  "base_model": "...",
  "dataset_sha256": "...",
  "samples": 60,
  "mix_spec": "...",
  "created_at": "..."
}
```

Treat both as read-only.

### Output checkpoint and metrics

Checkpoint files are adapter-defined. The reference scripts write
`config.json`, the weights (`model.safetensors`, `pytorch_model.bin`, a LoRA
adapter, or the mock `mock_weights.json`) and `metrics.json`. The metrics keys
the rest of the product reads are:

| Key                                                                              | Type          | Meaning                                                          |
| -------------------------------------------------------------------------------- | ------------- | ---------------------------------------------------------------- |
| `status`                                                                         | `str`         | Required; `"ok"` on success.                                     |
| `steps`                                                                          | `int`         | Optimizer steps.                                                 |
| `epochs`                                                                         | `int`         | Epochs requested.                                                |
| `loss`                                                                           | `list[float]` | Logged loss values.                                              |
| `train_tokens`                                                                   | `int`         | Tokens seen in one pass.                                         |
| `duration_s`                                                                     | `float`       | Wall-clock seconds.                                              |
| `peak_mem_gb`                                                                    | `float`       | Peak device memory.                                              |
| `device`                                                                         | `str`         | `mock`, `cpu`, `mps` (Apple GPU) or `cuda`.                      |
| `step`, `total_steps`, `eta_s`, `lr`, `tokens_per_s`, `loss_curve`, `final_loss` | —             | UI-facing detail; optional but written by the reference scripts. |

### Built-in `mock` and `sft` adapters

`mock` is deterministic, needs no GPU or weights, and writes
`config.json`, `mock_weights.json` and metrics with `device: "mock"`.
`train_mock.sh` calls this same function, then adds `train_result.json`; the
script and the adapter cannot drift.

`sft` is a real full-parameter reference built on `transformers.Trainer`. It
requires `torch`, `transformers` and `accelerate` (the `Trainer` imports it);
`peft` is needed only for LoRA (`--lora` or `params.lora`) and `trl` is
optional. When a required package is missing it raises `adapter_unavailable`
(engine exit 1) with the install hint
`pip install 'distill-studio-pipeline[train]'`. Training runs on CUDA, on
Apple MPS (slower) or on CPU; `metrics.device` reports which. The adapter and
`train_sft.sh` share one implementation
(`scripts.train_sft.run_from_context`).

## 2. Inference adapters

The gateway serves one or more lines. A line's `mode` selects an adapter, and
the adapter owns the wire behaviour. State (status, pointer, model name) is
owned by the gateway app.

### Discovery

```python
from distill_studio_server.inference.adapters import register_inference_adapter

register_inference_adapter("my-mode", factory)   # factory(line: LineConfig) -> adapter
```

Third-party distributions can use the entry-point group
`distill_studio.inference_adapter`. Built-in modes are `mock`, `openai_proxy`
and `vllm`. The entry point target is a factory with the same signature; see
[`EXTENDING.md`](EXTENDING.md#other-extension-points) for a comparable
packaging example.

### Interface

An adapter is an object with:

| Method                         | Contract                                                                               |
| ------------------------------ | -------------------------------------------------------------------------------------- |
| `health()`                     | Dict with `name`, `mode`, `status`, `model_name` and mode-specific fields.             |
| `list_models()`                | List of `{"id": ...}` objects exposed on `/v1/models`.                                 |
| `chat(payload)`                | Dict with `content` and `finish_reason` for the gateway's `/v1/chat/completions` path. |
| `switch(path)`                 | Dict describing the new model/checkpoint; raise a gateway error for unsupported modes. |
| `complete(messages, sampling)` | `Completion(content, prompt_tokens, completion_tokens, finish_reason, model)`.         |
| `stream(messages, sampling)`   | Iterator of `StreamEvent`; the final event carries usage and the finish reason.        |

A factory receives the validated `LineConfig`. `create_adapter(line)` resolves
the mode (including entry points) and raises `line_unavailable` with the
available modes when it is unknown.

### Modes

- `mock` — deterministic, network-free; returns canned text and token
  estimates. Useful for the UI, demos and tests.
- `openai_proxy` — forwards to `line.base_url` with `line.model`; the key comes
  from the environment variable named by `line.api_key_env`. `switch` is not
  supported.
- `vllm` — forwards to the locally supervised engine at
  `http://127.0.0.1:<line.vllm_port>`; the supervisor starts and switches the
  process.

### vLLM argv source

The supervisor builds the engine command from the line:

```text
<vllm_bin> serve <ckpt_path> --port <vllm_port> --host <host> \
  --served-model-name <model_name> [--<vllm_args key>=<value> ...]
```

`vllm_args` keys are emitted in sorted order with underscores mapped to dashes;
`true` becomes a bare flag, `false` and `None` are skipped, and lists repeat the
flag per item. The reserved keys `port`, `host` and `served_model_name` are not
repeated. `serve_vllm.sh --print-cmd` produces the same convention plus four
template parameters (`gpu-memory-utilization`, `max-model-len`,
`max-num-seqs`, `chat-template`); see [the script table](#5-default-scripts).

### Admin API

All admin endpoints require a key with the `admin` scope and return
`X-Request-Id`:

| Method | Path                    | Body                              | Purpose                                        |
| ------ | ----------------------- | --------------------------------- | ---------------------------------------------- |
| `POST` | `/v1/admin/switch`      | `{"line", "path"?, "candidate"?}` | Point a line at a checkpoint.                  |
| `POST` | `/v1/admin/reload`      | `{"line"}`                        | Re-read the configuration and reload the line. |
| `POST` | `/v1/admin/auto-update` | `{"line", "enabled"}`             | Enable/disable automatic checkpoint updates.   |
| `GET`  | `/v1/admin/status`      | —                                 | Supervisor snapshot.                           |

The key file is `{"version": 1, "keys": [{"name", "key", "scopes"}]}`. The
gateway reads the path from `inference.keys_path`. `switch_ckpt.sh` and
`auto_update.sh` select a key with the `admin` scope and send it **only** in
the `Authorization: Bearer` header; they never print it.

## 3. Judges

The judge is selected in this order: `stages[eval].judge` (a name, `rule` or
`llm`), then `models.judge.kind`, then the domain pack's default judge
(`judge:` in `domain.yaml`).

### Rule judge YAML

`judges/<name>.yaml`:

```yaml
name: toy_nlu
extract: first_json # optional label; the loader parses the first JSON object
fields:
  intent: { kind: exact }
  slots: { kind: slot_map }
  tags: { kind: set, case_insensitive: true }
  note: { kind: regex, pattern: '^[a-z ]+$' }
```

Supported `kind` values: `exact`, `set`, `slot_map`, `regex`, `contains`.
Common options: `case_insensitive` and `normalize` (`whitespace`, `punctuation`,
`lower`). The rule judge extracts the first JSON object from the prediction and
compares each configured field with the sample field of the same name.

### Python judge plugin

`judges/<name>.py` in the domain pack, loaded by the stage:

```python
def score(sample: dict, prediction: str) -> dict:
    return {
        "passed": True,
        "score": 1.0,
        "reason": "why it passed",
        "details": {"any": "json-serialisable detail"},
    }
```

The plugin is loaded first, before the YAML rules. Distributions can instead
register the same callable under the entry-point group `distill_studio.judge`
with the judge name as the entry point name. Judges use the same
pack-file-then-entry-point discovery model as validators and stage runners
(§4).

### LLM judge

`models.judge.kind: llm` builds the rubric-based judge described in
[`docs/CLOUD.md`](CLOUD.md). The prompt template comes from
`models.judge.prompt_template`, the provider from `models.judge.provider`, and
scores are cached per run. The judge still returns the same `Score` shape.

## 4. Validators and stage runners

Both extension points follow the same discovery model as judges: a file in the
domain pack is tried before an installed entry point. Every plugin is imported
in-process, on demand, and every failure is a structured `PipelineError`
(exit 2) rather than a traceback. [`EXTENDING.md`](EXTENDING.md) has minimal
examples and verification commands.

### Validators

`synthesize.validators` is an ordered list of names. The built-in names are
`schema`, `dedupe`, `leak_check` and `no_new_facts`, implemented inside
`distill_studio_pipeline/synth.py`; they always run as built-ins and cannot be
overridden by a plugin with the same name.

Any other name is resolved in this order:

1. `<domain_pack>/validators/<name>.py` — a file defining
   `validate(candidate: dict) -> tuple[bool, str]`;
2. the `distill_studio.validator` entry-point group, whose entry-point name is
   the validator name and whose target is either the callable or a module
   exposing `validate`.

```python
def validate(candidate):
    """Return (True, "") to accept, or (False, "reason") to reject."""
```

The candidate mapping carries `task`, `seed`, `mode`, `round`, `index`, `key`,
`parsed`, `text`, `intent`, `slots` and `pack`; see
[`EXTENDING.md`](EXTENDING.md#validators) for the field meanings. A rejection
reason is stored verbatim in `rejected.jsonl#reason` and counted in
`synthesize`'s `rejected_by_reason`. A plugin that fails to import, does not
define `validate`, raises, or returns anything other than a `(bool, str)` pair
is `validator_invalid` (exit 2, field path `synthesize.validators`). The chain
is resolved before the first teacher call, so a broken plugin costs no budget.

`config check` / `config validate` resolve every configured name without
importing plugin code. An unknown name is `validator_invalid` at
`synthesize.validators.<index>` with the available names and a `did_you_mean`
suggestion; a known file whose import fails is only discovered at run time.

### Stage runners

Stages are modules under `distill_studio_pipeline/stages/`, with the eight
canonical ids `ingest`, `synthesize`, `render`, `mix`, `train`, `eval`, `gate`
and `report`. Each implementation exposes
`run(context: StageContext) -> StageResult`.

A stage id is resolved in this order:

1. `<domain_pack>/runners/<stage_id>.py` — a file defining `run(context)`;
2. the `distill_studio.stage_runner` entry-point group, keyed by the stage id
   (the target is a module exposing `run`, or the callable itself);
3. the built-in module `stages/<stage_id>.py`.

A plugin therefore replaces a built-in implementation; it cannot add a stage
id, reorder stages, or change the meaning of `--from`/`--to`. `stage_runner_source`
returns `domain_pack`, `entry_point` or `builtin` for a canonical id and `None`
for anything else, and resolving a non-canonical id raises `KeyError`. The
runner still owns skipping, stage rows, logs, artifact hashes, seals and run
status. A plugin that fails to import, lacks `run`, or returns a non-`StageResult`
value is `stage_runner_invalid` (exit 2, field path `stages`); the stage row is
`failed`, earlier stages keep their status, and later stages do not run.

`config check` / `config validate` emit a `stage_runner_plugin` warning at
`stages.<index>.id` naming the source, without importing the plugin.

### Limits

- No network calls or configuration reads at import time; discovery imports
  only the module named by the configuration.
- Validators must be deterministic and fast: they run once per candidate
  inside the synthesis loop.
- A runner may call the built-in module of the same id (as the example does)
  and extend its `StageResult`, but anything it writes must be declared in
  `StageResult.artifacts` to be hashed and sealed.
- Plugin code is trusted in-process code. Installing a distribution or adding a
  pack file is an explicit trust decision.

## 5. Default scripts

Seven executable scripts ship in `presets/scripts/`. They are thin wrappers:
each resolves an interpreter ( `DISTILL_STUDIO_PYTHON`, then
`<repo>/.venv/bin/python`, then `python3`, then `python`), verifies that
`distill_studio_pipeline` imports, and runs one module with `python -m`. When no
usable interpreter exists they print an install hint and exit 4. The npm CLI
ships a byte-identical copy at `packages/cli/presets/scripts/`, so a global
install has the scripts too; a drift test keeps the two trees in sync.

| Script             | Module                      | Arguments (short form)                                                                                                                                                                                                                     | Environment                                                                                                                                                                                                           | Exit codes                                                    | Output                                                                                                                             |
| ------------------ | --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `train_sft.sh`     | `scripts.train_sft`         | `DATASET MANIFEST BASE_MODEL OUT PARAMS` or `--dataset --manifest --base-model --out --params --metrics --dry-run --lora --json --print-schema` plus `--epochs/--lr/--min-lr/--warmup-steps/--global-batch/--micro-batch/--max-len/--seed` | `DISTILL_STUDIO_PYTHON`, `DISTILL_RUN_ID`, `DISTILL_METRICS_PATH`                                                                                                                                                     | 0 ok, 1 failure, 2 usage, 4 missing deps                      | `<out>/config.json`, weights, `<out>/metrics.json`; `<run_dir>/metrics.json` under the command adapter; estimates with `--dry-run` |
| `train_mock.sh`    | `scripts.train_mock`        | same as `train_sft.sh` minus `--lora`                                                                                                                                                                                                      | same                                                                                                                                                                                                                  | 0 ok, 1 write failure, 2 usage                                | `<out>/config.json`, `mock_weights.json`, `metrics.json`, `train_result.json`; `<run_dir>/metrics.json` under the command adapter  |
| `serve_vllm.sh`    | `scripts.serve_vllm`        | `--config --line --ckpt/--model --host --port --gpu --vllm-bin --gpu-memory-utilization --max-model-len --max-num-seqs --chat-template --print-cmd --json`                                                                                 | `DISTILL_VLLM_HOST`, `DISTILL_VLLM_PORT`, `DISTILL_VLLM_BIN`, `DISTILL_VLLM_GPU_MEMORY_UTILIZATION`, `DISTILL_VLLM_MAX_MODEL_LEN`, `DISTILL_VLLM_MAX_NUM_SEQS`, `DISTILL_VLLM_CHAT_TEMPLATE`, `DISTILL_STUDIO_PYTHON` | 0 printed/started, 1 engine failure, 2 usage, 4 vllm missing  | prints the shell-quoted argv (`--print-cmd`) or execs vLLM                                                                         |
| `serve_gateway.sh` | `scripts.serve_gateway`     | `--config --port --control-port --host --log-level --no-supervisor --foreground --dry-run --json`                                                                                                                                          | `DISTILL_GATEWAY_HOST`, `DISTILL_STUDIO_PYTHON`                                                                                                                                                                       | 0 started/planned, 1 start failure, 2 usage, 4 server missing | ports, line summary, commands; pid/log when backgrounded                                                                           |
| `switch_ckpt.sh`   | `scripts.admin switch`      | `--line --path/--ckpt --candidate --keys --url --config --timeout --dry-run --json`                                                                                                                                                        | `DISTILL_STUDIO_GATEWAY_BASE`, `DISTILL_KEYS_PATH`, `DISTILL_STUDIO_PYTHON`                                                                                                                                           | 0 ok, 1 failed/unreachable, 2 usage                           | response JSON summary and `X-Request-Id`                                                                                           |
| `auto_update.sh`   | `scripts.admin auto-update` | `--line --enable/--disable/--enabled --keys --url --config --timeout --dry-run --json`                                                                                                                                                     | same as `switch_ckpt.sh`                                                                                                                                                                                              | 0 ok, 1 failed/unreachable, 2 usage                           | response JSON summary and `X-Request-Id`                                                                                           |
| `eval_run.sh`      | `scripts.eval_run`          | `--run-id/--run --data-version --target --judge --eval-target --endpoint --model --api-key-env --ckpt --dry-run --json`                                                                                                                    | `DISTILL_STUDIO_PYTHON`                                                                                                                                                                                               | 0 ran, 1 execution failure, 2 usage/target                    | engine envelope (with `--json`) or a human summary                                                                                 |

Every script supports `--help` with its usage and exit codes.

### Training scripts and the command adapter

`train_sft.sh` and `train_mock.sh` accept both positional and named forms, and
repeated options (last wins) because the command adapter appends its five flags
after the configured template. They always write `metrics.json` into `--out`.
When the command adapter sets `DISTILL_RUN_ID` (and the working directory is
the run directory) they also write `<run_dir>/metrics.json`, which is what the
adapter reads. `DISTILL_METRICS_PATH` / `--metrics` overrides the primary path.

A missing manifest is allowed for a standalone run; when supplied it must be a
JSON object. A missing or empty dataset is a usage error (exit 2). Dry runs read
inputs only and write nothing.

### `eval_run.sh` mapping

The engine CLI's `eval --target` selects the **prediction target** (`mock`,
`local`, `line`, `openai_proxy`) and the judge is configuration-only.
`eval_run.sh` adds the judge axis:

| `--target`              | eval target    | judge       |
| ----------------------- | -------------- | ----------- |
| `rule` (default)        | `mock`         | `rule`      |
| `llm`                   | `mock`         | `llm`       |
| `openai_proxy`          | `openai_proxy` | from config |
| `mock`, `local`, `line` | same name      | from config |

`local` and `line` are implemented: `local` loads this run's checkpoint (or
`training.base_model`) with `transformers` in-process, and `line` calls the
project's inference gateway on `inference.port`, so a vLLM line can be scored
without loading weights in the eval process. Both report `target_kind: local`
and `target_kind: line` in the summary. `local` exits 4 when `transformers` or
`torch` is missing; `line` exits 4 when `inference.keys_path` has no
`infer`-scoped key.

`--judge` and `--eval-target` override either axis. `--endpoint URL --model ID`
adds a temporary `cli_eval_target` provider and selects `openai_proxy`;
`--api-key-env` names its key variable. `--ckpt` is validated and recorded for
provenance; `mock` and `openai_proxy` do not load local weights (use `local`
for an in-process checkpoint or `--endpoint` for a served one). The wrapper
calls `runner.run_single("eval", ...)` with an in-memory config so the override
is exact; the envelope and exit codes match the CLI.

## 6. Worked examples

### 6.1 A command adapter that round-trips

`train_stub.py`:

```python
import json
import sys
from pathlib import Path

args = dict(zip(sys.argv[1::2], sys.argv[2::2], strict=False))
out = Path(args["--out"])
out.mkdir(parents=True, exist_ok=True)
(out / "config.json").write_text(json.dumps({"note": "stub checkpoint"}))
metrics = {
    "status": "ok",
    "steps": 1,
    "epochs": 1,
    "loss": [1.0],
    "train_tokens": 32,
    "duration_s": 0.1,
    "peak_mem_gb": 0.0,
    "device": "cpu",
}
(out / "metrics.json").write_text(json.dumps(metrics))
# The adapter's working directory is the run directory; it reads this copy.
Path("metrics.json").write_text(json.dumps(metrics))
```

`distill.yaml`:

```yaml
training:
  adapter: command
  command:
    - python
    - train_stub.py
    - --dataset
    - '{dataset}'
    - --manifest
    - '{manifest}'
    - --base-model
    - '{base_model}'
    - --out
    - '{out}'
    - --params
    - '{params}'
```

Run and inspect:

```sh
distill-studio data freeze --name toy-v1
distill-studio run --run-id command-round-trip --to train --json
```

The adapter appends the same five flags again; `train_stub.py` tolerates the
repetition. `presets/scripts/train_mock.sh` is a worked implementation of this
contract and is covered by tests that run it through the command adapter.

### 6.2 A custom judge plugin

`judges/keyword_hit.py`:

```python
def score(sample, prediction):
    expected = str(sample.get("text", ""))
    keywords = [word for word in expected.split() if len(word) > 3][:3]
    hit = bool(keywords) and any(word in prediction for word in keywords)
    return {
        "passed": hit,
        "score": 1.0 if hit else 0.0,
        "reason": "matched a keyword" if hit else "none of the keywords appeared",
        "details": {"keywords": keywords},
    }
```

Select it for one stage:

```yaml
stages:
  - { id: eval, kind: builtin, judge: keyword_hit }
```

`distill-studio eval --run <id>` then scores the held-out split with this
function. To reuse the judge from another distribution, expose the same
`score(sample, prediction)` callable under the `distill_studio.judge` entry
point with the name `keyword_hit`.

## 7. Compatibility notes

- Adapters must not make network calls at import time.
- Keys are referenced by environment-variable name in configuration; adapters
  must never persist or log a key. The admin scripts enforce the stricter rule:
  the key appears only in the `Authorization` header.
- Adding a field to `TrainContext`/`TrainResult`, a metrics key, or a new
  adapter name is additive. Removing or renaming them is a breaking change and
  needs a schema version bump.
- `packages/pipeline/tests/test_scripts_*.py` cover the script contracts with
  loopback HTTP servers and temporary projects; run `pytest packages/pipeline`
  after changing any of them.
