/**
 * The stable JSON envelope shared with the Python engine.
 *
 * `error` always has exactly five keys so agents can rely on the shape:
 * code, message, hint, field_path, did_you_mean.
 */

export const EXIT = Object.freeze({
  OK: 0,
  FAILED: 1,
  CONFIG: 2,
  GATE: 3,
  ENV: 4,
});

/**
 * Build a structured error object.
 * @param {string} code
 * @param {string} message
 * @param {{hint?: string, fieldPath?: string|null, didYouMean?: string|null}} [extra]
 * @returns {{code: string, message: string, hint: string, field_path: string|null, did_you_mean: string|null}}
 */
export function errorObject(code, message, extra = {}) {
  return {
    code,
    message,
    hint: extra.hint ?? '',
    field_path: extra.fieldPath ?? null,
    did_you_mean: extra.didYouMean ?? null,
  };
}

/**
 * Build the stable envelope.
 * @param {{ok: boolean, exitCode: number, command: string, error?: object|null, artifacts?: string[], next?: string[], data?: object}} input
 * @returns {object}
 */
export function envelope(input) {
  return {
    ok: input.ok,
    exit_code: input.exitCode,
    command: input.command,
    stage: null,
    error: input.error ?? null,
    artifacts: input.artifacts ?? [],
    next: input.next ?? [],
    data: input.data ?? {},
  };
}

/**
 * Build a failed envelope from an error object.
 * @param {string} command
 * @param {object} error
 * @param {number} exitCode
 * @param {{artifacts?: string[], next?: string[], data?: object}} [extra]
 * @returns {object}
 */
export function failure(command, error, exitCode, extra = {}) {
  return envelope({
    ok: false,
    exitCode,
    command,
    error,
    artifacts: extra.artifacts ?? [],
    next: extra.next ?? [],
    data: extra.data ?? { errors: [error] },
  });
}
