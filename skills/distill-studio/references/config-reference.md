# Configuration reference

`distill.yaml` is validated by the Python engine; the Node commands only read a
few settings so they keep working without it. Run
`distill-studio validate --json` after every edit.

## Top level

| Key | Type | Notes |
| --- | --- | --- |
| `project` | string | Required, non-empty display name. |
| `version` | integer | Must be `1`. |
| `paths` | mapping | See below. |
| `stages` | list | Ordered pipeline. Each item has `id`, `kind` and optional keys. |
| `gates` | mapping | Named gate definitions. |
| `data` | mapping | `format: jsonl` today. |
| `training` | mapping | `adapter` plus optional `preset`. |
| `eval` | mapping | `target` (`mock`, `local`, `openai_proxy` or `line`). |
| `inference` | mapping | Gateway port, lines and key file location. |
| `service` | mapping | Studio `host`, `port`, `static_dir`. |

## paths

| Key | Default | Notes |
| --- | --- | --- |
| `work_root` | required | Relative to the config file. Holds `state.sqlite`, runs, data versions and models. |
| `domain_pack` | `./domain` | Domain pack with `domain.yaml`, `tasks.yaml`, seeds and judges. |
| `models_dir` | `<work_root>/models` | Where downloaded weights are expected. Nothing is downloaded automatically. |

## stages

Each stage has `id` and `kind` (`builtin` or `adapter`). Builtin ids:
`ingest`, `synthesize`, `render`, `mix`, `train`, `eval`, `gate`, `report`.
`train` is `kind: adapter` and takes `adapter: mock|sft|command`. `gate` takes a
list of gate names in `gates`.

A listed stage must be able to run. In particular, the `synthesize` stage needs
`synthesize.enabled: true`; when it is disabled, run the chain from `render`
onward with `run --from render --to report`.

## gates

```yaml
gates:
  pass_rate:
    metric: pass_rate
    op: ">="
    value: 0.85
```

`metric` names a measured value, `op` is a comparison, `value` the threshold.
The run verdict is `pass` only when every configured gate passes; an unmeasured
gate makes it `partial` and a measured failure makes it `fail`.

## training

| Key | Values | Notes |
| --- | --- | --- |
| `adapter` | `mock`, `sft`, `command` | `mock` needs no GPU and is used for demos and CI. |
| `preset` | a preset id | See `references/model-presets.md`. |

## inference

| Key | Default | Notes |
| --- | --- | --- |
| `port` | `8440` | OpenAI-compatible gateway port on loopback. |
| `control_port` | `8443` | Gateway control port. |
| `keys_path` | `./config/keys.json` | Server-side key records; never commit it. |
| `lines` | one `default` line | Each line has `name`, `mode`, `model_name`, `prompt_template`, `defaults`. |

## service

| Key | Default | Notes |
| --- | --- | --- |
| `host` | `127.0.0.1` | Keep loopback for local use. |
| `port` | `8427` | Studio API and UI. |
| `static_dir` | `web/dist` | Built web app location. Only used when it contains `index.html`; `--static-dir`/`DISTILL_STUDIO_STATIC_DIR` override it, and `serve` auto-detects an installed `@sparklumina/distill-studio` or a repository build. |

## Related commands

```sh
distill-studio config check [path]             # engine validation
distill-studio config check --export-schema    # print the JSON schema
distill-studio status --json                   # resolved settings and runs
```
