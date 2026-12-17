import assert from 'node:assert/strict';
import { test } from 'node:test';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { cli, projectWithConfig, stubPython, tempDir } from './helpers.js';
import { findPipelinePython } from './python.js';
import { serverOptions } from '../src/pipeline.js';
import { serverArgv } from '../src/server.js';

/** A stub that answers the version probe and records every later argv. */
function recordingPython(log, body) {
  return stubPython(
    [
      'if [ "$1" = "-c" ]; then',
      '  case "$2" in',
      "    *sys.version_info*) echo '3.11.8'; exit 0 ;;",
      '    *distill_studio_pipeline*) exit 0 ;;',
      '    *distill_studio_server*) exit 1 ;;',
      '  esac',
      'fi',
      'for arg in "$@"; do printf "%s\\n" "$arg" >> "' + log + '"; done',
      body,
    ].join('\n'),
  );
}

const OK_ENVELOPE = JSON.stringify({
  ok: true,
  exit_code: 0,
  command: 'run',
  stage: null,
  error: null,
  artifacts: ['runs/r1/metrics.json'],
  next: [],
  data: { run_id: 'r1', status: 'succeeded', verdict: 'pass' },
});

test('run forwards the pipeline command to the engine with the config path', () => {
  const dir = tempDir('distill-forward-');
  const log = path.join(dir, 'args.log');
  const stub = recordingPython(log, `cat <<'JSON'\n${OK_ENVELOPE}\nJSON\nexit 0`);
  const { dir: project, configPath } = projectWithConfig();

  const result = cli(['run', '--run-id', 'r1', '--from', 'ingest', '--json'], {
    cwd: project,
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0, result.stdout);
  assert.deepEqual(result.json, JSON.parse(OK_ENVELOPE));
  const args = readFileSync(log, 'utf8').trim().split('\n');
  assert.deepEqual(args.slice(0, 2), ['-m', 'distill_studio_pipeline.cli']);
  assert.equal(args[2], 'run');
  assert.ok(args.includes('--run-id'));
  assert.equal(args[args.indexOf('--run-id') + 1], 'r1');
  assert.equal(args[args.indexOf('--from') + 1], 'ingest');
  assert.equal(args[args.indexOf('-c') + 1], path.join(project, 'distill.yaml'));
  assert.ok(args.includes('--json'));
  assert.ok(existsSync(configPath));
});

test('data freeze forwards --name and --source and keeps the exit code', () => {
  const dir = tempDir('distill-forward-');
  const log = path.join(dir, 'args.log');
  const envelope = OK_ENVELOPE.replace('"command":"run"', '"command":"data freeze"');
  const stub = recordingPython(log, `cat <<'JSON'\n${envelope}\nJSON\nexit 0`);

  const result = cli(
    ['data', 'freeze', '--name', 'toy-v1', '--source', 'template:toy-nlu', '--json'],
    {
      cwd: dir,
      env: { DISTILL_STUDIO_PYTHON: stub },
    },
  );

  assert.equal(result.code, 0, result.stdout);
  const args = readFileSync(log, 'utf8').trim().split('\n');
  assert.deepEqual(args.slice(2, 4), ['data', 'freeze']);
  assert.equal(args[args.indexOf('--name') + 1], 'toy-v1');
  assert.equal(args[args.indexOf('--source') + 1], 'template:toy-nlu');
});

test('data validate forwards an optional --schema', () => {
  const dir = tempDir('distill-forward-');
  const log = path.join(dir, 'args.log');
  const envelope = OK_ENVELOPE.replace('"command":"run"', '"command":"data validate"');
  const stub = recordingPython(log, `cat <<'JSON'\n${envelope}\nJSON\nexit 0`);
  const schema = '{"fields":{"intent":{"type":"string","required":true}}}';

  const result = cli(
    ['data', 'validate', '--source', 'template:toy-nlu', '--schema', schema, '--json'],
    {
      cwd: dir,
      env: { DISTILL_STUDIO_PYTHON: stub },
    },
  );

  assert.equal(result.code, 0, result.stdout);
  const args = readFileSync(log, 'utf8').trim().split('\n');
  assert.deepEqual(args.slice(2, 4), ['data', 'validate']);
  assert.equal(args[args.indexOf('--source') + 1], 'template:toy-nlu');
  assert.equal(args[args.indexOf('--schema') + 1], schema);
});

test('an unknown data subcommand is a usage error that never reaches the engine', () => {
  const dir = tempDir('distill-data-');
  const result = cli(['data', 'explode', '--json'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: '/nonexistent/python3' },
  });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'usage_error');
  assert.match(result.json.error.hint, /data validate\|freeze/);
});

