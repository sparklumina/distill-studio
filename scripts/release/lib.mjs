/**
 * Shared release-unit discovery for the release scripts.
 *
 * A *release unit* is one place that stores a version literal. The repository
 * keeps the same version in several kinds of place:
 *
 *   - npm workspaces (`package.json`, non-private ones are publishable),
 *   - Python distributions (`pyproject.toml` `[project]` name/version),
 *   - Python package constants (`__init__.py` `__version__`),
 *   - the CLI constant (`src/version.js` `VERSION`),
 *   - an optional root `VERSION` file.
 *
 * Discovery is dynamic: it walks the `workspaces` globs from the root
 * `package.json` and every `packages/<name>/pyproject.toml` that exists, so new
 * packages (for example a scaffolding CLI or a template package) are picked up
 * without editing this file.
 */

import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';

/** Read and parse a JSON file. */
export function readJson(file) {
  return JSON.parse(readFileSync(file, 'utf8'));
}

/** Write JSON with the repository's two-space style and a trailing newline. */
export function writeJson(file, value) {
  writeFileSync(file, `${JSON.stringify(value, null, 2)}\n`, 'utf8');
}

/** Normalise a path to forward slashes for report output. */
export function toPosix(file) {
  return file.split(path.sep).join('/');
}

/**
 * Expand one workspace pattern (`packages/*`, `packages/web`, `apps/**`).
 * Only `*` segments are supported, which is all the repository uses.
 * @param {string} root
 * @param {string} pattern
 * @returns {string[]} matching directories relative to root
 */
function expandPattern(root, pattern) {
  const segments = pattern.split('/').filter(Boolean);
  let current = [''];
  for (const segment of segments) {
    const next = [];
    for (const base of current) {
      if (segment === '*') {
        const dir = path.join(root, base);
        if (!existsSync(dir)) continue;
        for (const entry of readdirSync(dir, { withFileTypes: true })) {
          if (entry.isDirectory() && !entry.name.startsWith('.')) {
            next.push(path.join(base, entry.name));
          }
        }
      } else if (segment === '**') {
        const stack = [base];
        while (stack.length > 0) {
          const rel = stack.pop();
          next.push(rel);
          const dir = path.join(root, rel);
          if (!existsSync(dir)) continue;
          for (const entry of readdirSync(dir, { withFileTypes: true })) {
            if (
              entry.isDirectory() &&
              !entry.name.startsWith('.') &&
              entry.name !== 'node_modules'
            ) {
              stack.push(path.join(rel, entry.name));
            }
          }
        }
      } else {
        next.push(path.join(base, segment));
      }
    }
    current = next;
  }
  return current.filter((rel) => existsSync(path.join(root, rel, 'package.json')));
}

/**
 * Discover npm workspaces declared by the root package.json.
 * @param {string} root
 * @returns {string[]} workspace directories relative to root, sorted
 */
export function discoverWorkspaces(root) {
  const rootManifestPath = path.join(root, 'package.json');
  const rootManifest = readJson(rootManifestPath);
  const patterns = Array.isArray(rootManifest.workspaces) ? rootManifest.workspaces : [];
  const dirs = new Set();
  for (const pattern of patterns) {
    for (const dir of expandPattern(root, pattern)) {
      dirs.add(toPosix(dir));
    }
  }
  return [...dirs].sort();
}

