import assert from 'node:assert/strict';
import { test } from 'node:test';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';

import { cli, projectWithConfig, tempDir } from './helpers.js';
import { findPipelinePython } from './python.js';

test('init writes a distill.yaml that validates and reports artifacts', () => {
  const dir = tempDir('distill-init-');
  const target = path.join(dir, 'proj');

  const result = cli(['init', target, '--json'], { env: {} });

  assert.equal(result.code, 0);
  assert.equal(result.json.ok, true);
  assert.equal(result.json.command, 'init');
  const configPath = path.join(target, 'distill.yaml');
  assert.deepEqual(result.json.artifacts, [configPath]);
  assert.equal(result.json.data.project, 'proj');
  assert.equal(result.json.data.preset, 'qwen3.5-0.8b');
  const text = readFileSync(configPath, 'utf8');
  assert.match(text, /^project: proj$/m);
  assert.match(text, /^version: 1$/m);
  assert.match(text, /id: synthesize/);
  assert.match(text, /pass_rate/);
});

test('init output passes the real engine validator when available', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const dir = tempDir('distill-init-');
  const target = path.join(dir, 'proj');
  const env = { ...process.env, DISTILL_STUDIO_PYTHON: python };

  assert.equal(cli(['init', target, '--json'], { env }).code, 0);
  const validated = cli(['validate', path.join(target, 'distill.yaml'), '--json'], { env });
  assert.equal(validated.code, 0, validated.stdout);
  assert.equal(validated.json.ok, true);
});

test('init accepts an explicit preset and records it', () => {
  const dir = tempDir('distill-init-');
  const result = cli(['init', path.join(dir, 'p'), '--preset', 'lfm2-700m', '--json'], {
    env: {},
  });

  assert.equal(result.code, 0);
  const text = readFileSync(path.join(dir, 'p', 'distill.yaml'), 'utf8');
  assert.match(text, /preset: lfm2-700m/);
});

test('init refuses to overwrite an existing file and preserves its bytes', () => {
  const { dir, configPath } = projectWithConfig();
  const before = createHash('sha256').update(readFileSync(configPath)).digest('hex');

  const result = cli(['init', dir, '--json'], { env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'file_exists');
  assert.equal(result.json.ok, false);
  const after = createHash('sha256').update(readFileSync(configPath)).digest('hex');
  assert.equal(after, before);
});

test('init rejects an unknown preset', () => {
  const dir = tempDir('distill-init-');
  const result = cli(['init', path.join(dir, 'p'), '--preset', 'nope', '--json'], { env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'unknown_preset');
  assert.match(result.json.error.hint, /qwen3\.5-0\.8b/);
  assert.equal(existsSync(path.join(dir, 'p')), false);
});

test('init rejects an unsupported template and names the four valid ids', () => {
  const dir = tempDir('distill-init-');
  const result = cli(['init', path.join(dir, 'p'), '--template', 'not-a-template', '--json'], {
    env: {},
  });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'unsupported_template');
  assert.match(result.json.error.hint, /toy-nlu, structured-extract, chat-assistant, minimal/);
  assert.equal(existsSync(path.join(dir, 'p')), false);
});

test('init --dry-run plans files without writing them', () => {
  const dir = tempDir('distill-init-');
  const target = path.join(dir, 'planned');

  const result = cli(['init', target, '--dry-run', '--json'], { env: {} });

  assert.equal(result.code, 0);
  assert.deepEqual(result.json.data.planned_paths, [path.join(target, 'distill.yaml')]);
  assert.deepEqual(result.json.artifacts, []);
  assert.equal(existsSync(target), false);
});

test('init non-json mode prints the written path', () => {
  const dir = tempDir('distill-init-');
  const result = cli(['init', path.join(dir, 'p')], { env: {} });

  assert.equal(result.code, 0);
  assert.match(result.stdout, /Initialized/);
});

test('init works in the current directory by default', () => {
  const dir = tempDir('distill-init-cwd-');
  writeFileSync(path.join(dir, 'keep.txt'), 'x');

  const result = cli(['init', '--json'], { cwd: dir, env: {} });

  assert.equal(result.code, 0);
  assert.equal(result.json.data.project, path.basename(dir));
  assert.equal(existsSync(path.join(dir, 'distill.yaml')), true);
});
