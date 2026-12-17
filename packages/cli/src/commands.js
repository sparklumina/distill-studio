/** Node-native commands: init, models, doctor and status. */

import { spawnSync } from 'node:child_process';
import {
  accessSync,
  existsSync,
  constants as fsConstants,
  lstatSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  writeFileSync,
} from 'node:fs';
import path from 'node:path';

import YAML from 'yaml';

import { configSettings, readConfigFile, resolveConfigPath } from './config.js';
import { dispatchEngine, probePython, probePipeline } from './engine.js';
import { envelope, errorObject, EXIT, failure } from './envelope.js';
import { findPreset, loadPresets, presetIds } from './presets.js';
import { readStateSummary } from './state.js';
import {
  applyConfigSettings,
  copyPlannedFiles,
  isTemplateId,
  locateTemplate,
  planTemplateCopy,
  readTemplateSettings,
  unsupportedTemplateError,
} from './templates.js';

const DEFAULT_PRESET = 'qwen3.5-0.8b';
const DEFAULT_TEMPLATE = 'minimal';
const STAGES = ['ingest', 'synthesize', 'render', 'mix', 'train', 'eval', 'gate', 'report'];
const PORT_PROBE = [
  "const net=require('net');",
  'const port=Number(process.argv[1]);',
  'const server=net.createServer();',
  "server.once('error',()=>process.exit(1));",
  "server.listen(port,'127.0.0.1',()=>server.close(()=>process.exit(0)));",
].join('');
const MPS_PROBE = [
  'import platform',
  "if platform.system() != 'Darwin':",
  "    print('no_mps')",
  'else:',
  '    try:',
  '        import torch',
  '    except Exception:',
  "        print('no_torch')",
  '    else:',
  '        mps = torch.backends.mps',
  "        print('mps' if (mps.is_available() and mps.is_built()) else 'no_mps')",
].join('\n');

/**
 * Build the minimal distill.yaml document.
 * @param {string} project
 * @param {string} presetId
 * @returns {object}
 */
function minimalConfig(project, presetId) {
  return {
    project,
    version: 1,
    paths: {
      work_root: './work',
      domain_pack: './domain',
      models_dir: './work/models',
    },
    stages: STAGES.map((id) => {
      if (id === 'train') {
        return { id, kind: 'adapter', adapter: 'mock' };
      }
      if (id === 'gate') {
        return { id, kind: 'builtin', gates: ['pass_rate'] };
      }
      return { id, kind: 'builtin' };
    }),
    gates: {
      pass_rate: { metric: 'pass_rate', op: '>=', value: 0.85 },
    },
    data: { format: 'jsonl' },
    training: { adapter: 'mock', preset: presetId },
    eval: { target: 'mock' },
    inference: {
      port: 8440,
      lines: [
        {
          name: 'default',
          mode: 'mock',
          model_name: project,
          prompt_template: '{query}',
          defaults: { temperature: 0.0, top_p: 1.0, max_tokens: 256, system_prompt: '' },
        },
      ],
    },
    service: { host: '127.0.0.1', port: 8427, static_dir: 'web/dist' },
  };
}

/**
 * `init [dir] [--preset id] [--template minimal] [--dry-run]`
 * @param {{dir?: string, preset?: string, template?: string, dryRun?: boolean, cwd: string}} options
 * @returns {{exitCode: number, envelope: object}}
 */
export function runInit(options) {
  const template = options.template ?? DEFAULT_TEMPLATE;
  if (!isTemplateId(template)) {
    return {
      exitCode: EXIT.CONFIG,
      envelope: failure('init', unsupportedTemplateError(String(template)), EXIT.CONFIG),
    };
  }
  if (template === DEFAULT_TEMPLATE) {
    return runMinimalInit(options, template);
  }
  return runTemplateInit(options, template);
}

/**
 * The unchanged minimal init: write one distill.yaml produced by
 * `minimalConfig`. It intentionally does not copy the template directory, so a
 * non-empty working directory with no distill.yaml is still accepted.
 * @param {{dir?: string, preset?: string, dryRun?: boolean, cwd: string}} options
 * @param {string} template
 * @returns {{exitCode: number, envelope: object}}
 */
