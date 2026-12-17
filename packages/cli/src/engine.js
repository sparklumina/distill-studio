/** Python engine discovery and subprocess dispatch. */

import { spawnSync } from 'node:child_process';

import { envelope, errorObject, EXIT, failure } from './envelope.js';

const VERSION_PROBE = "import sys;print('%d.%d.%d' % sys.version_info[:3])";
const IMPORT_PROBE = 'import distill_studio_pipeline';

const INSTALL_HINT =
  'Point DISTILL_STUDIO_PYTHON at a Python 3.10+ interpreter, then install the ' +
  'pipeline package with `python3 -m pip install -e ./packages/pipeline` ' +
  '(or `python3 -m pip install distill-studio-pipeline`).';

/**
 * Find a usable Python interpreter in the documented order.
 * @param {NodeJS.ProcessEnv} env
 * @returns {{found: boolean, command: string|null, version: string|null, explicit: boolean, detail: string}}
 */
export function probePython(env = process.env) {
  const explicit = Boolean(env.DISTILL_STUDIO_PYTHON);
  const candidates = explicit ? [env.DISTILL_STUDIO_PYTHON] : ['python3', 'python'];
  for (const command of candidates) {
    const result = spawnSync(command, ['-c', VERSION_PROBE], {
      encoding: 'utf8',
      timeout: 20000,
      env,
    });
    if (result.error && result.error.code === 'ENOENT') {
      continue;
    }
    const match = String(result.stdout ?? '').match(/^(\d+)\.(\d+)\.(\d+)/m);
    if (!match) {
      continue;
    }
    const version = `${match[1]}.${match[2]}.${match[3]}`;
    const major = Number(match[1]);
    const minor = Number(match[2]);
    if (major < 3 || (major === 3 && minor < 10)) {
      return {
        found: false,
        command,
        version,
        explicit,
        detail: `Python ${version} is older than the required 3.10.`,
      };
    }
    return { found: true, command, version, explicit, detail: `Python ${version}` };
  }
  return {
    found: false,
    command: explicit ? env.DISTILL_STUDIO_PYTHON : null,
    version: null,
    explicit,
    detail: explicit
      ? `DISTILL_STUDIO_PYTHON is set to ${env.DISTILL_STUDIO_PYTHON}, which is not a usable Python 3.10+ interpreter.`
      : 'No Python 3.10+ interpreter found (tried python3, python).',
  };
}

/**
 * Check whether the pipeline package is importable by the interpreter.
 * @param {string} command
 * @param {NodeJS.ProcessEnv} env
 * @returns {{ok: boolean, detail: string}}
 */
export function probePipeline(command, env = process.env) {
  const result = spawnSync(command, ['-c', IMPORT_PROBE], {
    encoding: 'utf8',
    timeout: 20000,
    env,
  });
  if (result.error) {
    return { ok: false, detail: result.error.message };
  }
  if (result.status === 0) {
    return { ok: true, detail: 'distill_studio_pipeline imports successfully.' };
  }
  const tail = String(result.stderr ?? '')
    .trim()
    .split('\n')
    .slice(-2)
    .join(' ');
  return { ok: false, detail: tail || 'distill_studio_pipeline is not importable.' };
}

/**
 * Probe for a complete engine (Python + importable package).
 * @param {NodeJS.ProcessEnv} env
 * @returns {{available: boolean, command: string|null, version: string|null, code: string|null, detail: string}}
 */
export function probeEngine(env = process.env) {
  const python = probePython(env);
  if (!python.found) {
    return {
      available: false,
      command: python.command,
      version: python.version,
      code: 'env_python_missing',
      detail: python.detail,
    };
  }
  const pipeline = probePipeline(python.command, env);
  if (!pipeline.ok) {
    return {
      available: false,
      command: python.command,
      version: python.version,
      code: 'env_pipeline_missing',
      detail: pipeline.detail,
    };
  }
  return {
    available: true,
    command: python.command,
    version: python.version,
    code: null,
    detail: `Python ${python.version}`,
  };
}

/**
 * Run the engine CLI and return its envelope without printing anything.
 * @param {string[]} args
 * @param {NodeJS.ProcessEnv} env
 * @param {string} command
 * @param {string} [cwd] working directory for the engine (default: this process)
 * @returns {{exitCode: number, envelope: object|null, stdout: string, stderr: string}}
 */
export function dispatchEngine(args, env = process.env, command = args[0] ?? 'engine', cwd) {
  const probe = probeEngine(env);
  if (!probe.available) {
    const error = errorObject(probe.code, probe.detail, { hint: INSTALL_HINT });
    return {
      exitCode: EXIT.ENV,
      envelope: failure(command, error, EXIT.ENV),
      stdout: '',
      stderr: '',
    };
  }
  const result = spawnSync(
    probe.command,
    ['-m', 'distill_studio_pipeline.cli', ...args, '--json'],
    { encoding: 'utf8', timeout: 120000, env, cwd },
  );
  if (result.error) {
    const error = errorObject(
      result.error.code === 'ENOENT' ? 'env_python_missing' : 'engine_failed',
      `The engine could not run: ${result.error.message}`,
      { hint: INSTALL_HINT },
    );
    const code = result.error.code === 'ENOENT' ? EXIT.ENV : EXIT.FAILED;
    return { exitCode: code, envelope: failure(command, error, code), stdout: '', stderr: '' };
  }
  const stdout = String(result.stdout ?? '');
  const stderr = String(result.stderr ?? '');
  if (result.status === null) {
    const error = errorObject('engine_failed', 'The engine did not finish (timeout or signal).', {
      hint: 'Re-run the command; use DISTILL_STUDIO_PYTHON to select another interpreter.',
    });
    return {
      exitCode: EXIT.FAILED,
      envelope: failure(command, error, EXIT.FAILED),
      stdout,
      stderr,
    };
  }
  let parsed;
  try {
    parsed = JSON.parse(stdout);
  } catch {
    parsed = null;
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    const detail = stderr.trim().split('\n').slice(-3).join(' ') || 'empty stdout';
    const error = errorObject('engine_failed', 'The engine did not return a JSON envelope.', {
      hint:
        'Run `python -m distill_studio_pipeline.cli --help` directly and check the ' +
        `interpreter selected by DISTILL_STUDIO_PYTHON. Detail: ${detail}`,
    });
    return {
      exitCode: EXIT.FAILED,
      envelope: failure(command, error, EXIT.FAILED),
      stdout,
      stderr,
    };
  }
  return { exitCode: result.status, envelope: parsed, stdout, stderr };
}

/**
 * Build the envelope for a probe failure without contacting the engine.
 * @param {string} command
 * @param {object} probe
 * @returns {object}
 */
export function probeFailure(command, probe) {
  return envelope({
    ok: false,
    exitCode: EXIT.ENV,
    command,
    error: errorObject(probe.code, probe.detail, { hint: INSTALL_HINT }),
    next: [INSTALL_HINT],
  });
}
