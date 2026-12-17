#!/usr/bin/env node
/**
 * Release version sync.
 *
 * Changesets bump the npm packages and maintain CHANGELOG.md; this script keeps
 * every other version literal (Python `pyproject.toml`, Python `__version__`,
 * the CLI `VERSION` constant, an optional root `VERSION` file) aligned with the
 * same number.
 *
 * Usage:
 *   node scripts/release/sync-versions.mjs check [--json] [--root <dir>]
 *   node scripts/release/sync-versions.mjs sync --version <x.y.z> [--json] [--root <dir>]
 *   node scripts/release/sync-versions.mjs sync --from-changesets [--json] [--root <dir>]
 *
 * Exit codes: 0 ok, 1 inconsistent versions or nothing to sync, 2 usage error.
 * The script never touches the network and never runs `changeset version`
 * itself; it only reads and writes version literals.
 */

import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

import { checkUnits, discoverUnits, isSemver, versionFromChangesets, writeUnit } from './lib.mjs';

const USAGE = `usage: node scripts/release/sync-versions.mjs <command> [options]

commands:
  check                     verify every release unit carries the same version
  check --expect <x.y.z>    also fail when the common version differs from x.y.z
  sync --version <x.y.z>    write one version into every release unit
  sync --from-changesets    take the version from the npm packages and write it
  list                      print the discovered release units

options:
  --root <dir>   repository root (default: the directory two levels above)
  --names        with list: print package names only, one per line
  --json         print exactly one JSON object
  --help         print this help

exit codes: 0 ok, 1 version mismatch or nothing to sync, 2 usage error.`;

const HERE = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_ROOT = path.resolve(HERE, '..', '..');

/**
 * @typedef {object} Options
 * @property {string[]} positional
 * @property {Record<string, string|boolean>} flags
 */

/**
 * Parse argv into positional values and flags.
 * @param {string[]} argv
 * @returns {Options}
 */
export function parseArgs(argv) {
  const positional = [];
  const flags = {};
  const valueFlags = new Set(['--version', '--root', '--expect']);
  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (!token.startsWith('--')) {
      positional.push(token);
      continue;
    }
    const [name, inline] = token.split('=', 2);
    if (valueFlags.has(name)) {
      if (inline !== undefined) {
        flags[name] = inline;
      } else {
        index += 1;
        flags[name] = argv[index] ?? '';
      }
      continue;
    }
    flags[name] = true;
  }
  return { positional, flags };
}

/**
 * Build the report object shared by both commands.
 * @param {string} command
 * @param {ReturnType<typeof discoverUnits>} discovery
 * @param {object} [extra]
 */
function report(command, discovery, extra = {}) {
  return {
    ok: false,
    command,
    version: null,
    root: discovery.root,
    units: discovery.units,
    changed: [],
    warnings: discovery.warnings,
    differences: [],
    ...extra,
  };
}

/**
 * @param {Options} options
 * @returns {{exitCode: number, result: object}}
 */
export function runCheck(options) {
  const root = typeof options.flags['--root'] === 'string' ? options.flags['--root'] : DEFAULT_ROOT;
  const discovery = discoverUnits(root);
  const check = checkUnits(discovery.units);
  const privateUnits = discovery.units.filter((unit) => unit.private);
  const expected = typeof options.flags['--expect'] === 'string' ? options.flags['--expect'] : null;
  const matchesExpected = expected === null || check.version === expected;
  const result = report('check', discovery, {
    ok: check.ok && matchesExpected,
    version: check.version,
    expected,
    differences: check.differences,
  });
  if (expected !== null && check.ok && !matchesExpected) {
    result.reason = `release units are at ${check.version}, expected ${expected}`;
  }
  if (!check.ok) {
    result.reason = check.reason;
    result.private_units = privateUnits.map((unit) => ({ path: unit.path, version: unit.version }));
  }
  return { exitCode: result.ok ? 0 : 1, result };
}

/**
 * Print discovered units. `--names` prints publishable npm package names,
 * one per line, which the workflows pipe into `npm pack --workspace`.
 * @param {Options} options
 * @returns {{exitCode: number, result: object}}
 */
export function runList(options) {
  const root = typeof options.flags['--root'] === 'string' ? options.flags['--root'] : DEFAULT_ROOT;
  const discovery = discoverUnits(root);
  const units = discovery.units.filter((unit) => unit.publishable && unit.kind === 'npm');
  return {
    exitCode: 0,
    result: report('list', discovery, { ok: true, units }),
  };
}

/**
 * @param {Options} options
 * @returns {{exitCode: number, result: object}}
 */
