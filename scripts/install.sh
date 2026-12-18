#!/bin/sh
# Distill Studio one-line installer.
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/sparklumina/distill-studio/main/scripts/install.sh | sh
#
# What it does:
#   1. Checks that curl (or wget), tar, Node.js >= 18, npm and Python >= 3.10 exist.
#   2. Downloads the release assets for the pinned version straight from the
#      GitHub Release (no GitHub API call, so anonymous rate limits do not apply)
#      into $INSTALL_DIR/dist. Existing non-empty files are reused.
#   3. Creates (or reuses) a Python virtual environment at $INSTALL_DIR/venv and
#      installs both Python wheels into it.
#   4. Installs the CLI and Studio UI npm tarballs under $PREFIX (no sudo).
#   5. Writes $INSTALL_DIR/env.sh with the environment exports (Python path and
#      PATH covering the npm CLI and the venv console scripts) and prints the
#      next steps. It never edits your shell profile or rc files.
#
# Options:
#   --version <x.y.z>   Install another release version (default: 0.1.3).
#   --from-dir <dir>    Install from local release assets in <dir> instead of
#                       downloading (the five files named *-<version>*).
#   -h, --help          Print this help and exit 0.
#
# Environment overrides:
#   DISTILL_STUDIO_VERSION   Same as --version.
#   DISTILL_STUDIO_BASE_URL  Download base URL
#                            (default: https://github.com/sparklumina/distill-studio/releases/download).
#   DISTILL_STUDIO_HOME      Install root (default: $HOME/.local/share/distill-studio).
#   DISTILL_STUDIO_PREFIX    npm global prefix (default: $HOME/.local).
#   DISTILL_STUDIO_PYTHON    Python interpreter to use for the virtual environment.

set -eu

VERSION="0.1.3"
BASE="${DISTILL_STUDIO_BASE_URL:-https://github.com/sparklumina/distill-studio/releases/download}"
FROM_DIR=""
INSTALL_DIR="${DISTILL_STUDIO_HOME:-$HOME/.local/share/distill-studio}"
PREFIX="${DISTILL_STUDIO_PREFIX:-$HOME/.local}"
VENV="$INSTALL_DIR/venv"
DIST="$INSTALL_DIR/dist"

usage() {
  cat <<'EOF'
Distill Studio one-line installer.

Usage:
  curl -fsSL https://raw.githubusercontent.com/sparklumina/distill-studio/main/scripts/install.sh | sh
  sh scripts/install.sh [options]

What it does:
  1. Checks that curl (or wget), tar, Node.js >= 18, npm and Python >= 3.10 exist.
  2. Downloads the release assets for the pinned version straight from the
     GitHub Release (no GitHub API call, so anonymous rate limits do not apply)
     into $INSTALL_DIR/dist. Existing non-empty files are reused.
  3. Creates (or reuses) a Python virtual environment at $INSTALL_DIR/venv and
     installs both Python wheels into it.
  4. Installs the CLI and Studio UI npm tarballs under $PREFIX (no sudo).
  5. Writes $INSTALL_DIR/env.sh with the environment exports (Python path and
     PATH covering the npm CLI and the venv console scripts) and prints the
     next steps. It never edits your shell profile or rc files.

Options:
  --version <x.y.z>   Install another release version (default: 0.1.3).
  --from-dir <dir>    Install from local release assets in <dir> instead of
                      downloading (the five files named *-<version>*).
  -h, --help          Print this help and exit 0.

Environment overrides:
  DISTILL_STUDIO_VERSION   Same as --version.
  DISTILL_STUDIO_BASE_URL  Download base URL
                           (default: https://github.com/sparklumina/distill-studio/releases/download).
  DISTILL_STUDIO_HOME      Install root (default: $HOME/.local/share/distill-studio).
  DISTILL_STUDIO_PREFIX    npm global prefix (default: $HOME/.local).
  DISTILL_STUDIO_PYTHON    Python interpreter to use for the virtual environment.
EOF
}

say() {
  printf '%s\n' "$1"
}

err() {
  printf 'install.sh: %s\n' "$1" >&2
}

die() {
  err "$1"
  exit 1
}

need_value() {
  # need_value <option> <remaining-arg-count>
  if [ "$2" -lt 2 ]; then
    err "$1 needs a value"
    exit 2
  fi
}

while [ $# -gt 0 ]; do
  case "$1" in
    -h | --help)
      usage
      exit 0
      ;;
    --version)
      need_value "$1" $#
      if [ -n "${2:-}" ]; then VERSION=${2#v}; fi
      shift 2
      ;;
    --version=*)
      VERSION=${1#--version=}
      VERSION=${VERSION#v}
      shift
      ;;
    --from-dir)
      need_value "$1" $#
      FROM_DIR=${2:-}
      shift 2
      ;;
    --from-dir=*)
      FROM_DIR=${1#--from-dir=}
      shift
      ;;
    *)
      err "unknown argument: $1"
      say "Run with --help to see the supported options." >&2
      exit 2
      ;;
  esac
