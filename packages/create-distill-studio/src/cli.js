/**
 * create-distill-studio: copy a bundled project template into a new directory.
 *
 * The package is deliberately dependency-free and offline: it never runs
 * `npm install`, `pip install` or any network request. The only child process
 * is an optional `git init`, and its failure is ignored.
 */

import { spawnSync } from 'node:child_process';
import {
  copyFileSync,
  existsSync,
  lstatSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  writeFileSync,
} from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const TEMPLATES_DIR = fileURLToPath(new URL('../templates', import.meta.url));

export const TEMPLATE_IDS = Object.freeze([
  'toy-nlu',
  'structured-extract',
  'chat-assistant',
  'minimal',
]);

export const DEFAULT_TEMPLATE = 'toy-nlu';

const PRESET_PATTERN = /^[A-Za-z0-9._-]+$/;
const PROJECT_PATTERN = /^[A-Za-z0-9._-]+$/;

export const USAGE = [
  'create-distill-studio — scaffold a self-contained Distill Studio project',
  '',
  'Usage:',
  '  create-distill-studio <dir> [options]',
  '',
  'Options:',
  '  --template <id>   toy-nlu (default), structured-extract, chat-assistant, minimal',
  '  --preset <id>     override training.preset in the generated distill.yaml',
  '  --no-install      accepted for compatibility; no install is ever run',
  '  --no-git          skip `git init` (scaffolding never touches the network)',
  '  --dry-run         print the files that would be written, write nothing',
  '  --json            print exactly one JSON object on stdout',
  '  -h, --help        print this help and exit 0',
  '',
  'The generated project is offline by design. Install the engine and CLI later from',
  'the release assets (download them into ./dist first; installing fetches the',
  'declared dependencies once, after which the project runs offline):',
  '  pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl',
  '  npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz',
  '  export PATH="$HOME/.local/bin:$PATH"   # no sudo; plain `npm install -g` works if your global dir is user-writable',
  'Once published on PyPI and npm, the equivalent commands are:',
  '  pip install distill-studio-server distill-studio-pipeline',
  '  npm install -g distill-studio   # or: npx distill-studio',
].join('\n');

/**
 * @typedef {{code: string, message: string, hint: string}} CliError
 * @typedef {{
 *   dir?: string, template: string, preset?: string, noInstall: boolean,
 *   noGit: boolean, dryRun: boolean, json: boolean, help: boolean
 * }} Options
 */

/**
 * Parse argv without reading stdin or contacting the network.
 * @param {string[]} argv
 * @returns {{ok: true, options: Options}|{ok: false, error: CliError}}
 */
export function parseArgs(argv) {
  const options = {
    dir: undefined,
    template: DEFAULT_TEMPLATE,
    preset: undefined,
    noInstall: false,
    noGit: false,
    dryRun: false,
    json: false,
    help: false,
  };
  for (let index = 0; index < argv.length; index += 1) {
    const token = argv[index];
    if (token === '-h' || token === '--help') {
      options.help = true;
    } else if (token === '--no-install') {
      options.noInstall = true;
    } else if (token === '--no-git') {
      options.noGit = true;
    } else if (token === '--dry-run') {
      options.dryRun = true;
    } else if (token === '--json') {
      options.json = true;
    } else if (token === '--template' || token === '--preset') {
      const value = argv[index + 1];
      if (value === undefined || value.startsWith('-')) {
        return {
          ok: false,
          error: {
            code: 'usage_error',
            message: `${token} needs a value.`,
            hint: 'Run `create-distill-studio --help` to see the supported options.',
          },
        };
      }
      if (token === '--template') {
        options.template = value;
      } else {
        options.preset = value;
      }
      index += 1;
    } else if (token.startsWith('-')) {
      return {
        ok: false,
        error: {
          code: 'usage_error',
          message: `Unknown option: ${token}`,
          hint:
            'Supported options: --template, --preset, --no-install, --no-git, ' +
            '--dry-run, --json, --help.',
        },
      };
    } else if (options.dir === undefined) {
      options.dir = token;
    } else {
      return {
        ok: false,
        error: {
          code: 'usage_error',
          message: `Unexpected argument: ${token}`,
          hint: 'Pass exactly one target directory.',
        },
      };
    }
  }
  return { ok: true, options };
}

