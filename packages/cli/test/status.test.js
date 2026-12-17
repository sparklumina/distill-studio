import assert from 'node:assert/strict';
import { test } from 'node:test';
import path from 'node:path';

import { cli, projectWithConfig, tempDir } from './helpers.js';
import { findPipelinePython } from './python.js';

test('status reports the project for a valid configuration', () => {
  const { configPath } = projectWithConfig();

  const result = cli(['status', '-c', configPath, '--json'], { env: {} });

  assert.equal(result.code, 0, result.stdout);
  assert.equal(result.json.command, 'status');
  assert.equal(result.json.data.project, 'demo');
  assert.equal(result.json.data.config_path, configPath);
  assert.equal(result.json.data.state_store, 'unavailable');
  assert.deepEqual(result.json.data.runs, []);
  assert.equal(result.json.data.work_root_exists, false);
});

test('status reports a missing configuration', () => {
  const dir = tempDir('distill-status-');
  const result = cli(['status', '-c', path.join(dir, 'absent.yaml'), '--json'], { env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'config_not_found');
});

test('status reports a missing default configuration', () => {
  const dir = tempDir('distill-status-');
  const result = cli(['status', '--json'], { cwd: dir, env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'config_not_found');
});

test('status rejects a structurally broken configuration without the engine', () => {
  const { configPath } = projectWithConfig('version: 1\npaths:\n  work_root: ./work\n');

  const result = cli(['status', '-c', configPath, '--json'], { env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'missing_key');
  assert.equal(result.json.error.field_path, 'project');
});

test('status defers to the engine when it is available', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const { configPath } = projectWithConfig();
  const env = { ...process.env, DISTILL_STUDIO_PYTHON: python };

  const result = cli(['status', '-c', configPath, '--json'], { env });

  assert.equal(result.code, 0, result.stdout);
  assert.equal(result.json.data.validation, 'engine');
  assert.equal(result.json.data.project, 'demo');
});

test('status surfaces engine field errors for an invalid configuration', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const { configPath } = projectWithConfig(
    'project: ""\nversion: 1\npaths:\n  work_root: ./work\nstages:\n  - { id: ingest }\ntraining:\n  adapter: mock\n',
  );
  const env = { ...process.env, DISTILL_STUDIO_PYTHON: python };

  const result = cli(['status', '-c', configPath, '--json'], { env });

  assert.equal(result.code, 2);
  assert.equal(result.json.ok, false);
  assert.ok(Array.isArray(result.json.data.errors));
});