test('stage commands forward their options', () => {
  const dir = tempDir('distill-forward-');
  const log = path.join(dir, 'args.log');
  const stub = recordingPython(log, `cat <<'JSON'\n${OK_ENVELOPE}\nJSON\nexit 3`);

  const result = cli(['eval', '--run', 'r1', '--target', 'mock', '--json'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 3);
  const args = readFileSync(log, 'utf8').trim().split('\n');
  assert.equal(args[2], 'eval');
  assert.equal(args[args.indexOf('--run') + 1], 'r1');
  assert.equal(args[args.indexOf('--target') + 1], 'mock');
});

test('train forwards --run and the adapter override to the engine', () => {
  const dir = tempDir('distill-train-');
  const log = path.join(dir, 'args.log');
  const stub = recordingPython(log, `cat <<'JSON'\n${OK_ENVELOPE}\nJSON`);

  const result = cli(['train', '--run', 'r1', '--adapter', 'mock', '--json'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0);
  const args = readFileSync(log, 'utf8').trim().split('\n');
  assert.equal(args[2], 'train');
  assert.equal(args[args.indexOf('--run') + 1], 'r1');
  assert.equal(args[args.indexOf('--adapter') + 1], 'mock');
});

test('a missing interpreter makes run exit 4 before the engine starts', () => {
  const dir = tempDir('distill-nopy-');
  const result = cli(['run', '--json'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: '/nonexistent/python3' },
  });

  assert.equal(result.code, 4);
  assert.equal(result.json.error.code, 'env_python_missing');
});

test('serve reports env_server_missing when the server package is absent', () => {
  const stub = recordingPython(path.join(tempDir('distill-log-'), 'unused.log'), 'exit 0');

  const result = cli(['serve', '--json'], { env: { DISTILL_STUDIO_PYTHON: stub } });

  assert.equal(result.code, 4);
  assert.equal(result.json.error.code, 'env_server_missing');
  assert.match(result.json.error.hint, /pip install distill-studio-server/);
  assert.match(result.json.error.hint, /packages\/server/);
});

test('gateway without any interpreter is an environment gap', () => {
  const result = cli(['gateway', '--json'], {
    env: { DISTILL_STUDIO_PYTHON: '/nonexistent/python3' },
  });

  assert.equal(result.code, 4);
  assert.equal(result.json.error.code, 'env_server_missing');
});

test('serve forwards -m distill_studio_server.cli with --apply when available', () => {
  const dir = tempDir('distill-server-');
  const log = path.join(dir, 'args.log');
  const stub = stubPython(
    [
      'if [ "$1" = "-c" ]; then',
      '  case "$2" in',
      "    *sys.version_info*) echo '3.11.8'; exit 0 ;;",
      '    *) exit 0 ;;',
      '  esac',
      'fi',
      'for arg in "$@"; do printf "%s\\n" "$arg" >> "' + log + '"; done',
      'echo "listening"',
      'exit 0',
    ].join('\n'),
  );

  const result = cli(['serve', '--apply', '--port', '9000'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0);
  assert.match(result.stdout, /listening/);
  const args = readFileSync(log, 'utf8').trim().split('\n');
  assert.deepEqual(args.slice(0, 3), ['-m', 'distill_studio_server.cli', 'serve']);
  assert.equal(args[args.indexOf('--config') + 1], path.join(dir, 'distill.yaml'));
  assert.ok(args.includes('--apply'));
  assert.equal(args[args.indexOf('--port') + 1], '9000');
});

test('serve rejects an argument it does not understand', () => {
  const result = cli(['serve', '--explode', '--json'], { env: {} });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'usage_error');
});

test('serverOptions accepts --static-dir for serve only', () => {
  const serve = serverOptions(['--static-dir', '/tmp/dist'], 'serve');
  assert.equal(serve.error, null);
  assert.equal(serve.staticDir, '/tmp/dist');
  assert.deepEqual(serve.passthrough, ['--static-dir', '/tmp/dist']);

  const gateway = serverOptions(['--static-dir', '/tmp/dist'], 'gateway');
  assert.match(gateway.error, /Unexpected argument: --static-dir/);

  const missing = serverOptions(['--static-dir'], 'serve');
  assert.match(missing.error, /--static-dir needs a value/);
});

test('serverArgv forwards --static-dir after the config path', () => {
  const argv = serverArgv('serve', {
    configPath: '/tmp/project/distill.yaml',
    apply: false,
    passthrough: ['--static-dir', '/tmp/dist'],
  });
  assert.deepEqual(argv, [
    '-m',
    'distill_studio_server.cli',
    'serve',
    '--config',
    '/tmp/project/distill.yaml',
    '--static-dir',
    '/tmp/dist',
  ]);
});

test('serve forwards an explicit --static-dir and skips CLI auto-resolution', () => {
  const dir = tempDir('distill-static-flag-');
  const log = path.join(dir, 'args.log');
  const stub = stubPython(
    [
      'if [ "$1" = "-c" ]; then',
      '  case "$2" in',
      "    *sys.version_info*) echo '3.11.8'; exit 0 ;;",
      '    *) exit 0 ;;',
      '  esac',
      'fi',
      'echo "resolved=${DISTILL_STUDIO_RESOLVED_STATIC_DIR-}" >> "' + log + '"',
      'for arg in "$@"; do printf "%s\\n" "$arg" >> "' + log + '"; done',
      'exit 0',
    ].join('\n'),
  );

  const result = cli(['serve', '--static-dir', '/tmp/custom-dist'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0, result.stderr);
  const lines = readFileSync(log, 'utf8').trim().split('\n');
  assert.equal(lines[0], 'resolved=');
  assert.equal(lines[lines.indexOf('--static-dir') + 1], '/tmp/custom-dist');
});

test('serve respects a user DISTILL_STUDIO_STATIC_DIR without auto-resolution', () => {
  const dir = tempDir('distill-static-env-');
  const log = path.join(dir, 'args.log');
  const stub = stubPython(
    [
      'if [ "$1" = "-c" ]; then',
      '  case "$2" in',
      "    *sys.version_info*) echo '3.11.8'; exit 0 ;;",
      '    *) exit 0 ;;',
      '  esac',
      'fi',
      'echo "resolved=${DISTILL_STUDIO_RESOLVED_STATIC_DIR-}" >> "' + log + '"',
      'exit 0',
    ].join('\n'),
  );

  const result = cli(['serve'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: stub, DISTILL_STUDIO_STATIC_DIR: '/tmp/user-dist' },
  });

  assert.equal(result.code, 0, result.stderr);
  assert.equal(readFileSync(log, 'utf8').trim(), 'resolved=');
});

test('gateway rejects --static-dir', () => {
  const result = cli(['gateway', '--static-dir', '/tmp/dist', '--json'], { env: {} });
  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'usage_error');
});

