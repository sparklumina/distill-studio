# Cloud assistance: providers, teacher synthesis, LLM judge and cloud eval

This page documents the optional cloud-assisted paths. Every path is off by
default, every endpoint is one the user configured, and every key is read from
an environment variable named by the configuration. The workbench never reads a
key at import time, never prints one, and never writes one into an artifact,
report, cache or the lineage database.

## Providers

An endpoint is a `models.providers[]` entry:

```yaml
models:
  providers:
    - name: cloud_teacher
      base_url: ${TEACHER_BASE_URL}   # https://api.example.com/v1
      api_key_env: TEACHER_API_KEY    # the variable NAME, never the key
      model: ${TEACHER_MODEL}         # e.g. example-chat
      timeout_s: 60
      concurrency: 4
      roles: [teacher, judge]         # teacher | judge | eval_target
      pricing:                        # optional; cost_estimate stays null without it
        prompt_per_1k: 0.0
        completion_per_1k: 0.0
```

`base_url`, `model` and (for `synthesize.teacher` or `models.teacher`) any other
string in the provider block may use `${ENV}` placeholders. Each placeholder
must be set when the value is used; the error names the variable and shows a
configuration example. `api_key_env` is a variable name, so it is stored as
plain text; the variable's value is read only inside the HTTP client.

Request URL joining:

| `base_url` | Request URL |
| ---------- | ----------- |
| `https://api.example.com` | `https://api.example.com/v1/chat/completions` |
| `https://api.example.com/v1` | `https://api.example.com/v1/chat/completions` |
| `https://api.example.com/openai/v1` | `https://api.example.com/openai/v1/chat/completions` |
| `https://api.example.com/openai` | `https://api.example.com/openai/chat/completions` |

The client sends one `POST` with `{model, messages, temperature, max_tokens}`.
It retries only network failures, timeouts and HTTP 429, at most twice, with
exponential backoff. A `Retry-After` header is honoured up to 30 seconds. HTTP
401/403, other 4xx responses and malformed bodies are never retried. Every
failure carries one of these kinds:

| Kind | Meaning |
| ---- | ------- |
| `auth` | 401/403, or a rejected key |
| `timeout` | The request exceeded `timeout_s` |
| `rate_limit` | HTTP 429 after the retry budget |
| `network` | DNS, connection or socket failure after the retry budget |
| `invalid_response` | A non-JSON body, a missing `choices` entry or another 4xx |
| `unknown` | A 5xx or an unclassified failure |

The error text includes a short hint about which setting to check. Error text
and hints pass through `redact_secrets`, so neither an exact key value nor a
token-shaped substring reaches stdout, stderr, an exception message or an
artifact.

### Role resolution

A role argument selects a provider in this order:

1. an explicit reference (`synthesize.teacher`, `models.teacher`,
   `models.judge.provider`, or `stages[].teacher`);
2. `"mock"`, which always resolves to the deterministic mock provider;
3. the first provider in configuration order whose `roles` list contains the
   requested role.

A named provider that exists but does not serve the role is an
`invalid_reference` error that lists the roles it does serve. When several
providers serve `eval_target`, the first in `models.providers` order wins; this
is deliberate so a run is reproducible from the configuration file.

An inline teacher is also accepted when no named provider is shared:

```yaml
models:
  teacher:
    base_url: ${TEACHER_BASE_URL}
    api_key_env: TEACHER_API_KEY
    model: example-chat
```

### `providers list` / `providers check`

```sh
distill-studio providers list [--name <provider>] [--json]
distill-studio providers check [--name <provider>] [--timeout <seconds>] [--json]
```

`list` returns `data.providers[]` with `name`, raw `base_url` (placeholders are
not expanded), `api_key_env`, `model`, `roles`, `timeout_s`, `concurrency` and
a boolean `key_present`. It never reads or prints the key value.

`check` sends one lightweight chat request per selected provider and returns
`data.results[]` with `name`, `key_present`, `reachable`, `latency_ms`,
`model_echo` and, on failure, `error: {kind, message, hint}`. Exit codes:

- `0` — every selected provider answered;
- `1` — at least one provider was unreachable; the envelope error is
  `provider_unreachable` and `data.results` still lists every provider;
- `2` — no providers are configured, `--name` is unknown, or the configuration
  is invalid.

A missing key is reported per provider without making a network request. A
`mock` provider reports `key_present: false` because it has no key variable,
while remaining reachable without one.

## Teacher synthesis

