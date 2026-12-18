import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

import { TEMPLATE_IDS, main, parseArgs } from '../src/cli.js';

const PACKAGE_DIR = fileURLToPath(new URL('..', import.meta.url));
const REPO_ROOT = path.resolve(PACKAGE_DIR, '../..');
const PACKAGE_TEMPLATES = path.join(PACKAGE_DIR, 'templates');
const ROOT_TEMPLATES = path.join(REPO_ROOT, 'templates');
const BIN = path.join(PACKAGE_DIR, 'bin', 'create-distill-studio.js');
const CLI_BIN = path.resolve(PACKAGE_DIR, '../cli/bin/distill-studio.js');

const ENGINE_PACKAGES = ['distill-studio-server', 'distill-studio-pipeline'];
const PYTHON_INSTALL = `pip install ${ENGINE_PACKAGES.join(' ')}`;
const CLI_INSTALL = 'npm install -g distill-studio';
const STALE_INSTALL = `${PYTHON_INSTALL} distill-studio`;

/**
 * @param {string[]} args
 * @param {string} cwd
 * @returns {{code: number, stdout: string, stderr: string}}
 */
function run(args, cwd) {
  let stdout = '';
  let stderr = '';
  const code = main(args, {
    cwd,
    out: (text) => {
      stdout += text;
    },
    err: (text) => {
      stderr += text;
    },
  });
  return { code, stdout, stderr };
}

/**
 * @param {string} prefix
 * @returns {string}
 */
function tempDir(prefix) {
  return mkdtempSync(path.join(tmpdir(), `${prefix}-`));
}

/**
 * @param {string} dir
 * @returns {string[]} relative paths, sorted
 */