/**
 * Read the template configuration's project name and preset with a
 * line-oriented reader, so the package needs no YAML dependency.
 * @param {string} text
 * @returns {{project: string|null, preset: string|null}}
 */
export function readConfigSettings(text) {
  const projectMatch = text.match(/^project:\s*(.+?)\s*$/m);
  let preset = null;
  const lines = text.split('\n');
  let inTraining = false;
  for (const line of lines) {
    if (/^training:\s*$/.test(line)) {
      inTraining = true;
      continue;
    }
    if (inTraining && /^\S/.test(line)) {
      break;
    }
    if (inTraining) {
      const match = line.match(/^(\s+)preset:\s*(.+?)\s*$/);
      if (match) {
        preset = match[2];
        break;
      }
    }
  }
  return {
    project: projectMatch ? stripQuotes(projectMatch[1]) : null,
    preset: preset === null ? null : stripQuotes(preset),
  };
}

/**
 * @param {string} value
 * @returns {string}
 */
function stripQuotes(value) {
  const trimmed = value.trim();
  if (
    (trimmed.startsWith('"') && trimmed.endsWith('"')) ||
    (trimmed.startsWith("'") && trimmed.endsWith("'"))
  ) {
    return trimmed.slice(1, -1);
  }
  return trimmed;
}

/**
 * Rewrite a single top-level `project:` line and the `training.preset` line,
 * leaving every other byte alone.
 * @param {string} text
 * @param {{project?: string|null, preset?: string|null}} settings
 * @returns {string}
 */
export function applyConfigSettings(text, settings) {
  let lines = text.split('\n');
  if (settings.project) {
    lines = lines.map((line) =>
      /^project:\s*(.*)$/.test(line) ? `project: ${settings.project}` : line,
    );
  }
  if (settings.preset) {
    let inTraining = false;
    lines = lines.map((line) => {
      if (/^training:\s*$/.test(line)) {
        inTraining = true;
        return line;
      }
      if (inTraining && /^\S/.test(line)) {
        inTraining = false;
        return line;
      }
      if (inTraining) {
        const match = line.match(/^(\s+)preset:\s*/);
        if (match) {
          inTraining = false;
          return `${match[1]}preset: ${settings.preset}`;
        }
      }
      return line;
    });
  }
  return lines.join('\n');
}

/**
 * List the files a template would copy. The template's `gitignore` resource
 * becomes `.gitignore` in the target, which keeps the file out of npm's pack
 * rules while still producing a git-ignoring project.
 * @param {string} templateDir
 * @returns {{source: string, relative: string}[]}
 */
export function planFiles(templateDir) {
  const files = [];
  /** @param {string} dir @param {string} prefix */
  const walk = (dir, prefix) => {
    const entries = readdirSync(dir, { withFileTypes: true }).sort((a, b) =>
      a.name.localeCompare(b.name),
    );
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
        files.push({ source, relative: relative === 'gitignore' ? '.gitignore' : relative });
      }
    }
  };
  walk(templateDir, '');
  return files;
}

/**
 * @param {{code: string, message: string, hint: string}} error
 * @param {number} exitCode
 * @returns {object}
 */
function failure(error, exitCode) {
  return { ok: false, exit_code: exitCode, error };
}

/**
 * Scaffold one project. Pure filesystem work plus an optional `git init`.
 * @param {Options} options
 * @param {{cwd?: string}} [context]
 * @returns {object} the JSON payload (also used by the human renderer)
 */