done

if [ -n "${DISTILL_STUDIO_VERSION:-}" ]; then
  VERSION=${DISTILL_STUDIO_VERSION#v}
fi

if [ -z "$VERSION" ]; then
  die "--version needs a value"
fi

ASSET_PIPELINE="distill_studio_pipeline-${VERSION}-py3-none-any.whl"
ASSET_SERVER="distill_studio_server-${VERSION}-py3-none-any.whl"
ASSET_CLI="distill-studio-${VERSION}.tgz"
ASSET_WEB="sparklumina-distill-studio-${VERSION}.tgz"
ASSET_CREATE="create-distill-studio-${VERSION}.tgz"

say "Distill Studio installer (version ${VERSION})"

# --- dependency probes ------------------------------------------------------

if command -v curl >/dev/null 2>&1; then
  DOWNLOADER=curl
elif command -v wget >/dev/null 2>&1; then
  DOWNLOADER=wget
else
  die "curl or wget is required to download the release assets. Install curl (macOS and most Linux systems ship it) and re-run."
fi

if ! command -v tar >/dev/null 2>&1; then
  die "tar is required to unpack the npm tarballs. Install tar and re-run."
fi

if ! command -v node >/dev/null 2>&1; then
  die "Node.js 18 or newer is required (the CLI and Studio UI are Node packages). Install it from https://nodejs.org/ and re-run."
fi

NODE_VERSION=$(node -v 2>/dev/null || true)
NODE_MAJOR=${NODE_VERSION#v}
NODE_MAJOR=${NODE_MAJOR%%.*}
case "$NODE_MAJOR" in
  '' | *[!0-9]*) NODE_MAJOR=0 ;;
esac
if [ "$NODE_MAJOR" -lt 18 ]; then
  die "Node.js 18 or newer is required, but node ${NODE_VERSION:-unknown} was found. Install Node 18+ from https://nodejs.org/ and re-run."
fi

if ! command -v npm >/dev/null 2>&1; then
  die "npm is required (it ships with Node.js). Install Node.js 18+ from https://nodejs.org/ and re-run."
fi

python_is_new() {
  # python_is_new <interpreter> -> 0 when it runs and is >= 3.10
  [ -x "$1" ] || return 1
  "$1" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1
}

python_version_of() {
  "$1" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null || true
}

PYTHON=""
OLD_PYTHON=""

if [ -n "${DISTILL_STUDIO_PYTHON:-}" ]; then
  RESOLVED_PY=$(command -v "$DISTILL_STUDIO_PYTHON" 2>/dev/null || true)
  if [ -z "$RESOLVED_PY" ] && [ -x "$DISTILL_STUDIO_PYTHON" ]; then
    RESOLVED_PY="$DISTILL_STUDIO_PYTHON"
  fi
  if [ -n "$RESOLVED_PY" ] && python_is_new "$RESOLVED_PY"; then
    PYTHON="$RESOLVED_PY"
  else
    FOUND_VER=""
    if [ -n "$RESOLVED_PY" ]; then FOUND_VER=$(python_version_of "$RESOLVED_PY"); fi
    if [ -n "$FOUND_VER" ]; then
      FOUND_DESC="points at ${DISTILL_STUDIO_PYTHON} (Python ${FOUND_VER})"
    else
      FOUND_DESC="points at ${DISTILL_STUDIO_PYTHON}, which cannot be run"
    fi
    die "DISTILL_STUDIO_PYTHON ${FOUND_DESC}, but Python 3.10 or newer is required. Install Python 3.10+ from https://www.python.org/downloads/ or run 'brew install python@3.12', then set DISTILL_STUDIO_PYTHON to that interpreter and re-run."
  fi
fi

if [ -z "$PYTHON" ]; then
  for candidate in python3.13 python3.12 python3.11 python3.10 python3 python \
    /opt/homebrew/bin/python3 /usr/local/bin/python3 "$HOME/.pyenv/shims/python3"; do
    if command -v "$candidate" >/dev/null 2>&1 || [ -x "$candidate" ]; then
      resolved=$(command -v "$candidate" 2>/dev/null || printf '%s' "$candidate")
      if python_is_new "$resolved"; then
        PYTHON="$resolved"
        break
      fi
      if [ -z "$OLD_PYTHON" ]; then
        OLD_PYTHON="$resolved"
      fi
    fi
  done
fi

if [ -z "$PYTHON" ]; then
  FOUND_VER=""
  if [ -n "$OLD_PYTHON" ]; then
    FOUND_VER=$(python_version_of "$OLD_PYTHON")
    err "Found Python ${FOUND_VER:-unknown} at ${OLD_PYTHON}, but Distill Studio needs Python 3.10 or newer."
  else
    err "No Python interpreter was found, and Distill Studio needs Python 3.10 or newer."
  fi
  err "Install Python 3.10+ from https://www.python.org/downloads/ or run 'brew install python@3.12',"
  err "then confirm 'python3 --version' reports 3.10 or newer and re-run this installer."
  err "To pin a specific interpreter: export DISTILL_STUDIO_PYTHON=/path/to/python3.10"
  exit 1
fi

say "  node:   $NODE_VERSION"
say "  python: $(python_version_of "$PYTHON") ($PYTHON)"

# --- download the release assets -------------------------------------------

mkdir -p "$DIST"

ASSETS="$ASSET_PIPELINE $ASSET_SERVER $ASSET_CLI $ASSET_WEB $ASSET_CREATE"

asset_source() {
  # asset_source <asset-name> -> where to read it from
  if [ -n "$FROM_DIR" ]; then
    printf '%s/%s' "$FROM_DIR" "$1"
  else
    printf '%s/v%s/%s' "${BASE%/}" "$VERSION" "$1"
  fi
}

fetch_asset() {
  # fetch_asset <asset-name>
  asset=$1
  target="$DIST/$asset"
  if [ -s "$target" ]; then
    say "  cached: $asset"
    return 0
  fi
  source_url=$(asset_source "$asset")
  tmp="$target.partial"
  rm -f "$tmp"
  say "  fetch:  $asset"
  if [ -n "$FROM_DIR" ]; then
    if [ ! -f "$source_url" ]; then
      err "missing local asset: $source_url"
      return 1
    fi
    cp "$source_url" "$tmp"
  elif [ "$DOWNLOADER" = "curl" ]; then
    curl -fsSL --retry 3 --retry-delay 2 -o "$tmp" "$source_url"
  else
    wget -qO "$tmp" "$source_url"
  fi
  if [ ! -s "$tmp" ]; then
    err "download failed or empty: $source_url"
    rm -f "$tmp"
    return 1
  fi
  mv "$tmp" "$target"
}

say ""
say "Downloading release assets for v${VERSION}"
if [ -n "$FROM_DIR" ]; then
  say "  from: $FROM_DIR"
else
  say "  from: ${BASE%/}/v${VERSION}/"
fi
for asset in $ASSETS; do
  if ! fetch_asset "$asset"; then
    die "Could not fetch ${asset}. Check your network connection (or pass --from-dir with the release files) and re-run."
  fi
done

# --- Python virtual environment --------------------------------------------

say ""
if [ -x "$VENV/bin/python" ]; then
  say "Reusing Python virtual environment at $VENV"
else
  say "Creating Python virtual environment at $VENV"
  mkdir -p "$INSTALL_DIR"
  "$PYTHON" -m venv "$VENV" || die "Could not create a virtual environment with $PYTHON. Install the 'venv' module (on Debian/Ubuntu: apt install python3-venv) and re-run."
fi

say "Installing Python wheels"
"$VENV/bin/python" -m pip install --quiet --upgrade pip >/dev/null 2>&1 || true
if ! "$VENV/bin/python" -m pip install "$DIST/$ASSET_PIPELINE" "$DIST/$ASSET_SERVER"; then
  die "pip could not install the Python wheels from $DIST. Check the output above and re-run."
fi

# --- npm packages -----------------------------------------------------------

say "Installing CLI and Studio UI (npm prefix: $PREFIX)"
mkdir -p "$PREFIX"
if ! npm install -g --prefix "$PREFIX" "$DIST/$ASSET_CLI" "$DIST/$ASSET_WEB"; then
  die "npm could not install the CLI and Studio UI tarballs. Check the output above and re-run."
fi

# --- env file and next steps ------------------------------------------------

ENV_FILE="$INSTALL_DIR/env.sh"
cat >"$ENV_FILE" <<EOF
# Distill Studio environment (written by scripts/install.sh)
export DISTILL_STUDIO_PYTHON="$VENV/bin/python"
# $PREFIX/bin holds the npm distill-studio CLI; $VENV/bin holds the
# distill-studio-gateway and distill-studio-server console scripts.
export PATH="$PREFIX/bin:$VENV/bin:\$PATH"
EOF

if [ ! -x "$PREFIX/bin/distill-studio" ]; then
  die "The CLI was installed but $PREFIX/bin/distill-studio is missing. Check the npm output above and re-run."
fi

if [ ! -x "$VENV/bin/distill-studio-gateway" ]; then
  die "The Python wheels were installed but $VENV/bin/distill-studio-gateway is missing. Check the pip output above and re-run."
fi

INSTALLED=$(
  DISTILL_STUDIO_PYTHON="$VENV/bin/python" "$PREFIX/bin/distill-studio" --version 2>/dev/null || true
)
if [ "$INSTALLED" != "$VERSION" ]; then
  err "Post-install check failed: expected distill-studio --version to print ${VERSION}, got '${INSTALLED:-nothing}'."
  err "Try: DISTILL_STUDIO_PYTHON=\"$VENV/bin/python\" \"$PREFIX/bin/distill-studio\" doctor"
  exit 1
fi

say ""
say "Distill Studio ${VERSION} is installed."
say "  CLI:    $PREFIX/bin/distill-studio"
say "  Python: $VENV/bin/python"
say ""
say "Next steps — run these in your shell (or: . \"$ENV_FILE\"):"
say "  export DISTILL_STUDIO_PYTHON=\"$VENV/bin/python\""
say "  export PATH=\"$PREFIX/bin:$VENV/bin:\$PATH\""
say ""
say "Then try:"
say "  distill-studio doctor"
say "  distill-studio init my-studio --template toy-nlu"
say "  cd my-studio && distill-studio validate && distill-studio data freeze --name toy-nlu-v1 --source template:toy-nlu && distill-studio run --json"
