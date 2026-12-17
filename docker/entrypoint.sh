#!/bin/sh
# Container entrypoint for Distill Studio.
#
# With no arguments it starts `distill-studio-server serve` using the
# DISTILL_STUDIO_* environment variables below. With arguments it treats the
# first token as a command: `serve` is expanded with the same flags, anything
# else is executed as-is (for example `distill-studio-server --version`).

set -eu

CONFIG="${DISTILL_STUDIO_CONFIG:-/config/distill.yaml}"
HOST="${DISTILL_STUDIO_HOST:-0.0.0.0}"
PORT="${DISTILL_STUDIO_PORT:-8427}"
LOG_LEVEL="${DISTILL_STUDIO_LOG_LEVEL:-info}"

# Set up the fallback configuration when the mounted project has none. The
# bundled example is never written over a mounted file.
serve() {
  if [ ! -f "$CONFIG" ]; then
    echo "warning: no configuration at $CONFIG" >&2
    echo "  Mount a project configuration at /config/distill.yaml, or seed it with:" >&2
    echo "    cp /app/config.example.yaml /config/distill.yaml" >&2
    echo "  Add the domain pack at /config/domain. The server will start in setup mode." >&2
  fi
  if [ "$APPLY" -eq 1 ]; then
    exec distill-studio-server serve \
      -c "$CONFIG" --host "$HOST" --port "$PORT" --log-level "$LOG_LEVEL" --apply "$@"
  fi
  exec distill-studio-server serve \
    -c "$CONFIG" --host "$HOST" --port "$PORT" --log-level "$LOG_LEVEL" "$@"
}

case "${DISTILL_STUDIO_APPLY:-0}" in
  1 | true | TRUE | yes | YES) APPLY=1 ;;
  *) APPLY=0 ;;
esac

if [ "$#" -eq 0 ]; then
  serve
fi

case "$1" in
  serve)
    shift
    serve "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