export function scaffold(options, context = {}) {
  const cwd = context.cwd ?? process.cwd();
  if (!TEMPLATE_IDS.includes(options.template)) {
    return failure(
      {
        code: 'unknown_template',
        message: `Unknown template '${options.template}'.`,
        hint: `Use --template with one of: ${TEMPLATE_IDS.join(', ')}.`,
      },
      2,
    );
  }
  if (options.preset !== undefined && !PRESET_PATTERN.test(options.preset)) {
    return failure(
      {
        code: 'invalid_preset',
        message: `Invalid preset id '${options.preset}'.`,
        hint: 'Use letters, digits, dots, underscores or dashes, for example qwen3.5-0.8b.',
      },
      2,
    );
  }

  const target = path.resolve(cwd, options.dir);
  if (existsSync(target)) {
    const stat = lstatSync(target);
    if (stat.isSymbolicLink() || !stat.isDirectory()) {
      return failure(
        {
          code: 'target_not_directory',
          message: `Refusing to write into ${target}: it is not a regular directory.`,
          hint: 'Choose a new or empty directory; existing files and links are never replaced.',
        },
        2,
      );
    }
    if (readdirSync(target).length > 0) {
      return failure(
        {
          code: 'target_not_empty',
          message: `Refusing to scaffold into the non-empty directory ${target}.`,
          hint: 'Choose a new or empty directory. Nothing in it has been changed.',
        },
        2,
      );
    }
  }

  const templateDir = path.join(TEMPLATES_DIR, options.template);
  let files;
  try {
    files = planFiles(templateDir);
  } catch (error) {
    return failure(
      {
        code: 'template_unreadable',
        message: `Cannot read the ${options.template} template: ${error.message}`,
        hint: 'Reinstall create-distill-studio so the bundled templates are present.',
      },
      1,
    );
  }
  const configFile = files.find((file) => file.relative === 'distill.yaml');
  if (configFile === undefined) {
    return failure(
      {
        code: 'template_unreadable',
        message: `The ${options.template} template has no distill.yaml.`,
        hint: 'Reinstall create-distill-studio so the bundled templates are present.',
      },
      1,
    );
  }

  const templateText = readFileSync(configFile.source, 'utf8');
  const templateSettings = readConfigSettings(templateText);
  const baseName = path.basename(target);
  const project =
    PROJECT_PATTERN.test(baseName) && baseName !== '.' && baseName !== '..'
      ? baseName
      : templateSettings.project;
  const preset = options.preset ?? templateSettings.preset;

  const planned = files.map((file) => path.join(target, ...file.relative.split('/')));
  const next = [
    'Install the Python engine and the Node CLI from the release assets: ' +
      'pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ' +
      './dist/distill_studio_server-0.1.3-py3-none-any.whl, then npm install -g ' +
      '--prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz ' +
      './dist/sparklumina-distill-studio-0.1.3.tgz and export ' +
      'PATH="$HOME/.local/bin:$PATH" (no sudo; plain npm install -g works if your ' +
      'global directory is user-writable). Installing fetches the declared dependencies ' +
      'once; after that the project runs offline. ' +
      '(once published on PyPI and npm: pip install distill-studio-server ' +
      'distill-studio-pipeline, then npm install -g distill-studio, or run it with ' +
      'npx distill-studio). No packages were installed by this command.',
    'distill-studio validate',
    `distill-studio data freeze --name ${options.template}-v1 --source template:${options.template}`,
    'distill-studio run --json',
    'distill-studio serve (or distill-studio-server serve)',
  ];

  if (options.dryRun) {
    return {
      ok: true,
      template: options.template,
      target,
      project,
      preset,
      dry_run: true,
      files: planned,
      next,
      git: { initialized: false, skipped: true },
    };
  }

  try {
    mkdirSync(target, { recursive: true });
    for (const file of files) {
      const destination = path.join(target, ...file.relative.split('/'));
      mkdirSync(path.dirname(destination), { recursive: true });
      copyFileSync(file.source, destination);
    }
    const configPath = path.join(target, 'distill.yaml');
    const updated = applyConfigSettings(readFileSync(configPath, 'utf8'), { project, preset });
    writeFileSync(configPath, updated, 'utf8');
  } catch (error) {
    return failure(
      {
        code: 'write_failed',
        message: `Cannot write the project into ${target}: ${error.message}`,
        hint: 'Check permissions and free space, then retry with a new directory.',
      },
      1,
    );
  }

  let git = { initialized: false, skipped: true };
  if (!options.noGit) {
    const result = spawnSync('git', ['init'], { cwd: target, stdio: 'ignore', timeout: 10000 });
    git = { initialized: result.status === 0, skipped: false };
  }

  return {
    ok: true,
    template: options.template,
    target,
    project,
    preset,
    dry_run: false,
    files: planned,
    next,
    git,
  };
}

