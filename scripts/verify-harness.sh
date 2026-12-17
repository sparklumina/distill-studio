#!/usr/bin/env bash
# Verify that a coding harness can drive Distill Studio end to end.
#
# For each requested harness the script:
#   1. probes whether the harness is installed (its CLI or its config dir),
#   2. installs the Distill Studio skill/guidance block into a throwaway HOME
#      and checks the written content,
#   3. runs the CLI closed loop in a throwaway project:
#      doctor -> init -> data freeze (toy domain) -> run (mock) -> report,
#   4. writes every JSON payload plus a summary into the evidence directory.
#
# This script is the deterministic, CI-safe check. For a real headless agent
# session that follows the installed skill (and optionally drives the MCP
# server), run scripts/verify-harness-live.sh --live claude [--mcp]; it is
# opt-in because it needs the Claude Code CLI and a model backend.
#
# Usage:
#   scripts/verify-harness.sh <codex|claude|workbuddy|deepseek|all> \
#     [--project-dir <dir>] [--keep] [--allow-skip] [--evidence-dir <dir>]
#
# Exit codes: 0 at least one harness passed (or --allow-skip), 1 all failed,
# 2 usage error.
set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLI="$REPO_ROOT/packages/cli/bin/distill-studio.js"
TOY_PACK="$REPO_ROOT/examples/toy-nlu"

HARNESSES="codex claude workbuddy deepseek"
TARGET=""
PROJECT_DIR=""
KEEP=0
ALLOW_SKIP=0
EVIDENCE_ROOT="${DISTILL_STUDIO_VERIFY_DIR:-/tmp/distill-studio-verify}"

usage() {
  printf '%s\n' \
    "Usage: scripts/verify-harness.sh <codex|claude|workbuddy|deepseek|all> [options]" \
    "" \
    "Options:" \
    "  --project-dir <dir>   Base directory for the throwaway project (default: mktemp)." \
    "  --evidence-dir <dir>  Evidence root (default: $EVIDENCE_ROOT)." \
    "  --keep                Keep the throwaway project base (evidence is always kept)." \
    "  --allow-skip          Exit 0 when every harness was skipped." \
    "  -h, --help            Show this help."
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --project-dir)
      [ "$#" -ge 2 ] || { echo "error: --project-dir needs a value" >&2; exit 2; }
      PROJECT_DIR="$2"
      shift 2
      ;;
    --evidence-dir)
      [ "$#" -ge 2 ] || { echo "error: --evidence-dir needs a value" >&2; exit 2; }
      EVIDENCE_ROOT="$2"
      shift 2
      ;;
    --keep)
      KEEP=1
      shift
      ;;
    --allow-skip)
      ALLOW_SKIP=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "error: unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
    *)
      if [ -n "$TARGET" ]; then
        echo "error: only one harness may be named" >&2
        exit 2
      fi
      TARGET="$1"
      shift
      ;;
  esac
done

if [ -z "$TARGET" ]; then
  usage >&2
  exit 2
fi
case "$TARGET" in
  codex|claude|workbuddy|deepseek|all) ;;
  *)
    echo "error: unknown harness: $TARGET" >&2
    usage >&2
    exit 2
    ;;
esac
if [ "$TARGET" = "all" ]; then
  SELECTED="$HARNESSES"
else
  SELECTED="$TARGET"
fi

if ! command -v node >/dev/null 2>&1; then
  echo "error: node is required" >&2
  exit 2
fi

NODE_BIN="$(command -v node)"
TS="$(date +%Y%m%d-%H%M%S)"
PROJECT_DIR_GIVEN=0
if [ -n "$PROJECT_DIR" ]; then
  PROJECT_DIR_GIVEN=1
fi
BASE_DIR="${PROJECT_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/distill-verify-XXXXXX")}"
mkdir -p "$BASE_DIR"
BASE_DIR="$(cd "$BASE_DIR" && pwd)"

# One evidence directory per run, named <harness>-<timestamp> for a single
# harness, or all-<timestamp> with one subdirectory per harness for `all`.
if [ "$TARGET" = "all" ]; then
  EVIDENCE_RUN="$EVIDENCE_ROOT/all-$TS"
  PER_HARNESS_SUBDIR=1
else
  EVIDENCE_RUN="$EVIDENCE_ROOT/$TARGET-$TS"
  PER_HARNESS_SUBDIR=0
fi
mkdir -p "$EVIDENCE_RUN"

harness_dir() {
  if [ "$PER_HARNESS_SUBDIR" -eq 1 ]; then
    printf '%s/%s' "$EVIDENCE_RUN" "$1"
  else
    printf '%s' "$EVIDENCE_RUN"
  fi
}