```yaml
synthesize:
  enabled: true
  tasks_source: domain          # tasks.yaml in the domain pack
  modes: [variant, generate, label]
  rounds: 1
  per_task: 2
  sample: null                  # null: all tasks; --sample overrides
  budget: { max_calls: 200, max_tokens: 500000, concurrency: 4 }
  validators: [schema, dedupe, leak_check, no_new_facts]
  teacher: cloud_teacher        # or "mock"
  out_mode: candidates
```

`tasks.yaml` lists one object per task:

```yaml
tasks:
  - id: alarm-time
    intent: alarm_set
    description: Ask to set an alarm at a particular time.
    slots: [time]
    constraints:
      - Use a clock time that appears in the seed or task definition.
    seed_examples:
      - text: Set an alarm for 06:45 tomorrow
        slots: {time: "06:45"}
```

Task ids are unique. Seeds come from `seeds/seed.jsonl` for the intent; inline
`seed_examples` are the fallback. A task with no seed is planned in `generate`
mode. One plan entry is produced for every round × task × `per_task`; modes
cycle deterministically across the entries, so two runs with the same inputs
plan the same calls.

```sh
distill-studio synthesize --dry-run [--sample N] [--json]
distill-studio synthesize --yes [--sample N] [--run-id ID] [--resume] [--json]
```

`--dry-run` resolves the task table and budget, reports `estimated_calls`,
`estimated_tokens`, the budget and `fits_budget`, and makes no request and no
write. A real run requires `--yes`; without it the command exits 2 with
`confirmation_required`. If `synthesize.enabled` is false, both forms exit 2
with `invalid_value`.

Runs write to `work_root/data/synth/<run-id>/`:

| File | Content |
| ---- | ------- |
| `candidates.jsonl` | Every teacher response, including its raw text |
| `accepted.jsonl` | Rows that passed every configured validator |
| `rejected.jsonl` | Rows that failed, with `reason`, `reasons[]` and `detail` |
| `report.json` | Counters, budget, timings and `stopped_reason` |
| `state.json` | Completed plan keys plus cumulative counters for `--resume` |

Accepted rows are `{text, intent, slots, meta}` with `meta.source="teacher"`,
`meta.teacher_model`, `meta.task_id`, `meta.mode`, `meta.round`, `meta.seed_sha`
and `meta.synth_run`; the accepted file is directly consumable as a dataset.

### Validators

Validators run in the configured order and stop at the first failure. The
reason code is the validator name:

- `schema` — the answer is a JSON object with a known intent, a slot map whose
  keys are defined by the task or domain pack, and scalar slot values;
- `dedupe` — the normalized text is not already in the accepted set, the seed
  pool or the heldout set;
- `leak_check` — the text does not contain a heldout row and its 5-gram Jaccard
  similarity with any heldout row is below 0.6;
- `no_new_facts` — `variant`/`label` keep the seed intent and slot map;
  `generate` may use only the task's slots; no numeric literal may appear that
  was absent from the seed text or slot values.

`rejected_by_reason` in the report counts failures per code.

### Budget and resume

`budget.max_calls`, `budget.max_tokens` and `budget.concurrency` bound one
invocation. Reaching `max_calls` or `max_tokens` stops new calls, keeps every
artifact written so far and records `stopped_reason: "budget"`; anything else is
`"complete"`. Report counters are cumulative for the run directory while the
budget applies again on `--resume`, so a stopped run can be finished without
losing completed work:

```sh
distill-studio synthesize --yes --run-id synth-20260101-120000 --resume
```

Resume reads `state.json`, skips completed plan keys, and refuses an unknown run
id with `invalid_value`. The sample size that was in effect when the run started
is stored there, so `--resume` keeps it without repeating `--sample`; an
explicit `--sample` on the resume call still overrides it. A new run id that
already has a directory without `--resume` fails with `file_exists`.

### Freezing synthesized data

```sh
distill-studio data freeze --name synth-v1 --source synth:<run-id>
distill-studio data freeze --name synth-v1 --source teacher:<run-id>   # alias
distill-studio data freeze --name synth-v1 --source synth:<run-id> \
  --merge template:toy-nlu
```

The new Data Version has `source: {type: "teacher", label: "synth:<run-id>",
run_id: "<run-id>"}` and is sealed in lineage with `source=teacher`. Without
`--merge` its train split is exactly `accepted.jsonl`; the heldout split still
comes from the domain pack's gold file. `--merge template:<id>` appends the
template seed rows to the train split before de-duplication, so the version
mixes teacher data with the fixed seed set.

