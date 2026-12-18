# structured-extract template

A synthetic field-extraction project. Each document is one short, made-up
order or invoice sentence; the task is to return a JSON object with the intent
and the six extracted fields:

| Field | Meaning |
| --- | --- |
| `order_id` | Synthetic order identifier such as `EX-1001`. |
| `date` | Document date in `YYYY-MM-DD` form. |
| `currency` | Three-letter currency code. |
| `total` | Document total as a decimal string. |
| `vendor` | Fictional vendor name. |
| `status` | Order status such as `shipped` or `pending`. |

The domain pack declares two intents: `extract` for in-scope documents and
`unsupported` for anything else. All vendors, identifiers and values are
invented; the documents never contain addresses, links or personal data.

## Layout

| Path | Contents |
| --- | --- |
| `distill.yaml` | Mock training, mock evaluation, the rule judge and a `pass_rate >= 0.85` gate. |
| `domain/domain.yaml` | Pack identity, the two intents, the six slots and the schema. |
| `domain/templates.yaml` | The chat template plus one prompt template shared by evaluation and inference. |
| `domain/judges/extract_fields.yaml` | The rule judge: exact intent plus exact slot map. |
| `domain/seeds/seed.jsonl` | 24 training rows: 22 in-scope documents and 2 unsupported requests. |
| `domain/gold/heldout.jsonl` | 12 heldout rows (11 in-scope, 1 unsupported) with no text shared with the seeds. |
| `.gitignore` | Ignores `work/`, `.venv/`, `__pycache__/`, `*.sqlite` and `keys.json`. |

## Prompt and judge

The prompt asks for one JSON object with `intent` and `slots`. The rule judge
extracts the first JSON object from the prediction and compares two fields:

- `intent` — `exact` match;
- `slots` — `slot_map` match, which is exact dictionary equality after
  whitespace normalisation.

Because every row carries all six fields, a passing prediction must reproduce
the complete field map.

## Run it

```sh
# run from the folder that holds the downloaded release assets (./dist); once published on PyPI and npm the package names work directly
# installing fetches the declared dependencies once; after that this template runs offline, with no GPU or API key
python3 -m pip install ./dist/distill_studio_pipeline-0.1.1-py3-none-any.whl ./dist/distill_studio_server-0.1.1-py3-none-any.whl
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.1.tgz ./dist/sparklumina-distill-studio-0.1.1.tgz
export PATH="$HOME/.local/bin:$PATH"   # no sudo; plain `npm install -g` works if your global dir is user-writable
distill-studio validate
distill-studio data freeze --name extract-v1 --source template:structured-extract
distill-studio run --json
```

The mock predictor returns the reference answer on 15 of every 16 rows; with 12
heldout rows the deterministic result is 11/12 = 0.9167, which clears the
`>= 0.85` gate.

## Inspect the result

- `work/reports/<run-id>/REPORT.md` and `report.json` — verdict and numbers.
- `work/eval/<run-id>/predictions.jsonl` — one row per heldout document.
- `distill-studio serve` — browse the same data in the Studio.

Real training (`sft`, CUDA or Apple silicon, weights and metrics): see `docs/TRAINING.md` in the repository.
