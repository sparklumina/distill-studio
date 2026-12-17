#!/usr/bin/env bash
# Live harness verification: let a real coding agent drive Distill Studio from
# natural language, instead of replaying fixed CLI steps.
#
# Session A installs the Claude skill into a throwaway project and asks the
# agent (headless `claude -p`) to scaffold a toy project and run the mock
# pipeline end to end. Session B, with --mcp, registers `distill-studio mcp` as
# an MCP server and asks the agent to do the same through `ds_*` tools.
#
# This script is opt-in: it runs nothing without `--live`, it needs the Claude
# Code CLI and network access to whatever model backend that CLI uses, and it
# never runs in CI. It writes only to the evidence directory, a throwaway
# project base, and a temporary `distill-studio` wrapper on PATH. It never
# touches the real harness home (`~/.claude` etc.): the skill is installed with
# `--project`, into the throwaway workspace.
#
# Usage:
#   scripts/verify-harness-live.sh --live claude [--mcp] [--timeout <seconds>]
#     [--evidence-dir <dir>] [--project-dir <dir>] [--keep] [--claude <path>]
#     [--model <name>]
#
# A gateway that maps the default model to an agent runtime without MCP support
# may hide `mcp__*` tools from the model. In that case pass `--model sonnet`
# (or another model that surfaces them) for session B; the assertion fails
# rather than silently accepting a CLI-only run.
#
# Requirements:
#   - node on PATH
#   - the `claude` CLI on PATH (or --claude <path>)
#   - a Python 3.10+ interpreter with distill-studio-pipeline installed, either
#     on PATH as python3 or in DISTILL_STUDIO_PYTHON
#
# Exit codes: 0 every requested assertion passed, 1 a session or assertion
# failed, 2 usage error or missing prerequisite.
set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLI="$REPO_ROOT/packages/cli/bin/distill-studio.js"
TARGET=""
WITH_MCP=0
TIMEOUT_S=600
EVIDENCE_ROOT="${DISTILL_STUDIO_LIVE_DIR:-/tmp/distill-studio-live}"
PROJECT_DIR=""
KEEP=0
CLAUDE_BIN_ARG=""
MODEL=""

usage() {
  printf '%s\n' \
    "Usage: scripts/verify-harness-live.sh --live claude [--mcp] [options]" \
    "" \
    "Runs a real headless Claude Code session that follows the installed skill." \
    "Session A scaffolds a toy project and runs the mock pipeline; --mcp adds" \
    "session B, which drives the same workflow through the Distill Studio MCP" \
    "server. Nothing runs without --live." \
    "" \
    "Options:" \
    "  --live claude         Required. The harness to exercise (only claude)." \
    "  --mcp                 Also run session B over MCP (2+ ds_* tool calls)." \
    "  --timeout <seconds>   Per-session limit (default: 600)." \
    "  --evidence-dir <dir>  Evidence root (default: $EVIDENCE_ROOT)." \
    "  --project-dir <dir>   Project base (default: mktemp)." \
    "  --claude <path>       Claude Code CLI (default: claude on PATH)." \
    "  --model <name>        Pass --model to both sessions (try sonnet when the" \
    "                        default gateway model hides MCP tools)." \
    "  --keep                Keep the throwaway project base (evidence is always kept)." \
    "  -h, --help            Show this help."
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --live)
      [ "$#" -ge 2 ] || { echo "error: --live needs a value" >&2; exit 2; }
      TARGET="$2"
      shift 2
      ;;
    --mcp)
      WITH_MCP=1
      shift
      ;;
    --timeout)
      [ "$#" -ge 2 ] || { echo "error: --timeout needs a value" >&2; exit 2; }
      TIMEOUT_S="$2"
      shift 2
      ;;
    --evidence-dir)
      [ "$#" -ge 2 ] || { echo "error: --evidence-dir needs a value" >&2; exit 2; }
      EVIDENCE_ROOT="$2"
      shift 2
      ;;
    --project-dir)
      [ "$#" -ge 2 ] || { echo "error: --project-dir needs a value" >&2; exit 2; }
      PROJECT_DIR="$2"
      shift 2
      ;;
    --claude)
      [ "$#" -ge 2 ] || { echo "error: --claude needs a value" >&2; exit 2; }
      CLAUDE_BIN_ARG="$2"
      shift 2
      ;;
    --model)
      [ "$#" -ge 2 ] || { echo "error: --model needs a value" >&2; exit 2; }
      MODEL="$2"
      shift 2
      ;;
    --keep)
      KEEP=1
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
      echo "error: unexpected argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [ -z "$TARGET" ]; then
  echo "error: --live <harness> is required; this script runs nothing by default" >&2
  usage >&2
  exit 2
