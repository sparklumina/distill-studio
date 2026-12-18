# templates

Runnable project templates for the Distill Studio scaffolding tools. Every
template is self-contained and synthetic: once the packages are installed it
validates, freezes and runs end to end with the mock training adapter, without
a GPU, network call or account.

| Template | What it shows | Data |
| --- | --- | --- |
| `toy-nlu/` | Intent classification with slot extraction; 12 intents and a rule judge. | 60 seeds, 30 heldout |
| `structured-extract/` | Six-field extraction from short synthetic order documents. | 24 seeds, 12 heldout |
| `chat-assistant/` | A small multi-turn assistant with optional tool calls. | 15 seeds, 9 heldout |
| `minimal/` | One intent, a tiny starter pack and the default mock pipeline. | 3 seeds, 2 heldout |

Every template contains:

- `distill.yaml` — mock training, mock evaluation, the rule judge and a
  `pass_rate >= 0.85` gate, with stages
  `ingest -> render -> mix -> train -> eval -> gate -> report`;
- `domain/` — the domain pack: identity, intents and slots, chat and prompt
  templates, the judge and the seed/heldout rows;
- `README.md` — what the template is, its fields and how to inspect results;
- `.gitignore` — `work/`, `.venv/`, `__pycache__/`, `*.sqlite`, `keys.json`.

`toy-nlu/domain/` is a byte-for-byte copy of the repository's
`examples/toy-nlu` pack, so the template and the example stay in sync.

## Scaffold one

```sh
# install from the release assets (download them first; see the repository README Quickstart).
# Installing fetches the declared dependencies once; afterwards the template runs offline.
python3 -m pip install ./dist/distill_studio_pipeline-0.1.2-py3-none-any.whl ./dist/distill_studio_server-0.1.2-py3-none-any.whl
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.2.tgz ./dist/sparklumina-distill-studio-0.1.2.tgz
export PATH="$HOME/.local/bin:$PATH"   # no sudo; plain `npm install -g` works if your global dir is user-writable
npx ./dist/create-distill-studio-0.1.2.tgz my-studio --template toy-nlu
cd my-studio
distill-studio validate
distill-studio data freeze --name toy-v1 --source template:toy-nlu
distill-studio run --json
distill-studio serve
```

Once the packages are published on npm and PyPI, `npx create-distill-studio`,
`pip install distill-studio-pipeline distill-studio-server` and
`npm install -g distill-studio @sparklumina/distill-studio` are the equivalent
registry commands.

Replace `toy-nlu` with `structured-extract`, `chat-assistant` or `minimal`, and
use `--template <id>` the same way with `distill-studio init <dir>`. The freeze
source always follows the pack id: `template:structured-extract`,
`template:chat-assistant` or `template:minimal`.

`distill-studio init --template minimal` intentionally writes only
`distill.yaml`; the `minimal/` directory here adds the starter pack for the
standalone scaffolder. The other three template directories are copied whole
(`domain/`, `README.md`, `.gitignore` and `distill.yaml`).

## Inspect the result

Each run writes `work/reports/<run-id>/REPORT.md` and `report.json`, plus
`work/eval/<run-id>/predictions.jsonl` for the per-row scores. `distill-studio
serve` shows the same data in the Studio.

## Keep them neutral

Every value, name and dialogue turn is invented. Do not add real people,
companies, addresses, links or credentials; use `example.com`-style
placeholders if a value is needed. Keep the prompt template identical under
`prompt_template`, `eval.prompt_template` and `inference.prompt_template`; the
loader rejects a pack where they drift.
