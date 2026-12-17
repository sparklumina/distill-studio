import assert from 'node:assert/strict';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { cli, tempDir } from './helpers.js';

const REPO_ROOT = fileURLToPath(new URL('../../../', import.meta.url));
const CODEX_BLOCK = readFileSync(
  path.join(REPO_ROOT, 'harnesses/codex/AGENTS.block.md'),
  'utf8',
).trim();
const SKILL_SOURCE = readFileSync(
  path.join(REPO_ROOT, 'skills/distill-studio/SKILL.md'),
  'utf8',
).trim();
const REFERENCE_FILES = [
  'config-reference.md',
  'adapters.md',
  'gate-troubleshooting.md',
  'model-presets.md',
];

function home() {
  return tempDir('distill-home-');
}

function runInstaller(args, options = {}) {
  return cli(args, {
    cwd: options.cwd ?? tempDir('distill-project-'),
    env: { HOME: options.home ?? home() },
  });
}

function jsonInstaller(command, harness, extra, options) {
  return runInstaller([command, 'install', '--for', harness, ...extra, '--json'], options);
}

test('codex installs a marked block into ~/.codex/AGENTS.md', () => {
  const homeDir = home();
  mkdirSync(path.join(homeDir, '.codex'));
  const result = jsonInstaller('skills', 'codex', [], { home: homeDir });

  assert.equal(result.code, 0, result.stdout);
  assert.equal(result.json.ok, true);
  assert.equal(result.json.harness, 'codex');
  assert.equal(result.json.targets.length, 1);
  const target = path.join(homeDir, '.codex', 'AGENTS.md');
  assert.equal(result.json.targets[0].path, target);
  assert.equal(result.json.targets[0].action, 'create');
  assert.equal(result.json.targets[0].dry_run, false);

  const content = readFileSync(target, 'utf8');
  assert.ok(content.includes('<!-- distill-studio:begin -->'));
  assert.ok(content.includes('<!-- distill-studio:end -->'));
  assert.ok(content.includes(CODEX_BLOCK));
  assert.ok(content.includes('distill-studio mcp'));
});

test('codex install is idempotent and preserves user content', () => {
  const homeDir = home();
  const codexDir = path.join(homeDir, '.codex');
  mkdirSync(codexDir);
  const target = path.join(codexDir, 'AGENTS.md');
  writeFileSync(target, '# Team notes\n\nKeep this line.\n', 'utf8');

  const first = jsonInstaller('skills', 'codex', [], { home: homeDir });
  assert.equal(first.json.targets[0].action, 'update');
  const afterFirst = readFileSync(target, 'utf8');
  assert.ok(afterFirst.startsWith('# Team notes\n\nKeep this line.\n'));
  assert.ok(afterFirst.includes(CODEX_BLOCK));

  const second = jsonInstaller('skills', 'codex', [], { home: homeDir });
  assert.equal(second.json.targets[0].action, 'unchanged');
  assert.equal(readFileSync(target, 'utf8'), afterFirst);
});

test('codex --project writes the project AGENTS.md', () => {
  const cwd = tempDir('distill-project-');
  const result = jsonInstaller('skills', 'codex', ['--project'], { cwd });

  assert.equal(result.code, 0);
  const target = path.join(cwd, 'AGENTS.md');
  assert.equal(result.json.targets[0].path, target);
  assert.ok(existsSync(target));
});

test('codex without ~/.codex reports manual without failing', () => {
  const homeDir = home();
  const result = jsonInstaller('skills', 'codex', [], { home: homeDir });

  assert.equal(result.code, 0, result.stdout);
  assert.equal(result.json.ok, true);
  assert.equal(result.json.targets[0].action, 'manual');
  assert.equal(existsSync(path.join(homeDir, '.codex')), false);
  assert.match(result.stdout, /manual/);
});

test('claude installs SKILL.md and references; a second run is unchanged', () => {
  const homeDir = home();
  mkdirSync(path.join(homeDir, '.claude'));
  const result = jsonInstaller('skills', 'claude', [], { home: homeDir });

  assert.equal(result.code, 0, result.stdout);
  const skillDir = path.join(homeDir, '.claude', 'skills', 'distill-studio');
  const skillPath = path.join(skillDir, 'SKILL.md');
  assert.equal(result.json.targets[0].path, skillPath);
  const content = readFileSync(skillPath, 'utf8');
  assert.ok(content.includes('distill-studio:managed'));
  assert.ok(content.startsWith('---\nname: distill-studio'));
  assert.ok(content.includes(SKILL_SOURCE));
  for (const name of REFERENCE_FILES) {
    assert.ok(existsSync(path.join(skillDir, 'references', name)), name);
  }

  const second = jsonInstaller('skills', 'claude', [], { home: homeDir });
  assert.equal(second.json.ok, true);
  assert.ok(second.json.targets.every((target) => target.action === 'unchanged'));
  assert.equal(readFileSync(skillPath, 'utf8'), content);
});