function listFiles(dir) {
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

test('no arguments prints usage and succeeds', () => {
  const dir = tempDir('create-usage');
  try {
    const result = run([], dir);
    assert.equal(result.code, 0);
    assert.match(result.stdout, /Usage:/);
    assert.equal(result.stderr, '');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('--help lists the published Python and npm install commands', () => {
  const dir = tempDir('create-help-install');
  try {
    const result = run(['--help'], dir);
    assert.equal(result.code, 0, result.stderr);
    assert.ok(result.stdout.includes(PYTHON_INSTALL), 'help lists the Python engine install');
    assert.ok(result.stdout.includes(CLI_INSTALL), 'help lists the Node CLI install');
    assert.ok(!result.stdout.includes(STALE_INSTALL), 'help drops the stale combined command');
    assert.ok(
      result.stdout.includes('--prefix "$HOME/.local"'),
      'help shows the no-sudo install form',
    );
    assert.ok(
      result.stdout.includes('distill-studio-0.1.3.tgz'),
      'help names the current release asset',
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('next steps list the published install commands, not the stale one', () => {
  const parent = tempDir('create-next-install');
  try {
    const result = run([path.join(parent, 'hint-project'), '--dry-run', '--json'], parent);
    assert.equal(result.code, 0, result.stderr);
    const payload = JSON.parse(result.stdout);
    const steps = payload.next.join('\n');
    assert.ok(steps.includes(PYTHON_INSTALL), 'next lists the Python engine install');
    assert.ok(steps.includes(CLI_INSTALL), 'next lists the Node CLI install');
    assert.ok(!steps.includes(STALE_INSTALL), 'next drops the stale combined command');
    assert.ok(steps.includes('--prefix "$HOME/.local"'), 'next shows the no-sudo install form');
    assert.ok(steps.includes('distill-studio-0.1.3.tgz'), 'next names the current release asset');
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('parseArgs defaults to the toy-nlu template', () => {
  const parsed = parseArgs(['my-project', '--no-git', '--no-install']);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.options.template, 'toy-nlu');
  assert.equal(parsed.options.noGit, true);
  assert.equal(parsed.options.noInstall, true);
});

test('parseArgs rejects unknown options and missing values', () => {
  const unknown = parseArgs(['demo', '--install']);
  assert.equal(unknown.ok, false);
  assert.equal(unknown.error.code, 'usage_error');
  const missing = parseArgs(['--template']);
  assert.equal(missing.ok, false);
  assert.equal(missing.error.code, 'usage_error');
});

test('scaffolds the default template with the target name as project', () => {
  const parent = tempDir('create-default');
  const target = path.join(parent, 'acme-intents');
  try {
    const result = run([target, '--no-git'], parent);
    assert.equal(result.code, 0, result.stderr);
    assert.match(result.stdout, /Created \d+ file\(s\)/);
    const config = readFileSync(path.join(target, 'distill.yaml'), 'utf8');
    assert.match(config, /^project: acme-intents$/m);
    assert.match(config, /^ {2}preset: qwen3\.5-0\.8b$/m);
    assert.ok(readFileSync(path.join(target, '.gitignore'), 'utf8').includes('work/'));
    assert.ok(!readFileSync(path.join(target, 'distill.yaml'), 'utf8').includes('gitignore'));
    assert.ok(readdirSync(target).includes('domain'));
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('dry run plans files and writes nothing', () => {
  const parent = tempDir('create-dry');
  const target = path.join(parent, 'dry-project');
  try {
    const result = run([target, '--dry-run', '--json'], parent);
    assert.equal(result.code, 0, result.stderr);
    const payload = JSON.parse(result.stdout);
    assert.equal(payload.dry_run, true);
    assert.ok(payload.files.some((file) => file.endsWith('.gitignore')));
    assert.ok(!readdirSync(parent).includes('dry-project'));
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('refuses a non-empty target without changing it', () => {
  const parent = tempDir('create-nonempty');
  const target = path.join(parent, 'occupied');
  mkdirSync(target);
  writeFileSync(path.join(target, 'keep.txt'), 'do not touch\n');
  try {
    const result = run([target, '--json'], parent);
    assert.equal(result.code, 2);
    const payload = JSON.parse(result.stdout);
    assert.equal(payload.ok, false);
    assert.equal(payload.error.code, 'target_not_empty');
    assert.equal(readFileSync(path.join(target, 'keep.txt'), 'utf8'), 'do not touch\n');
    assert.deepEqual(listFiles(target), ['keep.txt']);
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('rejects an unknown template and lists the four ids', () => {
  const parent = tempDir('create-unknown');
  try {
    const result = run([path.join(parent, 'x'), '--template', 'nope'], parent);
    assert.equal(result.code, 2);
    assert.match(result.stderr, /unknown_template/);
    assert.match(result.stderr, /toy-nlu, structured-extract, chat-assistant, minimal/);
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('rejects an invalid preset id', () => {
  const parent = tempDir('create-preset-bad');
  try {
    const result = run([path.join(parent, 'x'), '--preset', 'bad preset'], parent);
    assert.equal(result.code, 2);
    assert.match(result.stderr, /invalid_preset/);
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('a preset override rewrites only the training preset line', () => {
  const parent = tempDir('create-preset');
  const target = path.join(parent, 'preset-project');
  try {
    const result = run([target, '--preset', 'lfm2-700m', '--no-git'], parent);
    assert.equal(result.code, 0, result.stderr);
    const config = readFileSync(path.join(target, 'distill.yaml'), 'utf8');
    assert.match(config, /^ {2}preset: lfm2-700m$/m);
    const original = readFileSync(path.join(PACKAGE_TEMPLATES, 'toy-nlu', 'distill.yaml'), 'utf8');
    assert.equal(
      config.replace('preset: lfm2-700m', 'preset: qwen3.5-0.8b').replace(/^project: .*$/m, ''),
      original.replace(/^project: .*$/m, ''),
    );
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('the four bundled templates are byte-identical to the repo templates', () => {
  for (const id of TEMPLATE_IDS) {
    const root = path.join(ROOT_TEMPLATES, id);
    const bundled = path.join(PACKAGE_TEMPLATES, id);
    const rootFiles = listFiles(root)
      .map((file) => file.replace(/^\.gitignore$/, 'gitignore'))
      .sort();
    const bundledFiles = listFiles(bundled).sort();
    assert.deepEqual(bundledFiles, rootFiles, `file list differs for ${id}`);
    for (const file of bundledFiles) {
      const rootPath = path.join(root, file === 'gitignore' ? '.gitignore' : file);
      assert.deepEqual(
        readFileSync(path.join(bundled, file)),
        readFileSync(rootPath),
        `${id}/${file} differs`,
      );
    }
  }
});

test('every template scaffolds a project whose config names the target', () => {
  const parent = tempDir('create-all');
  try {
    for (const id of TEMPLATE_IDS) {
      const target = path.join(parent, `${id}-demo`);
      const result = run([target, '--template', id, '--no-git', '--json'], parent);
      assert.equal(result.code, 0, `${id}: ${result.stderr}`);
      const payload = JSON.parse(result.stdout);
      assert.equal(payload.template, id);
      assert.equal(payload.project, `${id}-demo`);
      assert.ok(payload.files.includes(path.join(target, '.gitignore')));
      assert.match(readFileSync(path.join(target, 'distill.yaml'), 'utf8'), /^project: /m);
      assert.ok(!readdirSync(target).includes('gitignore'));
    }
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('--json prints exactly one JSON object on stdout and nothing else', () => {
  const parent = tempDir('create-json');
  try {
    const stdout = execFileSync(
      process.execPath,
      [BIN, path.join(parent, 'json-project'), '--no-git', '--json'],
      { cwd: parent, encoding: 'utf8' },
    );
    assert.equal(stdout.trim().split('\n').length, 1);
    const payload = JSON.parse(stdout);
    assert.equal(payload.ok, true);
    assert.equal(payload.dry_run, false);
    assert.equal(payload.git.skipped, true);
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('--no-install never creates install artifacts', () => {
  const parent = tempDir('create-noinstall');
  const target = path.join(parent, 'offline-project');
  try {
    const result = run([target, '--no-install', '--no-git'], parent);
    assert.equal(result.code, 0, result.stderr);
    assert.ok(!readdirSync(target).includes('node_modules'));
    assert.ok(!readdirSync(target).includes('.venv'));
    assert.match(result.stdout, /No packages were installed by this command/);
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('all four scaffolded projects run end to end with the mock adapter', (t) => {
  const python = process.env.DISTILL_STUDIO_PYTHON;
  if (!python) {
    t.skip('set DISTILL_STUDIO_PYTHON to a Python with the pipeline installed');
    return;
  }
  const env = { ...process.env, DISTILL_STUDIO_PYTHON: python };
  const parent = tempDir('create-e2e');
  try {
    for (const id of TEMPLATE_IDS) {
      const target = path.join(parent, `${id}-e2e`);
      execFileSync(process.execPath, [BIN, target, '--template', id, '--no-git', '--json'], {
        cwd: parent,
        env,
      });
      execFileSync(
        process.execPath,
        [CLI_BIN, 'data', 'freeze', '--name', `${id}-v1`, '--source', `template:${id}`, '--json'],
        { cwd: target, env, timeout: 120000 },
      );
      const stdout = execFileSync(process.execPath, [CLI_BIN, 'run', '--json'], {
        cwd: target,
        env,
        timeout: 120000,
        encoding: 'utf8',
      });
      const payload = JSON.parse(stdout);
      const gate = payload.data.gate.gates.find((item) => item.id === 'pass_rate');
      assert.ok(gate, `${id} has a pass_rate gate`);
      assert.equal(gate.status, 'pass', `${id} gate`);
    }
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});