fi
if [ "$TARGET" != "claude" ]; then
  echo "error: only --live claude is supported (codex, workbuddy and deepseek are not installed)" >&2
  exit 2
fi
case "$TIMEOUT_S" in
  ''|*[!0-9]*) echo "error: --timeout must be a positive integer" >&2; exit 2 ;;
esac
if [ "$TIMEOUT_S" -lt 30 ]; then
  echo "error: --timeout must be at least 30 seconds" >&2
  exit 2
fi

if ! command -v node >/dev/null 2>&1; then
  echo "error: node is required" >&2
  exit 2
fi
[ -f "$CLI" ] || { echo "error: CLI not found at $CLI" >&2; exit 2; }
NODE_BIN="$(command -v node)"

if [ -n "$CLAUDE_BIN_ARG" ]; then
  CLAUDE_BIN="$CLAUDE_BIN_ARG"
else
  CLAUDE_BIN="$(command -v claude 2>/dev/null || true)"
fi
if [ -z "$CLAUDE_BIN" ] || [ ! -x "$CLAUDE_BIN" ]; then
  echo "error: the Claude Code CLI was not found; pass --claude <path> or add claude to PATH" >&2
  exit 2
fi

if [ -n "${DISTILL_STUDIO_PYTHON:-}" ]; then
  PYTHON="$DISTILL_STUDIO_PYTHON"
elif command -v python3 >/dev/null 2>&1; then
  PYTHON="$(command -v python3)"
else
  echo "error: no Python 3.10+ found; set DISTILL_STUDIO_PYTHON" >&2
  exit 2
fi
if [ ! -x "$PYTHON" ]; then
  echo "error: DISTILL_STUDIO_PYTHON is not executable: $PYTHON" >&2
  exit 2
fi

TS="$(date +%Y%m%d-%H%M%S)"
EVIDENCE_RUN="$EVIDENCE_ROOT/claude-$TS"
mkdir -p "$EVIDENCE_RUN"
SUMMARY="$EVIDENCE_RUN/summary.txt"
ROWS="$EVIDENCE_RUN/summary.rows"
: > "$SUMMARY"
: > "$ROWS"

log_line() {
  printf '%s\n' "$*" | tee -a "$SUMMARY"
}

record() {
  local status="$1" step="$2" detail="$3"
  printf '%s\t%s\t%s\n' "$status" "$step" "$detail" >> "$ROWS"
  log_line "$status $step — $detail"
}

PROJECT_DIR_GIVEN=0
if [ -n "$PROJECT_DIR" ]; then
  PROJECT_DIR_GIVEN=1
fi
BASE_DIR="${PROJECT_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/distill-live-XXXXXX")}"
mkdir -p "$BASE_DIR"
BASE_DIR="$(cd "$BASE_DIR" && pwd)"

# A stable wrapper so the agent can run `distill-studio` from a checkout, and
# a one-line MCP config that points at the same checkout.
BIN_DIR="$EVIDENCE_RUN/bin"
mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/distill-studio" <<EOF
#!/bin/sh
exec "$NODE_BIN" "$CLI" "\$@"
EOF
chmod +x "$BIN_DIR/distill-studio"
export PATH="$BIN_DIR:$PATH"
export DISTILL_STUDIO_PYTHON="$PYTHON"