test('status reads the lineage database once the pipeline has run', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const env = { ...process.env, DISTILL_STUDIO_PYTHON: python };
  const repoRoot = fileURLToPath(new URL('../../../', import.meta.url));
  const domainPack = path.join(repoRoot, 'examples', 'toy-nlu');
  const { dir } = projectWithConfig(`\
project: demo
version: 1
paths:
  work_root: ./work
  domain_pack: ${path.join(domainPack)}
stages:
  - { id: ingest, kind: builtin }
  - { id: render, kind: builtin }
  - { id: mix, kind: builtin }
  - { id: train, kind: adapter, adapter: mock }
  - { id: eval, kind: builtin, judge: rule }
  - { id: gate, kind: builtin, gates: [pass_rate] }
  - { id: report, kind: builtin }
gates:
  pass_rate: { metric: pass_rate, op: ">=", value: 0.5 }
training:
  adapter: mock
  preset: qwen3.5-0.8b
eval:
  target: mock
inference:
  lines:
    - name: default
      mode: mock
      model_name: demo
      prompt_template: "{query}"
service: { host: 127.0.0.1, port: 8427, static_dir: web/dist }
`);

  const frozen = cli(
    ['data', 'freeze', '--source', 'template:toy-nlu', '--name', 'toy-v1', '--json'],
    {
      cwd: dir,
      env,
    },
  );
  assert.equal(frozen.code, 0, frozen.stdout);

  const run = cli(['run', '--run-id', 'status-demo', '--json'], { cwd: dir, env });
  assert.equal(run.code, 0, run.stdout);

  const status = cli(['status', '--json'], { cwd: dir, env });
  assert.equal(status.code, 0, status.stdout);
  assert.equal(status.json.data.state_store, 'sqlite');
  assert.equal(status.json.data.data_versions, 1);
  assert.equal(status.json.data.runs.length, 1);
  assert.equal(status.json.data.runs[0].id, 'status-demo');
  assert.equal(status.json.data.runs[0].status, 'succeeded');
  assert.equal(status.json.data.runs[0].verdict, 'pass');
  assert.match(status.json.data.runs[0].data_version, /^v-/);
});

