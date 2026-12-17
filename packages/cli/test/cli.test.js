import assert from 'node:assert/strict';
import { test } from 'node:test';
import { writeFileSync } from 'node:fs';
import path from 'node:path';

import { run } from '../src/cli.js';
import { VERSION } from '../src/version.js';
import { loadPresets, presetIds } from '../src/presets.js';
import { cli, projectWithConfig, tempDir, VALID_CONFIG } from './helpers.js';

function capture() {
  const chunks = [];
  return {
    io: {
      out: (text) => chunks.push(text),
      err: (text) => chunks.push(text),
    },
    text: () => chunks.join(''),
  };
}

test('--version prints a SemVer version', () => {
  const sink = capture();
  assert.equal(run(['--version'], sink.io), 0);
  assert.equal(sink.text().trim(), VERSION);
  assert.match(sink.text().trim(), /^\d+\.\d+\.\d+$/);
});

test('-v behaves like --version', () => {
  const sink = capture();
  assert.equal(run(['-v'], sink.io), 0);
  assert.equal(sink.text().trim(), VERSION);
});

test('--help exits 0 and prints usage', () => {
  const sink = capture();
  assert.equal(run(['--help'], sink.io), 0);
  assert.match(sink.text(), /Usage:/);
});

test('no arguments prints usage and exits 0', () => {
  const sink = capture();
  assert.equal(run([], sink.io), 0);
  assert.match(sink.text(), /Usage:/);
});

test('unknown command exits 2', () => {
  const sink = capture();
  assert.equal(run(['nope'], sink.io), 2);
  assert.match(sink.text(), /Unknown command: nope/);
});

test('unknown command in --json mode emits a usage_error envelope', () => {
  const result = cli(['nope', '--json'], { env: {} });
  assert.equal(result.code, 2);
  assert.equal(result.json.ok, false);
  assert.equal(result.json.error.code, 'usage_error');
});

test('--json is accepted anywhere in argv', () => {
  const result = cli(['models', '--json', 'list'], { env: {} });
  assert.equal(result.code, 0);
  assert.equal(result.json.command, 'models list');
});

test('the envelope has exactly the documented keys', () => {
  const result = cli(['models', 'list', '--json'], { env: {} });
  assert.deepEqual(Object.keys(result.json).sort(), [
    'artifacts',
    'command',
    'data',
    'error',
    'exit_code',
    'next',
    'ok',
    'stage',
  ]);
});

test('the error object has exactly the documented keys', () => {
  const result = cli(['nope', '--json'], { env: {} });
  assert.deepEqual(Object.keys(result.json.error).sort(), [
    'code',
    'did_you_mean',
    'field_path',
    'hint',
    'message',
  ]);
});

test('a missing value after -c is a usage error', () => {
  const result = cli(['-c', '--json'], { env: {} });
  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'usage_error');
});

test('the preset catalogue exposes eight presets in order', () => {
  assert.deepEqual(presetIds(), [
    'qwen3.5-0.8b',
    'qwen3-0.6b',
    'qwen3-1.7b',
    'qwen3.5-2b',
    'qwen3.5-4b',
    'minicpm5-1b',
    'lfm2.5-1.2b-instruct',
    'lfm2-700m',
  ]);
  for (const preset of loadPresets()) {
    for (const key of [
      'id',
      'display_name',
      'params_b',
      'hf_repo',
      'modelscope_repo',
      'recommended_for',
      'license',
      'license_verified',
      'license_display',
      'default_recipe',
      'download',
    ]) {
      assert.ok(preset[key] !== undefined, `${preset.id} is missing ${key}`);
    }
    assert.equal(preset.license_verified, true, preset.id);
    assert.ok(['apache-2.0', 'other'].includes(preset.license), preset.id);
    if (preset.id.startsWith('lfm')) {
      assert.equal(preset.license_name, 'lfm1.0', preset.id);
    }
  }
  assert.match(VALID_CONFIG, /qwen3\.5-0\.8b/);
});

test('commands read the default config path from the cwd', () => {
  const dir = tempDir('distill-cwd-');
  writeFileSync(path.join(dir, 'distill.yaml'), VALID_CONFIG, 'utf8');
  const result = cli(['status', '--json'], { cwd: dir, env: {} });
  assert.equal(result.code, 0);
  assert.equal(result.json.data.config_path, path.join(dir, 'distill.yaml'));
});

test('projectWithConfig helper produces a readable config', () => {
  const { configPath } = projectWithConfig();
  assert.ok(configPath.endsWith('distill.yaml'));
});