log_line "Live harness verification: claude"
log_line "Repository: $REPO_ROOT"
log_line "Evidence: $EVIDENCE_RUN"
log_line "Project base: $BASE_DIR"
log_line "Timeout: ${TIMEOUT_S}s per session"
log_line "Model: ${MODEL:-<CLI default>}"
log_line "Claude: $("$CLAUDE_BIN" --version 2>&1 | head -n 1)"
log_line ""

# Preflight: the pipeline must import, or the sessions would fail for
# environment reasons rather than harness reasons.
PREFLIGHT_DIR="$BASE_DIR/preflight"
mkdir -p "$PREFLIGHT_DIR"
(
  cd "$PREFLIGHT_DIR" || exit 1
  DISTILL_STUDIO_PYTHON="$PYTHON" "$NODE_BIN" "$CLI" doctor --json \
    >"$EVIDENCE_RUN/doctor.json" 2>"$EVIDENCE_RUN/doctor.stderr"
  echo "$?" > "$EVIDENCE_RUN/doctor.rc"
)
DOCTOR_RC="$(cat "$EVIDENCE_RUN/doctor.rc" 2>/dev/null || echo 99)"
DOCTOR_OK="$("$NODE_BIN" -e '
const fs = require("node:fs");
try {
  const doc = JSON.parse(fs.readFileSync(process.argv[1], "utf8"));
  process.stdout.write(doc.ok === true ? "true" : "false");
} catch { process.stdout.write("false"); }
' "$EVIDENCE_RUN/doctor.json")"
if [ "$DOCTOR_RC" -ne 0 ] || [ "$DOCTOR_OK" != "true" ]; then
  record FAIL preflight "doctor --json rc $DOCTOR_RC, ok=$DOCTOR_OK (see doctor.json)"
  log_line "Hint: install distill-studio-pipeline for $PYTHON and re-run, or set DISTILL_STUDIO_PYTHON."
  log_line ""
  log_line "Summary: 0 passed, 1 failed"
  exit 1
fi
record PASS preflight "doctor --json ok with $PYTHON"

# Install the skill into a throwaway project and verify the files landed.
install_skill() {
  local workdir="$1" name="$2"
  mkdir -p "$workdir"
  (
    cd "$workdir" || exit 1
    DISTILL_STUDIO_SOURCE="$REPO_ROOT" "$NODE_BIN" "$CLI" skills install \
      --for claude --project --json \
      >"$EVIDENCE_RUN/install-$name.json" 2>"$EVIDENCE_RUN/install-$name.stderr"
    echo "$?" > "$EVIDENCE_RUN/install-$name.rc"
  )
  local rc
  rc="$(cat "$EVIDENCE_RUN/install-$name.rc" 2>/dev/null || echo 99)"
  if [ "$rc" -ne 0 ]; then
    record FAIL "install-$name" "skills install rc $rc"
    return 1
  fi
  local skill="$workdir/.claude/skills/distill-studio/SKILL.md"
  local reference="$workdir/.claude/skills/distill-studio/references/config-reference.md"
  if [ ! -f "$skill" ] || [ ! -f "$reference" ]; then
    record FAIL "install-$name" "missing $skill or references"
    return 1
  fi
  record PASS "install-$name" "$skill and references installed"
  return 0
}

# Run the Claude CLI headless with a wall-clock limit. The watchdog polls once
# per second and exits as soon as the session finishes, so it does not linger.
# `exec` makes the background PID the Claude process itself, so the timeout
# signal reaches it.
run_session() {
  local workdir="$1" prompt_file="$2" transcript="$3" stderr_file="$4" mcp_config="$5" label="$6"
  local prompt
  prompt="$(cat "$prompt_file")"
  local -a args
  args=(-p "$prompt" --permission-mode bypassPermissions \
    --output-format stream-json --verbose --max-turns 80)
  if [ -n "$MODEL" ]; then
    args+=(--model "$MODEL")
  fi
  if [ -n "$mcp_config" ]; then
    args+=(--mcp-config "$mcp_config")
  fi
  (
    cd "$workdir" || exit 1
    exec "$CLAUDE_BIN" "${args[@]}" >"$transcript" 2>"$stderr_file"
  ) &
  local pid=$!
  local waited=0
  while kill -0 "$pid" 2>/dev/null; do
    if [ "$waited" -ge "$TIMEOUT_S" ]; then
      kill -TERM "$pid" 2>/dev/null || true
      sleep 2
      kill -KILL "$pid" 2>/dev/null || true
      break
    fi
    sleep 1
    waited=$((waited + 1))
  done
  local rc=0
  wait "$pid" 2>/dev/null || rc=$?
  echo "$rc" > "$EVIDENCE_RUN/session-$label.rc"
  echo "$waited" > "$EVIDENCE_RUN/session-$label.seconds"
  printf '%s' "$rc"
}

