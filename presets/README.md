# presets

Model presets and the default training recipes.

`models.yaml` is the single source of truth: eight public base models with the
metadata the Studio and the CLI need, plus command templates for fetching the
weights yourself. Weights are never bundled and never downloaded automatically —
only metadata and download guidance ship in this repository.

Two byte-identical copies ship with the packages: `packages/pipeline` (package
data, read with `importlib.resources`) and `packages/cli/presets/models.yaml`.
Tests in both packages fail if a copy drifts from this file.

`distill.schema.json` is the generated JSON Schema for `distill.yaml` v1. It is
produced by `distill_studio_pipeline.config.export_json_schema_text()`; do not
edit it by hand, and let the drift test in `packages/pipeline` catch a stale
copy.

## Fields

| Field | Meaning |
| ----- | ------- |
| `id` | Stable preset id used by `training.preset` and `models download-guide`. |
| `display_name` | Human-readable model name. |
| `family` | Model family (`qwen3`, `qwen3.5`, `minicpm5`, `lfm2`, `lfm2.5`). |
| `params_b` | Parameter count in billions. |
| `hf_repo` | Public Hugging Face repository id. |
| `modelscope_repo` | ModelScope repository id (same path today). |
| `license` | Licence identifier: an SPDX-style value such as `apache-2.0` when the model card exposes one, or `other` when the licence has its own name. Never a guess. |
| `license_verified` | `true` once the licence has been checked against the public model card. Every preset shipped here is verified; the field exists so future entries can be added before verification. |
| `license_name` | The upstream licence identifier when `license` is `other` (for example `lfm1.0`). Absent for models with a standard SPDX licence. |
| `license_display` | Human-readable licence name for the Studio and the CLI (for example `Apache-2.0` or `LFM Open License v1.0`). |
| `recommended_for` | Neutral description of when to pick this model. |
| `default_recipe` | Starting recipe: `epochs`, `lr`, `min_lr`, `warmup_steps`, `global_batch`, `micro_batch`, `max_len`, `full_length_mode`. |
| `chat_template` | Chat template source (`tokenizer` means the one shipped with the weights). |
| `notes` | Caveats; the recipes are starting points, not guarantees. |
| `download` | Command templates: `hf_cli`, `modelscope_cli`, `mirror`. |

Download templates use two placeholders: `{models_dir}` (the configured models
directory, default `./work/models`) and `{preset_id}` (the local directory name).

## The eight presets

| id | display name | params | licence | recommended for |
| -- | ------------ | ------ | ------- | --------------- |
| `qwen3.5-0.8b` | Qwen3.5-0.8B | 0.8B | Apache-2.0 | edge default: smallest footprint for NLU and small tasks |
| `qwen3-0.6b` | Qwen3-0.6B | 0.6B | Apache-2.0 | ultra-small alternative when compute or memory is tightest |
| `qwen3-1.7b` | Qwen3-1.7B | 1.7B | Apache-2.0 | small base upper arm for accuracy-sensitive tasks |
| `qwen3.5-2b` | Qwen3.5-2B | 2B | Apache-2.0 | main edge base and agentic tasks |
| `qwen3.5-4b` | Qwen3.5-4B | 4B | Apache-2.0 | larger distillation target and teacher reference |
| `minicpm5-1b` | MiniCPM5-1B | ~1B | Apache-2.0 | edge alternative from a different model family |
| `lfm2.5-1.2b-instruct` | LFM2.5-1.2B-Instruct | 1.2B | LFM Open License v1.0 | edge alternative with an instruct-tuned checkpoint |
| `lfm2-700m` | LFM2-700M | 0.7B | LFM Open License v1.0 | ultra-small alternative for latency-critical use |

The six Qwen/MiniCPM presets are Apache-2.0. The two LFM presets record
`license: other`, `license_name: lfm1.0` and a display name of LFM Open License
v1.0; commercial use requires reading the upstream LICENSE before redistribution.

## Download guidance behaviour

```sh
distill-studio models list --json
distill-studio models download-guide qwen3.5-0.8b --json
```

`models download-guide` substitutes `{models_dir}` and `{preset_id}` and reports
`present: true|false` depending on whether `<models_dir>/<id>` already exists. It
prints commands and checks the filesystem only: it never downloads anything and
makes no network calls. Run one of the printed commands (Hugging Face CLI,
ModelScope, or the hf-mirror variant) yourself when you are ready.

## Recipe tiers

The `default_recipe` in `models.yaml` follows three tiers, sized by parameter
count. They are conservative starting points for small-model fine-tuning; the
same `epochs`/`lr` pair does not transfer unchanged between tiers.

| Tier | Presets | Epochs | Learning rate (min) | `max_len` | Rationale |
| ---- | ------- | ------ | ------------------- | --------- | --------- |
| Small (≤ 1B) | `qwen3-0.6b`, `qwen3.5-0.8b`, `lfm2-700m` | 10 | `2e-5` (`5e-6`) | 1024 | The smallest models need more passes to move, and tolerate the higher rate without drifting. |
| Mid (1B–2B) | `minicpm5-1b`, `lfm2.5-1.2b-instruct`, `qwen3-1.7b`, `qwen3.5-2b` | 3–5 | `1e-5` (`2e-6`) | 1024–2048 | Fewer passes at a lower rate avoid overfitting; the longer context suits 2B tasks. |
| Large (≥ 4B) | `qwen3.5-4b` | 2 | `1e-5` (`2e-6`) | 4096 | One or two passes are enough at this capacity; the wide context is the point of the tier. |

Every preset also shares `warmup_steps: 20`, `global_batch: 32`,
`micro_batch: 8` and `full_length_mode: false`. The tiers are guidance, not a
gate: nothing validates that your overrides stay within a tier.

## How a recipe is assembled

Resolution order, later entries winning per key:

1. the preset `default_recipe` for `training.preset` (or the preset matching
   `training.base_model`);
2. the project recipe in `training.params`;
3. explicit script overrides (`train_sft.sh --params FILE` and the individual
   `--epochs`, `--lr`, `--max-len`, … options).

Unset keys keep the earlier value; the merged recipe is what the train stage
writes to `runs/<run>/params.json` and passes to the adapter. See
[`docs/ADAPTERS.md`](../docs/ADAPTERS.md) for the adapter contract.

## Default scripts

`presets/scripts/` holds the seven executable reference scripts
(`train_sft.sh`, `train_mock.sh`, `serve_vllm.sh`, `serve_gateway.sh`,
`switch_ckpt.sh`, `auto_update.sh`, `eval_run.sh`). Each is a thin wrapper over
a `distill_studio_pipeline.scripts.*` module; run any of them with `--help`
for usage and exit codes, and read [`docs/ADAPTERS.md`](../docs/ADAPTERS.md)
for the contract each one implements.

## Overriding a recipe

A preset supplies defaults; `distill.yaml` overrides them per project:

```yaml
training:
  adapter: sft
  preset: qwen3.5-0.8b
  params:
    epochs: 6
    lr: 1.5e-5
    global_batch: 16
    max_len: 1536
```

Unset values fall back to the preset recipe. These numbers are documented
starting points from small-model fine-tuning, not guarantees — measure on your
own data.
