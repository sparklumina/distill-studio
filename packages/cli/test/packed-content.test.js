/**
 * Packed-content tests: run the CLI from a copy of the package placed outside
 * any repository checkout. This proves the bundled templates, skill and harness
 * templates are enough for `init` and `skills install` without
 * `DISTILL_STUDIO_SOURCE` or a repository parent directory.
 */

import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  cpSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  rmSync,
  symlinkSync,
} from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { tempDir } from './helpers.js';
import { findPipelinePython } from './python.js';

const PACKAGE_DIR = fileURLToPath(new URL('..', import.meta.url));
const REPO_ROOT = fileURLToPath(new URL('../../..', import.meta.url));
const TOY_FILES = [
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
];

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
 * Copy the package outside the repository and resolve its one runtime
 * dependency through the repository's installed tree.
 * @param {string} parent
 * @returns {string} the copied package root
 */
function unpackPackage(parent) {
  const packageDir = path.join(parent, 'distill-studio-package');
  cpSync(PACKAGE_DIR, packageDir, {
    recursive: true,
    filter: (source) => path.basename(source) !== 'node_modules',
  });
  symlinkSync(path.join(REPO_ROOT, 'node_modules'), path.join(packageDir, 'node_modules'), 'dir');
  return packageDir;
}

/**
 * @param {string} packageDir
 * @param {string[]} args
 * @param {{cwd: string, home: string, python?: string}} options
 * @returns {{code: number, stdout: string, stderr: string, json: any}}
 */
function packedCli(packageDir, args, options) {
  const env = { ...process.env, HOME: options.home, USERPROFILE: options.home };
  delete env.DISTILL_STUDIO_SOURCE;
  delete env.DISTILL_STUDIO_TEMPLATES_DIR;
  if (options.python) {
    env.DISTILL_STUDIO_PYTHON = options.python;
  }
  const result = spawnSync(
    process.execPath,
    [path.join(packageDir, 'bin', 'distill-studio.js'), ...args],
    { cwd: options.cwd, env, encoding: 'utf8', timeout: 180000 },
  );
  let json = null;
  if (args.includes('--json') && result.stdout.trim()) {
    json = JSON.parse(result.stdout);
  }
  return { code: result.status ?? -1, stdout: result.stdout, stderr: result.stderr, json };
}

test('a packed CLI initializes toy-nlu from its bundled template', () => {
  const parent = tempDir('distill-packed-init-');
  try {
    const packageDir = unpackPackage(parent);
    const home = path.join(parent, 'home');
    mkdirSync(home);
    const project = path.join(parent, 'demo');
    const init = packedCli(packageDir, ['init', project, '--template', 'toy-nlu', '--json'], {
      cwd: parent,
      home,
    });

    assert.equal(init.code, 0, init.stderr);
    assert.equal(init.json.ok, true);
    assert.deepEqual(listRelative(project), TOY_FILES);
    assert.ok(existsSync(path.join(project, '.gitignore')));
    assert.ok(!existsSync(path.join(project, 'gitignore')));

    for (const file of listRelative(path.join(REPO_ROOT, 'templates', 'toy-nlu', 'domain'))) {
      assert.deepEqual(
        readFileSync(path.join(project, 'domain', file)),
        readFileSync(path.join(REPO_ROOT, 'templates', 'toy-nlu', 'domain', file)),
        `demo/domain/${file} differs from the template`,
      );
    }

    const python = findPipelinePython();
    if (!python) {
      return;
    }
    const validated = packedCli(packageDir, ['validate', '--json'], {
      cwd: project,
      home,
      python,
    });
    assert.equal(validated.code, 0, validated.stdout + validated.stderr);

    const frozen = packedCli(
      packageDir,
      ['data', 'freeze', '--name', 'toy-v1', '--source', 'template:toy-nlu', '--json'],
      { cwd: project, home, python },
    );
    assert.equal(frozen.code, 0, frozen.stdout + frozen.stderr);

    const run = packedCli(packageDir, ['run', '--adapter', 'mock', '--json'], {
      cwd: project,
      home,
      python,
    });
    assert.equal(run.code, 0, run.stdout + run.stderr);
    const gate = run.json.data.gate.gates.find((item) => item.id === 'pass_rate');
    assert.ok(gate, 'the run reports a pass_rate gate');
    assert.equal(gate.status, 'pass');
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('a packed CLI installs the bundled skill and harness blocks', () => {
  const parent = tempDir('distill-packed-skills-');
  try {
    const packageDir = unpackPackage(parent);
    const home = path.join(parent, 'home');
    mkdirSync(path.join(home, '.codex'), { recursive: true });
    mkdirSync(path.join(home, '.claude'), { recursive: true });
    const cwd = path.join(parent, 'project');
    mkdirSync(cwd);

    const first = packedCli(packageDir, ['skills', 'install', '--for', 'all', '--json'], {
      cwd,
      home,
    });
    assert.equal(first.code, 0, first.stderr);
    assert.equal(first.json.ok, true);
    const byHarness = (payload) =>
      Object.fromEntries(payload.targets.map((target) => [target.harness, target]));
    const firstTargets = byHarness(first.json);
    assert.notEqual(firstTargets.codex.action, 'manual');
    assert.notEqual(firstTargets.claude.action, 'manual');
    assert.equal(firstTargets.codex.action, 'create');
    assert.equal(firstTargets.claude.action, 'create');
    assert.ok(
      existsSync(
        path.join(home, '.claude', 'skills', 'distill-studio', 'references', 'adapters.md'),
      ),
    );

    const second = packedCli(packageDir, ['skills', 'install', '--for', 'all', '--json'], {
      cwd,
      home,
    });
    assert.equal(second.code, 0, second.stderr);
    const secondTargets = byHarness(second.json);
    assert.equal(secondTargets.codex.action, 'unchanged');
    assert.equal(secondTargets.claude.action, 'unchanged');

    const projectFirst = packedCli(
      packageDir,
      ['skills', 'install', '--for', 'all', '--project', '--json'],
      { cwd, home },
    );
    assert.equal(projectFirst.code, 0, projectFirst.stderr);
    const projectTargets = byHarness(projectFirst.json);
    assert.equal(projectTargets.codex.action, 'create');
    assert.equal(projectTargets.claude.action, 'create');
    assert.ok(existsSync(path.join(cwd, 'AGENTS.md')));
    assert.ok(existsSync(path.join(cwd, '.claude', 'skills', 'distill-studio', 'SKILL.md')));
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});

test('a packed CLI rejects an unknown template with exit code 2', () => {
  const parent = tempDir('distill-packed-unknown-');
  try {
    const packageDir = unpackPackage(parent);
    const home = path.join(parent, 'home');
    mkdirSync(home);
    const result = packedCli(
      packageDir,
      ['init', path.join(parent, 'demo'), '--template', 'nope', '--json'],
      { cwd: parent, home },
    );
    assert.equal(result.code, 2);
    assert.equal(result.json.ok, false);
    assert.equal(result.json.error.code, 'unsupported_template');
  } finally {
    rmSync(parent, { recursive: true, force: true });
  }
});