/** Parse the `[project]` table of a pyproject.toml without a YAML/TOML dependency. */
export function readPyproject(file) {
  const text = readFileSync(file, 'utf8');
  const lines = text.split(/\r?\n/);
  const result = { name: null, version: null, srcDirs: [] };
  let section = '';
  let inProject = false;
  let inFind = false;
  for (const line of lines) {
    const sectionMatch = line.match(/^\s*\[([^\]]+)\]\s*$/);
    if (sectionMatch) {
      section = sectionMatch[1].trim();
      inProject = section === 'project';
      inFind = section === 'tool.setuptools.packages.find';
      continue;
    }
    const nameMatch = line.match(/^\s*name\s*=\s*(["'])(.*?)\1/);
    if (inProject && nameMatch && result.name === null) {
      result.name = nameMatch[2];
    }
    const versionMatch = line.match(/^\s*version\s*=\s*(["'])(.*?)\1/);
    if (inProject && versionMatch && result.version === null) {
      result.version = versionMatch[2];
    }
    if (inFind) {
      const whereMatch = line.match(/^\s*where\s*=\s*\[(.*)\]\s*$/);
      if (whereMatch) {
        for (const part of whereMatch[1].split(',')) {
          const value = part.trim().replace(/^["']|["']$/g, '');
          if (value) result.srcDirs.push(value);
        }
      }
    }
  }
  return result;
}

/** Every `__init__.py` that declares `__version__` under the given source dirs. */
function findPythonVersionFiles(pkgDir, srcDirs) {
  const found = [];
  for (const srcDir of srcDirs.length > 0 ? srcDirs : ['src']) {
    const absSrc = path.join(pkgDir, srcDir);
    if (!existsSync(absSrc)) continue;
    for (const entry of readdirSync(absSrc, { withFileTypes: true })) {
      if (!entry.isDirectory() || entry.name.startsWith('.') || entry.name === 'node_modules') {
        continue;
      }
      const initFile = path.join(absSrc, entry.name, '__init__.py');
      if (!existsSync(initFile)) continue;
      const text = readFileSync(initFile, 'utf8');
      if (/^__version__\s*=\s*(["'])/m.test(text)) {
        found.push(initFile);
      }
    }
  }
  return found;
}

/** Extract the version literal from a file using a regex with a captured group. */
export function matchVersion(text, regex) {
  const match = text.match(regex);
  return match ? match[match.length - 1] : null;
}

const PY_VERSION_RE = /^__version__\s*=\s*(["'])([^"'\n]+)\1/m;
const JS_VERSION_RE = /\bVERSION\s*=\s*(["'])([^"'\n]+)\1/;

/**
 * Discover every release unit in the repository.
 * @param {string} root absolute path to the repository root
 * @returns {{root: string, units: Array<object>, warnings: string[]}}
 */
export function discoverUnits(root) {
  const units = [];
  const warnings = [];

  const rootManifestPath = path.join(root, 'package.json');
  if (!existsSync(rootManifestPath)) {
    throw new Error(`${root} does not look like a repository root (no package.json).`);
  }
  const rootManifest = readJson(rootManifestPath);
  const rootRel = 'package.json';
  units.push({
    kind: 'npm',
    scope: 'root',
    path: rootRel,
    name: rootManifest.name ?? path.basename(root),
    private: rootManifest.private === true,
    publishable: false,
    version: rootManifest.version ?? null,
  });
  if (rootManifest.version === undefined) {
    warnings.push(`${rootRel} has no version field; skipped.`);
  }

  for (const workspace of discoverWorkspaces(root)) {
    const manifestPath = path.join(root, workspace, 'package.json');
    const manifest = readJson(manifestPath);
    const isPrivate = manifest.private === true;
    units.push({
      kind: 'npm',
      scope: 'workspace',
      path: toPosix(path.join(workspace, 'package.json')),
      name: manifest.name ?? workspace,
      private: isPrivate,
      publishable: !isPrivate,
      version: manifest.version ?? null,
    });
    if (isPrivate) {
      warnings.push(`${workspace} is private; excluded from release units.`);
      continue;
    }
    const versionJs = path.join(root, workspace, 'src', 'version.js');
    if (existsSync(versionJs)) {
      const text = readFileSync(versionJs, 'utf8');
      const version = matchVersion(text, JS_VERSION_RE);
      if (version) {
        units.push({
          kind: 'js-version',
          scope: 'workspace',
          path: toPosix(path.relative(root, versionJs)),
          name: `${manifest.name ?? workspace} (VERSION)`,
          private: false,
          publishable: true,
          version,
        });
      }
    }
  }

  const packagesDir = path.join(root, 'packages');
  if (existsSync(packagesDir)) {
    for (const entry of readdirSync(packagesDir, { withFileTypes: true })) {
      if (!entry.isDirectory() || entry.name.startsWith('.')) continue;
      const pkgDir = path.join(packagesDir, entry.name);
      const pyproject = path.join(pkgDir, 'pyproject.toml');
      if (!existsSync(pyproject)) continue;
      const project = readPyproject(pyproject);
      if (!project.name || !project.version) {
        warnings.push(`${toPosix(path.relative(root, pyproject))} has no [project] name/version.`);
        continue;
      }
      units.push({
        kind: 'pyproject',
        scope: 'python',
        path: toPosix(path.relative(root, pyproject)),
        name: project.name,
        private: false,
        publishable: true,
        version: project.version,
      });
      for (const file of findPythonVersionFiles(pkgDir, project.srcDirs)) {
        const text = readFileSync(file, 'utf8');
        const version = matchVersion(text, PY_VERSION_RE);
        if (version) {
          units.push({
            kind: 'python-version',
            scope: 'python',
            path: toPosix(path.relative(root, file)),
            name: `${project.name} (__version__)`,
            private: false,
            publishable: true,
            version,
          });
        }
      }
    }
  }

  const versionFile = path.join(root, 'VERSION');
  if (existsSync(versionFile) && statSync(versionFile).isFile()) {
    const version = readFileSync(versionFile, 'utf8').trim();
    if (version) {
      units.push({
        kind: 'version-file',
        scope: 'root',
        path: 'VERSION',
        name: 'VERSION file',
        private: false,
        publishable: true,
        version,
      });
    }
  }

  return { root, units, warnings };
}

/** Compare two semver strings; prerelease sorts before the matching release. */
export function compareSemver(a, b) {
  const split = (value) => {
    const [core, prerelease = ''] = String(value).split('+')[0].split('-', 2);
    const [major, minor, patch] = core.split('.').map((part) => Number.parseInt(part, 10) || 0);
    return { major, minor, patch, prerelease };
  };
  const left = split(a);
  const right = split(b);
  for (const key of ['major', 'minor', 'patch']) {
    if (left[key] !== right[key]) return left[key] < right[key] ? -1 : 1;
  }
  if (left.prerelease === right.prerelease) return 0;
  if (left.prerelease === '') return 1;
  if (right.prerelease === '') return -1;
  return left.prerelease < right.prerelease ? -1 : 1;
}

/** True when the value is a strict x.y.z semver (optional prerelease/build). */
export function isSemver(value) {
  return /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/.test(String(value));
}

/** The publishable units, in discovery order. */
export function publishableUnits(units) {
  return units.filter((unit) => unit.publishable);
}

/**
 * Check that every publishable unit carries the same version.
 * @returns {{ok: boolean, version: string|null, differences: Array<object>}}
 */
export function checkUnits(units) {
  const publishable = publishableUnits(units);
  const versions = [...new Set(publishable.map((unit) => unit.version))];
  if (publishable.length === 0) {
    return { ok: false, version: null, differences: [], reason: 'no publishable units found' };
  }
  if (versions.length === 1) {
    return { ok: true, version: versions[0], differences: [] };
  }
  const counts = new Map();
  for (const unit of publishable) {
    counts.set(unit.version, (counts.get(unit.version) ?? 0) + 1);
  }
  const ranked = [...counts.entries()].sort((a, b) => b[1] - a[1] || compareSemver(a[0], b[0]));
  const expected = ranked[0][0];
  const differences = publishable
    .filter((unit) => unit.version !== expected)
    .map((unit) => ({ ...unit, expected }));
  return { ok: false, version: null, differences, reason: 'versions differ' };
}

/**
 * The version to release when syncing from changesets: the largest current
 * version across publishable npm packages (changesets bump them together).
 * @returns {{version: string|null, warnings: string[]}}
 */
export function versionFromChangesets(units) {
  const npm = publishableUnits(units).filter((unit) => unit.kind === 'npm');
  if (npm.length === 0) {
    return { version: null, warnings: ['no publishable npm packages found'] };
  }
  const versions = [...new Set(npm.map((unit) => unit.version))];
  const sorted = versions.sort(compareSemver);
  const version = sorted[sorted.length - 1];
  const warnings = [];
  if (versions.length > 1) {
    warnings.push(
      `npm packages disagree on the version (${versions.join(', ')}); using the largest (${version}). ` +
        'Pass --version to override.',
    );
  }
  return { version, warnings };
}

/** Replace the `[project]` version in a pyproject.toml, preserving formatting. */
function replacePyprojectVersion(text, version) {
  const lines = text.split(/\r?\n/);
  let inProject = false;
  let replaced = false;
  for (let index = 0; index < lines.length; index += 1) {
    const sectionMatch = lines[index].match(/^\s*\[([^\]]+)\]\s*$/);
    if (sectionMatch) {
      inProject = sectionMatch[1].trim() === 'project';
      continue;
    }
    if (!inProject || replaced) continue;
    const versionMatch = lines[index].match(/^(\s*version\s*=\s*)(["'])(.*?)\2(.*)$/);
    if (versionMatch) {
      lines[index] =
        `${versionMatch[1]}${versionMatch[2]}${version}${versionMatch[2]}${versionMatch[4]}`;
      replaced = true;
    }
  }
  return replaced ? lines.join('\n') : null;
}

/**
 * Write one unit's version. Returns the previous version, or null when the
 * literal could not be located (the caller reports that as a failure).
 */
export function writeUnit(root, unit, version) {
  const abs = path.join(root, unit.path);
  const text = readFileSync(abs, 'utf8');
  switch (unit.kind) {
    case 'npm': {
      const manifest = readJson(abs);
      const previous = manifest.version ?? null;
      manifest.version = version;
      writeJson(abs, manifest);
      return previous;
    }
    case 'pyproject': {
      const next = replacePyprojectVersion(text, version);
      if (next === null) return null;
      writeFileSync(abs, next, 'utf8');
      return matchVersion(text, new RegExp(String.raw`^\s*version\s*=\s*(["'])([^"'\n]+)\1`, 'm'));
    }
    case 'python-version': {
      const next = text.replace(
        PY_VERSION_RE,
        (_match, quote) => `__version__ = ${quote}${version}${quote}`,
      );
      if (next === text) return null;
      writeFileSync(abs, next, 'utf8');
      return matchVersion(text, PY_VERSION_RE);
    }
    case 'js-version': {
      const next = text.replace(
        JS_VERSION_RE,
        (_match, quote) => `VERSION = ${quote}${version}${quote}`,
      );
      if (next === text) return null;
      writeFileSync(abs, next, 'utf8');
      return matchVersion(text, JS_VERSION_RE);
    }
    case 'version-file': {
      writeFileSync(abs, `${version}\n`, 'utf8');
      return text.trim();
    }
    default:
      return null;
  }
}
