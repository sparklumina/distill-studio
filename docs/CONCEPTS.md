# Concepts — how one distillation run fits together

For a reader who has done the Quickstart and now wants the mental model before
changing a configuration. It explains the objects the pipeline creates and the
boundaries between the Studio, the gateway and the engine.

## The project is a directory

A project is any directory with a `distill.yaml`. Every path in that file is
resolved relative to the directory holding it, so a project is portable. The
configuration is the single entry point: the CLI, the Studio wizard, the MCP
server and the pipeline all read the same file. `distill-studio validate`
checks it against the version-1 contract.

## The domain pack

The domain pack (`paths.domain_pack`, default `./domain`) describes the task
without hard-coding it into the product: `domain.yaml`, task definitions,
prompt templates, seed and heldout JSONL, and judge definitions. Templates ship
one; `toy-nlu` is a 12-intent synthetic NLU pack.

## Data versions

`data validate` reads a source and reports issues without writing. A source is
one of `template:<id>`, `dir:<path>`, `file:<path>`, `synth:<run>` (or its alias
`teacher:<run>`). `data freeze` validates the same source and copies the corpus,
train and heldout splits into `work_root/data/versions/<id>/` through a
temporary directory and an atomic rename. The id derives from the canonical
content hash, so the same input always yields the same version. Errors block a
freeze; warnings do not.

## A run

A run is one execution of the configured `stages`, in the canonical order:

```text
ingest → synthesize → render → mix → train → eval → gate → report
```

- `ingest` loads the frozen data version.
- `synthesize` optionally grows or labels data with a teacher endpoint.
- `render` applies the domain prompt template.
- `mix` builds the final training dataset and records the mix spec.
- `train` calls the selected adapter (`mock`, `sft` or `command`).
- `eval` predicts on the heldout split and applies the judge.
- `gate` compares metrics against named thresholds.
- `report` writes `REPORT.md` and `report.json`.

Stages may be omitted, and the `synthesize` stage needs
`synthesize.enabled: true`; otherwise start at `render`. `run --from <stage>
--to <stage>` with an existing `--run-id` replays only that range and keeps the
other stage records.

## Lineage and state

`paths.work_root` (default `./work`) holds everything the pipeline writes:
`state.sqlite`, data versions, rendered and mixed datasets, run directories,
checkpoints, eval output and reports. Only the pipeline writes `state.sqlite`;
the Studio server and the CLI `status` command read it. This is why a Studio and
a CLI run must not drive the same project at the same instant: one writer.

## Gates and verdicts

A gate is a metric, an operator and a threshold, for example `pass_rate >=
0.85`. A run verdict is `pass` only when every configured gate passes; a
measured failure makes it `fail`, and a gate whose metric was never measured
(`measured: false`, `rate: null`) makes it `partial`. A gate's own `status` is
`pass` or `fail`. An unmeasured gate usually means the metric name does not
match the eval summary or eval did not run. Exit code 3 means the pipeline ran
and the verdict is not `pass` — it is a result, not a crash.

## The three processes

| Process       | Command                                                         | Owns                                                                                                                                            |
| ------------- | --------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| Pipeline      | `distill-studio validate\|data\|run\|train\|eval\|gate\|report` | The run, the state database, data versions, reports.                                                                                            |
| Studio server | `distill-studio serve` / `distill-studio-server serve`          | HTTP API on port 8427, the web app, config editing and run control. It reads lineage and starts runs through the same engine.                   |
| Gateway       | `distill-studio gateway` / `distill-studio-server gateway`      | OpenAI-compatible inference on port 8440, line switching, key checks. Admin calls go through the Studio proxy so the browser never holds a key. |

## Two agent interfaces

- The CLI with `--json`: one envelope
  `{ok, exit_code, command, stage, error, artifacts, next, data}` and stable exit
  codes (0 ok, 1 failed, 2 config/usage, 3 gate failed, 4 environment gap).
- The MCP server (`distill-studio mcp`): 16 `ds_*` tools over JSON-RPC stdio,
  each returning the same envelope with `message` and `artifact_paths` in place
  of `stage` and `artifacts`.

Both drive the same command layer, so behaviour does not fork between a human
terminal and an agent.

## Related documents

- `docs/QUICKSTART.md` — the commands in order.
- `docs/CONFIG.md` — every configuration key.
- `docs/API.md` — HTTP routes and envelopes.
- `docs/ADAPTERS.md` — training, inference and judge contracts.
