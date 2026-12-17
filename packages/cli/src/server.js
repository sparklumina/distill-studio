/**
 * Thin forwarding for `serve` and `gateway`.
 *
 * The Studio server and the inference gateway live in the Python server package.
 * This module checks that the package is importable and hands the command
 * over; the server implements the real behaviour.
 */

import { spawnSync } from 'node:child_process';

import { probePython } from './engine.js';

const SERVER_PROBE = 'import distill_studio_server';

export const SERVER_HINT =
  'Install the server package with `python3 -m pip install distill-studio-server` ' +
  '(or `python3 -m pip install -e ./packages/server`), then re-run the command.';

/**
 * Check that the server package is importable by the engine interpreter.
 * @param {NodeJS.ProcessEnv} env
 * @returns {{available: boolean, pythonFound: boolean, command: string|null, version: string|null, detail: string}}
 */
export function probeServer(env = process.env) {
  const python = probePython(env);
  if (!python.found) {
    return {
      available: false,
      pythonFound: false,
      command: python.command,
      version: null,
      detail: python.detail,
    };
  }
  const result = spawnSync(python.command, ['-c', SERVER_PROBE], {
    encoding: 'utf8',
    timeout: 20000,
    env,
  });
  if (result.status === 0) {
    return {
      available: true,
      pythonFound: true,
      command: python.command,
      version: python.version,
      detail: `distill_studio_server imports successfully (Python ${python.version}).`,
    };
  }
  const tail = String(result.stderr ?? '')
    .trim()
    .split('\n')
    .slice(-2)
    .join(' ');
  return {
    available: false,
    pythonFound: true,
    command: python.command,
    version: python.version,
    detail: tail || 'distill_studio_server is not importable.',
  };
}

/**
 * Build the child argv for `python -m distill_studio_server.cli <mode>`.
 * @param {'serve'|'gateway'} mode
 * @param {{configPath: string, apply: boolean, passthrough?: string[]}} options
 * @returns {string[]}
 */
export function serverArgv(mode, options) {
  const argv = ['-m', 'distill_studio_server.cli', mode, '--config', options.configPath];
  if (options.apply) {
    argv.push('--apply');
  }
  argv.push(...(options.passthrough ?? []));
  return argv;
}

/**
 * Run the forwarded command.
 *
 * `serve` and `gateway` are foreground services, so the default inherits stdio:
 * logs stream live and the CLI exits with the child's status. Embedded callers
 * (tests, library use) pass `capture: true` to collect the output and replay
 * it through their own sinks instead.
 * @param {string} command python interpreter
 * @param {string[]} argv
 * @param {NodeJS.ProcessEnv} env
 * @param {string|undefined} cwd
 * @param {{capture?: boolean}} [options]
 * @returns {{status: number|null, stdout: string, stderr: string, error: Error|null}}
 */
export function forward(command, argv, env, cwd, options = {}) {
  const capture = options.capture === true;
  const result = spawnSync(command, argv, {
    encoding: 'utf8',
    env,
    cwd,
    stdio: capture ? ['ignore', 'pipe', 'pipe'] : 'inherit',
  });
  return {
    status: result.status,
    stdout: capture ? String(result.stdout ?? '') : '',
    stderr: capture ? String(result.stderr ?? '') : '',
    error: result.error ?? null,
  };
}
