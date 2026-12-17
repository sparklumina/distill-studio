/**
 * The npm package carries byte-identical copies of the repository resources it
 * needs outside a checkout: project templates, the agent skill, harness
 * templates and the default scripts. These tests fail with the copy command to
 * run when a source file changes without refreshing the bundled mirror.
 */

import assert from 'node:assert/strict';
import { readFileSync, readdirSync, statSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

const PACKAGE_DIR = fileURLToPath(new URL('..', import.meta.url));
const REPO_ROOT = fileURLToPath(new URL('../../..', import.meta.url));
const TEMPLATE_IDS = ['toy-nlu', 'structured-extract', 'chat-assistant', 'minimal'];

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
 * Compare two trees byte for byte after mapping the bundled resource name back
 * to the repository name.
 * @param {string} source root directory (repository name)
 * @param {string} bundled bundled directory (resource name)
 * @param {{toBundled: (relative: string) => string, toSource: (relative: string) => string}} names
 * @param {string} hint command that refreshes the mirror
 * @param {string} label human label used in failure messages
 */
function assertTreesMatch(source, bundled, names, hint, label) {
  const sourceFiles = listRelative(source).map(names.toBundled).sort();
  const bundledFiles = listRelative(bundled).sort();
  assert.deepEqual(bundledFiles, sourceFiles, `${label} file list drifted; ${hint}`);
  for (const relative of bundledFiles) {
    const sourceRelative = names.toSource(relative);
    assert.deepEqual(
      readFileSync(path.join(bundled, relative)),
      readFileSync(path.join(source, sourceRelative)),
      `${label}: ${relative} differs from ${sourceRelative}; ${hint}`,
    );
  }
}

const IDENTITY = { toBundled: (relative) => relative, toSource: (relative) => relative };
const GITIGNORE = {
  toBundled: (relative) => (relative === '.gitignore' ? 'gitignore' : relative),
  toSource: (relative) => (relative === 'gitignore' ? '.gitignore' : relative),
};

test('bundled templates are byte-identical to the repository templates', () => {
  for (const id of TEMPLATE_IDS) {
    const hint = `copy from templates/${id}/ (store .gitignore as gitignore)`;
    assertTreesMatch(
      path.join(REPO_ROOT, 'templates', id),
      path.join(PACKAGE_DIR, 'presets', 'templates', id),
      GITIGNORE,
      hint,
      `template ${id}`,
    );
  }
});

test('the bundled skill is byte-identical to skills/distill-studio', () => {
  const hint = 'copy from skills/distill-studio/';
  assertTreesMatch(
    path.join(REPO_ROOT, 'skills', 'distill-studio'),
    path.join(PACKAGE_DIR, 'skills', 'distill-studio'),
    IDENTITY,
    hint,
    'bundled skill',
  );
});

test('bundled harness templates are byte-identical to harnesses/', () => {
  const hint = 'copy from harnesses/';
  assertTreesMatch(
    path.join(REPO_ROOT, 'harnesses'),
    path.join(PACKAGE_DIR, 'harnesses'),
    IDENTITY,
    hint,
    'bundled harnesses',
  );
});

test('bundled default scripts match presets/scripts and keep the executable bit', () => {
  const source = path.join(REPO_ROOT, 'presets', 'scripts');
  const bundled = path.join(PACKAGE_DIR, 'presets', 'scripts');
  const hint = 'copy from presets/scripts/ and keep the executable bit';
  const sourceScripts = readdirSync(source)
    .filter((name) => name.endsWith('.sh'))
    .sort();
  const bundledScripts = readdirSync(bundled)
    .filter((name) => name.endsWith('.sh'))
    .sort();
  assert.deepEqual(bundledScripts, sourceScripts, `bundled script list drifted; ${hint}`);
  for (const name of sourceScripts) {
    assert.deepEqual(
      readFileSync(path.join(bundled, name)),
      readFileSync(path.join(source, name)),
      `script ${name} differs; ${hint}`,
    );
    assert.equal(
      statSync(path.join(bundled, name)).mode & 0o111,
      statSync(path.join(source, name)).mode & 0o111,
      `script ${name} lost the executable bit; ${hint}`,
    );
    assert.notEqual(
      statSync(path.join(bundled, name)).mode & 0o111,
      0,
      `script ${name} is not executable; ${hint}`,
    );
  }
});
