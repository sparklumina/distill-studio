/**
 * `distill-studio skills install --for <harness>`.
 *
 * The installer reads the single-source templates (`skills/distill-studio/` and
 * `harnesses/`) from `DISTILL_STUDIO_SOURCE`, the installed npm package (which
 * bundles both), the repository checkout containing the package, or a parent
 * of the working directory. It probes the harness directories and writes
 * idempotent marked blocks. It never creates a missing harness home and never
 * overwrites content it does not own; those targets are reported as `manual`
 * with steps, and the command still exits 0.
 */

import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { errorObject, EXIT } from './envelope.js';

export const HARNESSES = Object.freeze(['codex', 'claude', 'workbuddy', 'deepseek']);
const PACKAGE_ROOT = fileURLToPath(new URL('../', import.meta.url));
const MANAGED_MARKER = 'distill-studio:managed';
const SKILL_DIR = 'skills/distill-studio';
const REFERENCE_DIR = `references`;

/**
 * Locate a source tree that contains the skill and harness templates. The npm
 * package ships `skills/` and `harnesses/` itself, so `PACKAGE_ROOT` is the
 * first fallback when the package is installed outside a checkout.
 * @param {string} cwd
 * @param {NodeJS.ProcessEnv} env
 * @returns {string|null}
 */
function findSourceRoot(cwd, env) {
  const candidates = [];
  if (env.DISTILL_STUDIO_SOURCE) {
    candidates.push(path.resolve(env.DISTILL_STUDIO_SOURCE));
  }
  candidates.push(PACKAGE_ROOT);
  candidates.push(path.resolve(PACKAGE_ROOT, '../..'));
  let current = path.resolve(cwd);
  for (;;) {
    candidates.push(current);
    const parent = path.dirname(current);
    if (parent === current) {
      break;
    }
    current = parent;
  }
  for (const candidate of candidates) {
    if (existsSync(path.join(candidate, SKILL_DIR, 'SKILL.md'))) {
      return candidate;
    }
  }
  return null;
}

/**
 * Read a template file, or null when the checkout lacks it.
 * @param {string|null} root
 * @param {string} relative
 * @returns {string|null}
 */
function readSource(root, relative) {
  if (!root) {
    return null;
  }
  const file = path.join(root, relative);
  if (!existsSync(file)) {
    return null;
  }
  return readFileSync(file, 'utf8');
}

/**
 * Resolve the user home from the injected environment (tests rely on this).
 * @param {NodeJS.ProcessEnv} env
 * @returns {string}
 */
function homeDirectory(env) {
  return env.HOME || env.USERPROFILE || os.homedir();
}

/**
 * Build one marked block.
 * @param {string} qualifier e.g. "distill-studio" or "distill-studio:workbuddy"
 * @param {string} body
 * @returns {string}
 */
function markedBlock(qualifier, body) {
  return `<!-- ${qualifier}:begin -->\n${body.trim()}\n<!-- ${qualifier}:end -->`;
}

/**
 * Insert or replace a marked block while preserving everything outside it.
 * @param {string|null} existing null when the file does not exist
 * @param {string} block
 * @param {string} qualifier
 * @returns {{content: string, action: 'create'|'update'|'unchanged'|'manual', message?: string}}
 */
function mergeBlock(existing, block, qualifier) {
  if (existing === null) {
    return { content: `${block}\n`, action: 'create' };
  }
  const begin = `<!-- ${qualifier}:begin -->`;
  const end = `<!-- ${qualifier}:end -->`;
  const beginIndex = existing.indexOf(begin);
  const endIndex = existing.indexOf(end);
  if (beginIndex >= 0 && endIndex > beginIndex) {
    const content = existing.slice(0, beginIndex) + block + existing.slice(endIndex + end.length);
    return { content, action: content === existing ? 'unchanged' : 'update' };
  }
  if (beginIndex >= 0 || endIndex >= 0) {
    return {
      content: existing,
      action: 'manual',
      message: 'The Distill Studio markers are unbalanced; edit the file by hand.',
    };
  }
  const separator = existing.endsWith('\n\n') ? '' : existing.endsWith('\n') ? '\n' : '\n\n';
  return { content: `${existing}${separator}${block}\n`, action: 'update' };
}

/**
 * Write a file when the target is ours; report an action without touching a
 * foreign file.
 * @param {string} file
 * @param {string} content
 * @param {{dryRun: boolean, action: string}} options
 */