test('synthesize forwards its flags, sample and run id', () => {
  const dir = tempDir('distill-forward-');
  const log = path.join(dir, 'args.log');
  const envelope = OK_ENVELOPE.replace('"command":"run"', '"command":"synthesize"');
  const stub = recordingPython(log, `cat <<'JSON'\n${envelope}\nJSON\nexit 0`);

  const result = cli(
    ['synthesize', '--dry-run', '--sample', '2', '--run-id', 'synth-1', '--yes', '--json'],
    {
      cwd: dir,
      env: { DISTILL_STUDIO_PYTHON: stub },
    },
  );

  assert.equal(result.code, 0, result.stdout);
  const args = readFileSync(log, 'utf8').trim().split('\n');
  assert.equal(args[2], 'synthesize');
  assert.ok(args.includes('--dry-run'));
  assert.ok(args.includes('--yes'));
  assert.equal(args[args.indexOf('--sample') + 1], '2');
  assert.equal(args[args.indexOf('--run-id') + 1], 'synth-1');
  assert.equal(args[args.indexOf('-c') + 1], path.join(dir, 'distill.yaml'));
});

test('providers list and check forward the subcommand and options', () => {
  const dir = tempDir('distill-providers-');
  const log = path.join(dir, 'args.log');
  const envelope = OK_ENVELOPE.replace('"command":"run"', '"command":"providers check"');
  const stub = recordingPython(log, `cat <<'JSON'\n${envelope}\nJSON\nexit 0`);

  const list = cli(['providers', 'list', '--name', 'cloud_teacher', '--json'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: stub },
  });
  assert.equal(list.code, 0, list.stdout);
  let args = readFileSync(log, 'utf8').trim().split('\n');
  assert.deepEqual(args.slice(2, 4), ['providers', 'list']);
  assert.equal(args[args.indexOf('--name') + 1], 'cloud_teacher');

  writeFileSync(log, '');
  const check = cli(['providers', 'check', '--timeout', '3', '--json'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: stub },
  });
  assert.equal(check.code, 0, check.stdout);
  args = readFileSync(log, 'utf8').trim().split('\n');
  assert.deepEqual(args.slice(2, 4), ['providers', 'check']);
  assert.equal(args[args.indexOf('--timeout') + 1], '3');
});

test('an unknown providers subcommand is a usage error that never reaches the engine', () => {
  const dir = tempDir('distill-providers-');
  const result = cli(['providers', 'explode', '--json'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: '/nonexistent/python3' },
  });

  assert.equal(result.code, 2);
  assert.equal(result.json.error.code, 'usage_error');
  assert.match(result.json.error.hint, /providers list\|check/);
});

test('data validate and freeze forward an optional --merge', () => {
  const dir = tempDir('distill-merge-');
  const log = path.join(dir, 'args.log');
  const envelope = OK_ENVELOPE.replace('"command":"run"', '"command":"data freeze"');
  const stub = recordingPython(log, `cat <<'JSON'\n${envelope}\nJSON\nexit 0`);

  const result = cli(
    ['data', 'freeze', '--name', 'synth-v1', '--source', 'synth:s1', '--merge', 'template:toy-nlu', '--json'],
    { cwd: dir, env: { DISTILL_STUDIO_PYTHON: stub } },
  );

  assert.equal(result.code, 0, result.stdout);
  const args = readFileSync(log, 'utf8').trim().split('\n');
  assert.equal(args[args.indexOf('--merge') + 1], 'template:toy-nlu');
});

