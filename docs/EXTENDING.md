# Extending Distill Studio

Every place where your code or configuration can plug into Distill Studio, with
the smallest working example and the command that proves it. Each section says
when to use the extension point, where it lives, what to write, and how to
verify it. The reference contract for each adapter lives in
[`ADAPTERS.md`](ADAPTERS.md); this page is the task-oriented walkthrough.

## Extension points at a glance

| Extension point   | Selected by                                                                                 | Pack file               | Entry-point group                  | Built-ins                                        |
| ----------------- | ------------------------------------------------------------------------------------------- | ----------------------- | ---------------------------------- | ------------------------------------------------ |
| Training adapter  | `--adapter`; `training.adapter` and `stages[train].adapter` accept the three built-ins only | —                       | `distill_studio.train_adapter`     | `mock`, `sft`, `command`                         |
| Inference adapter | `inference.lines[].mode`, a closed set in v0.1 (`mock`, `vllm`, `openai_proxy`)             | —                       | `distill_studio.inference_adapter` | `mock`, `openai_proxy`, `vllm`                   |
| Judge             | `stages[eval].judge`, `models.judge.kind`, pack `judge:`                                    | `judges/<name>.py`      | `distill_studio.judge`             | `rule`, `llm`                                    |
| Validator         | `synthesize.validators`                                                                     | `validators/<name>.py`  | `distill_studio.validator`         | `schema`, `dedupe`, `leak_check`, `no_new_facts` |
| Stage runner      | canonical stage id                                                                          | `runners/<stage_id>.py` | `distill_studio.stage_runner`      | eight modules under `stages/`                    |