function commit(file, content, options) {
  if (options.dryRun || options.action === 'manual' || options.action === 'unchanged') {
    return;
  }
  mkdirSync(path.dirname(file), { recursive: true });
  writeFileSync(file, content, 'utf8');
}

/**
 * Build the managed skill file content (frontmatter must stay first).
 * @param {string} source
 * @param {string} harness
 * @returns {string}
 */
function managedSkill(source, harness) {
  return `${source.trimEnd()}\n\n<!-- ${MANAGED_MARKER} (regenerate with: distill-studio skills install --for ${harness}) -->\n`;
}

/**
 * Whether an existing skill file was written by this installer.
 * @param {string} existing
 * @returns {boolean}
 */
function ownsSkill(existing) {
  return existing.includes(MANAGED_MARKER);
}

/**
 * Install the skill body and references into a skills directory.
 * @param {object} options
 * @returns {object[]} targets
 */
function installSkill(options) {
  const { harness, skillDir, sourceRoot, dryRun } = options;
  const source = readSource(sourceRoot, `${SKILL_DIR}/SKILL.md`);
  const target = path.join(skillDir, 'SKILL.md');
  if (source === null) {
    return [
      {
        harness,
        path: target,
        action: 'manual',
        dry_run: dryRun,
        message: 'Template not found. Reinstall distill-studio, or run from a repository checkout.',
      },
    ];
  }
  const generated = managedSkill(source, harness);
  const existing = existsSync(target) ? readFileSync(target, 'utf8') : null;
  if (existing !== null && !ownsSkill(existing)) {
    return [
      {
        harness,
        path: target,
        action: 'manual',
        dry_run: dryRun,
        message:
          'An existing skill file was not written by Distill Studio; left untouched. ' +
          `Merge ${SKILL_DIR}/SKILL.md manually.`,
      },
    ];
  }
  let action;
  if (existing === null) {
    action = 'create';
  } else {
    action = existing === generated ? 'unchanged' : 'update';
  }
  commit(target, generated, { dryRun, action });
  const targets = [{ harness, path: target, action, dry_run: dryRun }];

  const referencesSource = path.join(sourceRoot ?? '', SKILL_DIR, REFERENCE_DIR);
  const names = existsSync(referencesSource)
    ? readdirSync(referencesSource).filter((name) => name.endsWith('.md'))
    : [];
  for (const name of names) {
    const body = readFileSync(path.join(referencesSource, name), 'utf8');
    const referenceTarget = path.join(skillDir, REFERENCE_DIR, name);
    const current = existsSync(referenceTarget) ? readFileSync(referenceTarget, 'utf8') : null;
    let referenceAction;
    if (current === null) {
      referenceAction = 'create';
    } else if (current === body) {
      referenceAction = 'unchanged';
    } else {
      // The parent skill is ours (created or updated), so the references
      // directory is ours too and may be refreshed.
      referenceAction = 'update';
    }
    commit(referenceTarget, body, { dryRun, action: referenceAction });
    targets.push({
      harness,
      path: referenceTarget,
      action: referenceAction,
      dry_run: dryRun,
    });
  }
  return targets;
}

/**
 * Install a marked AGENTS block into one file.
 * @param {object} options
 * @returns {object[]}
 */
function installBlock(options) {
  const { harness, target, qualifier, sourceRelative, sourceRoot, dryRun } = options;
  const body = readSource(sourceRoot, sourceRelative);
  if (body === null) {
    return [
      {
        harness,
        path: target,
        action: 'manual',
        dry_run: dryRun,
        message: 'Template not found. Reinstall distill-studio, or run from a repository checkout.',
      },
    ];
  }
  const block = markedBlock(qualifier, body);
  const existing = existsSync(target) ? readFileSync(target, 'utf8') : null;
  const merged = mergeBlock(existing, block, qualifier);
  commit(target, merged.content, { dryRun, action: merged.action });
  const entry = { harness, path: target, action: merged.action, dry_run: dryRun };
  if (merged.message) {
    entry.message = merged.message;
  }
  return [entry];
}

/**
 * Install one harness.
 * @param {string} harness
 * @param {{project: boolean, dryRun: boolean, cwd: string, env: NodeJS.ProcessEnv, sourceRoot: string|null}} options
 * @returns {object[]} targets
 */
