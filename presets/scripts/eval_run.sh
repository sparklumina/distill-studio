#!/usr/bin/env bash
# eval_run.sh — offline evaluation wrapper over `distill-studio eval`.
#
# Maps the rule/llm judge selectors onto the engine's eval targets, passes the
# run id, and forwards --json. Run with --help for the full argument list and
# exit codes.
set -euo pipefail

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

find_python() {
  for candidate in "${DISTILL_STUDIO_PYTHON:-}" "$SCRIPT_DIR/../../.venv/bin/python" python3 python; do
    [ -n "$candidate" ] || continue
    if command -v "$candidate" >/dev/null 2>&1 \
      && "$candidate" -c 'import distill_studio_pipeline' >/dev/null 2>&1; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

if ! PYTHON=$(find_python); then
  echo "error: no Python interpreter with distill_studio_pipeline installed." >&2
  echo 'hint: pip install -e "./packages/pipeline" or set DISTILL_STUDIO_PYTHON.' >&2
  exit 4
fi

exec "$PYTHON" -m distill_studio_pipeline.scripts.eval_run "$@"