function runMinimalInit(options, template) {
  const command = 'init';
  const presetId = options.preset ?? DEFAULT_PRESET;

  if (!findPreset(presetId)) {
    const error = errorObject('unknown_preset', `Unknown model preset '${presetId}'.`, {
      hint: `Valid preset ids: ${presetIds().join(', ')}.`,
    });
    return { exitCode: EXIT.CONFIG, envelope: failure(command, error, EXIT.CONFIG) };
  }

  const targetDir = path.resolve(options.cwd, options.dir ?? '.');
  const target = path.join(targetDir, 'distill.yaml');
  if (existsSync(target)) {
    const error = errorObject('file_exists', `Refusing to overwrite existing ${target}.`, {
      hint: 'Move or remove the existing file, or choose another directory.',
    });
    return {
      exitCode: EXIT.CONFIG,
      envelope: failure(command, error, EXIT.CONFIG, { data: { config_path: target } }),
    };
  }

  if (options.dryRun) {
    return {
      exitCode: EXIT.OK,
      envelope: envelope({
        ok: true,
        exitCode: EXIT.OK,
        command,
        artifacts: [],
        next: ['Re-run without --dry-run to write the file.'],
        data: {
          template,
          planned_paths: [target],
          written_paths: [],
          project: path.basename(targetDir),
          preset: presetId,
          config_path: target,
        },
      }),
    };
  }

  const project = path.basename(targetDir) || 'distill-project';
  const content = YAML.stringify(minimalConfig(project, presetId), { lineWidth: 0 });
  mkdirSync(targetDir, { recursive: true });
  writeFileSync(target, content, 'utf8');
  return {
    exitCode: EXIT.OK,
    envelope: envelope({
      ok: true,
      exitCode: EXIT.OK,
      command,
      artifacts: [target],
      next: [
        'Run `distill-studio validate` to confirm the configuration.',
        'Run `distill-studio doctor` to check the local environment.',
      ],
      data: {
        template,
        config_path: target,
        project,
        preset: presetId,
        written_paths: [target],
      },
    }),
  };
}

/**
 * Copy one of the full template directories into the target and make it the
 * project's own configuration. Nothing is written when any target path already
 * exists, so an existing project is never partially overwritten.
 * @param {{dir?: string, preset?: string, dryRun?: boolean, cwd: string, env?: NodeJS.ProcessEnv}} options
 * @param {string} template
 * @returns {{exitCode: number, envelope: object}}
 */