export function runSync(options) {
  const root = typeof options.flags['--root'] === 'string' ? options.flags['--root'] : DEFAULT_ROOT;
  const discovery = discoverUnits(root);
  const warnings = [...discovery.warnings];
  let version = null;

  if (typeof options.flags['--version'] === 'string') {
    version = options.flags['--version'];
    if (!isSemver(version)) {
      return {
        exitCode: 2,
        result: report('sync', discovery, {
          warnings,
          error: `--version must be a semver like 0.1.0 (got '${version}').`,
        }),
      };
    }
  } else if (options.flags['--from-changesets'] === true) {
    const derived = versionFromChangesets(discovery.units);
    version = derived.version;
    warnings.push(...derived.warnings);
    if (!version) {
      return {
        exitCode: 1,
        result: report('sync', discovery, {
          warnings,
          error: 'No publishable npm package version to sync from.',
        }),
      };
    }
  } else {
    return {
      exitCode: 2,
      result: report('sync', discovery, {
        warnings,
        error: 'sync needs --version <x.y.z> or --from-changesets.',
      }),
    };
  }

  const changed = [];
  const failures = [];
  for (const unit of discovery.units) {
    if (unit.private || (unit.kind === 'npm' && unit.scope === 'root')) {
      continue;
    }
    if (unit.version === version) continue;
    const previous = writeUnit(root, unit, version);
    if (previous === null) {
      failures.push({ path: unit.path, kind: unit.kind, reason: 'version literal not found' });
      continue;
    }
    changed.push({
      path: unit.path,
      kind: unit.kind,
      name: unit.name,
      from: previous,
      to: version,
    });
    unit.version = version;
  }

  const post = checkUnits(discovery.units);
  const result = report('sync', discovery, {
    ok: failures.length === 0 && post.ok,
    version,
    changed,
    failures,
    differences: post.differences,
  });
  if (!post.ok) {
    result.reason = post.reason;
  }
  return { exitCode: result.ok ? 0 : 1, result };
}

/**
 * Print a human summary of the result.
 * @param {object} result
 * @param {(text: string) => void} out
 */
function renderHuman(result, out) {
  if (result.error) {
    out(`error: ${result.error}\n`);
  }
  for (const warning of result.warnings ?? []) {
    out(`warning: ${warning}\n`);
  }
  if (result.command === 'check') {
    if (result.ok) {
      out(`versions consistent at ${result.version}\n`);
    } else {
      out('version mismatch\n');
      for (const difference of result.differences ?? []) {
        out(`  ${difference.path}: ${difference.version} (expected ${difference.expected})\n`);
      }
    }
  } else if (result.command === 'list') {
    for (const unit of result.units ?? []) {
      out(`  ${unit.kind}\t${unit.path}\t${unit.name}\t${unit.version}\n`);
    }
  } else if (result.command === 'sync') {
    for (const change of result.changed ?? []) {
      out(`  ${change.path}: ${change.from} -> ${change.to}\n`);
    }
    for (const failure of result.failures ?? []) {
      out(`  ${failure.path}: ${failure.reason}\n`);
    }
    if (result.ok) {
      out(`synced ${result.version} across ${result.units.length} unit(s)\n`);
    } else {
      out('sync did not converge\n');
    }
  }
  out(`units: ${result.units?.length ?? 0}\n`);
}

/**
 * CLI entry point.
 * @param {string[]} argv
 * @param {{out?: (text: string) => void, err?: (text: string) => void}} [io]
 * @returns {number}
 */
export function main(argv, io = {}) {
  const out = io.out ?? ((text) => process.stdout.write(text));
  const err = io.err ?? ((text) => process.stderr.write(text));
  const options = parseArgs(argv);
  const command = options.positional[0];

  if (options.flags['--help'] === true || command === 'help' || command === undefined) {
    (options.flags['--help'] === true ? out : err)(`${USAGE}\n`);
    return options.flags['--help'] === true ? 0 : 2;
  }

  let outcome;
  if (command === 'check' && options.positional.length === 1) {
    outcome = runCheck(options);
  } else if (command === 'sync' && options.positional.length === 1) {
    outcome = runSync(options);
  } else if (command === 'list' && options.positional.length === 1) {
    outcome = runList(options);
  } else {
    err(`${USAGE}\n`);
    return 2;
  }

  if (options.flags['--names'] === true && outcome.result.command === 'list') {
    for (const unit of outcome.result.units) {
      out(`${unit.name}\n`);
    }
  } else if (options.flags['--json'] === true) {
    out(`${JSON.stringify(outcome.result)}\n`);
  } else {
    renderHuman(outcome.result, out);
  }
  return outcome.exitCode;
}

const invokedDirectly =
  process.argv[1] !== undefined && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

if (invokedDirectly) {
  process.exitCode = main(process.argv.slice(2));
}