test('providers list renders names, roles and key presence without a key value', () => {
  const dir = tempDir('distill-render-');
  const envelope = JSON.stringify({
    ok: true,
    exit_code: 0,
    command: 'providers list',
    stage: null,
    error: null,
    artifacts: [],
    next: [],
    data: {
      providers: [
        {
          name: 'cloud_teacher',
          base_url: 'https://api.example.com/v1',
          api_key_env: 'TEACHER_API_KEY',
          model: 'example-model',
          roles: ['teacher'],
          key_present: true,
        },
        {
          name: 'mock',
          base_url: 'mock://local',
          api_key_env: null,
          model: 'mock',
          roles: ['teacher', 'judge'],
          key_present: false,
          mock: true,
        },
      ],
    },
  });
  const stub = recordingPython(path.join(dir, 'args.log'), `cat <<'JSON'\n${envelope}\nJSON`);

  const result = cli(['providers', 'list'], { cwd: dir, env: { DISTILL_STUDIO_PYTHON: stub } });

  assert.equal(result.code, 0);
  assert.match(result.stdout, /cloud_teacher: model=example-model key=TEACHER_API_KEY \(present\)/);
  assert.match(result.stdout, /mock: model=mock key=none \(not needed\)/);
  assert.match(result.stdout, /roles: teacher/);
  assert.doesNotMatch(result.stdout, /sk-/);
});

test('synthesize renders the dry-run estimate and budget', () => {
  const dir = tempDir('distill-render-');
  const envelope = JSON.stringify({
    ok: true,
    exit_code: 0,
    command: 'synthesize',
    stage: null,
    error: null,
    artifacts: [],
    next: [],
    data: {
      dry_run: true,
      estimated_calls: 4,
      estimated_tokens: 3072,
      teacher: 'mock',
      fits_budget: true,
      budget: { max_calls: 10, max_tokens: 5000, concurrency: 2 },
    },
  });
  const stub = recordingPython(path.join(dir, 'args.log'), `cat <<'JSON'\n${envelope}\nJSON`);

  const result = cli(['synthesize', '--dry-run'], {
    cwd: dir,
    env: { DISTILL_STUDIO_PYTHON: stub },
  });

  assert.equal(result.code, 0);
  assert.match(result.stdout, /synthesize dry run: 4 call\(s\), ~3072 token\(s\), teacher=mock/);
  assert.match(result.stdout, /budget: calls<=10 tokens<=5000 concurrency=2 fits=true/);
});

test('an unreachable provider keeps exit 1 and renders the error kind', () => {
  const dir = tempDir('distill-render-');
  const envelope = JSON.stringify({
    ok: false,
    exit_code: 1,
    command: 'providers check',
    stage: null,
    error: {
      code: 'provider_unreachable',
      message: '1 of 1 provider(s) unreachable: cloud_teacher.',
      hint: 'Inspect data.results.',
      field_path: null,
      did_you_mean: null,
    },
    artifacts: [],
    next: [],
    data: {
      reachable: false,
      results: [
        {
          name: 'cloud_teacher',
          reachable: false,
          error: { kind: 'auth', message: 'The endpoint rejected the key.', hint: 'Check TEACHER_API_KEY.' },
        },
      ],
    },
  });
  const stub = recordingPython(path.join(dir, 'args.log'), `cat <<'JSON'\n${envelope}\nJSON\nexit 1`);

  const result = cli(['providers', 'check'], { cwd: dir, env: { DISTILL_STUDIO_PYTHON: stub } });

  assert.equal(result.code, 1);
  assert.match(result.stderr, /cloud_teacher: unreachable \[auth\]/);
  assert.match(result.stderr, /Check TEACHER_API_KEY/);
});

test('the CLI smoke test still prints the version', () => {
  const result = cli(['--version'], { env: {} });
  assert.equal(result.code, 0);
  assert.match(result.stdout, /^\d+\.\d+\.\d+/);
});
