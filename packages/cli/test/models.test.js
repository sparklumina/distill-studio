import assert from 'node:assert/strict';
import { test } from 'node:test';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';

import { cli, projectWithConfig, tempDir } from './helpers.js';

const REQUIRED_KEYS = [
  'id',
  'display_name',
  'params_b',
  'hf_repo',
  'modelscope_repo',
  'recommended_for',
  'license',
  'license_verified',
  'license_display',
];

test('models list returns eight presets with the documented fields', () => {
  const result = cli(['models', 'list', '--json'], { env: {} });

  assert.equal(result.code, 0);
  assert.equal(result.json.data.presets.length, 8);
  assert.deepEqual(
    result.json.data.presets.map((preset) => preset.id),
    [
      'qwen3.5-0.8b',
      'qwen3-0.6b',
      'qwen3-1.7b',
      'qwen3.5-2b',
      'qwen3.5-4b',
      'minicpm5-1b',
      'lfm2.5-1.2b-instruct',
      'lfm2-700m',
    ],
  );
  for (const preset of result.json.data.presets) {
    for (const key of REQUIRED_KEYS) {
      assert.ok(preset[key] !== undefined, `${preset.id} is missing ${key}`);
    }
  }
  const byId = Object.fromEntries(result.json.data.presets.map((preset) => [preset.id, preset]));
  assert.deepEqual(
    Object.fromEntries(
      result.json.data.presets.map((preset) => [preset.id, preset.license]),
    ),
    {
      'qwen3.5-0.8b': 'apache-2.0',
      'qwen3-0.6b': 'apache-2.0',
      'qwen3-1.7b': 'apache-2.0',
      'qwen3.5-2b': 'apache-2.0',
      'qwen3.5-4b': 'apache-2.0',
      'minicpm5-1b': 'apache-2.0',
      'lfm2.5-1.2b-instruct': 'other',
      'lfm2-700m': 'other',
    },
  );
  assert.equal(byId['qwen3.5-0.8b'].license_display, 'Apache-2.0');
  assert.equal(byId['lfm2-700m'].license_name, 'lfm1.0');
  assert.equal(byId['lfm2-700m'].license_display, 'LFM Open License v1.0');
  for (const preset of result.json.data.presets) {
    assert.equal(preset.license_verified, true, preset.id);
  }
});

test('models list in non-json mode prints one line per preset', () => {
  const result = cli(['models', 'list'], { env: {} });

  assert.equal(result.code, 0);
  assert.equal(
    result.stdout
      .trim()
      .split('\n')
      .filter((line) => line.startsWith('lfm2-700m')).length,
    1,
  );
});

test('models download-guide substitutes the default models dir and reports absence', () => {
  const result = cli(['models', 'download-guide', 'qwen3.5-0.8b', '--json'], { env: {} });

  assert.equal(result.code, 0);
  assert.equal(result.json.data.present, false);
  assert.equal(result.json.data.models_dir, './work/models');
  assert.match(result.json.data.hf_cli, /Qwen\/Qwen3\.5-0\.8B/);
  assert.match(result.json.data.hf_cli, /\.\/work\/models\/qwen3\.5-0\.8b/);
  assert.match(result.json.data.modelscope_cli, /^modelscope download --model /);
  assert.match(result.json.data.mirror, /^HF_ENDPOINT=https:\/\/hf-mirror\.com /);
});

test('models download-guide reports the verified licence fields', () => {
  const lfm = cli(['models', 'download-guide', 'lfm2-700m', '--json'], { env: {} });

  assert.equal(lfm.code, 0);
  assert.equal(lfm.json.data.license, 'other');
  assert.equal(lfm.json.data.license_name, 'lfm1.0');
  assert.equal(lfm.json.data.license_display, 'LFM Open License v1.0');
  assert.equal(lfm.json.data.license_verified, true);

  const apache = cli(['models', 'download-guide', 'qwen3.5-0.8b', '--json'], { env: {} });
  assert.equal(apache.code, 0);
  assert.equal(apache.json.data.license, 'apache-2.0');
  assert.equal(apache.json.data.license_display, 'Apache-2.0');
  assert.equal(apache.json.data.license_verified, true);
  assert.equal(apache.json.data.license_name, undefined);
});

test('models download-guide uses the configured models dir and detects present weights', () => {
  const { dir, configPath } = projectWithConfig();
  mkdirSync(path.join(dir, 'weights', 'qwen3.5-0.8b'), { recursive: true });
  const configText = `\
project: demo
version: 1
paths:
  work_root: ./work
  models_dir: ./weights
stages:
  - { id: ingest, kind: builtin }
  - { id: train, kind: adapter, adapter: mock }
training:
  adapter: mock
`;
  const fs = { writeFileSync };
  fs.writeFileSync(configPath, configText);

  const result = cli(['models', 'download-guide', 'qwen3.5-0.8b', '-c', configPath, '--json'], {
    env: {},
  });

  assert.equal(result.code, 0);
  assert.equal(result.json.data.present, true);
  assert.equal(result.json.data.models_dir, './weights');
  assert.match(result.json.data.hf_cli, /\.\/weights\/qwen3\.5-0\.8b/);
  assert.equal(path.dirname(configPath), dir);
});

test('models download-guide rejects an unknown preset and lists valid ids', () => {
  const result = cli(['models', 'download-guide', 'nope', '--json'], { env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'unknown_preset');
  assert.match(result.json.error.hint, /qwen3\.5-0\.8b/);
});

test('models download-guide reports config_not_found for an explicit missing config', () => {
  const dir = tempDir('distill-models-');
  const result = cli(
    ['models', 'download-guide', 'qwen3.5-0.8b', '-c', path.join(dir, 'absent.yaml'), '--json'],
    { env: {} },
  );

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'config_not_found');
});

test('models without a subcommand is a usage error', () => {
  const result = cli(['models', '--json'], { env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'usage_error');
});

test('models pull is not implemented in this milestone', () => {
  const result = cli(['models', 'pull', 'qwen3.5-0.8b', '--json'], { env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'usage_error');
});
