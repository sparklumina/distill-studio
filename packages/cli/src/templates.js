/**
 * Template discovery and copying for `distill-studio init --template`.
 *
 * Resolution priority, highest first:
 *
 * 1. `${DISTILL_STUDIO_TEMPLATES_DIR}/<id>` — an explicit override for tests
 *    and local checkouts. When the variable is set the directory must exist;
 *    a missing directory is a structured error rather than a silent fallback.
 * 2. `<cli package>/presets/templates/<id>` — the byte-identical copies the
 *    published package ships; a drift test keeps them in sync with the
 *    repository templates. Their `.gitignore` is stored as `gitignore` and
 *    renamed back while copying.
 * 3. `<repo root>/templates/<id>` — found by walking up from this module, or
 *    from `${DISTILL_STUDIO_REPO_ROOT}` when that is set.
 *
 * Template ids are always checked against the allowlist before a path is
 * built, so an id can never escape the template roots.
 */

import {
  existsSync,
  copyFileSync,
  lstatSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  statSync,
} from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import YAML from 'yaml';

import { errorObject } from './envelope.js';

const MODULE_DIR = path.dirname(fileURLToPath(import.meta.url));

/** The four template ids, in catalogue order. */
export const TEMPLATE_IDS = Object.freeze([
  'toy-nlu',
  'structured-extract',
  'chat-assistant',
  'minimal',
]);

/**
 * Whether an id is one of the supported templates.
 * @param {unknown} id
 * @returns {boolean}
 */
export function isTemplateId(id) {
  return typeof id === 'string' && TEMPLATE_IDS.includes(id);
}

/**
 * The structured error for an unknown template id. The hint always names all
 * four valid ids so an agent can retry without another lookup.
 * @param {string} id
 * @returns {object}
 */
export function unsupportedTemplateError(id) {
  return errorObject('unsupported_template', `Unknown template '${id}'.`, {
    hint: `Use --template with one of: ${TEMPLATE_IDS.join(', ')}.`,
  });
}

/**
 * Template roots in resolution order. The `kind` describes the source.
 * @param {{env?: NodeJS.ProcessEnv, moduleDir?: string}} [options]
 * @returns {{kind: 'env'|'package'|'repo', root: string}[]}
 */
export function templateRoots(options = {}) {
  const env = options.env ?? process.env;
  const moduleDir = options.moduleDir ?? MODULE_DIR;
  const roots = [];
  const override = env.DISTILL_STUDIO_TEMPLATES_DIR;
  if (override) {
    roots.push({ kind: 'env', root: path.resolve(override) });
  }
  roots.push({ kind: 'package', root: path.resolve(moduleDir, '..', 'presets', 'templates') });
  if (env.DISTILL_STUDIO_REPO_ROOT) {
    roots.push({
      kind: 'repo',
      root: path.join(path.resolve(env.DISTILL_STUDIO_REPO_ROOT), 'templates'),
    });
  }
  let current = moduleDir;
  for (;;) {
    roots.push({ kind: 'repo', root: path.join(current, 'templates') });
    const parent = path.dirname(current);
    if (parent === current) {
      break;
    }
    current = parent;
  }
  return roots;
}

/**
 * Locate one template directory.
 * @param {string} id
 * @param {{env?: NodeJS.ProcessEnv, moduleDir?: string}} [options]
 * @returns {{ok: true, id: string, dir: string, source: string}|{ok: false, error: object}}
 */
export function locateTemplate(id, options = {}) {
  if (!isTemplateId(id)) {
    return { ok: false, error: unsupportedTemplateError(String(id)) };
  }
  const env = options.env ?? process.env;
  const roots = templateRoots(options);
  const override = env.DISTILL_STUDIO_TEMPLATES_DIR;
  if (override && !existsSync(path.resolve(override))) {
    return {
      ok: false,
      error: errorObject(
        'templates_dir_missing',
        `DISTILL_STUDIO_TEMPLATES_DIR points at a missing directory: ${path.resolve(override)}`,
        {
          hint:
            'Point DISTILL_STUDIO_TEMPLATES_DIR at a directory that contains the template ' +
            'folders, or unset it to use the bundled repository templates.',
        },
      ),
    };
  }
  for (const entry of roots) {
    const candidate = path.join(entry.root, id);
    if (existsSync(candidate) && statSync(candidate).isDirectory()) {
      return { ok: true, id, dir: candidate, source: entry.kind };
    }
  }
  return {
    ok: false,
    error: errorObject('template_not_found', `Template '${id}' is not available on disk.`, {
      hint:
        `Valid templates: ${TEMPLATE_IDS.join(', ')}. Run from the repository root or set ` +
        'DISTILL_STUDIO_TEMPLATES_DIR to a directory holding the template folders.',
    }),
  };
}