# Assertions live in one node script; it prints PASS/FAIL rows and writes a
# small JSON summary the shell can copy into the evidence directory.
assert_session() {
  local mode="$1" workdir="$2" transcript="$3" label="$4"
  "$NODE_BIN" --input-type=module - "$mode" "$workdir" "$transcript" "$EVIDENCE_RUN" "$label" <<'NODE'
import fs from 'node:fs';
import path from 'node:path';

const [mode, workdir, transcriptFile, evidenceDir, label] = process.argv.slice(2);
const rows = [];
function record(ok, step, detail) {
  rows.push({ ok, step, detail });
  fs.appendFileSync(path.join(evidenceDir, 'summary.rows'), `${ok ? 'PASS' : 'FAIL'}\t${label}/${step}\t${detail}\n`);
}
function readLines(file) {
  try {
    return fs.readFileSync(file, 'utf8').split('\n').filter(Boolean).map((line) => {
      try { return JSON.parse(line); } catch { return null; }
    }).filter(Boolean);
  } catch { return []; }
}
function walk(dir, out = []) {
  let entries;
  try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { return out; }
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) walk(full, out);
    else out.push(full);
  }
  return out;
}

const events = readLines(transcriptFile);
const result = events.filter((event) => event.type === 'result').at(-1);
if (!result) {
  record(false, 'session-result', `no result event in ${path.basename(transcriptFile)}`);
} else {
  const ok = result.subtype === 'success' && result.is_error !== true;
  record(ok, 'session-result', `subtype=${result.subtype} is_error=${result.is_error} turns=${result.num_turns}`);
}

const toolUses = events.filter((event) => event.type === 'assistant')
  .flatMap((event) => event.message?.content ?? [])
  .filter((block) => block.type === 'tool_use');
record(toolUses.length >= 3, 'tool-calls', `${toolUses.length} tool call(s): ${[...new Set(toolUses.map((call) => call.name))].join(', ')}`);

if (mode === 'mcp') {
  const mcpTools = toolUses.map((call) => call.name).filter((name) => /^mcp__.*__ds_/.test(name));
  const unique = [...new Set(mcpTools)];
  record(unique.length >= 2, 'mcp-tool-calls', `${unique.length} distinct ds_* tool(s): ${unique.join(', ')}`);
  fs.writeFileSync(path.join(evidenceDir, 'mcp-tool-calls.json'), JSON.stringify(unique, null, 2));
}

const finalText = [
  result?.result ?? '',
  ...events.filter((event) => event.type === 'assistant')
    .flatMap((event) => event.message?.content ?? [])
    .filter((block) => block.type === 'text')
    .map((block) => block.text),
].join('\n');
const mentionsGate = /gate|verdict|门禁/i.test(finalText) && /pass|通过/i.test(finalText);
const mentionsRate = /93\.3|0?\.933|93\s*%/.test(finalText);
record(mentionsGate, 'answer-gate', mentionsGate ? 'answer states the gate verdict' : 'answer has no gate verdict');
record(mentionsRate, 'answer-pass-rate', mentionsRate ? 'answer states the measured pass rate' : 'answer has no pass rate (expected 93.3%)');
fs.writeFileSync(path.join(evidenceDir, `answer-${label}.txt`), finalText);