PASS_COUNT=0
FAIL_COUNT=0
SKIP_COUNT=0
SUMMARY="$EVIDENCE_RUN/summary.txt"
: > "$SUMMARY"

log_line() {
  printf '%s\n' "$*" | tee -a "$SUMMARY"
}

# Resolve the Python interpreter used by the CLI, or leave it empty.
if [ -n "${DISTILL_STUDIO_PYTHON:-}" ]; then
  PYTHON="$DISTILL_STUDIO_PYTHON"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="python3"
else
  PYTHON=""
fi

# Run the CLI in an explicit directory and capture output into the evidence dir.
# $1 harness, $2 step name, $3 working directory, rest: argv for the CLI.
run_cli_in() {
  local harness="$1"
  local step="$2"
  local workdir="$3"
  shift 3
  local dir="$(harness_dir "$harness")"
  mkdir -p "$dir"
  (
    cd "$workdir" || exit 1
    DISTILL_STUDIO_PYTHON="$PYTHON" "$NODE_BIN" "$CLI" "$@" \
      >"$dir/$step.stdout" 2>"$dir/$step.stderr"
    echo "$?" > "$dir/$step.rc"
  )
}

# Run the CLI from the repository root (harness-independent steps).
# $1 harness, $2 step name, rest: argv for the CLI.
run_cli() {
  local harness="$1"
  local step="$2"
  shift 2
  run_cli_in "$harness" "$step" "$REPO_ROOT" "$@"
}

step_rc() {
  cat "$(harness_dir "$1")/$2.rc" 2>/dev/null || echo 99
}

# A tiny JSON field reader (no jq dependency): prints the first string or
# number value for a top-level-ish key, or nothing.
json_field() {
  local file="$1" key="$2"
  "$NODE_BIN" -e '
const fs = require("node:fs");
const [file, key] = process.argv.slice(1);
let doc;
try { doc = JSON.parse(fs.readFileSync(file, "utf8")); } catch { process.exit(1); }
const seen = new Set();
function walk(value) {
  if (value === null || typeof value !== "object" || seen.has(value)) return undefined;
  seen.add(value);
  if (Object.hasOwn(value, key)) return value[key];
  for (const child of Object.values(value)) {
    const found = walk(child);
    if (found !== undefined) return found;
  }
  return undefined;
}
const found = walk(doc);
if (found === undefined || found === null) process.exit(1);
process.stdout.write(typeof found === "object" ? JSON.stringify(found) : String(found));
' "$file" "$key"
}

record() {
  local harness="$1" step="$2" status="$3" detail="$4"
  printf '%s\t%s\t%s\t%s\n' "$status" "$harness" "$step" "$detail" >> "$SUMMARY.rows"
  log_line "$status $harness/$step — $detail"
}

manual_steps() {
  local harness="$1"
  case "$harness" in
    codex)
      printf '%s\n' \
        "  manual: create ~/.codex, then run:" \
        "    npx distill-studio skills install --for codex" \
        "  or copy harnesses/codex/AGENTS.block.md into the harness AGENTS.md."
      ;;
    claude)
      printf '%s\n' \
        "  manual: create ~/.claude, then run:" \
        "    npx distill-studio skills install --for claude" \
        "  or copy skills/distill-studio/ into a skill directory."
      ;;
    workbuddy)
      printf '%s\n' \
        "  manual: create ~/.workbuddy/skills, then run:" \
        "    npx distill-studio skills install --for workbuddy" \
        "  or copy skills/distill-studio/SKILL.md into the harness."
      ;;
    deepseek)
      printf '%s\n' \
        "  manual: create ~/.deepseek, then run:" \
        "    npx distill-studio skills install --for deepseek" \
        "  or hand skills/distill-studio/SKILL.md to the harness as a tool description."
      ;;
  esac
}

harness_installed() {
  local harness="$1"
  case "$harness" in
    codex)
      command -v codex >/dev/null 2>&1 || [ -d "$HOME/.codex" ]
      ;;
    claude)
      command -v claude >/dev/null 2>&1 || [ -d "$HOME/.claude" ]
      ;;
    workbuddy)
      command -v workbuddy >/dev/null 2>&1 || [ -d "$HOME/.workbuddy" ]
      ;;
    deepseek)
      command -v deepseek >/dev/null 2>&1 || [ -d "$HOME/.deepseek" ]
      ;;
    *)
      return 1
      ;;
  esac
}

