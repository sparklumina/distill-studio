import assert from 'node:assert/strict';
import { test } from 'node:test';
import { existsSync, readFileSync, writeFileSync, chmodSync } from 'node:fs';
import path from 'node:path';

import {
  cli,
  projectWithConfig,
  stubEnginePython,
  stubMissingPipelinePython,
  tempDir,
} from './helpers.js';
import { findPipelinePython } from './python.js';

const ENVELOPE = JSON.stringify({
  ok: false,
  exit_code: 2,
  command: 'validate',
  stage: null,
  error: {
    code: 'missing_key',
    message: "Missing required key 'project'.",
    hint: 'Add it.',
    field_path: 'project',
    did_you_mean: null,
  },
  artifacts: [],
  next: [],
  data: { errors: [] },
});

test('a missing interpreter maps to env_python_missing and exit 4', () => {
  const result = cli(['validate', 'x', '--json'], {
    env: { DISTILL_STUDIO_PYTHON: '/nonexistent/python3' },
  });

  assert.equal(result.code, 4);
  assert.equal(result.json.ok, false);
  assert.equal(result.json.exit_code, 4);
  assert.equal(result.json.error.code, 'env_python_missing');
  assert.match(result.json.error.hint, /DISTILL_STUDIO_PYTHON/);
  assert.match(result.json.error.hint, /pip install/);
});

test('a non-json engine command with a missing interpreter exits 4', () => {
  const result = cli(['validate', 'x'], {
    env: { DISTILL_STUDIO_PYTHON: '/nonexistent/python3' },
  });

  assert.equal(result.code, 4);
  assert.match(result.stderr, /env_python_missing/);
});

test('an unimportable pipeline package maps to env_pipeline_missing', () => {
  const stub = stubMissingPipelinePython();

  const result = cli(['validate', 'x', '--json'], { env: { DISTILL_STUDIO_PYTHON: stub } });

  assert.equal(result.code, 4);
  assert.equal(result.json.error.code, 'env_pipeline_missing');
  assert.match(result.json.error.hint, /pip install -e \.\/packages\/pipeline/);
});

test('an old interpreter maps to env_python_missing', () => {
  const dir = tempDir('distill-stub-old-');
  const file = path.join(dir, 'python-old');
  writeFileSync(
    file,
    [
      '#!/bin/sh',
      'if [ "$1" = "-c" ]; then',
      '  case "$2" in',
      "    *sys.version_info*) echo '3.9.18'; exit 0 ;;",
      '  esac',
      'fi',
      'exit 0',
      '',
    ].join('\n'),
    'utf8',
  );
  chmodSync(file, 0o755);

  const result = cli(['validate', 'x', '--json'], { env: { DISTILL_STUDIO_PYTHON: file } });

  assert.equal(result.code, 4);
  assert.equal(result.json.error.code, 'env_python_missing');
  assert.match(result.json.error.message, /3\.9/);
});

test('engine output and exit code pass through unchanged', () => {
  const stub = stubEnginePython(`cat <<'JSON'
${ENVELOPE}
JSON
exit 2`);

  const result = cli(['validate', 'somewhere', '--json'], {
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 2);
  assert.equal(result.stdout.trim(), ENVELOPE);
  assert.deepEqual(result.json, JSON.parse(ENVELOPE));
});

test('garbage stdout maps to engine_failed', () => {
  const stub = stubEnginePython('echo not-json; exit 0');

  const result = cli(['validate', 'somewhere', '--json'], {
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 1);
  assert.equal(result.json.error.code, 'engine_failed');
  assert.match(result.json.error.hint, /python -m distill_studio_pipeline\.cli/);
});

test('a crashing engine maps to engine_failed', () => {
  const stub = stubEnginePython('echo boom >&2; exit 7');

  const result = cli(['config', 'check', 'somewhere', '--json'], {
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 1);
  assert.equal(result.json.error.code, 'engine_failed');
});

test('config check passes --export-schema and --json to the engine', () => {
  const dir = tempDir('distill-args-');
  const log = path.join(dir, 'args.log');
  const schemaPath = path.join(dir, 'out', 'distill.schema.json');
  const success = ENVELOPE.replace('"ok":false', '"ok":true').replace(
    '"exit_code":2',
    '"exit_code":0',
  );
  const stub = stubEnginePython(
    `for arg in "$@"; do printf '%s\\n' "$arg" >> "${log}"; done
cat <<'JSON'
${success}
JSON
exit 0`,
  );

  const result = cli(['config', 'check', 'somewhere', '--export-schema', schemaPath, '--json'], {
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0);
  assert.ok(existsSync(log));
  const logged = readFileSync(log, 'utf8');
  assert.match(logged, /--export-schema/);
  assert.match(logged, /distill\.schema\.json/);
  assert.match(logged, /--json/);
  assert.match(logged, /^validate$|^config$/m);
});

test('bare --export-schema is forwarded to the engine as a valueless flag', () => {
  const dir = tempDir('distill-args-');
  const log = path.join(dir, 'args.log');
  const success = ENVELOPE.replace('"ok":false', '"ok":true').replace(
    '"exit_code":2',
    '"exit_code":0',
  );
  const stub = stubEnginePython(
    `for arg in "$@"; do printf '%s\\n' "$arg" >> "${log}"; done
cat <<'JSON'
${success}
JSON
exit 0`,
  );

  const result = cli(['config', 'check', 'somewhere', '--export-schema', '--json'], {
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0);
  const args = readFileSync(log, 'utf8').trim().split('\n');
  assert.ok(args.includes('--export-schema'));
  const index = args.indexOf('--export-schema');
  assert.equal(args[index + 1], '--json', `--export-schema must not take an argument: ${args}`);
});

test('a real engine writes the default schema for a bare --export-schema', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const { dir, configPath } = projectWithConfig();
  const env = { ...process.env, DISTILL_STUDIO_PYTHON: python };

  const result = cli(['config', 'check', configPath, '--export-schema', '--json'], {
    cwd: dir,
    env,
  });

  assert.equal(result.code, 0, result.stdout);
  const expected = path.join('presets', 'distill.schema.json');
  assert.deepEqual(result.json.artifacts, [expected]);
  assert.ok(existsSync(path.join(dir, expected)));
  assert.match(readFileSync(path.join(dir, expected), 'utf8'), /2020-12\/schema/);
});

test('a real engine validates a generated configuration', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const { configPath } = projectWithConfig();
  const env = { ...process.env, DISTILL_STUDIO_PYTHON: python };

  const validate = cli(['validate', configPath, '--json'], { env });
  assert.equal(validate.code, 0, validate.stdout);
  assert.equal(validate.json.ok, true);
  assert.equal(validate.json.data.config_path, configPath);

  const check = cli(['config', 'check', configPath, '--json'], { env });
  assert.equal(check.code, 0, check.stdout);

  const dir = tempDir('distill-schema-');
  const schemaPath = path.join(dir, 'distill.schema.json');
  const exported = cli(['config', 'check', configPath, '--export-schema', schemaPath, '--json'], {
    env,
  });
  assert.equal(exported.code, 0, exported.stdout);
  assert.deepEqual(exported.json.artifacts, [schemaPath]);
});

test('a real engine reports an invalid configuration with all errors', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const { configPath } = projectWithConfig('version: 1\npaths:\n  work_root: ./work\n');
  const env = { ...process.env, DISTILL_STUDIO_PYTHON: python };

  const result = cli(['validate', configPath, '--json'], { env });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'missing_key');
  assert.equal(result.json.error.field_path, 'project');
  assert.ok(result.json.data.errors.length >= 1);
});
