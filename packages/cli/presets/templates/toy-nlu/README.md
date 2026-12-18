# toy-nlu template

A complete, synthetic intent-classification project. Twelve intents carry slot
annotations, the pack ships a heldout split and a rule judge, and the pipeline
runs end to end with the mock training adapter on a machine without a GPU.

Everything in this template is made up: the requests, the slot values and the
dialogue turns. No row depends on network access, real user data or an external
service.

## Layout

| Path | Contents |
| --- | --- |
| `distill.yaml` | Project configuration: mock training, mock evaluation, the rule judge and a `pass_rate >= 0.85` gate. |
| `domain/` | The self-contained domain pack: identity, intents and slots, chat/prompt templates, the rule judge, seed rows and the heldout split. |
| `.gitignore` | Ignores `work/`, `.venv/`, `__pycache__/`, `*.sqlite` and `keys.json`. |

`domain/` is a byte-for-byte copy of the repository's `examples/toy-nlu` pack,
so the standalone project behaves exactly like the example while remaining
independent of the monorepo.

## Run it

Install the Python engine and the Node CLI from the release assets (or with the
public names once published on PyPI and npm, or editable from the monorepo):

```sh
# run from the folder that holds the downloaded release assets (./dist); once published on PyPI and npm the package names work directly
# installing fetches the declared dependencies once; after that this template runs offline, with no GPU or API key
python3 -m pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz
export PATH="$HOME/.local/bin:$PATH"   # no sudo; plain `npm install -g` works if your global dir is user-writable
```

The Studio UI ships separately from the CLI. Installing both npm packages lets
`distill-studio serve` host the UI automatically; without the web package the
API still starts and `/` explains how to install it.

Then, from this directory:

```sh
distill-studio validate
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run --json
```

`data freeze --source template:toy-nlu` reads `domain/seeds/seed.jsonl` and
`domain/gold/heldout.jsonl` directly, because `domain.yaml` declares
`id: toy-nlu`. The heldout split never enters training; the evaluation stage
scores it through the pack's rule judge.

The mock predictor returns the reference answer for every row except indexes 0
and 16, so the deterministic gate passes on the 30 heldout rows: 28/30 = 0.9333.

## Inspect the result

- `work/reports/<run-id>/REPORT.md` — the human-readable report.
- `work/reports/<run-id>/report.json` — the same numbers as JSON.
- `work/eval/<run-id>/predictions.jsonl` — per-row predictions and scores.
- `distill-studio serve` — the Studio API and UI; an installed `@sparklumina/distill-studio` package supplies the UI automatically.

Real training (`sft`, CUDA or Apple silicon, weights and metrics): see `docs/TRAINING.md` in the repository.

## Make it yours

Replace files under `domain/` with your own pack, keep the pack `id` in
`domain.yaml`, and adjust `distill.yaml` if you rename the directories. The
prompt template must stay identical in `templates.yaml` under
`prompt_template`, `eval.prompt_template` and `inference.prompt_template`.