/**
 * Read the subset of a template's distill.yaml the scaffolder needs.
 * @param {string} configPath
 * @returns {{ok: true, project: string|null, preset: string|null}|{ok: false, error: object}}
 */
export function readTemplateSettings(configPath) {
  let text;
  try {
    text = readFileSync(configPath, 'utf8');
  } catch (error) {
    return {
      ok: false,
      error: errorObject(
        'template_invalid',
        `Cannot read the template configuration: ${error.message}`,
        {
          hint: 'Reinstall the templates or check the file permissions.',
        },
      ),
    };
  }
  let doc;
  try {
    doc = YAML.parse(text);
  } catch (error) {
    return {
      ok: false,
      error: errorObject(
        'template_invalid',
        `The template configuration is not valid YAML: ${error.message}`,
        {
          hint: 'Fix the template distill.yaml before scaffolding from it.',
        },
      ),
    };
  }
  if (doc === null || typeof doc !== 'object' || Array.isArray(doc)) {
    return {
      ok: false,
      error: errorObject('template_invalid', 'The template configuration root is not a mapping.', {
        hint: 'Fix the template distill.yaml before scaffolding from it.',
      }),
    };
  }
  return {
    ok: true,
    project: typeof doc.project === 'string' ? doc.project : null,
    preset:
      doc.training && typeof doc.training === 'object' && typeof doc.training.preset === 'string'
        ? doc.training.preset
        : null,
  };
}

/**
 * Rewrite `project` and `training.preset` while keeping the rest of the YAML
 * document (including comments and scalar styles) intact.
 * @param {string} text
 * @param {{project?: string|null, preset?: string|null}} settings
 * @returns {string}
 */
export function applyConfigSettings(text, settings) {
  const doc = YAML.parseDocument(text);
  if (settings.project) {
    doc.setIn(['project'], settings.project);
  }
  if (settings.preset) {
    doc.setIn(['training', 'preset'], settings.preset);
  }
  return doc.toString();
}

/**
 * List a template directory's files as `{source, relative}` pairs. Symbolic
 * links are rejected so a template can never write outside the target.
 * @param {string} root
 * @returns {{ok: true, files: {source: string, relative: string}[]}|{ok: false, error: object}}
 */
export function planTemplateCopy(root) {
  const files = [];
  /** @param {string} dir @param {string} prefix */
  const walk = (dir, prefix) => {
    let entries;
    try {
      entries = readdirSync(dir, { withFileTypes: true }).sort((a, b) =>
        a.name.localeCompare(b.name),
      );
    } catch (error) {
      throw new Error(`Cannot read template directory ${dir}: ${error.message}`);
    }
    for (const entry of entries) {
      const source = path.join(dir, entry.name);
      const relative = prefix ? `${prefix}/${entry.name}` : entry.name;
      const stat = lstatSync(source);
      if (stat.isSymbolicLink()) {
        throw new Error(`Template file is a symbolic link, refusing to copy it: ${relative}`);
      }
      if (stat.isDirectory()) {
        walk(source, relative);
      } else if (stat.isFile()) {
        // The bundled templates store `.gitignore` as `gitignore`, because
        // npm never publishes dotfiles. A repository checkout keeps the real
        // name, so only the resource name is rewritten.
        files.push({ source, relative: relative === 'gitignore' ? '.gitignore' : relative });
      }
    }
  };
  try {
    walk(root, '');
  } catch (error) {
    return {
      ok: false,
      error: errorObject('template_invalid', error.message, {
        hint: 'Replace symbolic links with regular files in the template directory.',
      }),
    };
  }
  return { ok: true, files };
}

/**
 * Copy planned files into a target directory. The caller has already checked
 * that nothing would be overwritten.
 * @param {{source: string, relative: string}[]} files
 * @param {string} targetDir
 */
export function copyPlannedFiles(files, targetDir) {
  for (const file of files) {
    const target = path.join(targetDir, ...file.relative.split('/'));
    mkdirSync(path.dirname(target), { recursive: true });
    copyFileSync(file.source, target);
  }
}