`ingest → render → mix → train → eval → gate → report` consumes the frozen
version like any other. `run --from synthesize` runs synthesis first, freezes
its accepted rows, then runs the adopting `ingest` before the rest. On a normal
`run` whose selected version is already teacher-sourced, the synthesize stage
records a no-op success instead of spending calls again.

## LLM judge

```yaml
models:
  judge:
    provider: cloud_judge       # provider name or "mock"
    kind: llm
    prompt_template: judges/llm_default.md
    temperature: 0.0            # fixed at 0.0 by the judge
    max_tokens: 256
stages:
  - { id: eval, kind: builtin, judge: llm }
```

The template is rendered with `{query}` (the sample text), `{prediction}` (the
model answer) and `{reference}` (the canonical answer). A sibling
`judges/llm_default.yaml` is optional; its content is part of the judge hash.
The provider answer is untrusted text: the first JSON object is parsed and must
be `{"passed": bool, "score": number in [0, 1], "reason": string}`. A parse
failure is retried once; a second failure scores the prediction as failed with
`reason: "parse_error"` and `details.parse_error: true`, and increments
`parse_errors`. The judge calls the provider with `temperature: 0.0` and the
configured `max_tokens`.

### Selector priority

1. `stages[id=eval].judge` — `rule`, `llm`, or the name of a pack judge
   (`judges/<name>.yaml` / `.py` / an installed entry point);
2. otherwise `models.judge.kind` — `llm` selects the LLM judge, anything else
   selects the pack's default rule judge.

An explicit stage selector wins, so `judge: rule` keeps a project on the rule
judge even when `models.judge.kind: llm` is set.

### Cache and accounting

Verdicts are cached under
`work_root/cache/judge/<sha256(sample_sha + judge_sha + provider_model)>.json`.
`sample_sha` covers the sample and the prediction, and `judge_sha` covers the
template text and the sibling rules file, so editing either invalidates the
cache. Cache files hold only the verdict, provider/model names and hashes; they
never contain a key or an `Authorization` header. `mock` judges call no
network and compare the parsed prediction with the reference intent and slots.

`summary.json` gains:

```json
"judge": {
  "kind": "llm", "provider": "cloud_judge", "model": "example-judge",
  "calls": 30, "cached": 0, "prompt_tokens": 0, "completion_tokens": 0,
  "cost_estimate": 0.0, "parse_errors": 0, "judge_sha": "…"
}
```

`report.json` repeats `judge_calls`, `judge_tokens`, `judge_cost_estimate` and
`judge_parse_errors`, and `numbers[]` includes a `judge_tokens` card. `REPORT.md`
lists the same judge tokens card and a judge cost estimate in its Numbers
section; without configured pricing it shows `n/a`.

## Cloud evaluation

```yaml
eval:
  target: openai_proxy
  params: { temperature: 0.0, max_tokens: 256 }
  max_consecutive_errors: 5
models:
  providers:
    - name: cloud_eval
      base_url: ${EVAL_BASE_URL}
      api_key_env: EVAL_API_KEY
      model: ${EVAL_MODEL}
      roles: [eval_target]
```

The cloud target uses the same heldout suite, domain prompt template and
`eval.params` as every other target; the assistant answer is not sent. The
first provider serving `eval_target` is used. `summary.json` records
`target: "openai_proxy"`, `target_kind: "cloud"`, `provider`, `model` and
`latency_ms: {mean, total}`; lineage records `evals.target_kind = "cloud"`.

A per-question auth, timeout, rate-limit or network failure becomes a failed
prediction: `status: "fail"`, `score: 0`, `reason` starting with the error kind,
and `meta.error: {kind, hint, provider}`. The run continues. After
`max_consecutive_errors` consecutive failures (default 5) the stage stops,
writes the predictions collected so far, and fails with
`provider_consecutive_errors` (exit 1) naming the last kind and attempted count.
A successful prediction resets the streak. This bounds time and spend without
discarding evidence.

## Security checklist (AC-21)

- Keys exist only in the environment variable named by `api_key_env`.
- Key values are never put in logs, artifacts, reports, SQLite, exception text,
  stdout/stderr, docs, tests or commits.
- `redact_secrets` scrubs exact configured values and generic key/token shapes
  from provider error messages.
- Missing provider configuration returns exit 2 with a readable message and a
  copyable example.
- 401/403, 429, timeout and network failures carry `kind` and a hint.
- Retries are bounded and never applied to authentication or malformed input.
- The mock provider and mock judge need no network, so CI covers every path.

Real-endpoint smoke tests remain pending until an environment with a user-owned
key is available; the mock evidence is the required CI path.