function runTemplateInit(options, template) {
  const command = 'init';
  if (options.preset !== undefined && !findPreset(options.preset)) {
    const error = errorObject('unknown_preset', `Unknown model preset '${options.preset}'.`, {
      hint: `Valid preset ids: ${presetIds().join(', ')}.`,
    });
    return { exitCode: EXIT.CONFIG, envelope: failure(command, error, EXIT.CONFIG) };
  }

  const located = locateTemplate(template, { env: options.env });
  if (!located.ok) {
    return { exitCode: EXIT.CONFIG, envelope: failure(command, located.error, EXIT.CONFIG) };
  }
  const plan = planTemplateCopy(located.dir);
  if (!plan.ok) {
    return { exitCode: EXIT.CONFIG, envelope: failure(command, plan.error, EXIT.CONFIG) };
  }
  const configFile = plan.files.find((file) => file.relative === 'distill.yaml');
  if (configFile === undefined) {
    const error = errorObject(
      'template_invalid',
      `The ${template} template has no distill.yaml at its root.`,
      { hint: 'Reinstall the templates or restore the missing configuration file.' },
    );
    return { exitCode: EXIT.CONFIG, envelope: failure(command, error, EXIT.CONFIG) };
  }
  const settings = readTemplateSettings(configFile.source);
  if (!settings.ok) {
    return { exitCode: EXIT.CONFIG, envelope: failure(command, settings.error, EXIT.CONFIG) };
  }

  const targetDir = path.resolve(options.cwd, options.dir ?? '.');
  if (existsSync(targetDir)) {
    const stat = lstatSync(targetDir);
    if (stat.isSymbolicLink() || !stat.isDirectory()) {
      const error = errorObject(
        'target_not_directory',
        `Refusing to write into ${targetDir}: it is not a regular directory.`,
        {
          hint: 'The target path is a file or a symbolic link. Choose a new or empty directory.',
        },
      );
      return { exitCode: EXIT.CONFIG, envelope: failure(command, error, EXIT.CONFIG) };
    }
    if (readdirSync(targetDir).length > 0) {
      const error = errorObject(
        'target_not_empty',
        `Refusing to scaffold into the non-empty directory ${targetDir}.`,
        {
          hint:
            'Choose a new or empty directory. Nothing is overwritten, so an existing project ' +
            'is never modified.',
        },
      );
      return {
        exitCode: EXIT.CONFIG,
        envelope: failure(command, error, EXIT.CONFIG, { data: { target: targetDir } }),
      };
    }
  }

  const plannedPaths = plan.files.map((file) => path.join(targetDir, ...file.relative.split('/')));
  const existing = plannedPaths.find((file) => existsSync(file));
  if (existing !== undefined) {
    const error = errorObject('file_exists', `Refusing to overwrite existing ${existing}.`, {
      hint: 'Move or remove the existing file, or choose another directory.',
    });
    return {
      exitCode: EXIT.CONFIG,
      envelope: failure(command, error, EXIT.CONFIG, { data: { config_path: existing } }),
    };
  }

  const project = path.basename(targetDir) || 'distill-project';
  const preset = options.preset ?? settings.preset;
  if (preset !== null && !findPreset(preset)) {
    const error = errorObject('unknown_preset', `Unknown model preset '${preset}'.`, {
      hint: `Valid preset ids: ${presetIds().join(', ')}.`,
    });
    return { exitCode: EXIT.CONFIG, envelope: failure(command, error, EXIT.CONFIG) };
  }

  const configPath = path.join(targetDir, 'distill.yaml');
  if (options.dryRun) {
    return {
      exitCode: EXIT.OK,
      envelope: envelope({
        ok: true,
        exitCode: EXIT.OK,
        command,
        artifacts: [],
        next: ['Re-run without --dry-run to write the files.'],
        data: {
          template,
          project,
          preset,
          config_path: configPath,
          planned_paths: plannedPaths,
          written_paths: [],
        },
      }),
    };
  }

  mkdirSync(targetDir, { recursive: true });
  copyPlannedFiles(plan.files, targetDir);
  const updated = applyConfigSettings(readFileSync(configPath, 'utf8'), { project, preset });
  writeFileSync(configPath, updated, 'utf8');

  return {
    exitCode: EXIT.OK,
    envelope: envelope({
      ok: true,
      exitCode: EXIT.OK,
      command,
      artifacts: plannedPaths,
      next: [
        'Run `distill-studio validate` to confirm the configuration.',
        `Run \`distill-studio data freeze --name ${template}-v1 --source template:${template}\` ` +
          'to create a data version.',
        'Run `distill-studio run --json` to train, evaluate and gate.',
      ],
      data: {
        template,
        config_path: configPath,
        project,
        preset,
        written_paths: plannedPaths,
      },
    }),
  };
}

/**
 * `models list`
 * @returns {{exitCode: number, envelope: object}}
 */
export function runModelsList() {
  const presets = loadPresets().map((preset) => ({
    id: preset.id,
    display_name: preset.display_name,
    family: preset.family,
    params_b: preset.params_b,
    hf_repo: preset.hf_repo,
    modelscope_repo: preset.modelscope_repo,
    license: preset.license,
    license_verified: preset.license_verified,
    license_display: preset.license_display,
    ...(preset.license_name !== undefined ? { license_name: preset.license_name } : {}),
    recommended_for: preset.recommended_for,
    default_recipe: preset.default_recipe,
    chat_template: preset.chat_template,
    notes: preset.notes,
  }));
  return {
    exitCode: EXIT.OK,
    envelope: envelope({
      ok: true,
      exitCode: EXIT.OK,
      command: 'models list',
      next: ['Run `distill-studio models download-guide <id>` to see download commands.'],
      data: { presets },
    }),
  };
}

/**
 * Substitute the documented template placeholders.
 * @param {string} template
 * @param {string} modelsDir
 * @param {string} presetId
 * @returns {string}
 */
function substitute(template, modelsDir, presetId) {
  return template.replaceAll('{models_dir}', modelsDir).replaceAll('{preset_id}', presetId);
}

/**
 * `models download-guide <id> [-c config]`
 * @param {{id?: string, configOption?: string, cwd: string}} options
 * @returns {{exitCode: number, envelope: object}}
 */
