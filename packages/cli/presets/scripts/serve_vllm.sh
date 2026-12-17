#!/usr/bin/env bash
# serve_vllm.sh — print or run the vLLM engine command for one line.
#
# The argv convention matches the gateway supervisor's builder. Use --print-cmd
# to inspect the exact command without starting anything. Run with --help for
# the full argument list and exit codes.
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

exec "$PYTHON" -m distill_studio_pipeline.scripts.serve_vllm "$@"