test('claude never overwrites a skill file written by someone else', () => {
  const homeDir = home();
  const skillDir = path.join(homeDir, '.claude', 'skills', 'distill-studio');
  mkdirSync(skillDir, { recursive: true });
  const skillPath = path.join(skillDir, 'SKILL.md');
  writeFileSync(skillPath, '# My own skill\n', 'utf8');

  const result = jsonInstaller('skills', 'claude', [], { home: homeDir });

  assert.equal(result.code, 0);
  assert.equal(result.json.targets[0].action, 'manual');
  assert.equal(readFileSync(skillPath, 'utf8'), '# My own skill\n');
  assert.equal(existsSync(path.join(skillDir, 'references')), false);
});

test('dry-run reports create without writing', () => {
  const homeDir = home();
  mkdirSync(path.join(homeDir, '.codex'));
  const result = jsonInstaller('skills', 'codex', ['--dry-run'], { home: homeDir });

  assert.equal(result.code, 0);
  assert.equal(result.json.targets[0].action, 'create');
  assert.equal(result.json.targets[0].dry_run, true);
  assert.equal(existsSync(path.join(homeDir, '.codex', 'AGENTS.md')), false);
});

test('workbuddy selects an existing directory and reports manual otherwise', () => {
  const missing = jsonInstaller('skills', 'workbuddy', [], { home: home() });
  assert.equal(missing.code, 0);
  assert.equal(missing.json.targets[0].action, 'manual');

  const homeDir = home();
  mkdirSync(path.join(homeDir, '.workbuddy', 'skills'), { recursive: true });
  const installed = jsonInstaller('skills', 'workbuddy', [], { home: homeDir });
  assert.equal(installed.code, 0);
  assert.equal(
    installed.json.targets[0].path,
    path.join(homeDir, '.workbuddy', 'skills', 'distill-studio', 'SKILL.md'),
  );
  assert.ok(existsSync(installed.json.targets[0].path));
});

test('deepseek writes ~/.deepseek/AGENTS.md when the directory exists', () => {
  const homeDir = home();
  mkdirSync(path.join(homeDir, '.deepseek'));
  const installed = jsonInstaller('skills', 'deepseek', [], { home: homeDir });
  assert.equal(installed.code, 0);
  const target = path.join(homeDir, '.deepseek', 'AGENTS.md');
  assert.equal(installed.json.targets[0].path, target);
  assert.ok(readFileSync(target, 'utf8').includes('<!-- distill-studio:deepseek:begin -->'));

  const missing = jsonInstaller('skills', 'deepseek', [], { home: home() });
  assert.equal(missing.json.targets[0].action, 'manual');
});

test('--for all aggregates the four harnesses', () => {
  const homeDir = home();
  mkdirSync(path.join(homeDir, '.codex'));
  mkdirSync(path.join(homeDir, '.claude'));
  mkdirSync(path.join(homeDir, '.workbuddy', 'skills'), { recursive: true });
  mkdirSync(path.join(homeDir, '.deepseek'));
  const result = jsonInstaller('skills', 'all', [], { home: homeDir });

  assert.equal(result.code, 0, result.stdout);
  assert.equal(result.json.harness, 'all');
  assert.equal(result.json.targets.length >= 4, true);
  const harnesses = new Set(result.json.targets.map((target) => target.harness));
  for (const name of ['codex', 'claude', 'workbuddy', 'deepseek']) {
    assert.equal(harnesses.has(name), true, name);
  }
});

test('unknown harness exits 2 and reports the valid choices', () => {
  const result = jsonInstaller('skills', 'nope', []);
  assert.equal(result.code, 2);
  assert.equal(result.json.ok, false);
  assert.equal(result.json.error.code, 'unknown_harness');
  assert.match(result.json.error.hint, /all/);
});

test('agent-setup --for all installs the codex block and the claude skill', () => {
  const homeDir = home();
  mkdirSync(path.join(homeDir, '.codex'));
  mkdirSync(path.join(homeDir, '.claude'));
  const result = runInstaller(['agent-setup', '--for', 'all', '--json'], { home: homeDir });

  assert.equal(result.code, 0, result.stdout);
  assert.equal(result.json.ok, true);
  const paths = result.json.targets.map((target) => target.path);
  assert.ok(paths.includes(path.join(homeDir, '.codex', 'AGENTS.md')));
  assert.ok(
    paths.includes(path.join(homeDir, '.claude', 'skills', 'distill-studio', 'SKILL.md')),
  );
});

test('harness templates are the single source used by the installer', () => {
  const homeDir = home();
  mkdirSync(path.join(homeDir, '.codex'));
  mkdirSync(path.join(homeDir, '.claude'));
  jsonInstaller('skills', 'codex', [], { home: homeDir });
  jsonInstaller('skills', 'claude', [], { home: homeDir });

  const codexContent = readFileSync(path.join(homeDir, '.codex', 'AGENTS.md'), 'utf8');
  assert.ok(codexContent.includes(CODEX_BLOCK));

  const installedSkill = readFileSync(
    path.join(homeDir, '.claude', 'skills', 'distill-studio', 'SKILL.md'),
    'utf8',
  );
  assert.ok(installedSkill.includes(SKILL_SOURCE));

  for (const name of REFERENCE_FILES) {
    assert.equal(
      readFileSync(
        path.join(homeDir, '.claude', 'skills', 'distill-studio', 'references', name),
        'utf8',
      ),
      readFileSync(path.join(REPO_ROOT, 'skills/distill-studio/references', name), 'utf8'),
    );
  }
});
