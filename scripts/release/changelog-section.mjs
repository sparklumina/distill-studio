#!/usr/bin/env node
/**
 * Print the CHANGELOG.md section for one released version, for use as GitHub
 * Release notes. Falls back to a short generic paragraph when the version has
 * no section yet.
 *
 * Usage: node scripts/release/changelog-section.mjs 0.1.0 [--file CHANGELOG.md]
 */

import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';
import process from 'node:process';

const args = process.argv.slice(2);
const version = args[0];
const fileFlag = args.indexOf('--file');
const file = fileFlag >= 0 ? args[fileFlag + 1] : 'CHANGELOG.md';

if (!version || version.startsWith('--')) {
  process.stderr.write(
    'usage: node scripts/release/changelog-section.mjs <version> [--file <path>]\n',
  );
  process.exit(2);
}

if (!existsSync(file)) {
  process.stderr.write(`warning: ${file} not found; using a generic note\n`);
  process.stdout.write(`Release ${version}.\n`);
  process.exit(0);
}

const text = readFileSync(file, 'utf8');
const escaped = version.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const heading = new RegExp(String.raw`^## \[${escaped}\].*$`, 'm');
const match = text.match(heading);

if (!match) {
  process.stdout.write(`Release ${version}.\n\nSee ${path.basename(file)} for the full notes.\n`);
  process.exit(0);
}

const rest = text.slice(match.index + match[0].length);
const nextHeading = rest.search(/^## /m);
const body = (nextHeading === -1 ? rest : rest.slice(0, nextHeading)).trim();
process.stdout.write(body ? `${body}\n` : `Release ${version}.\n`);
