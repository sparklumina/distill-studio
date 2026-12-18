# minimal template

The smallest runnable project: one `distill.yaml` plus a five-row starter domain
pack. It is the place to start when you want to replace everything with your
own data.

## Layout

| Path | Contents |
| --- | --- |
| `distill.yaml` | The same mock pipeline and `pass_rate >= 0.85` gate that `distill-studio init --template minimal` writes, with `project: minimal`. |
| `domain/domain.yaml` | One `note` intent with a `topic` slot and the sample schema. |
| `domain/templates.yaml` | The chat template plus one prompt template shared by evaluation and inference. |
| `domain/judges/minimal_rule.yaml` | The rule judge: exact intent plus exact slot map. |
| `domain/seeds/seed.jsonl` | Three training rows. |
| `domain/gold/heldout.jsonl` | Two heldout rows. |
| `.gitignore` | Ignores `work/`, `.venv/`, `__pycache__/`, `*.sqlite` and `keys.json`. |

## Two ways to get it

- `distill-studio init --template minimal` keeps the original behaviour: it
  writes only `distill.yaml` (no `domain/`), so you can add your own pack.
- `create-distill-studio <dir> --template minimal` copies this whole directory,
  including the starter pack, so the project validates and runs immediately.

The pipeline needs `paths.domain_pack` to point at a real pack before
`data freeze`; replace `./domain` with your own pack when you are ready.

## Run it

```sh
# run from the folder that holds the downloaded release assets (./dist); once published on PyPI and npm the package names work directly
# installing fetches the declared dependencies once; after that this template runs offline, with no GPU or API key
python3 -m pip install ./dist/distill_studio_pipeline-0.1.2-py3-none-any.whl ./dist/distill_studio_server-0.1.2-py3-none-any.whl
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.2.tgz ./dist/sparklumina-distill-studio-0.1.2.tgz
export PATH="$HOME/.local/bin:$PATH"   # no sudo; plain `npm install -g` works if your global dir is user-writable
distill-studio validate
distill-studio data freeze --name minimal-v1 --source template:minimal
distill-studio run --json
```

With two heldout rows, the mock predictor passes both (its only deliberate miss
is index 0, and with a single intent the deterministic fallback still produces
the right intent), so the gate reports 2/2 = 1.0.

## Inspect the result

- `work/reports/<run-id>/REPORT.md` and `report.json` — verdict and numbers.
- `work/eval/<run-id>/predictions.jsonl` — both heldout predictions.
- `distill-studio serve` — browse the same data in the Studio.

Real training (`sft`, CUDA or Apple silicon, weights and metrics): see `docs/TRAINING.md` in the repository.