export function installForHarness(harness, options) {
  const { project, dryRun, cwd, env, sourceRoot } = options;
  const home = homeDirectory(env);
  switch (harness) {
    case 'codex': {
      if (project) {
        return installBlock({
          harness,
          target: path.join(cwd, 'AGENTS.md'),
          qualifier: 'distill-studio',
          sourceRelative: 'harnesses/codex/AGENTS.block.md',
          sourceRoot,
          dryRun,
        });
      }
      if (!existsSync(path.join(home, '.codex'))) {
        return [
          {
            harness,
            path: path.join(home, '.codex', 'AGENTS.md'),
            action: 'manual',
            dry_run: dryRun,
            message:
              'No ~/.codex directory. Create it, or run from the project with --project, ' +
              'then copy harnesses/codex/AGENTS.block.md into AGENTS.md.',
          },
        ];
      }
      return installBlock({
        harness,
        target: path.join(home, '.codex', 'AGENTS.md'),
        qualifier: 'distill-studio',
        sourceRelative: 'harnesses/codex/AGENTS.block.md',
        sourceRoot,
        dryRun,
      });
    }
    case 'claude': {
      if (!project && !existsSync(path.join(home, '.claude'))) {
        return [
          {
            harness,
            path: path.join(home, '.claude', 'skills', 'distill-studio', 'SKILL.md'),
            action: 'manual',
            dry_run: dryRun,
            message:
              'No ~/.claude directory. Create it, or run with --project to install under ' +
              '<cwd>/.claude/skills/distill-studio/.',
          },
        ];
      }
      const skillDir = project
        ? path.join(cwd, '.claude', 'skills', 'distill-studio')
        : path.join(home, '.claude', 'skills', 'distill-studio');
      return installSkill({ harness, skillDir, sourceRoot, dryRun });
    }
    case 'workbuddy': {
      if (project) {
        const root = path.join(cwd, '.workbuddy');
        if (existsSync(path.join(root, 'skills'))) {
          return installSkill({
            harness,
            skillDir: path.join(root, 'skills', 'distill-studio'),
            sourceRoot,
            dryRun,
          });
        }
        if (existsSync(root)) {
          return installBlock({
            harness,
            target: path.join(root, 'AGENTS.md'),
            qualifier: 'distill-studio:workbuddy',
            sourceRelative: 'harnesses/workbuddy/AGENTS.block.md',
            sourceRoot,
            dryRun,
          });
        }
        return [
          {
            harness,
            path: path.join(root, 'skills', 'distill-studio', 'SKILL.md'),
            action: 'manual',
            dry_run: dryRun,
            message:
              'No .workbuddy directory in the project. Create .workbuddy/skills/ and re-run, ' +
              'or copy skills/distill-studio/ manually.',
          },
        ];
      }
      const userSkills = path.join(home, '.workbuddy', 'skills');
      const userRoot = path.join(home, '.workbuddy');
      if (existsSync(userSkills)) {
        return installSkill({
          harness,
          skillDir: path.join(userSkills, 'distill-studio'),
          sourceRoot,
          dryRun,
        });
      }
      if (existsSync(userRoot)) {
        return installBlock({
          harness,
          target: path.join(userRoot, 'AGENTS.md'),
          qualifier: 'distill-studio:workbuddy',
          sourceRelative: 'harnesses/workbuddy/AGENTS.block.md',
          sourceRoot,
          dryRun,
        });
      }
      return [
        {
          harness,
          path: path.join(userRoot, 'skills', 'distill-studio', 'SKILL.md'),
          action: 'manual',
          dry_run: dryRun,
          message:
            'No ~/.workbuddy directory. Create ~/.workbuddy/skills/ and re-run, or copy ' +
            'skills/distill-studio/ manually.',
        },
      ];
    }
    case 'deepseek': {
      if (project) {
        return installBlock({
          harness,
          target: path.join(cwd, 'AGENTS.md'),
          qualifier: 'distill-studio:deepseek',
          sourceRelative: 'harnesses/deepseek/AGENTS.block.md',
          sourceRoot,
          dryRun,
        });
      }
      if (!existsSync(path.join(home, '.deepseek'))) {
        return [
          {
            harness,
            path: path.join(home, '.deepseek', 'AGENTS.md'),
            action: 'manual',
            dry_run: dryRun,
            message:
              'No ~/.deepseek directory. Create it, or hand skills/distill-studio/SKILL.md to ' +
              'the harness as its tool description.',
          },
        ];
      }
      return installBlock({
        harness,
        target: path.join(home, '.deepseek', 'AGENTS.md'),
        qualifier: 'distill-studio:deepseek',
        sourceRelative: 'harnesses/deepseek/AGENTS.block.md',
        sourceRoot,
        dryRun,
      });
    }
    default:
      return [];
  }
}

