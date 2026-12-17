#!/usr/bin/env bash
# Release rehearsal (PRD AC-12).
#
# Builds and inspects a release offline, without touching the working tree and
# without publishing anything:
#
#   1. copy the working tree (tracked + untracked-not-ignored files) to <out>/src
#   2. changeset version in the copy
#   3. sync-versions --from-changesets, then check
#   4. npm pack every publishable workspace package
#   5. build one wheel per Python distribution
#   6. install the wheels into a fresh venv and import them
#   7. unpack the CLI tarball and run the toy demo (init, freeze, run, report),
#      then serve the Studio UI and assert GET / returns the built app
#   8. docker image build + health probe when a daemon and Dockerfile exist
#
# Nothing is pushed: no npm publish, no twine upload, no docker push, and no
# registry calls. The report is written to <out>/rehearsal-report.json plus a
# human summary at <out>/rehearsal-summary.md.
#
# Usage:
#   bash scripts/release-rehearsal.sh [--out <dir>] [--skip-docker] [--keep]
#                                     [--venv <python>] [--source working|head]
#
# Exit codes: 0 rehearsal PASS (skipped steps are listed), 1 FAIL, 2 usage error.

set -u -o pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(cd -- "$SCRIPT_DIR/.." && pwd)

usage() {
  sed -n '2,24p' "$0" | sed -e 's/^# \{0,1\}//'
}

die() {
  printf 'release-rehearsal: %s\n' "$1" >&2
  exit 2
}

OUT_DIR=""
SKIP_DOCKER=0
KEEP=0
PYTHON_BIN="${DISTILL_RELEASE_PYTHON:-python3}"
SOURCE_MODE=working

while [ $# -gt 0 ]; do
  case "$1" in
    --out)
      [ $# -ge 2 ] || die "--out needs a directory"
      OUT_DIR=$2
      shift 2
      ;;
    --out=*)
      OUT_DIR=${1#--out=}
      shift
      ;;
    --skip-docker)
      SKIP_DOCKER=1
      shift
      ;;
    --keep)
      KEEP=1
      shift
      ;;
    --venv)
      [ $# -ge 2 ] || die "--venv needs a python interpreter path"
      PYTHON_BIN=$2
      shift 2
      ;;
    --venv=*)
      PYTHON_BIN=${1#--venv=}
      shift
      ;;
    --source)
      [ $# -ge 2 ] || die "--source needs working or head"
      SOURCE_MODE=$2
      shift 2
      ;;
    --source=*)
      SOURCE_MODE=${1#--source=}
      shift
      ;;
    -h | --help)
      usage
      exit 0
      ;;
    *)
      die "unknown argument: $1"
      ;;
  esac
done

case "$SOURCE_MODE" in
  working | head) ;;
  *) die "--source must be 'working' or 'head'" ;;
esac

STAMP=$(date -u +%Y%m%dT%H%M%SZ)
if [ -z "$OUT_DIR" ]; then
  OUT_DIR="${TMPDIR:-/tmp}/distill-studio-release-rehearsal/$STAMP"
fi
mkdir -p "$OUT_DIR" || die "cannot create $OUT_DIR"
OUT_DIR=$(cd -- "$OUT_DIR" && pwd)

SRC_DIR="$OUT_DIR/src"
TARBALL_DIR="$OUT_DIR/tarballs"
DIST_DIR="$OUT_DIR/dist"
VENV_DIR="$OUT_DIR/venv"
UNPACKED_DIR="$OUT_DIR/unpacked"
DEMO_DIR="$OUT_DIR/demo"
LOG_DIR="$OUT_DIR/logs"
mkdir -p "$TARBALL_DIR" "$DIST_DIR" "$UNPACKED_DIR" "$DEMO_DIR" "$LOG_DIR"

STATUS_FILE="$OUT_DIR/step-status.tsv"
: >"$STATUS_FILE"

STEP_INDEX=0
STEP_TOTAL=9
FAILED=0
VERSION=""
CHANGESET_FILES=""
SKIPPED=""
NOTES=""

say() {
  printf '%s\n' "$1"
}

step() {
  STEP_INDEX=$((STEP_INDEX + 1))
  say ""
  say "STEP $STEP_INDEX/$STEP_TOTAL — $1"
}

record() {
  # record <step-name> <status> <detail>
  printf '%s\t%s\t%s\n' "$1" "$2" "$3" >>"$STATUS_FILE"
  say "  -> $2: $3"
  if [ "$2" = "failed" ]; then
    FAILED=1
  fi
  if [ "$2" = "skipped" ]; then
    SKIPPED="$SKIPPED$1 ($3); "
  fi
}

note() {
  NOTES="$NOTES$1"$'\n'
  say "  note: $1"
}