export function runDownloadGuide(options) {
  const command = 'models download-guide';
  if (!options.id) {
    const error = errorObject('usage_error', 'models download-guide needs a preset id.', {
      hint: `Usage: distill-studio models download-guide <id> [--json] [-c config].`,
    });
    return { exitCode: EXIT.CONFIG, envelope: failure(command, error, EXIT.CONFIG) };
  }
  const preset = findPreset(options.id);
  if (!preset) {
    const error = errorObject('unknown_preset', `Unknown model preset '${options.id}'.`, {
      hint: `Valid preset ids: ${presetIds().join(', ')}.`,
    });
    return { exitCode: EXIT.CONFIG, envelope: failure(command, error, EXIT.CONFIG) };
  }

  const configPath = resolveConfigPath(options.configOption, options.cwd);
  const config = readConfigFile(configPath);
  if (options.configOption && !config.exists) {
    const error = errorObject('config_not_found', `Configuration file not found: ${configPath}`, {
      hint: 'Pass an existing path with -c/--config, or omit it to use defaults.',
    });
    return {
      exitCode: EXIT.CONFIG,
      envelope: failure(command, error, EXIT.CONFIG, { data: { config_path: configPath } }),
    };
  }
  if (config.error) {
    const error = errorObject('invalid_value', `Cannot read ${configPath}: ${config.error}`, {
      hint: 'Fix the YAML syntax or pass another file with -c/--config.',
    });
    return {
      exitCode: EXIT.CONFIG,
      envelope: failure(command, error, EXIT.CONFIG, { data: { config_path: configPath } }),
    };
  }

  const settings = configSettings(config.doc, configPath);
  const modelsDir = settings.modelsDir;
  const present = existsSync(path.join(settings.modelsDirPath, preset.id));
  const data = {
    preset_id: preset.id,
    models_dir: modelsDir,
    models_dir_path: settings.modelsDirPath,
    present,
    license: preset.license,
    license_verified: preset.license_verified,
    license_display: preset.license_display,
    ...(preset.license_name !== undefined ? { license_name: preset.license_name } : {}),
    hf_cli: substitute(preset.download.hf_cli, modelsDir, preset.id),
    modelscope_cli: substitute(preset.download.modelscope_cli, modelsDir, preset.id),
    mirror: substitute(preset.download.mirror, modelsDir, preset.id),
    note: 'Download commands are printed only; nothing is downloaded automatically.',
  };
  return {
    exitCode: EXIT.OK,
    envelope: envelope({
      ok: true,
      exitCode: EXIT.OK,
      command,
      next: present
        ? ['The weights directory looks present; run `distill-studio doctor` to confirm.']
        : ['Run one of the printed commands, then re-run this command to confirm.'],
      data,
    }),
  };
}

/**
 * Check whether a TCP port is free by letting a child process bind it.
 * @param {number} port
 * @returns {'free'|'busy'|'unknown'}
 */
function portState(port) {
  const result = spawnSync(process.execPath, ['-e', PORT_PROBE, String(port)], {
    encoding: 'utf8',
    timeout: 5000,
  });
  if (result.status === 0) {
    return 'free';
  }
  if (result.status === 1) {
    return 'busy';
  }
  return 'unknown';
}

/**
 * Find the nearest existing ancestor of a path.
 * @param {string} target
 * @returns {string}
 */
function nearestExisting(target) {
  let current = target;
  while (!existsSync(current)) {
    const parent = path.dirname(current);
    if (parent === current) {
      return current;
    }
    current = parent;
  }
  return current;
}

/**
 * Free space in GiB for the filesystem holding a path, or null when unknown.
 * @param {string} target
 * @returns {number|null}
 */
function freeSpaceGb(target) {
  const result = spawnSync('df', ['-Pk', target], { encoding: 'utf8', timeout: 5000 });
  if (result.status !== 0) {
    return null;
  }
  const lines = String(result.stdout ?? '')
    .trim()
    .split('\n');
  if (lines.length < 2) {
    return null;
  }
  const columns = lines[1].split(/\s+/);
  const availableKb = Number(columns[3]);
  if (!Number.isFinite(availableKb)) {
    return null;
  }
  return availableKb / (1024 * 1024);
}

/**
 * @param {string} id
 * @param {'ok'|'warn'|'fail'|'skip'} status
 * @param {string} detail
 * @param {string} [fix]
 * @returns {{id: string, status: string, detail: string, fix: string}}
 */
function doctorItem(id, status, detail, fix = '') {
  return { id, status, detail, fix };
}

