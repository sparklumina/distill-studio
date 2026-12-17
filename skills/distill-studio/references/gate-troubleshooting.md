# Gate troubleshooting

A gate compares one measured metric with an operator and a threshold. The run
verdict is `pass` only when every configured gate passes; a measured failure
makes it `fail`, and a gate whose metric was never measured makes it `partial`.

## Reading the envelope

`distill-studio gate --json`, `report --json` and the tail of `run --json`
carry a gate block:

```json
{
  "verdict": "pass",
  "gates": [
    {
      "id": "pass_rate", "metric": "pass_rate", "op": ">=", "value": 0.85,
      "rate": 0.9, "unit": "ratio", "status": "pass", "measured": true,
      "reason": "90.0% meets the threshold ≥ 85.0%"
    }
  ]
}
```

- `status` is `pass` or `fail`.
- `measured` says whether the metric was produced. An unmeasured gate keeps
  `status: "fail"`, has `rate: null` and a `reason` naming the missing metric;
  the run verdict becomes `partial`.
- `rate` is the measured value (`null` when unmeasured); `reason` is the
  human-readable comparison.
- Exit code `3` means the gates ran and the verdict is not `pass`. It is not a
  crash.

## Report

Rebuild the report after any change:

```sh
distill-studio report --run <run-id> --json
```

The files live under `paths.work_root/reports/<run-id>/`:

- `REPORT.md` — verdict, numbers, gate table and failed examples;
- `report.json` — the same content for tools.

`data.artifacts` and `artifact_paths` in the MCP envelope list their absolute
paths.

## Common cases

| Symptom | Likely cause | Next step |
| --- | --- | --- |
| `measured: false`, `rate: null` | The metric name does not match the eval summary, or eval did not run. | Re-run `eval`, then `gate`; check `gates.<name>.metric`. |
| Consistently low pass rate | Data or template quality, or an intentionally hard judge. | Inspect failed examples in `REPORT.md`; improve the data or prompt. |
| Gate passes trivially | Threshold too low or mock eval. | Confirm the eval target and raise the threshold only with the user. |
| `run` exit 3 but report says pass | Report was built from an older run. | Re-run `report --run <run-id>`. |

## Do not

- Do not lower a threshold just to turn a gate green unless the user asks.
- Do not delete a run to hide a failure; use the report to explain it.
- Do not edit `report.json` by hand; rebuild it from the run.