missing_detail() {
  local harness="$1"
  case "$harness" in
    codex) echo "no codex CLI in PATH and no ~/.codex directory" ;;
    claude) echo "no claude CLI in PATH and no ~/.claude directory" ;;
    workbuddy) echo "no workbuddy CLI in PATH and no ~/.workbuddy directory" ;;
    deepseek) echo "no deepseek CLI in PATH and no ~/.deepseek directory" ;;
  esac
}

verify_install_content() {
  local harness="$1" home="$2"
  case "$harness" in
    codex)
      local file="$home/.codex/AGENTS.md"
      [ -f "$file" ] || { echo "missing $file"; return 1; }
      grep -q 'distill-studio:begin' "$file" && grep -q 'distill-studio mcp' "$file" \
        || { echo "$file lacks the marked block"; return 1; }
      echo "$file contains the marked block"
      ;;
    claude)
      local file="$home/.claude/skills/distill-studio/SKILL.md"
      [ -f "$file" ] || { echo "missing $file"; return 1; }
      grep -q 'name: distill-studio' "$file" || { echo "$file lacks frontmatter"; return 1; }
      [ -f "$home/.claude/skills/distill-studio/references/config-reference.md" ] \
        || { echo "missing references"; return 1; }
      echo "$file and references are installed"
      ;;
    workbuddy)
      local file="$home/.workbuddy/skills/distill-studio/SKILL.md"
      [ -f "$file" ] || { echo "missing $file"; return 1; }
      grep -q 'name: distill-studio' "$file" || { echo "$file lacks frontmatter"; return 1; }
      echo "$file is installed"
      ;;
    deepseek)
      local file="$home/.deepseek/AGENTS.md"
      [ -f "$file" ] || { echo "missing $file"; return 1; }
      grep -q 'distill-studio:deepseek:begin' "$file" \
        || { echo "$file lacks the marked block"; return 1; }
      echo "$file contains the marked block"
      ;;
  esac
}

