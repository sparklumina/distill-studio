#!/usr/bin/env bash
# Desensitization scanner (PRD FR-20 / PRD section 12.1).
#
# Scans tracked and untracked-but-not-ignored working-tree files, plus the
# commit messages of the current branch, for the prohibited literal patterns.
# The pattern list is stored base64-encoded so that the plaintext terms never
# appear in this repository.
#
# Usage:
#   bash scripts/desensitize-scan.sh                 # scan the repository
#   bash scripts/desensitize-scan.sh <dir>           # scan an arbitrary directory
#   bash scripts/desensitize-scan.sh --self-test     # verify the scanner itself
#
# Exit codes: 0 clean, 1 hits found, 2 scanner error.

set -u

SCRIPT_PATH=$0
case $SCRIPT_PATH in
  */*) SCRIPT_DIR=${SCRIPT_PATH%/*} ;;
  *) SCRIPT_DIR=. ;;
esac

# Base64 of the newline-separated, case-insensitive POSIX ERE pattern list.
# Decoded at runtime by decode_patterns(). Do not inline plaintext patterns here.
PATTERNS_B64='MTBcLjQ1XC4xMjhcLjEzMgppY29kZVwuYmFpZHVcLmNvbQpiYWlkdS1pbnQKYmFpZHVcLmNvbQpkdWVyb3MKZHVlcmN4CmljYWZlCi9tbnQvc2Z0X3BmcwovbW50L3ByZXRyYWluX3BmcwpqaWFuZ2NoZW5nbGluCnpob3VqaWF4aW4KVC1bMC05XXszfVxiCmhvbWVidWRkeQpleWVtYXNrCmV5ZV9tYXNrCnJrMzU4OApBVURJT19QTEFZCk1BU1NBR0VfU1RBUlQKRElBTE9HX0VORAp2MFwuMFwuNFswLTldCnNrLVtBLVphLXowLTldezE2LH0KQmVhcmVyIFtBLVphLXowLTkuXy1dezIwLH0K'

# Path components never scanned (build output, vendor trees, caches).
EXCLUDE_DIR_RE='(^|/)(\.git|node_modules|dist|dist-lib|build|\.venv|venv|env|__pycache__|\.pytest_cache|\.ruff_cache|\.mypy_cache|\.tox|\.eggs|[^/]*\.egg-info|coverage|htmlcov|\.next|\.turbo|\.cache|\.idea|\.vscode)(/|$)'
# File extensions that are binary or generated.
EXCLUDE_FILE_RE='\.(pyc|pyo|so|dylib|dll|exe|png|jpg|jpeg|gif|webp|ico|pdf|zip|gz|tgz|tar|whl|woff|woff2|ttf|eot|mp3|wav|mp4|onnx|bin|sqlite)$'

TMP_ROOT=${TMPDIR:-/tmp}
TMP_ROOT=${TMP_ROOT%/}

WORK_DIR=""

trap 'if [ -n "${WORK_DIR:-}" ] && [ -d "$WORK_DIR" ]; then rm -rf "$WORK_DIR"; fi' EXIT INT TERM

usage() {
  sed -n '2,16p' "$SCRIPT_PATH" | sed -e 's/^# \{0,1\}//'
}

decode_patterns() {
  printf '%s' "$PATTERNS_B64" | base64 -d
}

new_work_dir() {
  WORK_DIR=$(mktemp -d "$TMP_ROOT/dsscan.XXXXXX") || {
    echo "desensitize-scan: cannot create a temporary directory" >&2
    exit 2
  }
}

fail_self_test() {
  echo "self-test: FAILED - $1" >&2
  exit 1
}

run_self_test() {
  new_work_dir
  patterns_file="$WORK_DIR/patterns"
  decode_patterns > "$patterns_file" || fail_self_test "cannot decode the pattern list"

  # A plain token taken from the decoded list; never written literally in this file.
  sample=$(decode_patterns | grep -E '^[a-z][a-z0-9_]{3,}$' | head -n 1)
  if [ -z "$sample" ]; then
    fail_self_test "could not derive a sample token from the decoded pattern list"
  fi

  mkdir -p "$WORK_DIR/bad" "$WORK_DIR/good"
  printf 'a harmless first line\nsecond line mentions %s once\n' "$sample" > "$WORK_DIR/bad/injected.txt"
  printf 'a clean file with nothing of interest\n' > "$WORK_DIR/good/clean.txt"

  bash "$SCRIPT_PATH" "$WORK_DIR/bad" > "$WORK_DIR/bad.out" 2>&1
  bad_rc=$?
  if [ "$bad_rc" -eq 0 ]; then
    fail_self_test "scanner exited 0 on the injected sample"
  fi
  if ! grep -Eq 'injected\.txt:[0-9]+:' "$WORK_DIR/bad.out"; then
    echo "--- scanner output ---" >&2
    cat "$WORK_DIR/bad.out" >&2
    fail_self_test "scanner did not print a file:line location for the injected sample"
  fi

  bash "$SCRIPT_PATH" "$WORK_DIR/good" > "$WORK_DIR/good.out" 2>&1
  good_rc=$?
  if [ "$good_rc" -ne 0 ]; then
    echo "--- scanner output ---" >&2
    cat "$WORK_DIR/good.out" >&2
    fail_self_test "scanner did not exit 0 on a clean directory"
  fi

  echo "self-test: OK (injected sample detected with a file:line location; clean sample exits 0)"
  exit 0
}

scan_target() {
  target=$1
  if [ ! -d "$target" ]; then
    echo "desensitize-scan: not a directory: $target" >&2
    exit 2
  fi
  target_abs=$(cd "$target" && pwd -P) || {
    echo "desensitize-scan: cannot resolve $target" >&2
    exit 2
  }

  new_work_dir
  patterns_file="$WORK_DIR/patterns"
  decode_patterns > "$patterns_file" || {
    echo "desensitize-scan: cannot decode the pattern list" >&2
    exit 2
  }

  repo_top=$(git -C "$target_abs" rev-parse --show-toplevel 2>/dev/null) || repo_top=""
  if [ "$repo_top" != "$target_abs" ]; then
    repo_top=""
  fi

  if [ -n "$repo_top" ]; then
    git -C "$target_abs" ls-files --cached --others --exclude-standard > "$WORK_DIR/raw" 2>/dev/null
  else
    ( cd "$target_abs" && find . -type f ) > "$WORK_DIR/raw" 2>/dev/null
  fi
  grep -Ev "$EXCLUDE_DIR_RE" "$WORK_DIR/raw" | grep -Ev "$EXCLUDE_FILE_RE" > "$WORK_DIR/files" 2>/dev/null

  files_scanned=0
  hits=0
  while IFS= read -r rel; do
    [ -n "$rel" ] || continue
    path="$target_abs/$rel"
    [ -f "$path" ] || continue
    files_scanned=$((files_scanned + 1))
    if grep -I -o -n -i -E -f "$patterns_file" -- "$path" > "$WORK_DIR/matches" 2>/dev/null; then
      while IFS= read -r match; do
        printf '%s:%s\n' "$rel" "$match"
      done < "$WORK_DIR/matches"
      hits=$((hits + $(grep -c '' "$WORK_DIR/matches")))
    fi
  done < "$WORK_DIR/files"

  commits_scanned=0
  if [ -n "$repo_top" ]; then
    git -C "$target_abs" log --format=%H > "$WORK_DIR/shas" 2>/dev/null
    while IFS= read -r sha; do
      [ -n "$sha" ] || continue
      commits_scanned=$((commits_scanned + 1))
      short=$(printf '%s' "$sha" | cut -c1-12)
      git -C "$target_abs" log -1 --format=%B "$sha" > "$WORK_DIR/message" 2>/dev/null
      if grep -o -n -i -E -f "$patterns_file" -- "$WORK_DIR/message" > "$WORK_DIR/matches" 2>/dev/null; then
        while IFS= read -r match; do
          printf 'commit %s:%s\n' "$short" "$match"
        done < "$WORK_DIR/matches"
        hits=$((hits + $(grep -c '' "$WORK_DIR/matches")))
      fi
    done < "$WORK_DIR/shas"
  fi

  if [ "$hits" -gt 0 ]; then
    printf 'desensitize-scan: %s hit(s) across %s file(s) and %s commit message(s) in %s\n' \
      "$hits" "$files_scanned" "$commits_scanned" "$target_abs"
    exit 1
  fi
  printf 'desensitize-scan: 0 hits; %s file(s) and %s commit message(s) scanned in %s\n' \
    "$files_scanned" "$commits_scanned" "$target_abs"
  exit 0
}

case ${1:-} in
  --self-test)
    run_self_test
    ;;
  -h | --help)
    usage
    exit 0
    ;;
  --*)
    echo "desensitize-scan: unknown option: $1" >&2
    usage >&2
    exit 2
    ;;
  *)
    scan_target "${1:-$SCRIPT_DIR/..}"
    ;;
esac
