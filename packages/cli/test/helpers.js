import { chmodSync, mkdtempSync, realpathSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';

import { run } from '../src/cli.js';

/**
 * Create a hermetic temporary directory. The path is canonicalised because
 * macOS exposes /var as a symlink to /private/var and child processes report
 * the resolved form.
 */
export function tempDir(prefix = 'distill-test-') {
  return realpathSync(mkdtempSync(path.join(tmpdir(), prefix)));
}

/**
 * Run the CLI with captured output. The environment defaults to the parent
 * process environment so probes see PATH; `options.env` overrides it.
 * `capture` makes long-running forwards (serve, gateway) collect their output
 * instead of inheriting stdio.
 * @param {string[]} argv
 * @param {{cwd?: string, env?: NodeJS.ProcessEnv}} [options]
 */
export function cli(argv, options = {}) {
  const out = [];
  const err = [];
  const cwd = options.cwd ?? process.cwd();
  const code = run(argv, {
    out: (text) => out.push(text),
    err: (text) => err.push(text),
    cwd,
    env: { ...process.env, ...(options.env ?? {}) },
    capture: true,
  });
  const stdout = out.join('');
  const stderr = err.join('');
  let json = null;
  if (argv.includes('--json')) {
    json = JSON.parse(stdout);
  }
  return { code, stdout, stderr, json };
}

export const VALID_CONFIG = `\
project: demo
version: 1
paths:
  work_root: ./work
stages:
  - { id: ingest, kind: builtin }
  - { id: train, kind: adapter, adapter: mock }
training:
  adapter: mock
  preset: qwen3.5-0.8b
`;

/** Write a config file into a temp project directory and return its paths. */
export function projectWithConfig(text = VALID_CONFIG) {
  const dir = tempDir('distill-project-');
  const configPath = path.join(dir, 'distill.yaml');
  writeFileSync(configPath, text, 'utf8');
  return { dir, configPath };
}

/**
 * Create an executable stub interpreter.
 * @param {string} body shell script body
 * @returns {string} absolute path to the executable
 */
export function stubPython(body) {
  const dir = tempDir('distill-stub-');
  const file = path.join(dir, 'python-stub');
  writeFileSync(file, `#!/bin/sh\n${body}\n`, 'utf8');
  chmodSync(file, 0o755);
  return file;
}

/**
 * A stub that answers version and import probes, then delegates to `body`.
 * @param {string} body
 */
export function stubEnginePython(body) {
  return stubPython(
    [
      'if [ "$1" = "-c" ]; then',
      '  case "$2" in',
      "    *sys.version_info*) echo '3.11.8'; exit 0 ;;",
      '    *distill_studio_pipeline*) exit 0 ;;',
      '    *vllm*) exit 1 ;;',
      '  esac',
      'fi',
      body,
    ].join('\n'),
  );
}

/**
 * A stub that reports a modern Python but an unimportable pipeline package.
 */
export function stubMissingPipelinePython() {
  return stubPython(
    [
      'if [ "$1" = "-c" ]; then',
      '  case "$2" in',
      "    *sys.version_info*) echo '3.11.8'; exit 0 ;;",
      '    *) exit 1 ;;',
      '  esac',
      'fi',
      'exit 1',
    ].join('\n'),
  );
}