Outside the pipeline there are five integration surfaces, each with its own
section below: [providers](#providers), [domain packs](#domain-packs),
[the embed library](#embedding-the-studio-ui), [the Studio REST
API](#studio-rest-api) and [the MCP server](#mcp-server). The
[CLI JSON envelope](#cli-json-envelope-and-exit-codes) ties them together.

Two rules hold for the code plugins:

- **The four built-in validators cannot be replaced.** They run in the
  configured order and a domain pack or entry point with the same name is
  ignored.
- **A stage runner replaces one of the eight canonical stage ids** (`ingest`,
  `synthesize`, `render`, `mix`, `train`, `eval`, `gate`, `report`). It cannot
  add a stage id, change the order, or own `--from`/`--to`, skipping, lineage or
  seals — the runner keeps doing that work around every stage.

Discovery order is deterministic:

1. validators: built-in, then `<domain_pack>/validators/<name>.py`, then the
   entry point;
2. judges: `<domain_pack>/judges/<name>.py`, then the entry point, then
   `judges/<name>.yaml`;
3. stage runners: `<domain_pack>/runners/<stage_id>.py`, then the entry point,
   then the built-in module.

A plugin loaded from a domain pack wins over an installed entry point. Plugin
code runs in-process; there is no sandbox, so only install or drop in code you
trust.

### Conventions used below

`distill-studio` means the CLI. From a checkout, run
`node packages/cli/bin/distill-studio.js` and point `DISTILL_STUDIO_PYTHON` at a
Python that has `distill-studio-pipeline` installed. Commands run inside a
project directory; create one with:

```sh
distill-studio init . --template toy-nlu
distill-studio config check
```

`<domain_pack>` is the directory named by `paths.domain_pack` (default
`./domain`).

## Training adapters

**When to use it.** Your training stack is not `mock`, `sft` or the `command`
form — for example a custom trainer, a remote job launcher, or a wrapper that
needs Python objects rather than an argv list.

**Where it goes.** Three forms, in increasing order of integration:

1. `training.adapter: command` — configuration only, no Python.
2. `register(name, fn)` — Python in the same process that runs the stage.
3. the `distill_studio.train_adapter` entry point — an installed distribution,
   selected with `--adapter <name>`.

### `command` adapter, zero code

The adapter runs an argv list (never a shell) with the working directory set to
the run directory (`work/runs/<run-id>`), after appending `--dataset --manifest
--base-model --out --params`. A relative script path does not resolve from
there, so point at an absolute path or install the trainer as a console script.
The script must exit 0, leave `<out>` non-empty, and write `metrics.json` with at
least `status`.

`distill.yaml`:

```yaml
training:
  adapter: command
  command: [python3, /absolute/path/to/train_stub.py, --out, '{out}']
```

`train_stub.py` in the project root:

```python
import json
import sys
from pathlib import Path

args = dict(zip(sys.argv[1::2], sys.argv[2::2], strict=False))
out = Path(args["--out"])
out.mkdir(parents=True, exist_ok=True)
metrics = {"status": "ok", "adapter": "command"}
(out / "metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
# The stage also reads metrics.json from the run directory, which is the cwd.
Path("metrics.json").write_text(json.dumps(metrics), encoding="utf-8")
```

### Python `register`

Use this when you embed the pipeline in your own Python process:

```python
import json
from pathlib import Path

from distill_studio_pipeline.adapters.train import (
    TrainContext,
    TrainResult,
    register,
)


def run(context: TrainContext) -> TrainResult:
    metrics = {"status": "ok"}  # the keys the report and gates read
    Path(context.metrics_path).write_text(json.dumps(metrics), encoding="utf-8")
    return TrainResult(
        status="ok",
        metrics=metrics,
        ckpt_dir=context.out_dir,
        log_path=context.log_path,
    )


register("acme-trainer", run)
```

The stage reads `context.metrics_path`, not `TrainResult.metrics`, so the
adapter has to write the file itself. The CLI runs stages in a separate Python
process, so `register` does not reach it; use an entry point for CLI-driven
runs.

### Entry-point package

```toml
[project.entry-points."distill_studio.train_adapter"]
acme-demo = "acme_train_plugin.adapter:run"
```

The entry-point name is the adapter name and the target is a
`callable[TrainContext, TrainResult]`. `training.adapter` and
`stages[].adapter` only accept `mock`, `sft` and `command`, so an installed
plugin is selected with the flag:

```sh
distill-studio train --adapter acme-demo --json
distill-studio run --adapter acme-demo --run-id demo --json
```

### Verify

```sh
pip install -e ./acme-train-plugin
distill-studio train --adapter acme-demo --json
python3 -m json.tool work/runs/<run-id>/metrics.json   # adapter: acme-demo
```

`TrainContext` and `TrainResult` forbid unknown fields; the complete field
tables and the metrics keys the product reads are in
[`ADAPTERS.md` §1](ADAPTERS.md#1-training-adapters).

## Inference adapters

**When to use it.** You serve a model through a protocol the gateway does not
ship, or you want to replace a built-in line's wire behaviour when embedding the
gateway in your own Python service.

**Where it goes.** A factory registered with
`register_inference_adapter(name, factory)` or listed under the
`distill_studio.inference_adapter` entry-point group. `create_adapter(line)`
looks the factory up by `line.mode`.

### Factory signature

```python
from distill_studio_server.inference.adapters import (
    Completion,
    StreamEvent,
    register_inference_adapter,
)
from distill_studio_server.inference.config import LineConfig


class AcmeAdapter:
    def __init__(self, line: LineConfig) -> None:
        self.line = line

    def health(self) -> dict:
        return {
            "name": self.line.name,
            "mode": self.line.mode,
            "status": "ok",
            "model_name": self.line.model_name,
        }

    def list_models(self) -> list[dict]:
        return [{"id": self.line.model_name}]

    def chat(self, payload: dict) -> dict:
        return {"content": "...", "finish_reason": "stop"}

    def switch(self, path: str | None) -> dict:
        raise NotImplementedError("this line has no checkpoint switching")

    def complete(self, messages, sampling) -> Completion:
        return Completion(content="...", prompt_tokens=1, completion_tokens=1)

    def stream(self, messages, sampling):
        yield StreamEvent(
            content="...", finish_reason="stop", prompt_tokens=1, completion_tokens=1
        )


register_inference_adapter("mock", AcmeAdapter)  # replaces the mode in-process
```

Packaging form:

```toml
[project.entry-points."distill_studio.inference_adapter"]
acme-mode = "acme_inf_plugin.adapter:AcmeAdapter"
```

The entry-point name is the mode and the target is the factory
(`LineConfig -> adapter`). Entry points are discovered lazily, on the first
`create_adapter` call, and the built-in factories win when a name collides.

**Current limit.** The registry accepts any name, but `inference.lines[].mode`
is a closed set (`mock`, `vllm`, `openai_proxy`) in both the pipeline config
and the gateway's own config parser. A plugin entry point therefore registers a
mode that `distill.yaml` cannot select in v0.1, and because built-ins are
registered first it cannot shadow one of them either. `register_inference_adapter`
called in-process before the gateway app is built does replace a built-in mode
and works today; a new mode becomes selectable once the mode field accepts
arbitrary names. Until then, configure lines as `mock` or `openai_proxy`.

### Verify

```sh
distill-studio config check
python3 - <<'PY'
from distill_studio_server.inference import adapters
from distill_studio_server.inference.config import LineConfig

adapters.discover_entry_point_adapters()
line = LineConfig(name="demo", mode="mock", model_name="demo")
print(type(adapters.create_adapter(line)).__name__)
PY
```

The interface table (all six methods, plus `switch` semantics) is in
[`ADAPTERS.md` §2](ADAPTERS.md#2-inference-adapters).

## Judges

**When to use it.** The rule judge (`judges/<name>.yaml`) cannot express your
metric, or you want an LLM rubric instead of field comparison.

**Where it goes.** A domain-pack `judges/<name>.py`, an installed entry point in
`distill_studio.judge`, or `models.judge.kind: llm` with a prompt template. The
judge is selected in this order: `stages[eval].judge` (a name, `rule` or `llm`),
then `models.judge.kind`, then the domain pack's default (`judge:` in
`domain.yaml`).

### Domain-pack Python judge

`<domain_pack>/judges/strict.py`:

```python
import json


def score(sample, prediction):
    try:
        payload = json.loads(prediction)
    except ValueError:
        return {"passed": False, "score": 0.0, "reason": "not JSON"}
    ok = payload.get("intent") == sample.get("intent")
    return {"passed": ok, "score": 1.0 if ok else 0.0, "reason": "intent match"}
```

Select it for the eval stage:

```yaml
stages:
  - { id: eval, kind: builtin, judge: strict }
```

For the pack default, set `judge: strict` in `domain.yaml`. Keep
`judges/strict.yaml` as well: the pack loader validates that the default judge
has a YAML file even when a `.py` of the same name overrides it at run time.

### Entry-point judge

```toml
[project.entry-points."distill_studio.judge"]
acme_judge = "acme_judge_plugin.judge:score"
```

The entry-point name is the judge name; the target is `score(sample,
prediction)` or a module exposing it. A plugin that returns a mapping without
`passed` is `judge_invalid` (exit 2), and so is a `judges/<name>.py` that fails
to import. An entry point whose own import raises is not wrapped: the eval stage
reports `internal_error` with the import message and exit 1, so test the
installed package before wiring it into a run.

### LLM judge

```yaml
models:
  providers:
    - name: cloud_teacher
      base_url: ${TEACHER_BASE_URL}
      api_key_env: TEACHER_API_KEY
      model: ${TEACHER_MODEL}
      roles: [teacher, judge]
  judge:
    kind: llm
    provider: cloud_teacher
    prompt_template: ./domain/judges/llm_default.md
```

Set `stages[eval].judge: llm` to choose it for one stage, or leave
`models.judge.kind: llm` as the project default. `prompt_template` is required
for `kind: llm`; `provider` names a provider with the `judge` role (or `mock`).
See [`CLOUD.md`](CLOUD.md) for the rubric prompt and caching.

### Verify

```sh
distill-studio eval --run <run-id> --target mock --json
python3 -m json.tool work/eval/<run-id>/summary.json   # pass_rate, failure_count
```

A Python judge that always passes should move `pass_rate` to `1.0`; remove it
and the rule judge's original rate returns.

## Validators

**When to use it.** A candidate must satisfy a project rule the built-ins do not
cover — length, vocabulary, a required slot combination.

**Where it goes.** `<domain_pack>/validators/<name>.py`, or the
`distill_studio.validator` entry-point group. Select it by adding the name to
`synthesize.validators`.

A validator receives one candidate after the teacher JSON is parsed and decides
whether it may enter the accepted set. It runs once per candidate, so keep it
cheap, deterministic and offline.

### Contract

```python
def validate(candidate: dict) -> tuple[bool, str]:
    """Return (True, "") to accept, or (False, "<reason>") to reject."""
```

The reason is written verbatim to `rejected.jsonl#reason` and aggregated in the
synthesis report's `rejected_by_reason` map, so make it short and stable.
Returning anything other than a `(bool, str)` pair, raising, or failing to
import is a structured `validator_invalid` error (exit 2) with field path
`synthesize.validators`; the synthesis run fails before the first teacher call.

The candidate mapping is read-only:

| Key      | Type   | Meaning                                                       |
| -------- | ------ | ------------------------------------------------------------- |
| `task`   | dict   | Task table entry (`id`, `intent`, `description`, `slots`, …). |
| `seed`   | dict   | Seed example used for the call, if any.                       |
| `mode`   | str    | `variant`, `generate` or `label`.                             |
| `round`  | int    | Synthesis round, starting at 1.                               |
| `index`  | int    | Candidate index within the task call.                         |
| `key`    | str    | Stable candidate key.                                         |
| `parsed` | dict   | Parsed teacher JSON, or `None` when parsing failed.           |
| `text`   | str    | The asserted question/utterance text.                         |
| `intent` | str    | Parsed intent.                                                |
| `slots`  | dict   | Parsed slot map.                                              |
| `pack`   | object | Loaded domain pack (intents, schema, templates).              |

### Domain-pack example

`<domain_pack>/validators/min_words.py`:

```python
MIN_WORDS = 5


def validate(candidate):
    words = str(candidate.get("text") or "").split()
    if len(words) >= MIN_WORDS:
        return True, ""
    return False, f"text has {len(words)} word(s); at least {MIN_WORDS} are required."
```

```yaml
synthesize:
  enabled: true
  teacher: mock
  validators: [schema, dedupe, leak_check, no_new_facts, min_words]
```

### Entry-point example

```toml
[project.entry-points."distill_studio.validator"]
min_words = "acme_distill_plugins.validators:validate"
```

The entry point name is the validator name. The target may be the callable
itself or a module exposing `validate`.

### Verify

```sh
distill-studio config check
distill-studio synthesize --yes --json              # needs synthesize.enabled: true
python3 -m json.tool work/data/synth/<run-id>/report.json   # rejected_by_reason
```

`config check` resolves names without importing plugin code, so a syntax error
or missing dependency surfaces when `synthesize` runs, not while you edit the
config. An unknown name fails `config check` with `validator_invalid`, lists the
available names in `hint`, and adds a `did_you_mean` when the typo is close
(`shema` suggests `schema`).

## Stage runners

**When to use it.** One canonical stage must do something the built-in does not
— call an external service, use a different checkpoint layout, or add a report
artifact — without forking the pipeline.

**Where it goes.** `<domain_pack>/runners/<stage_id>.py`, the
`distill_studio.stage_runner` entry-point group, or (for the fallback) the
built-in module. A stage runner implements one of the eight canonical ids.

### Contract

```python
from distill_studio_pipeline.stages.base import StageContext, StageResult


def run(context: StageContext) -> StageResult:
    ...
```

Returning a non-`StageResult` value is `stage_runner_invalid` (exit 2, field
path `stages`). So is an import failure or a missing `run`. The stage row is
marked `failed`, earlier stages keep their status, and the JSON envelope
carries the error — no traceback.

`StageContext` exposes the run inputs: `run_id`, `config`, `work_root`,
`config_dir`, `state` (results of earlier stages), `preset`, `adapter`,
`data_version`, `pack()`, `log()` and the resolved paths. Treat
`context.state` as read-only unless the stage is documented to write it.

### What the runner owns

Replacing a stage does **not** change orchestration:

- `--from` / `--to` still select the same stage range;
- skipped stages and their reasons are still computed by the runner;
- stage rows, durations, logs, artifact hashes and append-only seals are still
  written to `state.sqlite`;
- a failing plugin fails the run with exit code 2 and a structured error.

A stage runner cannot introduce a stage id: `runners/explode.py` is inert, and
resolving `explode` raises `KeyError`.

### Domain-pack example

`<domain_pack>/runners/report.py` calls the built-in report and adds one file:

```python
from distill_studio_pipeline.stages import report as builtin_report
from distill_studio_pipeline.stages.base import StageResult
from distill_studio_pipeline.util import file_artifacts, write_text_atomic


def run(context):
    result = builtin_report.run(context)
    path = context.work_root / "reports" / context.run_id / "plugin-summary.txt"
    write_text_atomic(path, "rendered by a domain-pack runner\n")
    return StageResult(
        data=dict(result.data),
        artifacts=[
            *result.artifacts,
            *file_artifacts([path], base=context.work_root, kind="report"),
        ],
    )
```

### Entry-point example

```toml
[project.entry-points."distill_studio.stage_runner"]
report = "acme_distill_plugins.report:run"
```

The entry point name must be a canonical stage id. The target may be a module
exposing `run` or the callable itself.

### Verify

```sh
distill-studio config check          # warns that a stage is plugin-backed
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run --run-id demo --json
distill-studio run --run-id demo --from report --to report --json
ls work/reports/demo/
```

`config check` reports a `stage_runner_plugin` warning at `stages.<index>.id`
that names the source ("domain pack" or "entry point") without importing it.

## Providers

**When to use it.** Teacher synthesis, the LLM judge or cloud evaluation needs
an OpenAI-compatible endpoint. This is configuration, not code.

**Where it goes.** `models.providers` in `distill.yaml`. Every string may use
`${ENV}` placeholders; `api_key_env` is a variable **name**, never the key
itself.

```yaml
models:
  providers:
    - name: cloud_teacher
      base_url: ${TEACHER_BASE_URL} # https://api.example.com/v1
      api_key_env: TEACHER_API_KEY # the variable NAME, never the key
      model: ${TEACHER_MODEL} # e.g. example-chat
      timeout_s: 60
      concurrency: 4
      roles: [teacher, judge] # teacher | judge | eval_target
```

Roles decide which workflow may use the provider:

| Role          | Selected by                                                |
| ------------- | ---------------------------------------------------------- |
| `teacher`     | `synthesize.teacher`, `models.teacher`, `stages[].teacher` |
| `judge`       | `models.judge.provider` when `kind: llm`                   |
| `eval_target` | `eval.target: openai_proxy`                                |

A role argument selects an explicit reference first, then `mock`, then the
first provider in configuration order that lists the role. Omitting
`api_key_env` is correct for a local server that needs no key.

### Verify

```sh
distill-studio config check
distill-studio providers list --json          # names, roles, key_present
distill-studio synthesize --dry-run --json    # estimate spend, no calls
```

`providers check` sends one real request per provider; run it only when the
endpoint is reachable. `synthesize` also needs `synthesize.enabled: true` with a
`teacher`; without it the command exits 2 with `synthesize is disabled in this
project`. Request joining, retry and error kinds are in [`CLOUD.md`](CLOUD.md).

## Domain packs

**When to use it.** Every project has a pack: it defines the intents, the sample
schema, the prompts and the default judge. Extend it to change what the model
learns without touching Python.

**Where it goes.** The directory named by `paths.domain_pack` (default
`./domain`). A pack is data plus optional plugin files:

```text
domain/
├── domain.yaml          # required: identity, schema, prompt, default judge
├── templates.yaml       # required: chat template and prompt templates
├── tasks.yaml           # synthesis task table
├── judges/
│   ├── toy_nlu.yaml     # required for the default judge
│   └── strict.py        # optional plugin override (see Judges)
├── validators/          # optional validator plugins
├── runners/             # optional stage-runner plugins
├── seeds/seed.jsonl     # optional: seeds for synthesis and freezing
├── gold/heldout.jsonl   # optional: heldout suite
└── profiles/*.yaml      # optional: mixing weight profiles
```

Minimal `domain.yaml`:

```yaml
id: notes
name: Notes (notes)
prompt_template: |-
  Classify the note and extract its topic.
  Respond with only a JSON object {"intent": "...", "slots": {...}}.
  Request: {text}
judge: notes_rule
eval_suite: notes-heldout
intents:
  note:
    description: A short note request.
    slots:
      - name: topic
        description: The subject of the note.
schema:
  required: [text, intent, slots]
  fields:
    text: { type: string, required: true, description: The request. }
    intent: { type: string, required: true, description: The intent. }
    slots: { type: object, required: true, description: Slot values. }
```

Minimal `templates.yaml` (the three prompt templates must match exactly):

```yaml
chat:
  - role: system
    content: Respond with only a JSON object.
  - role: user
    content: '{text}'
  - role: assistant
    content: '{answer}'
prompt_template: 'Classify the note. Request: {text}'
eval:
  prompt_template: 'Classify the note. Request: {text}'
inference:
  prompt_template: 'Classify the note. Request: {text}'
```

Minimal `tasks.yaml` (read by `synthesize`):

```yaml
tasks:
  - id: note-topic
    intent: note
    description: Write a short note request about one topic.
    slots: [topic]
    seed_examples:
      - text: Remind me to water the garden
        slots: { topic: garden }
```

`examples/toy-nlu` is a complete pack with seeds, gold data and three judges.

### Verify

```sh
distill-studio config check
python3 -c "from distill_studio_pipeline.domain_pack import load_domain_pack; p = load_domain_pack('domain'); print(p.pack_id, p.judge_name)"
```

In a full template project such as `distill-studio init . --template toy-nlu`,
`distill-studio data freeze --name toy-v1 --source template:toy-nlu --json`
freezes the bundled seeds and gold data (90 corpus / 60 train / 30 heldout
samples). A pack with seeds but no heldout split fails the `heldout_present`
guard, which is expected.

`config check` loads and validates the pack, so a missing `judges/<name>.yaml`
or a prompt template in `templates.yaml` that does not match `prompt_template`
fails before a run. Task-table problems surface when `synthesize` reads
`tasks.yaml`.

## Embedding the Studio UI

**When to use it.** Your own page should show the Studio without an iframe and
without a separate deployment. The embed is the same React app under a mount
function.

**Where it goes.** Install `@sparklumina/distill-studio` in the host and import
the `/embed` entry; the host supplies the API origin.

```js
import { mount } from '@sparklumina/distill-studio/embed';

const handle = mount(document.getElementById('studio'), {
  baseUrl: 'http://127.0.0.1:8427',
  token: 'optional-bearer-token', // memory only, never persisted
  initialPath: '/eval', // same-document path only
  theme: { accent: '#8a5a3b', radius: '10px' },
});

// later
handle.unmount();
```

- `mount(el, options) -> { unmount }`; mounting twice into one element replaces
  the previous instance.
- React and React DOM are externals; the host page provides them.
- The token is kept in memory for the mount's lifetime. The admin key is never
  sent to the browser.
- Styles are injected once per document and removed with the last unmount.

### Verify

```sh
npm run build:lib
node -e "import('./packages/web/dist-lib/embed.js').then((m) => console.log(Object.keys(m).sort()))"
```

The second command prints `[ 'mount', 'normaliseInitialPath' ]`. The full theme
key list and route table are in `packages/web/README.md`.

## Studio REST API

**When to use it.** A script, a dashboard or a non-JavaScript client needs the
same data the UI shows.

**Where it goes.** `distill-studio serve` (default
<http://127.0.0.1:8427>). FastAPI serves interactive documentation at `/docs`
and the schema at `/openapi.json`.

Key routes:

| Area          | Routes                                                                         |
| ------------- | ------------------------------------------------------------------------------ |
| Health        | `GET /api/health`, `/api/meta`, `/api/overview`                                |
| Data          | `GET /api/data/versions`, `POST /api/data/validate`, `POST /api/data/versions` |
| Runs          | `GET/POST /api/runs`, `GET /api/runs/{run_id}`, `.../artifacts`, `.../logs`    |
| Evaluation    | `GET /api/eval/runs`, `.../failures`                                           |
| Reports       | `GET /api/reports`, `/api/reports/{id}`, `.../export?format=md`                |
| Configuration | `GET /api/config`, `POST /api/config/validate`, `POST /api/config/raw`         |
| Lines         | `GET /api/inference/lines`, `POST /api/inference/lines/{name}/switch`          |

Errors use one envelope: `{"error": {"code", "message"}}`, with `hint`,
`field_path` and `did_you_mean` added when they apply. Setting
`DISTILL_API_TOKEN` in the server environment
requires `Authorization: Bearer $DISTILL_API_TOKEN` on every `/api/*` route
except `/api/health`.

### Verify

```sh
distill-studio serve --port 8427 &
curl -s http://127.0.0.1:8427/api/health
curl -s http://127.0.0.1:8427/api/runs
open http://127.0.0.1:8427/docs          # interactive OpenAPI console
curl -s http://127.0.0.1:8427/openapi.json | python3 -m json.tool | head
```

`/docs` returns HTML and `/openapi.json` the schema; both are served before the
static app fallback. The complete route table, status codes and proxy behaviour
are in [`API.md`](API.md).

## MCP server

**When to use it.** An agent harness should call the pipeline as tools instead
of shell commands.

**Where it goes.** `distill-studio mcp` speaks JSON-RPC 2.0 over stdio and
prints only protocol frames on stdout. Register it in the harness:

```json
{
  "mcpServers": {
    "distill-studio": {
      "command": "distill-studio",
      "args": ["mcp"],
      "env": { "DISTILL_STUDIO_PYTHON": "/path/to/python" }
    }
  }
}
```

The 16 tools: `ds_project_init`, `ds_config_validate`, `ds_doctor`,
`ds_models_list`, `ds_providers_check`, `ds_synthesize`, `ds_data_validate`,
`ds_data_freeze`, `ds_train`, `ds_eval`, `ds_gate`, `ds_report`, `ds_run`,
`ds_status`, `ds_serve_info`, `ds_gateway_action`. Every tool returns the CLI
result in `structuredContent` (see below); each accepts `cwd`, and all but
`ds_project_init` and `ds_models_list` also accept `config`.

### Verify

```sh
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' \
  | distill-studio mcp \
  | python3 -c "import json, sys; print(len(json.load(sys.stdin)['result']['tools']))"
```

That prints `16`. A tool call from the same project directory:

```sh
printf '%s\n' '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"ds_status","arguments":{}}}' \
  | distill-studio mcp \
  | python3 -c "import json, sys; d = json.load(sys.stdin); print(d['result']['structuredContent']['ok'])"
```

Transport details, `ds_serve_info` and `ds_gateway_action` are in
[`MCP.md`](MCP.md); the canonical schema is `mcp/tools.json`.

## CLI JSON envelope and exit codes

**When to use it.** Any automation on top of the CLI should parse `--json`
instead of scraping human output.

**Where it goes.** Every command accepts `--json` and prints exactly one object
on stdout:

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

| Field       | Meaning                                                           |
| ----------- | ----------------------------------------------------------------- |
| `ok`        | True only when `exit_code` is 0.                                  |
| `exit_code` | Process exit code, repeated inside the envelope.                  |
| `command`   | The command that ran, e.g. `config check`, `data freeze`, `run`.  |
| `stage`     | Current or failing stage for pipeline commands, else `null`.      |
| `error`     | `null`, or `{code, message, hint, field_path, did_you_mean}`.     |
| `artifacts` | Paths written by this command, relative to the work root.         |
| `next`      | Suggested next commands; empty when there are none.               |
| `data`      | Command-specific payload; on failure usually `{errors: [error]}`. |

Exit codes:

| Code | Meaning                | Example                                              |
| ---- | ---------------------- | ---------------------------------------------------- |
| 0    | ok                     | `config check` on a valid project                    |
| 1    | execution failure      | A training command exits non-zero (`adapter_failed`) |
| 2    | configuration or usage | Unknown validator (`validator_invalid`)              |
| 3    | gate not passed        | `gate --run <id>` below a threshold                  |
| 4    | environment gap        | No Python with the pipeline installed                |

### Verify

```sh
distill-studio config check --json | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['ok'], d['exit_code'], d['command'])"
distill-studio gate --run <run-id> --json; echo "exit=$?"      # 3 when a gate fails
DISTILL_STUDIO_PYTHON=/nonexistent distill-studio config check --json   # exit 4
```

The MCP tools return the same object with `message` and `artifact_paths` in
place of `stage` and `artifacts`; see [`MCP.md`](MCP.md).

## Packaging a plugin

The complete, installable example is
[`examples/plugins`](../examples/plugins/README.md): one validator and one stage
runner in a single distribution.

```toml
[project]
name = "acme-distill-plugins"
dependencies = ["distill-studio-pipeline"]

[project.entry-points."distill_studio.validator"]
min_words = "acme_distill_plugins.validators:validate"

[project.entry-points."distill_studio.stage_runner"]
report = "acme_distill_plugins.report:run"
```

```sh
pip install -e ./examples/plugins
distill-studio config check
```

Rules of thumb:

- No network calls or configuration reads at import time; discovery imports
  only the module that a name resolves to.
- Never read, log or persist credentials. A plugin that needs a teacher or
  judge endpoint receives it through the context or the provider layer.
- Keep validators deterministic: a rejection reason is user-visible and part of
  the run report.
- Write files through `write_json_atomic` / `write_text_atomic` and return them
  in `StageResult.artifacts` so they are hashed and sealed.
- Test with `pytest packages/pipeline` after changing a plugin contract; the
  plugin suite covers discovery, error codes and both entry points.

## Other extension points

The adapter contracts for the remaining surfaces are documented in
[`ADAPTERS.md`](ADAPTERS.md):

| Topic                       | Start here                                           |
| --------------------------- | ---------------------------------------------------- |
| Training adapter internals  | [`ADAPTERS.md` §1](ADAPTERS.md#1-training-adapters)  |
| Inference adapter internals | [`ADAPTERS.md` §2](ADAPTERS.md#2-inference-adapters) |
| Judge rule YAML kinds       | [`ADAPTERS.md` §3](ADAPTERS.md#3-judges)             |
| Default scripts             | [`ADAPTERS.md` §5](ADAPTERS.md#5-default-scripts)    |

Neither adapter kind has a domain-pack file form: both are registered through
their entry-point group. A training adapter is selected with `--adapter`
(`training.adapter` in YAML only accepts `mock`, `sft`, `command`), and an
inference adapter's selection is limited as described under [Current
limit](#inference-adapters). Judges support both a domain-pack
`judges/<name>.py` file and the `distill_studio.judge` entry point, with the
pack file winning.
