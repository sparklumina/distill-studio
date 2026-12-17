import assert from 'node:assert/strict';
import { test } from 'node:test';
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { cli, tempDir } from './helpers.js';
import { findPipelinePython } from './python.js';
import { locateTemplate } from '../src/templates.js';

const REPO_ROOT = fileURLToPath(new URL('../../..', import.meta.url));

const FULL_TEMPLATES = {
  'toy-nlu': {
    preset: 'qwen3.5-0.8b',
    files: [
      '.gitignore',
      'README.md',
      'distill.yaml',
      'domain/README.md',
      'domain/domain.yaml',
      'domain/gold/heldout.jsonl',
      'domain/judges/llm_default.md',
      'domain/judges/llm_default.yaml',
      'domain/judges/toy_nlu.yaml',
      'domain/seeds/seed.jsonl',
      'domain/tasks.yaml',
      'domain/templates.yaml',
    ],
  },
  'structured-extract': {
    preset: 'qwen3.5-0.8b',
    files: [
      '.gitignore',
      'README.md',
      'distill.yaml',
      'domain/domain.yaml',
      'domain/gold/heldout.jsonl',
      'domain/judges/extract_fields.yaml',
      'domain/seeds/seed.jsonl',
      'domain/templates.yaml',
    ],
  },
  'chat-assistant': {
    preset: 'qwen3.5-2b',
    files: [
      '.gitignore',
      'README.md',
      'distill.yaml',
      'domain/domain.yaml',
      'domain/gold/heldout.jsonl',
      'domain/judges/assistant_rule.yaml',
      'domain/judges/llm_default.md',
      'domain/judges/llm_default.yaml',
      'domain/seeds/seed.jsonl',
      'domain/templates.yaml',
      'samples/transcripts.jsonl',
    ],
  },
};

/**
 * @param {string} dir
 * @returns {string[]} relative file paths, sorted
 */
function listRelative(dir) {
  /** @type {string[]} */
  const files = [];
  /** @param {string} current @param {string} prefix */
  const walk = (current, prefix) => {
    for (const entry of readdirSync(current, { withFileTypes: true })) {
      const relative = prefix ? `${prefix}/${entry.name}` : entry.name;
      if (entry.isDirectory()) {
        walk(path.join(current, entry.name), relative);
      } else {
        files.push(relative);
      }
    }
  };
  walk(dir, '');
  return files.sort();
}

/**
 * @param {string} id
 * @param {string} target
 * @returns {{code: number, json: any, stdout: string, stderr: string}}
 */
function initTemplate(id, target) {
  return cli(['init', target, '--template', id, '--json'], { env: {} });
}

test('DISTILL_STUDIO_TEMPLATES_DIR takes priority and must exist', () => {
  const override = tempDir('distill-tpl-override-');
  mkdirSync(path.join(override, 'toy-nlu'));
  const located = locateTemplate('toy-nlu', { env: { DISTILL_STUDIO_TEMPLATES_DIR: override } });
  assert.equal(located.ok, true);
  assert.equal(located.source, 'env');
  assert.equal(located.dir, path.join(override, 'toy-nlu'));

  const missing = locateTemplate('toy-nlu', {
    env: { DISTILL_STUDIO_TEMPLATES_DIR: path.join(override, 'absent') },
  });
  assert.equal(missing.ok, false);
  assert.equal(missing.error.code, 'templates_dir_missing');
});

test('init copies each full template and rewrites project and preset', () => {
  for (const [id, expected] of Object.entries(FULL_TEMPLATES)) {
    const dir = tempDir('distill-tpl-');
    const target = path.join(dir, `${id}-project`);
    const result = initTemplate(id, target);

    assert.equal(result.code, 0, `${id}: ${result.stdout}${result.stderr}`);
    assert.equal(result.json.data.template, id);
    assert.equal(result.json.data.project, `${id}-project`);
    assert.equal(result.json.data.preset, expected.preset);
    assert.deepEqual(listRelative(target), expected.files, `${id} file set`);
    assert.deepEqual(
      [...result.json.artifacts].sort(),
      expected.files.map((file) => path.join(target, file)).sort(),
    );
    const config = readFileSync(path.join(target, 'distill.yaml'), 'utf8');
    assert.match(config, new RegExp(`^project: ${id}-project$`, 'm'));
    assert.match(config, new RegExp(`^ {2}preset: ${expected.preset.replace(/\./g, '\\.')}$`, 'm'));
  }
});

test('explicit minimal init still writes only distill.yaml', () => {
  const dir = tempDir('distill-tpl-');
  const target = path.join(dir, 'minimal-project');
  const result = cli(['init', target, '--template', 'minimal', '--json'], { env: {} });

  assert.equal(result.code, 0, result.stdout);
  assert.deepEqual(listRelative(target), ['distill.yaml']);
  assert.match(
    readFileSync(path.join(target, 'distill.yaml'), 'utf8'),
    /^project: minimal-project$/m,
  );
});