/**
 * Probe the training accelerator. NVIDIA wins when nvidia-smi reports a card;
 * otherwise an Apple silicon interpreter is asked whether MPS is usable.
 * @param {{found: boolean, command: string|null}} python
 * @param {NodeJS.ProcessEnv} env
 * @returns {{id: string, status: string, detail: string, fix: string}}
 */
function detectGpu(python, env) {
  const nvidia = spawnSync(
    'nvidia-smi',
    ['--query-gpu=name,memory.total', '--format=csv,noheader'],
    { encoding: 'utf8', timeout: 10000, env },
  );
  if (nvidia.status === 0 && String(nvidia.stdout ?? '').trim()) {
    return doctorItem('gpu', 'ok', `NVIDIA GPU: ${String(nvidia.stdout).trim().split('\n')[0]}`);
  }
  const mps = probeMps(python, env);
  if (mps.available) {
    return doctorItem(
      'gpu',
      'ok',
      'Apple GPU (MPS): real training available (slow)',
      "Set training.adapter: sft with a small preset (for example qwen3.5-0.8b) and install " +
        "the training extra with `pip install 'distill-studio-pipeline[train]'`.",
    );
  }
  if (mps.reason === 'no_torch') {
    return doctorItem(
      'gpu',
      'warn',
      'No NVIDIA GPU detected; Apple GPU (MPS) is present but torch is not installed.',
      "On Apple silicon install torch with `pip install 'distill-studio-pipeline[train]'` " +
        'to train slowly on MPS, or keep training.adapter: mock for demos and CI.',
    );
  }
  return doctorItem(
    'gpu',
    'warn',
    'No NVIDIA GPU detected; mock training is available for demos and CI.',
    'Keep training.adapter: mock, or configure a machine with an NVIDIA GPU for real training. ' +
      "On Apple silicon, install torch (Apple GPU MPS) for slow real training: " +
      "`pip install 'distill-studio-pipeline[train]'`.",
  );
}

/**
 * Ask an interpreter whether torch can use Metal. Never throws: a missing
 * interpreter, a missing torch, a timeout or a non-Apple platform all report
 * `available: false` with a reason. The probe itself exits before importing
 * torch on non-darwin platforms, so it stays cheap on Linux and Windows.
 * @param {{found: boolean, command: string|null}} python
 * @param {NodeJS.ProcessEnv} env
 * @returns {{available: boolean, reason: string}}
 */
function probeMps(python, env) {
  if (!python.found) {
    return { available: false, reason: 'no_python' };
  }
  const probe = spawnSync(python.command, ['-c', MPS_PROBE], {
    encoding: 'utf8',
    timeout: 30000,
    env,
  });
  if (probe.error || probe.status !== 0) {
    return { available: false, reason: 'probe_failed' };
  }
  const answer = String(probe.stdout ?? '').trim().split('\n').pop() ?? '';
  if (answer === 'mps') {
    return { available: true, reason: 'mps' };
  }
  return { available: false, reason: answer === 'no_torch' ? 'no_torch' : 'no_mps' };
}

/**
 * `doctor [-c config]`
 * @param {{configOption?: string, cwd: string, env: NodeJS.ProcessEnv}} options
 * @returns {{exitCode: number, envelope: object}}
 */