/**
 * Human-readable rendering of a successful payload.
 * @param {object} payload
 * @returns {string}
 */
export function renderSuccess(payload) {
  const lines = [];
  if (payload.dry_run) {
    lines.push(
      `Would create ${payload.files.length} file(s) in ${payload.target} ` +
        `(template ${payload.template}, project ${payload.project}).`,
    );
    for (const file of payload.files) {
      lines.push(`  ${file}`);
    }
    lines.push('', 'Run again without --dry-run to write the project.');
    return lines.join('\n');
  }
  lines.push(
    `Created ${payload.files.length} file(s) in ${payload.target} ` +
      `(template ${payload.template}, project ${payload.project}).`,
  );
  for (const file of payload.files) {
    lines.push(`  ${file}`);
  }
  if (payload.git.skipped) {
    lines.push('', 'Skipped `git init` (--no-git).');
  } else if (payload.git.initialized) {
    lines.push('', 'Initialised an empty git repository.');
  } else {
    lines.push('', 'Skipped `git init` (git was unavailable inside an existing repository).');
  }
  lines.push('', 'Next:');
  for (const step of payload.next) {
    lines.push(`  ${step}`);
  }
  return lines.join('\n');
}

/**
 * CLI entry point.
 * @param {string[]} argv
 * @param {{cwd?: string, out?: (text: string) => void, err?: (text: string) => void}} [io]
 * @returns {number}
 */
export function main(argv, io = {}) {
  const out = io.out ?? ((text) => process.stdout.write(text));
  const err = io.err ?? ((text) => process.stderr.write(text));
  const parsed = parseArgs(argv);
  const wantsJson = argv.includes('--json');
  if (!parsed.ok) {
    if (wantsJson) {
      out(`${JSON.stringify(failure(parsed.error, 2))}\n`);
    } else {
      err(`error [${parsed.error.code}]: ${parsed.error.message}\n  hint: ${parsed.error.hint}\n`);
    }
    return 2;
  }
  if (argv.length === 0 || parsed.options.help) {
    out(`${USAGE}\n`);
    return 0;
  }
  if (parsed.options.dir === undefined) {
    if (parsed.options.json) {
      out(
        `${JSON.stringify(
          failure(
            {
              code: 'usage_error',
              message: 'A target directory is required.',
              hint: 'Run `create-distill-studio <dir> [options]`; see --help.',
            },
            2,
          ),
        )}\n`,
      );
    } else {
      err('error [usage_error]: a target directory is required.\n');
      out(`${USAGE}\n`);
    }
    return 2;
  }

  const payload = scaffold(parsed.options, { cwd: io.cwd });
  if (parsed.options.json) {
    out(`${JSON.stringify(payload)}\n`);
  } else if (payload.ok) {
    out(`${renderSuccess(payload)}\n`);
  } else {
    err(`error [${payload.error.code}]: ${payload.error.message}\n`);
    err(`  hint: ${payload.error.hint}\n`);
  }
  return payload.ok ? 0 : payload.exit_code;
}
