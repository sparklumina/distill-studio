import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';

import { resolveStaticDir } from '../src/static-dir.js';
import { tempDir } from './helpers.js';

function packageDir(root) {
  return path.join(root, 'node_modules', '@sparklumina', 'distill-studio');
}

function writeInstalledWeb(root, { index = true } = {}) {
  const dir = packageDir(root);
  mkdirSync(dir, { recursive: true });
  writeFileSync(
    path.join(dir, 'package.json'),
    JSON.stringify({
      name: '@sparklumina/distill-studio',
      exports: { './package.json': './package.json' },
    }),
    'utf8',
  );
  const dist = path.join(dir, 'dist');
  mkdirSync(dist, { recursive: true });
  if (index) {
    writeFileSync(path.join(dist, 'index.html'), '<div id="root"></div>', 'utf8');
  }
  return dist;
}

test('resolves a sibling global-style install from the CLI location', () => {
  const root = tempDir('distill-static-global-');
  const dist = writeInstalledWeb(root);
  const from = path.join(root, 'node_modules', 'distill-studio', 'src', 'cli.js');
  const elsewhere = tempDir('distill-static-cwd-');

  assert.equal(resolveStaticDir({ from, cwd: elsewhere }), dist);
});

test('resolves a project-local install from the cwd', () => {
  const root = tempDir('distill-static-project-');
  const dist = writeInstalledWeb(root);
  const from = path.join(tempDir('distill-static-other-'), 'src', 'cli.js');

  assert.equal(resolveStaticDir({ from, cwd: root }), dist);
});

test('returns null when the package is missing or has no built dist', () => {
  const empty = tempDir('distill-static-empty-');
  const from = path.join(empty, 'src', 'cli.js');

  assert.equal(resolveStaticDir({ from, cwd: empty }), null);

  const root = tempDir('distill-static-unbuilt-');
  writeInstalledWeb(root, { index: false });
  assert.equal(resolveStaticDir({ from: path.join(root, 'src', 'cli.js'), cwd: root }), null);
});

test('falls through to the cwd when the sibling package has no index.html', () => {
  const siblingRoot = tempDir('distill-static-sibling-');
  writeInstalledWeb(siblingRoot, { index: false });
  const cwdRoot = tempDir('distill-static-fallback-');
  const dist = writeInstalledWeb(cwdRoot);

  assert.equal(
    resolveStaticDir({
      from: path.join(siblingRoot, 'node_modules', 'distill-studio', 'src', 'cli.js'),
      cwd: cwdRoot,
    }),
    dist,
  );
});
