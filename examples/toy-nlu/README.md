# examples/toy-nlu

A complete, neutral domain pack for a small intent-classification task. Every
row is synthetic and hand-written; nothing here depends on network access, real
user data or proprietary vocabulary, so the pack runs end to end with the mock
training adapter on a machine without a GPU.

Twelve intents carry slot annotations, and the pack ships a heldout split and a
rule judge, which is enough to exercise validation, freezing, rendering, mixing,
training, evaluation, gating and reporting.

## Layout

| Path                   | Contents                                                                 |
| ---------------------- | ------------------------------------------------------------------------ |
| `domain.yaml`          | Pack identity, the twelve intents with their slots, the sample schema, the default judge name and the prompt entry point. |
| `templates.yaml`       | The chat template used to render training data and the prompt templates used by evaluation and inference — one source for all three paths. |
| `judges/toy_nlu.yaml`  | The rule judge: `intent` matches exactly and the `slots` map matches exactly; a row passes only when both match. |
| `judges/llm_default.md` | Prompt template for the optional LLM judge (`models.judge.kind: llm`). |
| `judges/llm_default.yaml` | Companion rules for the LLM judge; its content is part of the judge cache key. |
| `tasks.yaml`           | Twelve synthesis tasks, one per intent, used by the teacher-driven `synthesize` stage. |
| `seeds/seed.jsonl`     | 60 training rows, five per intent, one JSON object per line.              |
| `gold/heldout.jsonl`   | 30 heldout rows covering every intent; no text repeats a seed row.        |

Optional pack pieces a larger pack may add:

- `profiles/<name>.yaml` — a mixture profile with per-split `weights` and an
  `include_heldout` flag; `data.weight_profile` selects one and `default` is
  always available.
- `validators/` — validator plugins referenced by `data.validators`.

`tasks.yaml` is read only when a configuration enables `synthesize`; the toy
pack ships one task per intent so the mock teacher can exercise the full
candidate → validator → accepted path offline.

## Sample shape

`domain.yaml` declares the required fields `text`, `intent` and `slots`. A seed
or heldout row is one JSON object with those keys:

```json
{"intent": "alarm_set", "slots": {"time": "07:30"}, "text": "Wake me up at 7:30 am"}
```

The judge extracts the first JSON object from the prediction and compares
`intent` and `slots` with the reference. The chat template and the prompt
templates in `templates.yaml` are the single source used by rendering,
evaluation and inference, so a change to the prompt is visible everywhere at
once.

## Using the pack

Point `paths.domain_pack` at this directory, then validate or freeze the seed
rows:

```sh
distill-studio data validate --source file:examples/toy-nlu/seeds/seed.jsonl
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run --adapter mock
```

`--source template:toy-nlu` reads `seeds/seed.jsonl` and `gold/heldout.jsonl`
from this directory directly, which is why the pack can be frozen without a
separate data step. The heldout split never enters training; it is what the
evaluation stage scores against.

The engine accepts the same commands directly:

```sh
python -m distill_studio_pipeline.cli data freeze --name toy-v1 --source template:toy-nlu
```

## Teacher synthesis and the LLM judge

With `synthesize.enabled: true` and `synthesize.teacher: mock`, the pack's task
table drives an offline synthesis run:

```sh
distill-studio synthesize --dry-run
distill-studio synthesize --yes --sample 2
distill-studio data freeze --name synth-v1 --source synth:<run-id>
```

Swap `teacher: mock` for a configured provider to use a real endpoint, and see
`docs/CLOUD.md` for budgets, validators and resume. To score predictions with
the prompt template instead of the rule judge, set:

```yaml
models:
  judge:
    provider: mock          # or a configured judge provider
    kind: llm
    prompt_template: judges/llm_default.md
stages:
  - { id: eval, kind: builtin, judge: llm }
```

An explicit `judge: rule` on the eval stage keeps the deterministic rule judge
even when `models.judge.kind` is `llm`.

## Adding a pack

A new pack is a copy of this layout with its own `domain.yaml`,
`templates.yaml` and `judges/<judge>.yaml`. Keep the prompt template identical
across `prompt_template`, `eval.prompt_template` and
`inference.prompt_template`; the loader rejects a pack where they drift, and
the validator checks that every referenced file exists, that seed and heldout
rows use known intents and slots, and that no secret-shaped literal appears.
