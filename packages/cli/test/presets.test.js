import assert from 'node:assert/strict';
import { test } from 'node:test';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO_ROOT = fileURLToPath(new URL('../../../', import.meta.url));

test('the bundled preset copy is byte-identical to the root catalogue', () => {
  const root = readFileSync(path.join(REPO_ROOT, 'presets', 'models.yaml'));
  const copy = readFileSync(fileURLToPath(new URL('../presets/models.yaml', import.meta.url)));
  assert.deepEqual(copy, root);
});

test('the pipeline package copy is byte-identical to the root catalogue', () => {
  const root = readFileSync(path.join(REPO_ROOT, 'presets', 'models.yaml'));
  const copy = readFileSync(
    path.join(
      REPO_ROOT,
      'packages',
      'pipeline',
      'src',
      'distill_studio_pipeline',
      'data',
      'models.yaml',
    ),
  );
  assert.deepEqual(copy, root);
});
