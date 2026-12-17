/**
 * Locate the built Studio web app shipped in `@sparklumina/distill-studio`.
 *
 * The package is deliberately not a dependency of the CLI: installing
 * `distill-studio` and `@sparklumina/distill-studio` side by side (globally or
 * into a project) is enough for `serve` to find the UI. This module only reads
 * the filesystem and never downloads anything.
 */

import { existsSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';

export const WEB_PACKAGE = '@sparklumina/distill-studio';

/**
 * Resolve an installed web package's `dist` directory.
 *
 * Candidates, in order:
 * 1. the package resolved from the CLI's own location (`createRequire`), which
 *    covers a global prefix (`npm install -g distill-studio
 *    @sparklumina/distill-studio`) and a project-local install;
 * 2. `<cwd>/node_modules/@sparklumina/distill-studio/dist`, for commands run
 *    from a project that installed the web package locally.
 *
 * A candidate only counts when it holds `index.html`, so a half-installed or
 * unbuilt package falls through instead of being reported as the UI.
 * @param {{cwd?: string, from?: string | URL, exists?: (file: string) => boolean}} [options]
 * @returns {string|null} the absolute dist directory, or null when not installed
 */
export function resolveStaticDir(options = {}) {
  const cwd = options.cwd ?? process.cwd();
  const from = options.from ?? import.meta.url;
  const exists = options.exists ?? existsSync;
  const candidates = [];

  try {
    const requireFrom = createRequire(from);
    const manifest = requireFrom.resolve(`${WEB_PACKAGE}/package.json`);
    candidates.push(path.join(path.dirname(manifest), 'dist'));
  } catch {
    // The web package is optional; a missing install just means no candidate.
  }
  candidates.push(path.join(cwd, 'node_modules', WEB_PACKAGE, 'dist'));

  for (const dir of candidates) {
    if (exists(path.join(dir, 'index.html'))) {
      return dir;
    }
  }
  return null;
}
