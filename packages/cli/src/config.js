/** Lenient Node-side reading of distill.yaml for lightweight commands.
 *
 * The Python engine remains the single source of truth for validity; the Node
 * side only reads a few settings for commands (doctor, status fallback, model
 * guidance) that must keep working when the engine is unavailable.
 */

import { existsSync, readFileSync } from 'node:fs';
import path from 'node:path';

import YAML from 'yaml';

/**
 * Resolve the configuration path from -c/--config or the cwd default.
 * @param {string|undefined} configOption
 * @param {string} cwd
 * @returns {string}
 */
export function resolveConfigPath(configOption, cwd) {
  return configOption ? path.resolve(cwd, configOption) : path.join(cwd, 'distill.yaml');
}

/**
 * Read a configuration file leniently.
 * @param {string} configPath
 * @returns {{exists: boolean, doc: object|null, error: string|null}}
 */
export function readConfigFile(configPath) {
  if (!existsSync(configPath)) {
    return { exists: false, doc: null, error: null };
  }
  try {
    const doc = YAML.parse(readFileSync(configPath, 'utf8'));
    if (doc === null || typeof doc !== 'object' || Array.isArray(doc)) {
      return { exists: true, doc: null, error: 'The configuration root is not a mapping.' };
    }
    return { exists: true, doc, error: null };
  } catch (error) {
    return { exists: true, doc: null, error: String(error.message ?? error) };
  }
}

/**
 * Extract the settings lightweight commands need, applying the documented defaults.
 * @param {object|null} doc
 * @param {string} configPath
 * @returns {{project: string|null, workRoot: string, workRootPath: string, modelsDir: string, modelsDirPath: string, servicePort: number, inferencePort: number, preset: string|null}}
 */
export function configSettings(doc, configPath) {
  const configDir = path.dirname(configPath);
  const source = doc && typeof doc === 'object' ? doc : {};
  const paths = source.paths && typeof source.paths === 'object' ? source.paths : {};
  const workRoot = typeof paths.work_root === 'string' ? paths.work_root : './work';
  let modelsDir;
  if (typeof paths.models_dir === 'string') {
    modelsDir = paths.models_dir;
  } else {
    const joined = path.posix.join(workRoot, 'models');
    modelsDir = workRoot.startsWith('./') && !joined.startsWith('./') ? `./${joined}` : joined;
  }
  const service = source.service && typeof source.service === 'object' ? source.service : {};
  const inference =
    source.inference && typeof source.inference === 'object' ? source.inference : {};
  const training = source.training && typeof source.training === 'object' ? source.training : {};
  return {
    project: typeof source.project === 'string' ? source.project : null,
    workRoot,
    workRootPath: path.resolve(configDir, workRoot),
    modelsDir,
    modelsDirPath: path.resolve(configDir, modelsDir),
    servicePort: Number.isInteger(service.port) ? service.port : 8427,
    inferencePort: Number.isInteger(inference.port) ? inference.port : 8440,
    preset: typeof training.preset === 'string' ? training.preset : null,
  };
}
