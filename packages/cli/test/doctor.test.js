import assert from 'node:assert/strict';
import { test } from 'node:test';
import { chmodSync, mkdirSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import path from 'node:path';

import { cli, projectWithConfig, stubEnginePython, stubPython, tempDir } from './helpers.js';

const REQUIRED_ITEMS = [
  'node',
  'python',
  'pipeline_package',
  'gpu',
  'disk',
  'ports',
  'model_weights',
  'vllm',
];

function configWith(extra) {
  const dir = tempDir('distill-doctor-');
  const configPath = path.join(dir, 'distill.yaml');
  writeFileSync(
    configPath,
    `\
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
  preset: qwen3.5-0.8b
${extra}
`,
    'utf8',
  );
  return { dir, configPath };
}

function item(items, id) {
  const found = items.find((entry) => entry.id === id);
  assert.ok(found, `missing doctor item ${id}`);
  return found;
}

test('doctor reports every required item with the documented shape', () => {
  const stub = stubEnginePython('exit 1');
  const result = cli(['doctor', '--json'], { env: { DISTILL_STUDIO_PYTHON: stub } });

  assert.equal(result.code, 0, result.stdout);
  assert.equal(result.json.command, 'doctor');
  const items = result.json.data.items;
  const ids = items.map((entry) => entry.id);
  assert.deepEqual([...ids].sort(), [...REQUIRED_ITEMS].sort());
  assert.equal(new Set(ids).size, ids.length, 'doctor item ids must be unique');
  for (const entry of items) {
    assert.equal(typeof entry.id, 'string');
    assert.ok(['ok', 'warn', 'fail', 'skip'].includes(entry.status), entry.status);
    assert.equal(typeof entry.detail, 'string');
    assert.equal(typeof entry.fix, 'string');
  }
});

test('doctor fails with a copy-paste fix when DISTILL_STUDIO_PYTHON is broken', () => {
  const result = cli(['doctor', '--json'], {
    env: { DISTILL_STUDIO_PYTHON: '/nonexistent/python3' },
  });

  assert.equal(result.code, 4);
  assert.equal(result.json.ok, false);
  const python = item(result.json.data.items, 'python');
  assert.equal(python.status, 'fail');
  assert.match(python.fix, /DISTILL_STUDIO_PYTHON/);
  assert.equal(item(result.json.data.items, 'pipeline_package').status, 'skip');
});

test('doctor reads ports and model weights from the configuration', () => {
  const { configPath } = configWith('service:\n  port: 18427\ninference:\n  port: 18440\n');

  const result = cli(['doctor', '-c', configPath, '--json'], { env: {} });

  const items = result.json.data.items;
  const ports = item(items, 'ports');
  assert.match(ports.detail, /18427/);
  assert.match(ports.detail, /18440/);
  assert.ok(['ok', 'warn', 'skip'].includes(ports.status), ports.status);
  assert.equal(
    items.filter((entry) => entry.id.startsWith('ports')).length,
    1,
    'only one ports item is emitted',
  );
  const weights = item(items, 'model_weights');
  assert.equal(weights.status, 'warn');
  assert.match(weights.fix, /models download-guide qwen3\.5-0\.8b/);
});

test('doctor reports present weights as ok', () => {
  const { dir, configPath } = configWith('');
  mkdirSync(path.join(dir, 'weights', 'qwen3.5-0.8b'), { recursive: true });

  const result = cli(['doctor', '-c', configPath, '--json'], { env: {} });

  assert.equal(item(result.json.data.items, 'model_weights').status, 'ok');
});

test('doctor reports config_not_found for an explicit missing config', () => {
  const dir = tempDir('distill-doctor-');
  const result = cli(['doctor', '-c', path.join(dir, 'absent.yaml'), '--json'], { env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'config_not_found');
});

test('doctor warns when a configured port is busy', async () => {
  const server = createServer();
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const busyPort = server.address().port;
  try {
    const { configPath } = configWith(`service:\n  port: ${busyPort}\n`);
    const result = cli(['doctor', '-c', configPath, '--json'], { env: {} });

    const ports = item(result.json.data.items, 'ports');
    assert.equal(ports.status, 'warn');
    assert.match(ports.detail, new RegExp(String(busyPort)));
    assert.match(ports.fix, /distill\.yaml/);
  } finally {
    await new Promise((resolve) => server.close(resolve));
  }
});

test('doctor non-json mode prints one line per item', () => {
  const stub = stubEnginePython('exit 1');
  const result = cli(['doctor'], { env: { DISTILL_STUDIO_PYTHON: stub } });

  assert.equal(result.code, 0);
  assert.match(result.stdout, /\[(ok|warn|fail|skip)\] node:/);
});

test('doctor keeps working when the config has no preset', () => {
  const stub = stubEnginePython('exit 1');
  const { configPath } = projectWithConfig();
  const result = cli(['doctor', '-c', configPath, '--json'], {
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0);
});

/** A PATH directory holding only the executables a test wants visible. */
function isolatedPath(entries = {}) {
  const dir = tempDir('distill-bin-');
  for (const [name, body] of Object.entries(entries)) {
    const file = path.join(dir, name);
    writeFileSync(file, `#!/bin/sh\n${body}\n`, 'utf8');
    chmodSync(file, 0o755);
  }
  return dir;
}

/** Python stub that answers version/import/vllm probes and the MPS probe. */
function stubMpsPython(answer) {
  return stubPython(
    [
      'if [ "$1" = "-c" ]; then',
      '  case "$2" in',
      "    *sys.version_info*) echo '3.11.8'; exit 0 ;;",
      '    *distill_studio_pipeline*) exit 0 ;;',
      '    *vllm*) exit 1 ;;',
      '    *torch*) printf \'%s\\n\' "' + answer + '"; exit 0 ;;',
      '  esac',
      'fi',
      'exit 1',
    ].join('\n'),
  );
}

test('doctor reports an NVIDIA card as an ok gpu when nvidia-smi answers', () => {
  const bin = isolatedPath({ 'nvidia-smi': "echo 'Fake RTX 4090, 24564 MiB'" });
  const stub = stubMpsPython('mps');
  const result = cli(['doctor', '--json'], {
    env: { PATH: bin, DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0, result.stdout);
  const gpu = item(result.json.data.items, 'gpu');
  assert.equal(gpu.status, 'ok');
  assert.match(gpu.detail, /NVIDIA GPU: Fake RTX 4090, 24564 MiB/);
  assert.doesNotMatch(gpu.detail, /MPS/);
});

test('doctor falls back to Apple MPS when nvidia-smi is missing', () => {
  const bin = isolatedPath({});
  const stub = stubMpsPython('mps');
  const result = cli(['doctor', '--json'], {
    env: { PATH: bin, DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0, result.stdout);
  const gpu = item(result.json.data.items, 'gpu');
  assert.equal(gpu.status, 'ok');
  assert.match(gpu.detail, /Apple GPU \(MPS\): real training available \(slow\)/);
  assert.match(gpu.fix, /training\.adapter: sft/);
  assert.match(gpu.fix, /distill-studio-pipeline\[train\]/);
});

test('doctor warns and mentions Apple silicon when torch cannot use MPS', () => {
  const bin = isolatedPath({});
  const noTorch = stubMpsPython('no_torch');
  const none = cli(['doctor', '--json'], {
    env: { PATH: bin, DISTILL_STUDIO_PYTHON: noTorch },
  });
  const noTorchGpu = item(none.json.data.items, 'gpu');
  assert.equal(noTorchGpu.status, 'warn');
  assert.match(noTorchGpu.detail, /torch is not installed/);
  assert.match(noTorchGpu.fix, /distill-studio-pipeline\[train\]/);

  const noMps = stubMpsPython('no_mps');
  const plain = cli(['doctor', '--json'], {
    env: { PATH: bin, DISTILL_STUDIO_PYTHON: noMps },
  });
  const plainGpu = item(plain.json.data.items, 'gpu');
  assert.equal(plainGpu.status, 'warn');
  assert.match(plainGpu.detail, /No NVIDIA GPU detected/);
  assert.match(plainGpu.fix, /Apple silicon/);
  assert.match(plainGpu.fix, /MPS/);
});

test('doctor does not throw when the MPS probe fails or times out', () => {
  const bin = isolatedPath({});
  const broken = stubPython('exit 9');
  const result = cli(['doctor', '--json'], {
    env: { PATH: bin, DISTILL_STUDIO_PYTHON: broken },
  });

  assert.equal(result.code, 4, 'a broken python still fails the python item, not the probe');
  const gpu = item(result.json.data.items, 'gpu');
  assert.equal(gpu.status, 'warn');
  assert.match(gpu.detail, /No NVIDIA GPU detected/);
});