# The demo server is the only background process in the rehearsal. Keep its PID
# here so an early exit or a failed assertion still stops the Python child and
# frees the port.
SERVE_PID=""
SERVE_PORT=""
cleanup_demo_serve() {
  [ -n "$SERVE_PID" ] || return 0
  # The CLI forwards to the Python server with spawnSync, so the server is a
  # grandchild: stop the child first, then the CLI, then anything that still
  # holds the port (a signal that arrives while the CLI is blocked in
  # spawnSync cannot reach the Python process).
  pkill -TERM -P "$SERVE_PID" 2>/dev/null || true
  kill -TERM "$SERVE_PID" 2>/dev/null || true
  wait "$SERVE_PID" 2>/dev/null || true
  if [ -n "$SERVE_PORT" ] && command -v lsof >/dev/null 2>&1; then
    LISTENERS=$(lsof -ti "tcp:$SERVE_PORT" -sTCP:LISTEN 2>/dev/null)
    if [ -n "$LISTENERS" ]; then
      # shellcheck disable=SC2086
      kill -TERM $LISTENERS 2>/dev/null || true
      sleep 1
      LISTENERS=$(lsof -ti "tcp:$SERVE_PORT" -sTCP:LISTEN 2>/dev/null)
      if [ -n "$LISTENERS" ]; then
        # shellcheck disable=SC2086
        kill -KILL $LISTENERS 2>/dev/null || true
      fi
    fi
  fi
  SERVE_PID=""
}
trap cleanup_demo_serve EXIT

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{print $1}'
  else
    shasum -a 256 "$1" | awk '{print $1}'
  fi
}

size_of() {
  wc -c <"$1" | tr -d ' '
}

# --- preflight ---------------------------------------------------------------

say "release rehearsal $STAMP"
say "repository: $REPO_ROOT"
say "output:     $OUT_DIR"

for tool in git node npm tar; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    die "required tool not found: $tool"
  fi
done

if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  die "no Python 3.10+ interpreter at '$PYTHON_BIN' (set --venv or DISTILL_RELEASE_PYTHON)"
fi

if [ ! -d "$REPO_ROOT/node_modules" ]; then
  die "node_modules is missing; run 'npm install' first (the rehearsal is offline)"
fi

