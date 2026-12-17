/** Bundled model preset catalogue (a byte-identical copy of presets/models.yaml). */

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

import YAML from 'yaml';

const PRESETS_PATH = fileURLToPath(new URL('../presets/models.yaml', import.meta.url));

/**
 * Read every preset in catalogue order.
 * @returns {object[]}
 */
export function loadPresets() {
  const document = YAML.parse(readFileSync(PRESETS_PATH, 'utf8'));
  return document.presets;
}

/**
 * Find one preset by id.
 * @param {string} id
 * @returns {object|undefined}
 */
export function findPreset(id) {
  return loadPresets().find((preset) => preset.id === id);
}

/** @returns {string[]} */
export function presetIds() {
  return loadPresets().map((preset) => preset.id);
}