const files = walk(workdir);
const configs = files.filter((file) => path.basename(file) === 'distill.yaml');
record(configs.length > 0, 'distill-yaml', configs[0] ?? 'no distill.yaml under the project base');

const dataManifests = files.filter((file) => /(^|\/)work\/data\/versions\/[^/]+\/manifest\.json$/.test(file));
record(dataManifests.length > 0, 'data-version', dataManifests[0] ?? 'no frozen data version');

const reports = files.filter((file) => /(^|\/)work\/reports\/[^/]+\/report\.json$/.test(file));
if (reports.length === 0) {
  record(false, 'report-json', 'no work/reports/<run>/report.json');
} else {
  const reportFile = reports.at(-1);
  let report;
  try { report = JSON.parse(fs.readFileSync(reportFile, 'utf8')); } catch (error) {
    record(false, 'report-json', `unparseable ${reportFile}: ${error.message}`);
  }
  if (report) {
    record(report.verdict === 'pass', 'report-verdict', `verdict=${report.verdict}`);
    const gate = (report.gates ?? []).find((item) => item.id === 'pass_rate');
    if (!gate) {
      record(false, 'report-pass-rate', 'report.json has no pass_rate gate');
    } else {
      const rate = Number(gate.rate);
      const threshold = Number(gate.value);
      const ok = Number.isFinite(rate) && rate >= 0.85 && threshold === 0.85;
      record(ok, 'report-pass-rate', `pass_rate=${(rate * 100).toFixed(1)}% (threshold ${threshold})`);
    }
    fs.copyFileSync(reportFile, path.join(evidenceDir, `report-${label}.json`));
    const markdown = path.join(path.dirname(reportFile), 'REPORT.md');
    record(fs.existsSync(markdown), 'report-markdown', fs.existsSync(markdown) ? markdown : 'REPORT.md missing');
  }
}

const failed = rows.filter((row) => !row.ok);
process.stdout.write(rows.map((row) => `${row.ok ? 'PASS' : 'FAIL'} ${label}/${row.step} — ${row.detail}`).join('\n') + '\n');
process.exit(failed.length === 0 ? 0 : 1);
NODE
}

FAILED=0

# --- Session A: skill path -------------------------------------------------
WS_A="$BASE_DIR/session-a"
if install_skill "$WS_A" a; then
  cat > "$EVIDENCE_RUN/prompt-a.txt" <<'PROMPT'
Create a toy-nlu distillation project from scratch in the current directory, run the whole pipeline with mock training, and tell me whether the gate passed, the pass rate, and where the report files are. Execute it now; do not just list the steps.
PROMPT
  log_line ""
  log_line "== Session A: skill path =="
  log_line "Prompt: $(cat "$EVIDENCE_RUN/prompt-a.txt")"
  RC_A="$(run_session "$WS_A" "$EVIDENCE_RUN/prompt-a.txt" \
    "$EVIDENCE_RUN/session-a-transcript.jsonl" "$EVIDENCE_RUN/session-a-stderr.log" "" a)"
  record "$([ "$RC_A" -eq 0 ] && echo PASS || echo FAIL)" "session-a-exit" "claude exited $RC_A"
  if assert_session a "$WS_A" "$EVIDENCE_RUN/session-a-transcript.jsonl" a \
    > "$EVIDENCE_RUN/assert-a.txt"; then
    :
  else
    FAILED=1
  fi
  while IFS= read -r line; do
    [ -n "$line" ] && log_line "$line"
  done < "$EVIDENCE_RUN/assert-a.txt"
else
  FAILED=1
fi

# --- Session B: MCP path ---------------------------------------------------
if [ "$WITH_MCP" -eq 1 ]; then
  WS_B="$BASE_DIR/session-b"
  if install_skill "$WS_B" b; then
    MCP_CONFIG="$EVIDENCE_RUN/mcp-config.json"
    cat > "$MCP_CONFIG" <<EOF
{
  "mcpServers": {
    "distill-studio": {
      "command": "$NODE_BIN",
      "args": ["$CLI", "mcp"],
      "env": { "DISTILL_STUDIO_PYTHON": "$PYTHON" }
    }
  }
}
EOF
    cat > "$EVIDENCE_RUN/prompt-b.txt" <<'PROMPT'
