# chat-assistant template

A small synthetic conversational assistant. Each row is one latest user turn;
the chat template wraps it with a system message and the reference JSON answer,
which makes the training rendering and the inference prompt share one source.

The pack defines three intents:

| Intent | Slots | Meaning |
| --- | --- | --- |
| `answer` | `reply` | Reply directly, without a tool. |
| `tool_call` | `tool`, `argument` | Choose one synthetic tool and its single argument. |
| `unsupported` | none | The request is outside the supported actions. |

Example transcripts (system message, user turn, assistant or tool-call turn)
live in `samples/transcripts.jsonl` for illustration; the pipeline itself reads
`domain/seeds/seed.jsonl` and `domain/gold/heldout.jsonl`.

## Layout

| Path | Contents |
| --- | --- |
| `distill.yaml` | Mock training, mock evaluation, the rule judge and a `pass_rate >= 0.85` gate. |
| `domain/domain.yaml` | Pack identity, the three intents, their slots and the schema. |
| `domain/templates.yaml` | The chat template plus one prompt template shared by evaluation and inference. |
| `domain/judges/assistant_rule.yaml` | The default rule judge: exact intent plus exact reply/tool-call slot map. |
| `domain/judges/llm_default.md` | Prompt for the optional LLM judge (not selected by default). |
| `domain/seeds/seed.jsonl` | 15 training rows, five per intent. |
| `domain/gold/heldout.jsonl` | 9 heldout rows, three per intent, with no text shared with the seeds. |
| `samples/transcripts.jsonl` | Three illustrative dialogue transcripts. |
| `.gitignore` | Ignores `work/`, `.venv/`, `__pycache__/`, `*.sqlite` and `keys.json`. |

## Dialogue format

The rule judge compares the parsed prediction with the reference row:

- `intent` — `exact` match;
- `slots` — `slot_map` match, so the `reply` text or the complete `tool` and
  `argument` pair must match exactly.

That keeps a deterministic score without any network call. To score with a
prompt instead, switch the judge to the LLM judge documented in
`domain/judges/llm_default.md`:

```yaml
models:
  judge:
    provider: mock          # or a configured judge provider
    kind: llm
    prompt_template: judges/llm_default.md
stages:
  - { id: ingest, kind: builtin }
  - { id: render, kind: builtin }
  - { id: mix, kind: builtin }
  - { id: train, kind: adapter, adapter: mock }
  - { id: eval, kind: builtin, judge: llm }
  - { id: gate, kind: builtin, gates: [pass_rate] }
  - { id: report, kind: builtin }
```

The default `judge: rule` on the eval stage keeps the deterministic rule judge
even when `models.judge.kind` is set to `llm`.

## Run it

```sh
# run from the folder that holds the downloaded release assets (./dist); once published on PyPI and npm the package names work directly
# installing fetches the declared dependencies once; after that this template runs offline, with no GPU or API key
python3 -m pip install ./dist/distill_studio_pipeline-0.1.2-py3-none-any.whl ./dist/distill_studio_server-0.1.2-py3-none-any.whl
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.2.tgz ./dist/sparklumina-distill-studio-0.1.2.tgz
export PATH="$HOME/.local/bin:$PATH"   # no sudo; plain `npm install -g` works if your global dir is user-writable
distill-studio validate
distill-studio data freeze --name chat-v1 --source template:chat-assistant
distill-studio run --json
```

The mock predictor returns the reference answer on 15 of every 16 rows; with 9
heldout rows the deterministic result is 8/9 = 0.8889, which clears the
`>= 0.85` gate.

## Inspect the result

- `work/reports/<run-id>/REPORT.md` and `report.json` — verdict and numbers.
- `work/eval/<run-id>/predictions.jsonl` — one row per heldout dialogue turn.
- `distill-studio serve` — browse the same data in the Studio.

Real training (`sft`, CUDA or Apple silicon, weights and metrics): see `docs/TRAINING.md` in the repository.
