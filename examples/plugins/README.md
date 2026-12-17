# Example Distill Studio plugins

A small, installable package that exercises both plugin contracts:

| Entry point group         | Name        | Target                                          |
| ------------------------- | ----------- | ----------------------------------------------- |
| `distill_studio.validator`    | `min_words` | `distill_studio_plugin_example.validators:validate` |
| `distill_studio.stage_runner` | `report`    | `distill_studio_plugin_example.report:run`      |

- **`min_words`** rejects a synthesized candidate whose `text` has fewer than
  five words. Add it to `synthesize.validators` in `distill.yaml`; the four
  built-in validators stay in place and cannot be replaced.
- **`report`** runs the built-in report stage and then adds
  `reports/<run-id>/plugin-summary.json` as an extra artifact. A stage runner
  only replaces one of the eight canonical stage ids (`ingest`, `synthesize`,
  `render`, `mix`, `train`, `eval`, `gate`, `report`); it cannot add a stage.

Both contracts, the discovery order and the error codes are documented in
[`docs/EXTENDING.md`](../../docs/EXTENDING.md).

## Try it

Install the pipeline and this package into a virtual environment:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e ../../packages/pipeline -e .
```

Then add the validator to a project config that uses a domain pack:

```yaml
synthesize:
  enabled: true
  validators: [schema, dedupe, leak_check, no_new_facts, min_words]
```

```sh
distill-studio config check
distill-studio synthesize --yes --json
```

`min_words` now appears in `rejected_by_reason` for candidates that are too
short. Because `report` is installed as a stage runner, the next full run writes
the plugin summary too:

```sh
distill-studio run --json
cat work/reports/<run-id>/plugin-summary.json
```

To load the same code from a domain pack instead of an installed package, copy
`validators.py` to `<domain-pack>/validators/min_words.py` and `report.py` to
`<domain-pack>/runners/report.py`. A domain-pack file wins over an entry point;
for validators, the four built-in names always win over both.

## Layout

```text
examples/plugins/
├── pyproject.toml
├── README.md
└── src/distill_studio_plugin_example/
    ├── __init__.py
    ├── validators.py
    └── report.py
```