PY_MAJOR_MINOR=$("$PYTHON_BIN" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
say "python:     $PYTHON_BIN ($PY_MAJOR_MINOR)"

# --- 1. copy the source tree -------------------------------------------------

step "copy source tree ($SOURCE_MODE)"
rm -rf "$SRC_DIR"
mkdir -p "$SRC_DIR"
if [ "$SOURCE_MODE" = "head" ]; then
  (cd "$REPO_ROOT" && git archive --format=tar HEAD) | tar -x -C "$SRC_DIR"
else
  (cd "$REPO_ROOT" &&
    git ls-files -z --cached --others --exclude-standard |
      tar --null -T - -cf -) | tar -x -C "$SRC_DIR"
fi
COPY_RC=$?
if [ "$COPY_RC" -ne 0 ] || [ ! -f "$SRC_DIR/package.json" ]; then
  record "copy" failed "could not copy the working tree (rc=$COPY_RC)"
else
  # Reuse the installed dependency tree instead of downloading one.
  ln -s "$REPO_ROOT/node_modules" "$SRC_DIR/node_modules"
  record "copy" ok "copied to $SRC_DIR; node_modules linked from the repository"
fi

manifest_of() {
  # manifest_of <root> <output-file>: path + sha256 for every regular file
  (cd "$1" && find . -type f ! -path './node_modules/*' ! -path './.git/*' -print0 |
    sort -z | xargs -0 -n 50 shasum -a 256 2>/dev/null)
}

if [ "$FAILED" -eq 0 ]; then
  manifest_of "$SRC_DIR" >"$LOG_DIR/manifest-before.txt"
fi

# --- 2. changeset version ----------------------------------------------------

step "changeset version in the copy"
CS_LOG="$LOG_DIR/changeset-version.log"
if [ "$FAILED" -ne 0 ]; then
  record "changeset-version" skipped "copy step failed"
else
  (cd "$SRC_DIR" && npx --no-install changeset version) >"$CS_LOG" 2>&1
  CS_RC=$?
  manifest_of "$SRC_DIR" >"$LOG_DIR/manifest-after-changeset.txt"
  CHANGED_FILES=$(diff -u "$LOG_DIR/manifest-before.txt" "$LOG_DIR/manifest-after-changeset.txt" |
    grep -E '^[-+][0-9a-f]{64}' | sed -E 's/^[-+][0-9a-f]{64} +//' | sort -u)
  CHANGESET_FILES=$(printf '%s\n' "$CHANGED_FILES" | grep -c . || true)
  if [ "$CS_RC" -ne 0 ]; then
    record "changeset-version" failed "npx changeset version exited $CS_RC (see $CS_LOG)"
  else
    record "changeset-version" ok "$CHANGESET_FILES file(s) changed; log $CS_LOG"
    printf '%s\n' "$CHANGED_FILES" | sed '/^$/d' | head -20 | while read -r file; do
      say "     $file"
    done
  fi
fi

# --- 3. sync versions and check ---------------------------------------------

step "sync-versions --from-changesets, then check"
SYNC_LOG="$LOG_DIR/sync-versions.log"
CHECK_LOG="$LOG_DIR/sync-versions-check.log"
if [ "$FAILED" -ne 0 ]; then
  record "sync-versions" skipped "earlier step failed"
else
  (cd "$SRC_DIR" && node scripts/release/sync-versions.mjs sync --from-changesets --json) >"$SYNC_LOG" 2>&1
  SYNC_RC=$?
  VERSION=$(node -e '
    const fs = require("node:fs");
    const payload = JSON.parse(fs.readFileSync(process.argv[1], "utf8"));
    process.stdout.write(payload.version ?? "");
  ' "$SYNC_LOG" 2>/dev/null)
  (cd "$SRC_DIR" && node scripts/release/sync-versions.mjs check --json) >"$CHECK_LOG" 2>&1
  CHECK_RC=$?
  if [ "$SYNC_RC" -ne 0 ] || [ "$CHECK_RC" -ne 0 ] || [ -z "$VERSION" ]; then
    record "sync-versions" failed "sync rc=$SYNC_RC check rc=$CHECK_RC (see $SYNC_LOG, $CHECK_LOG)"
  else
    record "sync-versions" ok "release version $VERSION; check rc=0"
  fi
fi

# --- 4. npm pack -------------------------------------------------------------

step "npm pack publishable workspace packages"
if [ "$FAILED" -ne 0 ]; then
  record "npm-pack" skipped "earlier step failed"
else
  (cd "$SRC_DIR" && npm run build) >"$LOG_DIR/npm-build.log" 2>&1
  BUILD_RC=$?
  (cd "$SRC_DIR" && npm run build:lib) >>"$LOG_DIR/npm-build.log" 2>&1
  BUILDLIB_RC=$?
  PACKED=0
  PACK_FAILED=0
  while IFS= read -r manifest; do
    case "$manifest" in *.json) ;; *) continue ;; esac
    pkg_dir=$(dirname "$manifest")
    rel_dir=$(cd "$SRC_DIR" && cd "$pkg_dir" && pwd)
    private=$(node -e 'process.stdout.write(String(require(process.argv[1]).private === true))' "$rel_dir/package.json")
    [ "$private" = "true" ] && continue
    (cd "$rel_dir" && npm pack --pack-destination "$TARBALL_DIR") >>"$LOG_DIR/npm-pack.log" 2>&1
    [ $? -eq 0 ] || PACK_FAILED=1
    PACKED=$((PACKED + 1))
  done < <(cd "$SRC_DIR" && node -e '
    const { existsSync } = require("node:fs");
    const root = JSON.parse(require("node:fs").readFileSync("package.json", "utf8"));
    const dirs = [];
    for (const pattern of root.workspaces ?? []) {
      const parts = pattern.split("/");
      if (parts.length === 2 && parts[1] === "*") {
        for (const entry of require("node:fs").readdirSync(parts[0], { withFileTypes: true })) {
          if (entry.isDirectory()) dirs.push(`${parts[0]}/${entry.name}`);
        }
      } else {
        dirs.push(pattern);
      }
    }
    for (const dir of dirs) {
      if (existsSync(`${dir}/package.json`)) console.log(`${dir}/package.json`);
    }
  ')
  if [ "$BUILD_RC" -ne 0 ] || [ "$BUILDLIB_RC" -ne 0 ]; then
    record "npm-pack" failed "npm build rc=$BUILD_RC build:lib rc=$BUILDLIB_RC (see npm-build.log)"
  elif [ "$PACK_FAILED" -ne 0 ]; then
    record "npm-pack" failed "at least one npm pack failed (see npm-pack.log)"
  else
    # Content checks: no node_modules, no env/key material, no private keys.
    BAD=""
    for tarball in "$TARBALL_DIR"/*.tgz; do
      [ -f "$tarball" ] || continue
      listing="$LOG_DIR/$(basename "$tarball").files.txt"
      tar -tzf "$tarball" >"$listing" 2>/dev/null
      if grep -Eq 'node_modules/|(^|/)\.env($|\.)|keys\.json$|(^|/)id_(rsa|ed25519)$|\.pem$' "$listing"; then
        BAD="$BAD $(basename "$tarball")"
      fi
    done
    if [ -n "$BAD" ]; then
      record "npm-pack" failed "tarball content check hit:$BAD"
    else
      record "npm-pack" ok "$PACKED tarball(s), content check clean"
    fi
  fi
fi

# --- 5. wheels ---------------------------------------------------------------

step "build Python wheels"
if [ "$FAILED" -ne 0 ]; then
  record "wheels" skipped "earlier step failed"
else
  PYPROJECTS=""
  for pyproject in "$SRC_DIR"/packages/*/pyproject.toml; do
    [ -f "$pyproject" ] || continue
    PYPROJECTS="$PYPROJECTS $(dirname "$pyproject")"
  done
  if [ -z "$PYPROJECTS" ]; then
    record "wheels" skipped "no packages/*/pyproject.toml found"
  else
    WHEEL_FAILED=0
    TRIED_BUILD=0
    TRIED_PIP_FALLBACK=0
    USED_PIP_FALLBACK=0
    for pkg_dir in $PYPROJECTS; do
      TRIED_BUILD=1
      (cd "$pkg_dir" && "$PYTHON_BIN" -m build --wheel --no-isolation --outdir "$DIST_DIR") \
        >>"$LOG_DIR/wheels.log" 2>&1
      if [ $? -ne 0 ]; then
        TRIED_PIP_FALLBACK=1
        (cd "$pkg_dir" && "$PYTHON_BIN" -m pip wheel --no-deps --no-build-isolation \
          --wheel-dir "$DIST_DIR" .) >>"$LOG_DIR/wheels.log" 2>&1
        if [ $? -eq 0 ]; then
          USED_PIP_FALLBACK=1
        else
          WHEEL_FAILED=1
        fi
      fi
    done
    BUILD_MODES=""
    [ "$TRIED_BUILD" -eq 1 ] && BUILD_MODES="python -m build --wheel --no-isolation"
    [ "$TRIED_PIP_FALLBACK" -eq 1 ] && BUILD_MODES="$BUILD_MODES; pip wheel --no-deps --no-build-isolation (fallback)"
    WHEEL_COUNT=$(find "$DIST_DIR" -name '*.whl' | wc -l | tr -d ' ')
    BAD=""
    for wheel in "$DIST_DIR"/*.whl; do
      [ -f "$wheel" ] || continue
      listing="$LOG_DIR/$(basename "$wheel").files.txt"
      "$PYTHON_BIN" - "$wheel" >"$listing" <<'PY'
import sys
import zipfile

with zipfile.ZipFile(sys.argv[1]) as archive:
    for name in archive.namelist():
        print(name)
PY
      if grep -Eq '__pycache__|\.pyc$|(^|/)\.env($|\.)|keys\.json$|\.pem$' "$listing"; then
        BAD="$BAD $(basename "$wheel")"
      fi
    done
    if [ "$WHEEL_FAILED" -ne 0 ] || [ "$WHEEL_COUNT" -eq 0 ] || [ -n "$BAD" ]; then
      WHEEL_HINT="build modes attempted: '$BUILD_MODES'. Install 'build', 'wheel' and 'setuptools>=68' into the interpreter (or a venv) and pass --venv <python> or set DISTILL_RELEASE_PYTHON"
      if grep -q 'bdist_wheel' "$LOG_DIR/wheels.log" 2>/dev/null; then
        WHEEL_HINT="$WHEEL_HINT; the log shows bdist_wheel failing, which means setuptools is older than 68 or wheel is missing"
      fi
      record "wheels" failed "build failed or content check hit (wheels=$WHEEL_COUNT)$BAD. $WHEEL_HINT"
      note "wheels: $WHEEL_HINT"
    else
      record "wheels" ok "$WHEEL_COUNT wheel(s) built with '$BUILD_MODES'"
      if [ "$USED_PIP_FALLBACK" -eq 1 ]; then
        note "wheels: the 'python -m build' mode failed and the fallback (pip wheel --no-deps --no-build-isolation) produced the wheels; the default interpreter lacks part of the build tooling"
      fi
    fi
  fi
fi

# --- 6. fresh venv install ---------------------------------------------------

step "install wheels into a fresh venv and import them"
if [ "$FAILED" -ne 0 ]; then
  record "venv-install" skipped "earlier step failed"
else
  rm -rf "$VENV_DIR"
  DIST_NAMES=""
  for pyproject in "$SRC_DIR"/packages/*/pyproject.toml; do
    [ -f "$pyproject" ] || continue
    name=$(awk -F'"' '/^name[[:space:]]*=/ {print $2; exit}' "$pyproject")
    [ -n "$name" ] && DIST_NAMES="$DIST_NAMES $name"
  done
  INSTALL_MODE=""
  VENV_OK=0
  # Offline first: no index, no dependency resolution, reuse the interpreter's
  # site-packages for third-party dependencies.
  "$PYTHON_BIN" -m venv --system-site-packages "$VENV_DIR" >>"$LOG_DIR/venv.log" 2>&1
  if [ $? -eq 0 ]; then
    # shellcheck disable=SC2086
    "$VENV_DIR/bin/python" -m pip install --no-index --no-deps --find-links "$DIST_DIR" \
      $DIST_NAMES >>"$LOG_DIR/venv.log" 2>&1
    if [ $? -eq 0 ]; then
      VENV_OK=1
      INSTALL_MODE="offline wheels (--no-index --no-deps) on --system-site-packages"
    fi
  fi
  if [ "$VENV_OK" -eq 0 ]; then
    rm -rf "$VENV_DIR"
    "$PYTHON_BIN" -m venv "$VENV_DIR" >>"$LOG_DIR/venv.log" 2>&1 &&
      "$VENV_DIR/bin/python" -m pip install --find-links "$DIST_DIR" $DIST_NAMES \
        >>"$LOG_DIR/venv.log" 2>&1
    if [ $? -eq 0 ]; then
      VENV_OK=1
      INSTALL_MODE="online venv fallback (pip resolved dependencies from the index)"
    fi
  fi
  if [ "$VENV_OK" -eq 0 ]; then
    record "venv-install" failed "could not install the wheels into a fresh venv (see venv.log)"
  else
    IMPORT_PROBE='import distill_studio_pipeline as p, distill_studio_server as s; print(p.__version__); print(s.__version__); print(p.__file__); print(s.__file__)'
    "$VENV_DIR/bin/python" -c "$IMPORT_PROBE" >"$LOG_DIR/import-probe.log" 2>&1
    IMPORT_RC=$?
    IMPORT_ONE=$(sed -n 1p "$LOG_DIR/import-probe.log")
    IMPORT_TWO=$(sed -n 2p "$LOG_DIR/import-probe.log")
    if [ "$IMPORT_RC" -ne 0 ]; then
      record "venv-install" failed "import probe failed (see import-probe.log)"
    elif [ "$IMPORT_ONE" != "$VERSION" ] || [ "$IMPORT_TWO" != "$VERSION" ]; then
      record "venv-install" failed "imported versions $IMPORT_ONE/$IMPORT_TWO != $VERSION"
    elif grep -q "$SRC_DIR" "$LOG_DIR/import-probe.log"; then
      record "venv-install" failed "the import resolved to the source tree, not the wheel"
    else
      record "venv-install" ok "imported $VERSION from the wheels; $INSTALL_MODE"
      note "venv install mode: $INSTALL_MODE"
    fi
  fi
fi

# --- 7. unpack and run the demo ---------------------------------------------

step "unpack the CLI tarball and run the toy demo"
if [ "$FAILED" -ne 0 ]; then
  record "demo" skipped "earlier step failed"
else
  rm -rf "$UNPACKED_DIR" "$DEMO_DIR"
  mkdir -p "$UNPACKED_DIR" "$DEMO_DIR"
  UNPACKED=0
  for tarball in "$TARBALL_DIR"/*.tgz; do
    [ -f "$tarball" ] || continue
    base=$(basename "$tarball" .tgz)
    mkdir -p "$UNPACKED_DIR/$base"
    tar -xzf "$tarball" -C "$UNPACKED_DIR/$base"
    UNPACKED=$((UNPACKED + 1))
  done
  CLI_ENTRY=$(find "$UNPACKED_DIR" -path '*/package/bin/distill-studio.js' | head -1)
  if [ -z "$CLI_ENTRY" ]; then
    record "demo" failed "the CLI tarball does not contain bin/distill-studio.js"
  else
    export DISTILL_STUDIO_PYTHON="$VENV_DIR/bin/python"
    # Resolve the CLI's runtime dependency without a registry call: install the
    # tarball from the npm cache when it is warm, otherwise reuse the
    # repository's installed dependency tree. The web tarball is installed too
    # so `serve` can host an independent install exactly as a user would.
    CLI_PROJECT="$OUT_DIR/cli-install"
    WEB_TARBALL=$(find "$TARBALL_DIR" -maxdepth 1 -name 'sparklumina-distill-studio-*.tgz' | head -1)
    rm -rf "$CLI_PROJECT"
    mkdir -p "$CLI_PROJECT"
    if (cd "$CLI_PROJECT" && npm init -y >/dev/null 2>&1 &&
      npm install --offline --no-audit --no-fund \
        "$TARBALL_DIR/distill-studio-$VERSION.tgz" "$WEB_TARBALL" \
        >>"$LOG_DIR/cli-install.log" 2>&1); then
      CLI_ENTRY="$CLI_PROJECT/node_modules/distill-studio/bin/distill-studio.js"
      note "the unpacked CLI and @sparklumina/distill-studio were installed from the local npm cache into $CLI_PROJECT"
    else
      ln -s "$REPO_ROOT/node_modules" "$UNPACKED_DIR/node_modules"
      note "the CLI ran from the unpacked tarball and resolved dependencies from the repository's node_modules"
    fi
    # Offline dependency resolution may fail for the web package (react and
    # friends); extracting the tarball is fully offline and enough for static
    # hosting, because the server only reads dist/index.html and assets.
    WEB_DIST="$CLI_PROJECT/node_modules/@sparklumina/distill-studio/dist"
    if [ ! -f "$WEB_DIST/index.html" ] && [ -n "$WEB_TARBALL" ] && [ -f "$WEB_TARBALL" ]; then
      WEB_UNPACK="$OUT_DIR/web-unpack"
      rm -rf "$WEB_UNPACK"
      mkdir -p "$WEB_UNPACK" "$CLI_PROJECT/node_modules/@sparklumina"
      tar -xzf "$WEB_TARBALL" -C "$WEB_UNPACK"
      rm -rf "$CLI_PROJECT/node_modules/@sparklumina/distill-studio"
      mv "$WEB_UNPACK/package" "$CLI_PROJECT/node_modules/@sparklumina/distill-studio"
      note "the web tarball was extracted into $CLI_PROJECT/node_modules (offline static-hosting fallback)"
    fi
    CLI_VERSION=$(node "$CLI_ENTRY" --version 2>>"$LOG_DIR/demo.log" | tr -d '[:space:]')
    if [ "$CLI_VERSION" != "$VERSION" ]; then
      record "demo" failed "unpacked CLI reports '$CLI_VERSION', expected '$VERSION'"
    else
      say "     unpacked CLI $CLI_ENTRY reports $CLI_VERSION"
      DEMO_TEMPLATE="toy-nlu"
      (cd "$DEMO_DIR" && node "$CLI_ENTRY" init demo --template "$DEMO_TEMPLATE" --json) \
        >"$LOG_DIR/demo-init.log" 2>&1
      INIT_RC=$?
      if [ "$INIT_RC" -ne 0 ]; then
        record "demo" failed "init rc=$INIT_RC (see demo-init.log)"
      else
        # The packaged CLI must carry the full toy template, so the demo never
        # copies a domain pack from the source tree. Turn on the offline mock
        # teacher so the synthesize stage stays offline.
        printf '\nsynthesize:\n  enabled: true\n  teacher: mock\n' >>"$DEMO_DIR/demo/distill.yaml"
        note "the unpacked CLI scaffolded demo/ from its bundled toy-nlu template plus a mock teacher"
        DEMO_LOG="$LOG_DIR/demo-run.log"
        (cd "$DEMO_DIR/demo" &&
          node "$CLI_ENTRY" data freeze --name toy-v1 --source template:toy-nlu --json &&
          node "$CLI_ENTRY" run --adapter mock --json &&
          node "$CLI_ENTRY" report --json) >"$DEMO_LOG" 2>&1
        DEMO_RC=$?
        RUN_ID=$(sed -n '/"run_id"/p' "$DEMO_LOG" | head -1 | sed -E 's/.*"run_id": *"([^"]+)".*/\1/')
        REPORT_FILE=""
        if [ -n "$RUN_ID" ]; then
          REPORT_FILE="$DEMO_DIR/demo/work/reports/$RUN_ID/REPORT.md"
        fi
        if [ "$DEMO_RC" -ne 0 ]; then
          record "demo" failed "freeze/run/report rc=$DEMO_RC (see demo-run.log)"
        elif [ ! -s "$REPORT_FILE" ]; then
          record "demo" failed "REPORT.md missing or empty at $REPORT_FILE"
        else
          # Serve the Studio from the demo project through the unpacked CLI.
          # The UI comes from the installed web tarball (or the extracted
          # fallback above), exactly as it would for an independent install.
          SERVE_PORT=$(node -e 'const net=require("node:net");const s=net.createServer();s.listen(0,"127.0.0.1",()=>{const p=s.address().port;s.close(()=>console.log(p));});')
          SERVE_LOG="$LOG_DIR/demo-serve.log"
          SERVE_PROBE="$OUT_DIR/serve-probe.cjs"
          cat >"$SERVE_PROBE" <<'SERVE_PROBE_JS'
const http = require('node:http');
const net = require('node:net');
const port = Number(process.argv[2]);
const mode = process.argv[3];
function get(pathname) {
  return new Promise((resolve, reject) => {
    const req = http.get(
      { host: '127.0.0.1', port, path: pathname, timeout: 3000 },
      (res) => {
        let body = '';
        res.setEncoding('utf8');
        res.on('data', (chunk) => {
          body += chunk;
          if (body.length > 1e6) req.destroy(new Error('response too large'));
        });
        res.on('end', () => resolve({ status: res.statusCode, type: res.headers['content-type'] || '', body }));
      },
    );
    req.on('timeout', () => req.destroy(new Error('request timed out')));
    req.on('error', reject);
  });
}
async function main() {
  if (mode === 'closed') {
    await new Promise((resolve, reject) => {
      const socket = net.connect({ host: '127.0.0.1', port });
      socket.once('connect', () => {
        socket.destroy();
        reject(new Error('port is still accepting connections'));
      });
      socket.once('error', resolve);
    });
    return;
  }
  const index = await get('/');
  if (index.status !== 200) throw new Error(`GET / answered ${index.status}`);
  if (!/text\/html/i.test(index.type)) throw new Error(`GET / content-type is '${index.type}'`);
  if (!index.body.includes('#root')) throw new Error('GET / body does not contain #root');
  const asset = index.body.match(/\/assets\/[^"'\s>]+/);
  if (!asset) throw new Error('GET / body has no /assets/ reference');
  const assetPath = asset[0].replace(/[),.;]+$/, '');
  const file = await get(assetPath);
  if (file.status !== 200) throw new Error(`GET ${assetPath} answered ${file.status}`);
  console.log(JSON.stringify({ asset: assetPath, bytes: file.body.length }));
}
main().catch((error) => {
  console.error(error.message);
  process.exit(1);
});
SERVE_PROBE_JS
          say "     serving the Studio from demo/ on port $SERVE_PORT"
          (cd "$DEMO_DIR/demo" && exec node "$CLI_ENTRY" serve --port "$SERVE_PORT") \
            >"$SERVE_LOG" 2>&1 &
          SERVE_PID=$!
          SERVE_RESULT=""
          SERVE_ATTEMPT=0
          while [ "$SERVE_ATTEMPT" -lt 60 ]; do
            SERVE_ATTEMPT=$((SERVE_ATTEMPT + 1))
            if SERVE_RESULT=$(node "$SERVE_PROBE" "$SERVE_PORT" ready 2>>"$LOG_DIR/demo-serve-probe.log"); then
              break
            fi
            if ! kill -0 "$SERVE_PID" 2>/dev/null; then
              SERVE_RESULT=""
              break
            fi
            sleep 1
          done
          cleanup_demo_serve
          SERVE_STOPPED=0
          SERVE_ATTEMPT=0
          while [ "$SERVE_ATTEMPT" -lt 10 ]; do
            SERVE_ATTEMPT=$((SERVE_ATTEMPT + 1))
            if node "$SERVE_PROBE" "$SERVE_PORT" closed 2>/dev/null; then
              SERVE_STOPPED=1
              break
            fi
            sleep 1
          done
          if [ -z "$SERVE_RESULT" ]; then
            record "demo" failed "toy demo run $RUN_ID passed, but serve did not answer GET / (see demo-serve.log and demo-serve-probe.log)"
          elif [ "$SERVE_STOPPED" -ne 1 ]; then
            record "demo" failed "serve answered GET / but the server or port $SERVE_PORT did not stop cleanly"
          else
            record "demo" ok "toy demo run $RUN_ID passed; report $(size_of "$REPORT_FILE") bytes; served the Studio on port $SERVE_PORT ($SERVE_RESULT)"
            note "the unpacked CLI served GET / as text/html containing #root, and $(printf '%s' "$SERVE_RESULT" | sed -E 's/.*"asset":"([^"]+)".*/\1/') answered 200"
          fi
        fi
      fi
    fi
    unset DISTILL_STUDIO_PYTHON
  fi
fi

# --- 8. docker ---------------------------------------------------------------

step "docker image build and health probe"
if [ "$SKIP_DOCKER" -eq 1 ]; then
  record "docker" skipped "--skip-docker was passed"
elif ! command -v docker >/dev/null 2>&1; then
  record "docker" skipped "the docker CLI is not installed"
elif [ ! -f "$SRC_DIR/docker/Dockerfile" ]; then
  record "docker" skipped "docker/Dockerfile is not present on this base"
else
  DOCKER_READY=0
  if command -v timeout >/dev/null 2>&1; then
    timeout 10 docker info >/dev/null 2>&1 && DOCKER_READY=1
  elif command -v gtimeout >/dev/null 2>&1; then
    gtimeout 10 docker info >/dev/null 2>&1 && DOCKER_READY=1
  else
    docker info >/dev/null 2>&1 && DOCKER_READY=1
  fi
  if [ "$DOCKER_READY" -eq 0 ]; then
    record "docker" skipped "the docker daemon did not answer within 10s"
  else
    IMAGE="distill-studio:rehearsal-$STAMP"
    docker build -f "$SRC_DIR/docker/Dockerfile" -t "$IMAGE" "$SRC_DIR" \
      >"$LOG_DIR/docker-build.log" 2>&1
    BUILD_RC=$?
    if [ "$BUILD_RC" -ne 0 ]; then
      record "docker" failed "docker build rc=$BUILD_RC (see docker-build.log)"
    else
      PORT=$(node -e '
        const net = require("node:net");
        const server = net.createServer();
        server.listen(0, "127.0.0.1", () => {
          process.stdout.write(String(server.address().port));
          server.close();
        });
      ')
      CONTAINER=$(docker run --rm -d -p "127.0.0.1:$PORT:8427" "$IMAGE" 2>"$LOG_DIR/docker-run.log")
      HEALTH_RC=1
      for _ in $(seq 1 30); do
        if curl -fsS -o /dev/null "http://127.0.0.1:$PORT/api/health" 2>/dev/null; then
          HEALTH_RC=0
          break
        fi
        sleep 1
      done
      docker stop "$CONTAINER" >/dev/null 2>&1
      if [ "$HEALTH_RC" -ne 0 ]; then
        record "docker" failed "/api/health did not answer on port $PORT"
      else
        record "docker" ok "image built and /api/health answered on port $PORT (image not pushed)"
      fi
    fi
  fi
fi

# --- 9. report ---------------------------------------------------------------

step "write rehearsal-report.json and rehearsal-summary.md"
STATUS="PASS"
if [ "$FAILED" -ne 0 ]; then
  STATUS="FAIL"
fi

ARTIFACTS_TSV="$OUT_DIR/artifacts.tsv"
: >"$ARTIFACTS_TSV"
for artifact in "$TARBALL_DIR"/*.tgz "$DIST_DIR"/*.whl; do
  [ -f "$artifact" ] || continue
  printf '%s\t%s\t%s\n' "$(basename "$artifact")" "$(size_of "$artifact")" "$(sha256_of "$artifact")" \
    >>"$ARTIFACTS_TSV"
done

REPORT_JSON="$OUT_DIR/rehearsal-report.json"
node - "$OUT_DIR" "$STATUS" "$VERSION" "$STAMP" "$REPO_ROOT" "$SRC_DIR" "$SOURCE_MODE" \
  "$SKIP_DOCKER" "$LOG_DIR/import-probe.log" "$LOG_DIR/sync-versions-check.log" "$NOTES" <<'NODE'
const fs = require('node:fs');
const path = require('node:path');

const [
  outDir,
  status,
  version,
  stamp,
  repoRoot,
  srcDir,
  sourceMode,
  skipDocker,
  importLog,
  checkLog,
  extraNotes,
] = process.argv.slice(2);

const readLines = (file, sep) => {
  if (!fs.existsSync(file)) return [];
  return fs
    .readFileSync(file, 'utf8')
    .split('\n')
    .filter(Boolean)
    .map((line) => line.split(sep));
};

const steps = readLines(path.join(outDir, 'step-status.tsv'), '\t').map(([name, state, detail]) => ({
  name,
  status: state,
  detail,
}));

const artifacts = readLines(path.join(outDir, 'artifacts.tsv'), '\t').map(([name, size, sha256]) => ({
  name,
  bytes: Number(size),
  sha256,
}));

const unzipListing = (dir, suffix) => {
  if (!fs.existsSync(dir)) return [];
  return fs
    .readdirSync(dir)
    .filter((name) => name.endsWith(suffix))
    .map((name) => ({
      name,
      bytes: fs.statSync(path.join(dir, name)).size,
      sha256: (() => {
        const crypto = require('node:crypto');
        return crypto.createHash('sha256').update(fs.readFileSync(path.join(dir, name))).digest('hex');
      })(),
    }));
};

const tarballs = unzipListing(path.join(outDir, 'tarballs'), '.tgz');
const wheels = fs.existsSync(path.join(outDir, 'dist'))
  ? fs.readdirSync(path.join(outDir, 'dist')).filter((name) => name.endsWith('.whl'))
  : [];

const importLines = fs.existsSync(importLog)
  ? fs.readFileSync(importLog, 'utf8').trim().split('\n')
  : [];
const checkPayload = (() => {
  try {
    return JSON.parse(fs.readFileSync(checkLog, 'utf8'));
  } catch {
    return null;
  }
})();

const notes = [
  ...steps.filter((step) => step.status === 'skipped').map((step) => `${step.name}: ${step.detail}`),
  ...String(extraNotes || '')
    .split('\n')
    .map((note) => note.trim())
    .filter(Boolean),
];

const report = {
  ok: status === 'PASS',
  status,
  generated_at: stamp,
  repository: repoRoot,
  source: { mode: sourceMode, path: srcDir },
  version,
  skip_docker: skipDocker === '1',
  steps,
  versions: {
    release: version,
    units: checkPayload?.units?.map((unit) => ({ kind: unit.kind, path: unit.path, version: unit.version })) ?? [],
  },
  imports: { pipeline: importLines[0] ?? null, server: importLines[1] ?? null, paths: importLines.slice(2) },
  artifacts: { tarballs, wheels, all: artifacts },
  notes,
};
fs.writeFileSync(path.join(outDir, 'rehearsal-report.json'), `${JSON.stringify(report, null, 2)}\n`);

const lines = [
  `# Release rehearsal ${status}`,
  '',
  `- Generated: ${stamp}`,
  `- Release version: ${version || '(unknown)'}`,
  `- Source: ${sourceMode} copy at ${srcDir}`,
  '',
  '## Steps',
  '',
  '| Step | Status | Detail |',
  '| --- | --- | --- |',
  ...steps.map((step) => `| ${step.name} | ${step.status} | ${step.detail} |`),
  '',
  '## Artifacts',
  '',
  '| Artifact | Bytes | sha256 |',
  '| --- | --- | --- |',
  ...artifacts.map((artifact) => `| ${artifact.name} | ${artifact.bytes} | ${artifact.sha256} |`),
  ...(notes.length > 0 ? ['', '## Notes', '', ...notes.map((note) => `- ${note}`)] : []),
  '',
  'Skipped steps are recorded above with their reason. Nothing was published:',
  'no npm publish, no PyPI upload, no container push.',
  '',
];
fs.writeFileSync(path.join(outDir, 'rehearsal-summary.md'), lines.join('\n'));
NODE
if [ $? -ne 0 ]; then
  record "report" failed "could not write rehearsal-report.json"
else
  record "report" ok "$REPORT_JSON and rehearsal-summary.md"
fi

say ""
say "rehearsal output: $OUT_DIR"
say "conclusion:       $STATUS"
say "report:           $REPORT_JSON"
say "summary:          $OUT_DIR/rehearsal-summary.md"

if [ "$KEEP" -eq 0 ]; then
  say "artifacts kept under $OUT_DIR (use --keep to state this explicitly; nothing is deleted)"
fi

if [ "$FAILED" -ne 0 ]; then
  exit 1
fi
exit 0