Create a toy-nlu distillation project in the current directory and run it through to the report with the mock adapter. Do the whole workflow through the registered distill-studio MCP tools (the ds_* tools) — create the project, freeze the data, run the pipeline and read the report — rather than calling the distill-studio command line directly. Then tell me whether the gate passed, the pass rate, and where the report files are.
PROMPT
    log_line ""
    log_line "== Session B: MCP path =="
    log_line "Prompt: $(cat "$EVIDENCE_RUN/prompt-b.txt")"
    RC_B="$(run_session "$WS_B" "$EVIDENCE_RUN/prompt-b.txt" \
      "$EVIDENCE_RUN/session-b-transcript.jsonl" "$EVIDENCE_RUN/session-b-stderr.log" "$MCP_CONFIG" b)"
    record "$([ "$RC_B" -eq 0 ] && echo PASS || echo FAIL)" "session-b-exit" "claude exited $RC_B"
    if assert_session mcp "$WS_B" "$EVIDENCE_RUN/session-b-transcript.jsonl" b \
      > "$EVIDENCE_RUN/assert-b.txt"; then
      :
    else
      FAILED=1
    fi
    while IFS= read -r line; do
      [ -n "$line" ] && log_line "$line"
    done < "$EVIDENCE_RUN/assert-b.txt"
    # Cross-check the report against a direct CLI call in the same project.
    B_PROJECT="$(dirname "$(find "$WS_B" -maxdepth 4 -name distill.yaml -print 2>/dev/null | head -n 1)")"
    if [ -n "$B_PROJECT" ] && [ "$B_PROJECT" != "." ]; then
      (
        cd "$B_PROJECT" || exit 1
        DISTILL_STUDIO_PYTHON="$PYTHON" "$NODE_BIN" "$CLI" report --json \
          >"$EVIDENCE_RUN/cli-report-b.json" 2>"$EVIDENCE_RUN/cli-report-b.stderr"
        echo "$?" > "$EVIDENCE_RUN/cli-report-b.rc"
      )
      CLI_RC="$(cat "$EVIDENCE_RUN/cli-report-b.rc" 2>/dev/null || echo 99)"
      CLI_VERDICT="$("$NODE_BIN" -e '
const fs = require("node:fs");
try {
  const doc = JSON.parse(fs.readFileSync(process.argv[1], "utf8"));
  process.stdout.write(String(doc.data?.verdict ?? "missing"));
} catch { process.stdout.write("unreadable"); }
' "$EVIDENCE_RUN/cli-report-b.json")"
      record "$([ "$CLI_RC" -eq 0 ] && [ "$CLI_VERDICT" = "pass" ] && echo PASS || echo FAIL)" \
        "cli-cross-check" "distill-studio report --json rc $CLI_RC, verdict=$CLI_VERDICT"
      [ "$CLI_RC" -eq 0 ] && [ "$CLI_VERDICT" = "pass" ] || FAILED=1
    else
      record FAIL "cli-cross-check" "no project directory found after session B"
      FAILED=1
    fi
  else
    FAILED=1
  fi
fi

if [ "$KEEP" -eq 0 ] && [ "$PROJECT_DIR_GIVEN" -eq 0 ]; then
  rm -rf "$BASE_DIR"
  log_line ""
  log_line "(Throwaway project base removed; pass --keep to preserve it. Evidence is always kept.)"
fi

PASS_ROWS="$(grep -c '^PASS' "$ROWS" || true)"
FAIL_ROWS="$(grep -c '^FAIL' "$ROWS" || true)"
log_line ""
log_line "Evidence: $EVIDENCE_RUN"
log_line "Summary: ${PASS_ROWS:-0} passed, ${FAIL_ROWS:-0} failed"
if [ "$FAILED" -eq 0 ] && [ "${FAIL_ROWS:-0}" -eq 0 ]; then
  log_line "RESULT: PASS"
  exit 0
fi
log_line "RESULT: FAIL"
exit 1