export function runDoctor(options) {
  const command = 'doctor';
  const configPath = resolveConfigPath(options.configOption, options.cwd);
  const config = readConfigFile(configPath);
  if (options.configOption && !config.exists) {
    const error = errorObject('config_not_found', `Configuration file not found: ${configPath}`, {
      hint: 'Run `distill-studio init` first, or pass an existing path with -c/--config.',
    });
    return {
      exitCode: EXIT.CONFIG,
      envelope: failure(command, error, EXIT.CONFIG, { data: { config_path: configPath } }),
    };
  }
  const settings = configSettings(config.doc, configPath);
  const items = [];

  const nodeMajor = Number(process.versions.node.split('.')[0]);
  items.push(
    nodeMajor >= 18
      ? doctorItem('node', 'ok', `Node.js ${process.versions.node}`)
      : doctorItem(
          'node',
          'fail',
          `Node.js ${process.versions.node} is older than 18.`,
          'Install Node.js 18 or newer; CI uses 22.',
        ),
  );

  const python = probePython(options.env);
  if (python.found) {
    items.push(doctorItem('python', 'ok', `${python.detail} (${python.command})`));
  } else {
    items.push(
      doctorItem(
        'python',
        'fail',
        python.detail,
        'Install Python 3.10+ and set `export DISTILL_STUDIO_PYTHON=/path/to/python3`.',
      ),
    );
  }

  if (!python.found) {
    items.push(doctorItem('pipeline_package', 'skip', 'Skipped: no usable Python interpreter.'));
  } else {
    const pipeline = probePipeline(python.command, options.env);
    items.push(
      pipeline.ok
        ? doctorItem('pipeline_package', 'ok', pipeline.detail)
        : doctorItem(
            'pipeline_package',
            'fail',
            pipeline.detail,
            'Run `python3 -m pip install -e ./packages/pipeline` (or `python3 -m pip install distill-studio-pipeline`).',
          ),
    );
  }

  items.push(detectGpu(python, options.env));

  const diskTarget = nearestExisting(settings.workRootPath);
  let writable = true;
  try {
    accessSync(diskTarget, fsConstants.W_OK);
  } catch {
    writable = false;
  }
  const freeGb = freeSpaceGb(diskTarget);
  if (!writable) {
    items.push(
      doctorItem(
        'disk',
        'fail',
        `The work root is not writable: ${diskTarget}`,
        'Choose a writable paths.work_root.',
      ),
    );
  } else if (freeGb !== null && freeGb < 1) {
    items.push(
      doctorItem(
        'disk',
        'warn',
        `Only ${freeGb.toFixed(1)} GiB free at ${diskTarget}.`,
        'Free disk space before training.',
      ),
    );
  } else {
    const space = freeGb === null ? 'free space unknown' : `${freeGb.toFixed(1)} GiB free`;
    items.push(doctorItem('disk', 'ok', `Writable: ${diskTarget} (${space}).`));
  }

  const ports = [
    ['service', settings.servicePort],
    ['inference', settings.inferencePort],
  ].map(([role, port]) => ({ role, port, state: portState(port) }));
  const describe = (entry) => `${entry.role} ${entry.port} (${entry.state})`;
  const portSummary = ports.map(describe).join(', ');
  if (ports.every((entry) => entry.state === 'free')) {
    items.push(doctorItem('ports', 'ok', `Port state: ${portSummary}.`));
  } else if (ports.every((entry) => entry.state === 'unknown')) {
    items.push(
      doctorItem(
        'ports',
        'skip',
        `Port state: ${portSummary}.`,
        'Port probing is not available on this platform; confirm the ports are free before starting the Studio.',
      ),
    );
  } else {
    items.push(
      doctorItem(
        'ports',
        'warn',
        `Port state: ${portSummary}.`,
        'Stop the process using the busy port, or change service.port / inference.port in distill.yaml.',
      ),
    );
  }

  if (!settings.preset) {
    items.push(doctorItem('model_weights', 'skip', 'No training.preset configured.'));
  } else {
    const weights = path.join(settings.modelsDirPath, settings.preset);
    if (existsSync(weights)) {
      items.push(doctorItem('model_weights', 'ok', `Weights directory found: ${weights}`));
    } else {
      items.push(
        doctorItem(
          'model_weights',
          'warn',
          `Weights for ${settings.preset} are not present at ${weights}.`,
          `Run \`distill-studio models download-guide ${settings.preset}\` and follow the printed commands.`,
        ),
      );
    }
  }

  if (!python.found) {
    items.push(doctorItem('vllm', 'skip', 'Skipped: no usable Python interpreter.'));
  } else {
    const vllm = spawnSync(python.command, ['-c', 'import vllm'], {
      encoding: 'utf8',
      timeout: 20000,
      env: options.env,
    });
    items.push(
      vllm.status === 0
        ? doctorItem('vllm', 'ok', 'vLLM is importable.')
        : doctorItem(
            'vllm',
            'warn',
            'vLLM is not installed; only vllm inference lines need it.',
            'Use mock or openai_proxy inference lines, or install vLLM with `python3 -m pip install vllm`.',
          ),
    );
  }

  const failed = items.some((item) => item.status === 'fail');
  const exitCode = failed ? EXIT.ENV : EXIT.OK;
  return {
    exitCode,
    envelope: envelope({
      ok: !failed,
      exitCode,
      command,
      next: failed
        ? [
            'Fix the failing items (each has a copy-paste fix), then re-run `distill-studio doctor`.',
          ]
        : ['Run `distill-studio status` to see the project view.'],
      data: {
        items,
        config_path: configPath,
        config_found: config.exists && !config.error,
        config_error: config.error,
      },
    }),
  };
}

