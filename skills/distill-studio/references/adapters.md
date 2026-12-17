# Adapters and evaluation targets

Distill Studio keeps training and evaluation behind adapters so the same
pipeline runs on a laptop, a GPU box or CI.

## Training adapters

Set `training.adapter` and optionally a stage-level `adapter`.

### `mock`

Writes deterministic predictions. It needs no GPU, no model weights and no
network, so it is the right choice for demos, tests and CI.

```yaml
training:
  adapter: mock
  preset: qwen3.5-0.8b
```

```sh
distill-studio train --dry-run --json
distill-studio run --from render --to report --json
```

### `sft`

Supervised fine-tuning of the selected preset. It needs the weights present
under `paths.models_dir` and a working training environment. Check both with
`distill-studio doctor --json`; weights are reported as a separate item.

```yaml
training:
  adapter: sft
  preset: qwen3.5-0.8b
```

### `command`

Runs an external training command and records its output. Use it to plug in a
trainer that Distill Studio does not ship. The command receives the prepared
dataset path and the output directory from the stage; keep it deterministic and
write the checkpoint where the stage expects it.

## Evaluation targets

`eval.target` chooses how heldout predictions are produced:

| Target | Meaning |
| --- | --- |
| `mock` | Deterministic local predictions; pairs with the mock adapter. |
| `local` | Loads this run's checkpoint (`work/runs/<run-id>/ckpt`, falling back to `training.base_model`) in-process with `transformers`; needs the `[train]` extra and a real checkpoint. `target_unavailable` (exit 4) when torch/transformers are missing, exit 2 when no real weights resolve. |
| `openai_proxy` | An OpenAI-compatible endpoint configured under `providers`. |
| `line` | Calls the local inference gateway's `/v1/chat/completions` on the first configured line with the first `infer` key from `inference.keys_path`; needs the gateway running and a key file. `target_unavailable` (exit 4) when the key file or `infer` key is missing. |

```sh
distill-studio eval --target mock --json
distill-studio eval --run <run-id> --json
```

## Validators and stage runners

`synthesize.validators` accepts plugin names besides the four built-ins
(`schema`, `dedupe`, `leak_check`, `no_new_facts`). A domain pack can add
`validators/<name>.py` whose `validate(candidate)` returns
`(accepted, reason)`; an installed package can declare the
`distill_studio.validator` entry point instead. The built-ins cannot be
overridden.

A stage id can be replaced from `runners/<stage_id>.py` or the
`distill_studio.stage_runner` entry point; the plugin returns a `StageResult`
from `run(context)`. Only the eight built-in stage ids can be replaced, and
`--from`/`--to`, skipping, lineage and seals stay with the runner.

```sh
distill-studio config check
distill-studio run --from report --to report --json
```

`config check` names the source of a plugin-backed stage without importing it.
See `docs/EXTENDING.md` in the repository for the full contracts and the
installable example under `examples/plugins`.

## Choosing an adapter

1. Start with `mock` to prove the configuration, data and gates.
2. Move to `sft` only after `doctor` reports Python, the pipeline package and
   the expected weights as ok.
3. Use `command` when an existing training stack must stay in place.

The adapter is recorded in the run and shown in the report, so a mock result is
never mistaken for a real training result.
