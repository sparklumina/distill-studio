import { execFileSync, spawnSync } from 'node:child_process';
import { readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

/**
 * Locate a Python 3.10+ interpreter for integration tests, or null.
 * Uses DISTILL_STUDIO_PYTHON first so CI and developers control the choice.
 * Checks `distill_studio_pipeline` in the same process, so the interpreter is
 * only returned when the package is actually importable.
 */
export function findPipelinePython() {
  const candidates = [];
  if (process.env.DISTILL_STUDIO_PYTHON) {
    candidates.push(process.env.DISTILL_STUDIO_PYTHON);
  }
  candidates.push('python3', 'python');
  for (const command of candidates) {
    const version = spawnSync(command, ['-c', "import sys;print('%d.%d' % sys.version_info[:2])"], {
      encoding: 'utf8',
      timeout: 20000,
    });
    if (version.status !== 0) {
      continue;
    }
    const [major, minor] = String(version.stdout).trim().split('.').map(Number);
    if (major < 3 || (major === 3 && minor < 10)) {
      continue;
    }
    const imported = spawnSync(command, ['-c', 'import distill_studio_pipeline'], {
      encoding: 'utf8',
      timeout: 20000,
    });
    if (imported.status === 0) {
      return command;
    }
  }
  return null;
}

/** Absolute path of a test-file directory, for repo-relative assertions. */
export function testDir() {
  return fileURLToPath(new URL('.', import.meta.url));
}

/** List files matching a suffix in a directory. */
export function listFiles(dir, suffix) {
  return readdirSync(dir).filter((name) => name.endsWith(suffix));
}

export { execFileSync };