/**
 * Build the generic wiring instructions.
 * @returns {string[]}
 */
export function genericInstructions() {
  return [
    'Register the MCP server with the harness:',
    '  command: distill-studio',
    '  args: ["mcp"]',
    'Or use the CLI directly; every command accepts --json.',
    `Point the harness at ${SKILL_DIR}/SKILL.md (bundled in the npm package and written by this installer).`,
    'Full steps: harnesses/generic.md and docs/HARNESSES.md.',
  ];
}

/**
 * Install an explicit list of harnesses (used by both `skills install` and
 * `agent-setup`).
 * @param {string[]} names
 * @param {{project?: boolean, dryRun?: boolean, cwd: string, env: NodeJS.ProcessEnv, label?: string}} options
 * @returns {{exitCode: number, result: object, lines: string[]}}
 */
export function runInstallForHarnesses(names, options) {
  const label = options.label ?? (names.length === 1 ? names[0] : 'all');
  const sourceRoot = findSourceRoot(options.cwd, options.env);
  if (sourceRoot === null) {
    const message =
      'Skill and harness templates were not found. Reinstall distill-studio, or run this ' +
      'command from a repository checkout (or set DISTILL_STUDIO_SOURCE).';
    const pathGuess = path.join(options.cwd, SKILL_DIR, 'SKILL.md');
    const targets = names.map((name) => ({
      harness: name,
      path: pathGuess,
      action: 'manual',
      dry_run: options.dryRun === true,
      message,
    }));
    return {
      exitCode: EXIT.OK,
      result: { ok: true, harness: label, targets },
      lines: targets.map((target) => `manual ${target.path}: ${target.message}`),
    };
  }
  const targets = [];
  for (const name of names) {
    targets.push(...installForHarness(name, { ...options, sourceRoot }));
  }
  const lines = targets.map((target) => {
    const prefix = target.dry_run ? 'would ' : '';
    const detail = target.message ? `: ${target.message}` : '';
    return `${prefix}${target.action} ${target.path}${detail}`;
  });
  if (names.length > 1) {
    for (const name of names) {
      if (!targets.some((target) => target.harness === name && target.action !== 'manual')) {
        lines.push(`manual (${name}): ${manualHint(name)}`);
      }
    }
  }
  return {
    exitCode: EXIT.OK,
    result: { ok: true, harness: label, targets },
    lines,
  };
}

/**
 * `skills install --for <harness>`.
 * @param {{harness: string, project?: boolean, dryRun?: boolean, cwd: string, env: NodeJS.ProcessEnv}} options
 * @returns {{exitCode: number, result: object, lines: string[]}}
 */
export function runSkillsInstall(options) {
  const harness = options.harness;
  const valid = [...HARNESSES, 'all', 'generic'];
  if (!valid.includes(harness)) {
    const error = errorObject('unknown_harness', `Unknown harness: ${harness}`, {
      hint: `Choose one of: ${valid.join(', ')}.`,
    });
    return {
      exitCode: EXIT.CONFIG,
      result: { ok: false, harness, targets: [], error },
      lines: [`error [${error.code}]: ${error.message}`, `  hint: ${error.hint}`],
    };
  }
  if (harness === 'generic') {
    return {
      exitCode: EXIT.OK,
      result: { ok: true, harness, targets: [], instructions: genericInstructions() },
      lines: genericInstructions(),
    };
  }
  return runInstallForHarnesses(harness === 'all' ? [...HARNESSES] : [harness], options);
}

/**
 * Short manual hint per harness, used in the aggregated summary.
 * @param {string} harness
 * @returns {string}
 */
function manualHint(harness) {
  switch (harness) {
    case 'codex':
      return 'create ~/.codex and re-run, or copy harnesses/codex/AGENTS.block.md into AGENTS.md.';
    case 'claude':
      return 'create ~/.claude and re-run, or copy skills/distill-studio/ into a skill directory.';
    case 'workbuddy':
      return 'create ~/.workbuddy/skills and re-run, or copy skills/distill-studio/ manually.';
    case 'deepseek':
      return 'create ~/.deepseek and re-run, or copy harnesses/deepseek/AGENTS.block.md into AGENTS.md.';
    default:
      return 'copy the relevant template from harnesses/ manually.';
  }
}