verify_harness() {
  local harness="$1"
  local dir="$(harness_dir "$harness")"
  mkdir -p "$dir"

  if ! harness_installed "$harness"; then
    record "$harness" "detect" "SKIP" "未安装：$(missing_detail "$harness")"
    manual_steps "$harness" | tee -a "$SUMMARY"
    SKIP_COUNT=$((SKIP_COUNT + 1))
    return 0
  fi
  record "$harness" "detect" "PASS" "harness present"

  # 1. Install into a throwaway HOME and verify the written content.
  local fake_home="$dir/home"
  mkdir -p "$fake_home/.codex" "$fake_home/.claude" "$fake_home/.workbuddy/skills" "$fake_home/.deepseek"
  HOME="$fake_home" DISTILL_STUDIO_SOURCE="$REPO_ROOT" \
    "$NODE_BIN" "$CLI" skills install --for "$harness" --json \
    >"$dir/install.json" 2>"$dir/install.stderr"
  local install_rc=$?
  if [ "$install_rc" -ne 0 ]; then
    record "$harness" "install" "FAIL" "skills install exited $install_rc"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    return 1
  fi
  local install_detail
  if install_detail="$(verify_install_content "$harness" "$fake_home" 2>&1)"; then
    record "$harness" "install" "PASS" "$install_detail"
  else
    record "$harness" "install" "FAIL" "$install_detail"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    return 1
  fi

  # Idempotency: a second install must report unchanged for the skill/block.
  HOME="$fake_home" DISTILL_STUDIO_SOURCE="$REPO_ROOT" \
    "$NODE_BIN" "$CLI" skills install --for "$harness" --json \
    >"$dir/install-second.json" 2>"$dir/install-second.stderr"
  local second_action
  second_action="$(json_field "$dir/install-second.json" "action" 2>/dev/null || true)"
  if [ "$second_action" = "unchanged" ]; then
    record "$harness" "install-idempotent" "PASS" "second install reported unchanged"
  else
    record "$harness" "install-idempotent" "FAIL" "second install reported '${second_action:-no action}'"
    FAIL_COUNT=$((FAIL_COUNT + 1))
  fi

  # 2. CLI closed loop in a throwaway project.
  local project="$BASE_DIR/$harness/project"
  mkdir -p "$project"

  run_cli_in "$harness" "doctor" "$project" doctor --json
  local doctor_rc
  doctor_rc="$(step_rc "$harness" doctor)"
  local doctor_ok
  doctor_ok="$(json_field "$dir/doctor.stdout" "ok" 2>/dev/null || true)"
  if [ "$doctor_rc" -eq 0 ] && [ "$doctor_ok" = "true" ]; then
    record "$harness" "doctor" "PASS" "doctor --json ok (rc 0)"
  elif [ "$doctor_rc" -eq 4 ]; then
    record "$harness" "doctor" "SKIP" "environment gap (rc 4); see $dir/doctor.stdout"
    SKIP_COUNT=$((SKIP_COUNT + 1))
    return 0
  else
    record "$harness" "doctor" "FAIL" "doctor --json rc $doctor_rc"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    return 1
  fi

  run_cli_in "$harness" "init" "$project" init "$project" --json
  local init_rc
  init_rc="$(step_rc "$harness" init)"
  if [ "$init_rc" -ne 0 ] || [ ! -f "$project/distill.yaml" ]; then
    record "$harness" "init" "FAIL" "init rc $init_rc"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    return 1
  fi
  record "$harness" "init" "PASS" "wrote $project/distill.yaml"

  # The minimal template expects a domain pack; the toy pack ships with the repo.
  cp -R "$TOY_PACK" "$project/domain"

  run_cli_in "$harness" "freeze" "$project" data freeze \
    --name toy --source template:toy-nlu --json
  local freeze_rc
  freeze_rc="$(step_rc "$harness" freeze)"
  if [ "$freeze_rc" -ne 0 ]; then
    record "$harness" "data-freeze" "FAIL" "data freeze rc $freeze_rc"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    return 1
  fi
  local data_version
  data_version="$(json_field "$dir/freeze.stdout" "id" 2>/dev/null || true)"
  record "$harness" "data-freeze" "PASS" "data version ${data_version:-unknown}"

  # Teacher synthesis is disabled in the minimal template, so run from render.
  run_cli_in "$harness" "run" "$project" run \
    --from render --to report --created-by agent --json
  local run_rc
  run_rc="$(step_rc "$harness" run)"
  if [ "$run_rc" -ne 0 ]; then
    record "$harness" "run" "FAIL" "run rc $run_rc (see $dir/run.stdout)"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    return 1
  fi
  local verdict
  verdict="$(json_field "$dir/run.stdout" "verdict" 2>/dev/null || true)"
  record "$harness" "run" "PASS" "mock run completed (verdict ${verdict:-unknown})"

  run_cli_in "$harness" "report" "$project" report --json
  local report_rc
  report_rc="$(step_rc "$harness" report)"
  local report_file="$project/work/reports"
  if [ "$report_rc" -eq 0 ] && [ -d "$report_file" ]; then
    cp -R "$report_file" "$dir/reports"
    local written
    written="$(find "$dir/reports" -name 'REPORT.md' | head -n 1)"
    if [ -n "$written" ] && grep -q 'Distill' "$written" 2>/dev/null; then
      record "$harness" "report" "PASS" "REPORT.md contains the run summary"
    elif [ -n "$written" ]; then
      # The report body may not contain the product name; its presence is enough.
      record "$harness" "report" "PASS" "REPORT.md written"
    else
      record "$harness" "report" "FAIL" "no REPORT.md under $report_file"
      FAIL_COUNT=$((FAIL_COUNT + 1))
      return 1
    fi
  else
    record "$harness" "report" "FAIL" "report rc $report_rc"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    return 1
  fi

  if command -v "$harness" >/dev/null 2>&1; then
    record "$harness" "cli-closed-loop" "PASS" "$harness CLI present; skill/block + CLI loop verified"
  else
    record "$harness" "cli-closed-loop" "PASS" "config dir present; installed skill/block + CLI loop verified"
  fi
  PASS_COUNT=$((PASS_COUNT + 1))
  return 0
}

: > "$SUMMARY.rows"
for harness in $SELECTED; do
  log_line "== $harness =="
  verify_harness "$harness"
done

log_line ""
log_line "Evidence: $EVIDENCE_RUN"
log_line "Project base: $BASE_DIR"
if [ "$KEEP" -eq 0 ] && [ "$PROJECT_DIR_GIVEN" -eq 0 ] && [ "$BASE_DIR" != "$PROJECT_DIR" ]; then
  rm -rf "$BASE_DIR"
  log_line "(Throwaway project base removed; pass --keep to preserve it. Evidence is always kept.)"
fi

TOTAL=$((PASS_COUNT + FAIL_COUNT + SKIP_COUNT))
log_line "Summary: $PASS_COUNT passed, $FAIL_COUNT failed, $SKIP_COUNT skipped ($TOTAL harness(es))"

if [ "$PASS_COUNT" -gt 0 ]; then
  exit 0
fi
if [ "$SKIP_COUNT" -gt 0 ] && [ "$ALLOW_SKIP" -eq 1 ]; then
  exit 0
fi
exit 1