/**
 * `status [-c config]`
 * @param {{configOption?: string, cwd: string, env: NodeJS.ProcessEnv}} options
 * @returns {{exitCode: number, envelope: object}}
 */
export function runStatus(options) {
  const command = 'status';
  const configPath = resolveConfigPath(options.configOption, options.cwd);
  const config = readConfigFile(configPath);
  if (!config.exists) {
    const error = errorObject('config_not_found', `Configuration file not found: ${configPath}`, {
      hint: 'Run `distill-studio init` first, or pass an existing path with -c/--config.',
    });
    return {
      exitCode: EXIT.CONFIG,
      envelope: failure(command, error, EXIT.CONFIG, { data: { config_path: configPath } }),
    };
  }
  if (config.error) {
    const error = errorObject('invalid_value', `Cannot read ${configPath}: ${config.error}`, {
      hint: 'Fix the YAML syntax with `distill-studio validate`.',
    });
    return {
      exitCode: EXIT.CONFIG,
      envelope: failure(command, error, EXIT.CONFIG, { data: { config_path: configPath } }),
    };
  }

  const settings = configSettings(config.doc, configPath);
  let validation = 'structural';
  const engine = dispatchEngine(['validate', configPath], options.env, 'status', options.cwd);
  if (engine.envelope && engine.exitCode !== EXIT.ENV) {
    validation = 'engine';
    if (!engine.envelope.ok) {
      const first =
        engine.envelope.error ?? errorObject('invalid_value', 'The configuration is invalid.');
      return {
        exitCode: EXIT.CONFIG,
        envelope: failure(command, first, EXIT.CONFIG, {
          next: ['Fix the configuration errors with `distill-studio validate`.'],
          data: {
            config_path: configPath,
            validation,
            errors: engine.envelope.data?.errors ?? [first],
          },
        }),
      };
    }
  } else {
    const structuralError = structuralConfigError(config.doc);
    if (structuralError) {
      return {
        exitCode: EXIT.CONFIG,
        envelope: failure(command, structuralError, EXIT.CONFIG, {
          next: ['Fix the configuration errors with `distill-studio validate`.'],
          data: { config_path: configPath, validation, errors: [structuralError] },
        }),
      };
    }
  }

  const statePath = path.join(settings.workRootPath, 'state.sqlite');
  const data = {
    config_path: configPath,
    project: settings.project,
    work_root: settings.workRoot,
    work_root_path: settings.workRootPath,
    work_root_exists: existsSync(settings.workRootPath),
    state_store: 'unavailable',
    runs: [],
    data_versions: 0,
    validation,
  };
  if (existsSync(statePath)) {
    const state = readStateSummary(statePath);
    if (state.ok) {
      data.state_store = 'sqlite';
      data.runs = state.runs;
      data.data_versions = state.data_versions;
    } else {
      data.state_error = state.error;
    }
  }

  return {
    exitCode: EXIT.OK,
    envelope: envelope({
      ok: true,
      exitCode: EXIT.OK,
      command,
      next:
        data.state_store === 'sqlite'
          ? ['Run `distill-studio run` to add another run.']
          : ['Run `distill-studio data freeze --name <name>` to start the pipeline.'],
      data,
    }),
  };
}

/**
 * Minimal structural check used only when the Python engine is unavailable.
 * @param {object} doc
 * @returns {object|null}
 */
export function structuralConfigError(doc) {
  if (typeof doc.project !== 'string' || doc.project.trim() === '') {
    return errorObject('missing_key', "Missing required key 'project'.", {
      hint: 'Add `project: <name>` at the top of distill.yaml.',
      fieldPath: 'project',
    });
  }
  if (doc.version !== 1) {
    return errorObject('invalid_value', "Invalid value for 'version': expected 1.", {
      hint: 'Set `version: 1`.',
      fieldPath: 'version',
    });
  }
  if (!Array.isArray(doc.stages) || doc.stages.length === 0) {
    return errorObject('missing_key', "Missing required key 'stages'.", {
      hint: 'Add at least one pipeline stage.',
      fieldPath: 'stages',
    });
  }
  if (!doc.training || typeof doc.training !== 'object' || !doc.training.adapter) {
    return errorObject('missing_key', "Missing required key 'training.adapter'.", {
      hint: 'Set `training.adapter` to mock, sft or command.',
      fieldPath: 'training.adapter',
    });
  }
  return null;
}
