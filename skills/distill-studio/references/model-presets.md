# Model presets

Presets describe small base models that fit a single consumer GPU or run on CPU
for evaluation. They are metadata only: Distill Studio never bundles weights and
never downloads them automatically.

## Bundled presets

| Id | Display name | Params (B) | Suggested use |
| --- | --- | --- | --- |
| `qwen3.5-0.8b` | Qwen3.5-0.8B | 0.8 | Default edge model for NLU and small tasks. |
| `qwen3-0.6b` | Qwen3-0.6B | 0.6 | Smallest footprint when compute or memory is tight. |
| `qwen3-1.7b` | Qwen3-1.7B | 1.7 | Accuracy-sensitive tasks. |
| `qwen3.5-2b` | Qwen3.5-2B | 2.0 | Main edge base and agentic tasks. |
| `qwen3.5-4b` | Qwen3.5-4B | 4.0 | Larger distillation target or teacher reference. |
| `minicpm5-1b` | MiniCPM5-1B | 1.0 | Alternative model family. |
| `lfm2.5-1.2b-instruct` | LFM2.5-1.2B-Instruct | 1.2 | Instruct-tuned alternative. |
| `lfm2-700m` | LFM2-700M | 0.7 | Latency-critical use. |

List them from the CLI (the catalogue is the source of truth for licence and
download metadata):

```sh
distill-studio models list --json
distill-studio models download-guide qwen3.5-0.8b --json
```

The guide prints `hf` and `modelscope` commands plus a mirror hint, and reports
whether `paths.models_dir/<preset>` already exists. Run one of the printed
commands yourself; the CLI only prints them.

## Choosing a preset

1. Pick the smallest model that can meet the task, usually `qwen3.5-0.8b`.
2. Keep the mock adapter for the first end-to-end pass; the preset still shapes
   the config and the report.
3. Before real training, confirm weights are present:
   `distill-studio doctor --json` includes a `model_weights` item.
4. For an instruct/chat model, set the line `prompt_template` to match the
   model's chat format.

## Licence

Each preset records `license` and `license_verified`, plus `license_name` and
`license_display` for named licences. Six presets are Apache-2.0; the two LFM
presets use `license: other` with `license_name: lfm1.0`, displayed as
LFM Open License v1.0. Read the upstream LICENSE before redistribution or
commercial use; a preset entry is not a licence grant.
