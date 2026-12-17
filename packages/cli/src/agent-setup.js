/**
 * `distill-studio agent-setup` — the combined convenience entry.
 *
 * Equivalent to `skills install --for codex` plus `--for claude`: one command
 * that gives a coding agent both an AGENTS.md guidance block and a Claude-style
 * skill directory. `--for <harness>` installs just that harness, `--for
 * generic` prints wiring instructions. All flags and output shapes are shared
 * with `skills install`.
 */

import { errorObject, EXIT } from './envelope.js';
import { genericInstructions, HARNESSES, runInstallForHarnesses } from './skills-install.js';

/** Harnesses that `--for all` covers. */
export const SETUP_HARNESSES = Object.freeze(['codex', 'claude']);

/**
 * @param {{harness: string, project?: boolean, dryRun?: boolean, cwd: string, env: NodeJS.ProcessEnv}} options
 * @returns {{exitCode: number, result: object, lines: string[]}}
 */
export function runAgentSetup(options) {
  const harness = options.harness;
  if (harness === 'generic') {
    return {
      exitCode: EXIT.OK,
      result: { ok: true, harness, targets: [], instructions: genericInstructions() },
      lines: [
        'agent-setup has nothing to write for a generic harness.',
        ...genericInstructions(),
      ],
    };
  }
  const valid = [...HARNESSES, 'all'];
  if (!valid.includes(harness)) {
    const error = errorObject('unknown_harness', `Unknown harness: ${harness}`, {
      hint: `Choose one of: ${valid.join(', ')}, generic.`,
    });
    return {
      exitCode: EXIT.CONFIG,
      result: { ok: false, harness, targets: [], error },
      lines: [`error [${error.code}]: ${error.message}`, `  hint: ${error.hint}`],
    };
  }
  const names = harness === 'all' ? [...SETUP_HARNESSES] : [harness];
  const outcome = runInstallForHarnesses(names, { ...options, label: harness });
  if (harness === 'all') {
    outcome.lines.push(
      'agent-setup --for all covers codex (AGENTS.md block) and claude (skill directory); ' +
        'use `skills install --for workbuddy|deepseek` for the other harnesses.',
    );
  }
  return outcome;
}