test('the minimal default still accepts a non-empty directory', () => {
  const dir = tempDir('distill-tpl-cwd-');
  writeFileSync(path.join(dir, 'notes.txt'), 'keep me\n');
  const result = cli(['init', '--json'], { cwd: dir, env: {} });

  assert.equal(result.code, 0, result.stdout);
  assert.deepEqual(listRelative(dir).sort(), ['distill.yaml', 'notes.txt']);
});

test('template init dry-run plans every file and writes nothing', () => {
  const dir = tempDir('distill-tpl-dry-');
  const target = path.join(dir, 'planned');
  const result = cli(['init', target, '--template', 'structured-extract', '--dry-run', '--json'], {
    env: {},
  });

  assert.equal(result.code, 0, result.stdout);
  const planned = result.json.data.planned_paths.map((file) => path.relative(target, file)).sort();
  assert.deepEqual(planned, FULL_TEMPLATES['structured-extract'].files);
  assert.ok(result.json.data.planned_paths.includes(path.join(target, '.gitignore')));
  assert.deepEqual(result.json.artifacts, []);
  assert.equal(existsSync(target), false);
});

test('template init refuses a non-empty target and leaves it untouched', () => {
  const dir = tempDir('distill-tpl-occupied-');
  const target = path.join(dir, 'occupied');
  mkdirSync(target);
  writeFileSync(path.join(target, 'keep.txt'), 'unchanged\n');
  const result = initTemplate('toy-nlu', target);

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'target_not_empty');
  assert.deepEqual(listRelative(target), ['keep.txt']);
  assert.equal(readFileSync(path.join(target, 'keep.txt'), 'utf8'), 'unchanged\n');
});

test('template init accepts a preset override', () => {
  const dir = tempDir('distill-tpl-preset-');
  const target = path.join(dir, 'p');
  const result = cli(
    ['init', target, '--template', 'chat-assistant', '--preset', 'qwen3.5-0.8b', '--json'],
    { env: {} },
  );

  assert.equal(result.code, 0, result.stdout);
  assert.equal(result.json.data.preset, 'qwen3.5-0.8b');
  assert.match(
    readFileSync(path.join(target, 'distill.yaml'), 'utf8'),
    /^ {2}preset: qwen3\.5-0\.8b$/m,
  );
});

test('template init rejects an unknown preset without writing', () => {
  const dir = tempDir('distill-tpl-badpreset-');
  const target = path.join(dir, 'p');
  const result = cli(
    ['init', target, '--template', 'toy-nlu', '--preset', 'not-a-preset', '--json'],
    { env: {} },
  );

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'unknown_preset');
  assert.equal(existsSync(target), false);
});

test('toy-nlu domain pack is byte-identical to examples/toy-nlu', () => {
  const templateDomain = path.join(REPO_ROOT, 'templates', 'toy-nlu', 'domain');
  const exampleDomain = path.join(REPO_ROOT, 'examples', 'toy-nlu');
  assert.deepEqual(listRelative(templateDomain), listRelative(exampleDomain));
  for (const file of listRelative(exampleDomain)) {
    assert.deepEqual(
      readFileSync(path.join(templateDomain, file)),
      readFileSync(path.join(exampleDomain, file)),
      file,
    );
  }
});

test('every generated configuration passes the real engine validator', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const env = { DISTILL_STUDIO_PYTHON: python };
  for (const id of ['toy-nlu', 'structured-extract', 'chat-assistant', 'minimal']) {
    const dir = tempDir('distill-tpl-validate-');
    const target = path.join(dir, id);
    assert.equal(initTemplate(id, target).code, 0, `${id} init`);
    const result = cli(['validate', path.join(target, 'distill.yaml'), '--json'], { env });
    assert.equal(result.code, 0, `${id}: ${result.stdout}${result.stderr}`);
    assert.equal(result.json.ok, true);
  }
});

test('every full template freezes its template data and passes the mock gate', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const env = { DISTILL_STUDIO_PYTHON: python };
  // `init --template minimal` intentionally writes only distill.yaml, so it has
  // no domain pack to freeze. The bundled minimal directory is exercised by the
  // create-distill-studio scaffold test instead.
  for (const id of ['toy-nlu', 'structured-extract', 'chat-assistant']) {
    const dir = tempDir('distill-tpl-run-');
    const target = path.join(dir, id);
    assert.equal(initTemplate(id, target).code, 0, `${id} init`);

    const frozen = cli(
      ['data', 'freeze', '--name', `${id}-v1`, '--source', `template:${id}`, '--json'],
      { cwd: target, env },
    );
    assert.equal(frozen.code, 0, `${id} freeze: ${frozen.stdout}${frozen.stderr}`);

    const run = cli(['run', '--json'], { cwd: target, env });
    assert.equal(run.code, 0, `${id} run: ${run.stdout}${run.stderr}`);
    const gate = run.json.data.gate.gates.find((item) => item.id === 'pass_rate');
    assert.ok(gate, `${id} has a pass_rate gate`);
    assert.equal(gate.status, 'pass', `${id} gate`);
    assert.ok(gate.rate >= 0.85, `${id} rate ${gate.rate}`);
  }
});
