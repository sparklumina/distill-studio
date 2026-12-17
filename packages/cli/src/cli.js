/**
 * distill-studio CLI.
 *
 * Node-native commands (init, models, doctor, status) run in-process; engine
 * commands (validate, config check, data, run, the stage commands) are
 * dispatched to the Python pipeline package so there is exactly one source of
 * truth for the config contract and for pipeline behaviour. `serve` and
 * `gateway` are thin forwards to the server package.
 */

import { VERSION } from './version.js';
import { runAgentSetup } from './agent-setup.js';
import { resolveConfigPath } from './config.js';
import { runDoctor, runDownloadGuide, runInit, runModelsList, runStatus } from './commands.js';
import { dispatchEngine } from './engine.js';
import { envelope, errorObject, EXIT, failure } from './envelope.js';
import { runMcp } from './mcp/server.js';
import { engineArgs, engineCommandLabel, renderPipeline, serverOptions } from './pipeline.js';
import { forward, probeServer, SERVER_HINT, serverArgv } from './server.js';
import { runSkillsInstall } from './skills-install.js';
import { resolveStaticDir } from './static-dir.js';

const USAGE = [
  `distill-studio ${VERSION} — local-first distillation workbench`,
  '',
  'Usage:',
  '  distill-studio <command> [options]',
  '',
  'Commands:',
  '  init [dir] [--template <id>] [--preset <id>] [--dry-run]',
  '  validate [path]',
  '  config check [path] [--export-schema [<path>]]',
  '  data validate [--source <source>] [--schema <json-or-path>] [--merge <name>]',
  '  data freeze --name <name> [--source <source>] [--merge <name>]',
  '      [--include-warnings] [--ignore-errors]',
  '  synthesize [--dry-run] [--sample <n>] [--run-id <id>] [--yes] [--resume]',
  '  providers list [--name <provider>]',
  '  providers check [--name <provider>] [--timeout <seconds>]',
  '  run [--from <stage>] [--to <stage>] [--run-id <id>] [--data-version <id>]',
  '      [--adapter <name>] [--preset <id>] [--created-by cli|ui|agent]',
  '  train [--adapter <name>] [--preset <id>] [--data-version <id>] [--dry-run]',
  '  eval [--run <id>] [--target <target>] [--data-version <id>]',
  '  gate [--run <id>]',
  '  report [--run <id>]',
  '  serve [--apply] [--port <port>] [--static-dir <dir>] [-c <config>]',
  '  gateway [--apply] [--port <port>] [-c <config>]',
  '  mcp                    JSON-RPC 2.0 MCP server over stdio (16 ds_* tools)',
  '  skills install --for <codex|claude|workbuddy|deepseek|all|generic>',
  '      [--project] [--dry-run] [--json]',
  '  agent-setup --for <codex|claude|workbuddy|deepseek|all> [--project]',
  '      [--dry-run] [--json]',
  '  models list',
  '  models download-guide <id> [-c <config>]',
  '  doctor [-c <config>]',
  '  status [-c <config>]',
  '',
  'Templates (init --template): toy-nlu, structured-extract, chat-assistant,',
  'minimal (default). Full templates copy their directory, including domain/',
  'and README.md; minimal writes only distill.yaml, as before.',
  '',
  'Global options:',
  '  --json                 print exactly one JSON envelope on stdout',
  '  -c, --config <path>    configuration file (default: <cwd>/distill.yaml)',
  '  -v, --version          print the version and exit',
  '  -h, --help             print this help and exit',
  '',
  'Exit codes: 0 ok, 1 execution failure, 2 config/usage error, 3 gate failed,',
  '4 environment gap.',
].join('\n');

const defaultIo = {
  out: (text) => process.stdout.write(text),
  err: (text) => process.stderr.write(text),
};

/**
 * @typedef {{out: (text: string) => void, err: (text: string) => void, cwd?: string, env?: NodeJS.ProcessEnv, capture?: boolean}} Io
 */

/**
 * Normalise the io object so tests can inject cwd/env and capture output.
 * `capture` is for embedded callers: long-running forwarded commands
 * (serve, gateway) then collect the child's output instead of inheriting stdio.
 * @param {Io} io
 * @returns {{out: (text: string) => void, err: (text: string) => void, cwd: string, env: NodeJS.ProcessEnv, capture: boolean}}
 */
function normaliseIo(io) {
  return {
    out: typeof io?.out === 'function' ? io.out : defaultIo.out,
    err: typeof io?.err === 'function' ? io.err : defaultIo.err,
    cwd: typeof io?.cwd === 'string' ? io.cwd : process.cwd(),
    env: io?.env ?? process.env,
    capture: io?.capture === true,
  };
}

/**
 * @param {object} result
 * @param {boolean} wantsJson
 * @param {object} sink
 */
function emit(result, wantsJson, sink) {
  if (wantsJson) {
    sink.out(`${JSON.stringify(result.envelope)}\n`);
  } else {
    renderHuman(result, sink);
  }
  return result.exitCode;
}

/**
 * @param {object} result
 * @param {object} sink
 */
function renderHuman(result, sink) {
  const payload = result.envelope;
  if (!payload) {
    return;
  }
  if (payload.error) {
    sink.err(`error [${payload.error.code}]: ${payload.error.message}\n`);
    if (payload.error.field_path) {
      sink.err(`  field: ${payload.error.field_path}\n`);
    }
    if (payload.error.hint) {
      sink.err(`  hint: ${payload.error.hint}\n`);
    }
    for (const step of payload.next ?? []) {
      sink.err(`  next: ${step}\n`);
    }
    return;
  }
  for (const warning of payload.data?.warnings ?? []) {
    sink.err(`warning [${warning.code}]: ${warning.message}\n`);
  }
  for (const artifact of payload.artifacts ?? []) {
    sink.out(`wrote ${artifact}\n`);
  }
  renderSuccess(payload, sink);
}

/**
 * @param {object} payload
 * @param {object} sink
 */
function renderSuccess(payload, sink) {
  const command = payload.command;
  const data = payload.data ?? {};
  if (command === 'init') {
    if (data.planned_paths) {
      sink.out(`Would write: ${data.planned_paths.join(', ')}\n`);
    } else {
      sink.out(`Initialized ${data.config_path} (project ${data.project})\n`);
    }
  } else if (command === 'validate' || command === 'config check') {
    sink.out(`Configuration is valid: ${data.config_path}\n`);
  } else if (command === 'models list') {
    for (const preset of data.presets ?? []) {
      sink.out(
        `${preset.id}\t${preset.display_name}\t${preset.params_b}B\t${preset.recommended_for}\n`,
      );
    }
    sink.out('\nWeights are never bundled or downloaded automatically.\n');
  } else if (command === 'models download-guide') {
    sink.out(`preset: ${data.preset_id}\n`);
    sink.out(`models_dir: ${data.models_dir} (${data.present ? 'present' : 'not present'})\n`);
    sink.out(`hf: ${data.hf_cli}\n`);
    sink.out(`modelscope: ${data.modelscope_cli}\n`);
    sink.out(`mirror: ${data.mirror}\n`);
  } else if (command === 'doctor') {
    for (const item of data.items ?? []) {
      sink.out(`[${item.status}] ${item.id}: ${item.detail}\n`);
      if (item.status !== 'ok' && item.fix) {
        sink.out(`  fix: ${item.fix}\n`);
      }
    }
  } else if (command === 'status') {
    sink.out(`project: ${data.project}\n`);
    sink.out(`config: ${data.config_path}\n`);
    sink.out(
      `work_root: ${data.work_root_path} (${data.work_root_exists ? 'present' : 'missing'})\n`,
    );
    sink.out(`state_store: ${data.state_store}\n`);
    if (data.state_store === 'sqlite') {
      sink.out(`data_versions: ${data.data_versions}\n`);
      if ((data.runs ?? []).length === 0) {
        sink.out('runs: none\n');
      } else {
        sink.out('runs (latest first):\n');
        for (const item of data.runs) {
          const verdict = item.verdict ? ` verdict=${item.verdict}` : '';
          sink.out(`  ${item.id} ${item.status}${verdict} ${item.data_version ?? ''}\n`);
        }
      }
    } else if (data.state_error) {
      sink.err(`warning [state_unreadable]: ${data.state_error}\n`);
    }
  }
  for (const step of payload.next ?? []) {
    sink.out(`next: ${step}\n`);
  }
}

/**
 * @param {string} text
 * @returns {boolean}
 */
function isJsonObject(text) {
  if (!text) {
    return false;
  }
  try {
    const parsed = JSON.parse(text);
    return parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed);
  } catch {
    return false;
  }
}

/**
 * @param {string[]} args
 * @param {string} command
 * @param {boolean} wantsJson
 * @param {object} sink
 * @returns {number}
 */
function usageError(args, command, wantsJson, sink) {
  const error = errorObject('usage_error', `Unexpected argument(s): ${args.join(' ')}`, {
    hint: 'Run `distill-studio --help` to see the supported commands and options.',
  });
  return emit(
    { exitCode: EXIT.CONFIG, envelope: failure(command, error, EXIT.CONFIG) },
    wantsJson,
    sink,
  );
}

/**
 * @param {string[]} args
 * @param {{configOption?: string, cwd: string, env: NodeJS.ProcessEnv}} context
 * @param {string} commandLabel
 * @param {boolean} wantsJson
 * @param {object} sink
 * @param {true|string|undefined} exportSchema true means the bare flag; a
 *   string is an explicit target path; undefined leaves the flag off.
 * @returns {number}
 */
function runEngineCommand(args, context, commandLabel, wantsJson, sink, exportSchema) {
  const engineArgs = [...args, '--json'];
  if (exportSchema !== undefined) {
    engineArgs.push('--export-schema');
    if (exportSchema !== true) {
      engineArgs.push(exportSchema);
    }
  }
  const result = dispatchEngine(engineArgs, context.env, commandLabel, context.cwd);
  if (wantsJson) {
    const raw = result.stdout.trim();
    sink.out(`${isJsonObject(raw) ? raw : JSON.stringify(result.envelope)}\n`);
    return result.exitCode;
  }
  if (result.stderr) {
    sink.err(result.stderr.endsWith('\n') ? result.stderr : `${result.stderr}\n`);
  }
  return renderHuman(result, sink) ?? result.exitCode;
}

/**
 * Forward one pipeline command to the engine and render the result.
 *
 * `--json` keeps the engine envelope byte for byte; otherwise the engine's
 * stderr is passed through and the payload is summarised for humans.
 * @param {string} label engine command label, e.g. "data freeze"
 * @param {string[]} tokens validated option tokens
 * @param {{configOption?: string, cwd: string, env: NodeJS.ProcessEnv}} context
 * @param {string[]} commandTokens
 * @param {boolean} wantsJson
 * @param {object} sink
 * @returns {number}
 */
function runPipelineCommand(label, commandTokens, tokens, context, wantsJson, sink) {
  const configPath = resolveConfigPath(context.configOption, context.cwd);
  const engineArgv = [...commandTokens, '-c', configPath, ...tokens];
  const result = dispatchEngine(engineArgv, context.env, label, context.cwd);
  if (wantsJson) {
    const raw = result.stdout.trim();
    sink.out(`${isJsonObject(raw) ? raw : JSON.stringify(result.envelope)}\n`);
    return result.exitCode;
  }
  if (result.stderr) {
    sink.err(result.stderr.endsWith('\n') ? result.stderr : `${result.stderr}\n`);
  }
  if (result.envelope?.error) {
    if (label === 'providers check') {
      renderPipeline(result.envelope, sink);
    }
    renderHuman(result, sink);
    return result.exitCode;
  }
  renderPipeline(result.envelope ?? {}, sink);
  for (const step of result.envelope?.next ?? []) {
    sink.out(`next: ${step}\n`);
  }
  return result.exitCode;
}

/**
 * `serve` and `gateway`: check the server package, then hand the command over.
 * @param {'serve'|'gateway'} mode
 * @param {string[]} tokens
 * @param {{configOption?: string, cwd: string, env: NodeJS.ProcessEnv}} context
 * @param {boolean} wantsJson
 * @param {object} sink
 * @returns {number}
 */
function runServerCommand(mode, tokens, context, wantsJson, sink) {
  const options = serverOptions(tokens, mode);
  if (options.error) {
    return usageError(tokens, mode, wantsJson, sink);
  }
  const probe = probeServer(context.env);
  if (!probe.available) {
    const error = errorObject('env_server_missing', probe.detail, { hint: SERVER_HINT });
    return emit({ exitCode: EXIT.ENV, envelope: failure(mode, error, EXIT.ENV) }, wantsJson, sink);
  }
  const configPath = resolveConfigPath(context.configOption, context.cwd);
  const argv = serverArgv(mode, {
    configPath,
    apply: options.apply,
    passthrough: options.passthrough,
  });
  // The CLI looks for an installed @sparklumina/distill-studio and, when it
  // finds one, passes it through a distinct environment variable so the server
  // can let an existing service.static_dir win (see ProjectContext). A user's
  // --static-dir or DISTILL_STUDIO_STATIC_DIR always skips this resolution.
  const childEnv = { ...context.env };
  if (mode === 'serve' && options.staticDir === undefined && !childEnv.DISTILL_STUDIO_STATIC_DIR) {
    const resolved = resolveStaticDir({ cwd: context.cwd });
    if (resolved) {
      childEnv.DISTILL_STUDIO_RESOLVED_STATIC_DIR = resolved;
    }
  }
  const forwarded = forward(probe.command, argv, childEnv, context.cwd, {
    capture: context.capture,
  });
  if (forwarded.stdout) {
    sink.out(forwarded.stdout);
  }
  if (forwarded.stderr) {
    sink.err(forwarded.stderr);
  }
  if (forwarded.error) {
    const error = errorObject(
      'env_server_missing',
      `The server could not start: ${forwarded.error.message}`,
      {
        hint: 'Check that the server package is installed for the selected Python interpreter.',
      },
    );
    return emit({ exitCode: EXIT.ENV, envelope: failure(mode, error, EXIT.ENV) }, wantsJson, sink);
  }
  return forwarded.status ?? EXIT.FAILED;
}

/**
 * Parse `--for <harness> [--project] [--dry-run]` for the installer commands.
 * @param {string[]} tokens
 * @returns {{harness?: string, project: boolean, dryRun: boolean, error: string|null}}
 */
function installerOptions(tokens) {
  let harness;
  let project = false;
  let dryRun = false;
  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index];
    if (token === '--for') {
      const value = tokens[index + 1];
      if (value === undefined || value.startsWith('-')) {
        return { project, dryRun, error: '--for needs a harness name.' };
      }
      harness = value;
      index += 1;
    } else if (token === '--project') {
      project = true;
    } else if (token === '--dry-run') {
      dryRun = true;
    } else {
      return { project, dryRun, error: `Unexpected argument: ${token}` };
    }
  }
  if (harness === undefined) {
    return { project, dryRun, error: 'The --for <harness> option is required.' };
  }
  return { harness, project, dryRun, error: null };
}

/**
 * Run one installer and render its result.
 * @param {(options: object) => {exitCode: number, result: object, lines: string[]}} installer
 * @param {object} options
 * @param {boolean} wantsJson
 * @param {object} sink
 * @returns {number}
 */
function emitInstall(installer, options, wantsJson, sink) {
  const outcome = installer(options);
  if (wantsJson) {
    sink.out(`${JSON.stringify(outcome.result)}\n`);
  } else {
    for (const line of outcome.lines) {
      sink.out(`${line}\n`);
    }
  }
  return outcome.exitCode;
}

/**
 * Run the CLI with an argv slice (process.argv without node and the script).
 * @param {string[]} argv
 * @param {Io} [io]
 * @returns {number} process exit code
 */
export function run(argv, io = {}) {
  const sink = normaliseIo(io);
  const original = Array.isArray(argv) ? [...argv] : [];
  const wantsJson = original.includes('--json');
  const args = original.filter((token) => token !== '--json');

  if (args.includes('-h') || args.includes('--help')) {
    sink.out(`${USAGE}\n`);
    return EXIT.OK;
  }
  if (args.length === 0) {
    sink.out(`${USAGE}\n`);
    return EXIT.OK;
  }
  if (args[0] === '-v' || args[0] === '--version') {
    sink.out(`${VERSION}\n`);
    return EXIT.OK;
  }

  // The MCP server owns stdout as a protocol stream, so it must run before any
  // other argument handling can print or consume tokens.
  if (args[0] === 'mcp') {
    if (args.length > 1) {
      sink.err('distill-studio mcp takes no arguments.\n');
      return EXIT.CONFIG;
    }
    return runMcp({
      cwd: sink.cwd,
      env: sink.env,
      run,
    });
  }

  if (args[0] === 'agent-setup') {
    const parsed = installerOptions(args.slice(1));
    if (parsed.error) {
      return usageError(args.slice(1), 'agent-setup', wantsJson, sink);
    }
    return emitInstall(
      runAgentSetup,
      { harness: parsed.harness, project: parsed.project, dryRun: parsed.dryRun, cwd: sink.cwd, env: sink.env },
      wantsJson,
      sink,
    );
  }

  if (args[0] === 'skills') {
    const subcommand = args[1];
    if (subcommand !== 'install') {
      const error = errorObject(
        'usage_error',
        subcommand ? `Unknown skills subcommand: ${subcommand}` : 'The skills command needs a subcommand.',
        { hint: 'Usage: distill-studio skills install --for <harness> [--project] [--dry-run].' },
      );
      return emit(
        { exitCode: EXIT.CONFIG, envelope: failure('skills', error, EXIT.CONFIG) },
        wantsJson,
        sink,
      );
    }
    const parsed = installerOptions(args.slice(2));
    if (parsed.error) {
      return usageError(args.slice(2), 'skills install', wantsJson, sink);
    }
    return emitInstall(
      runSkillsInstall,
      { harness: parsed.harness, project: parsed.project, dryRun: parsed.dryRun, cwd: sink.cwd, env: sink.env },
      wantsJson,
      sink,
    );
  }

  let configOption;
  const cleaned = [];
  for (let index = 0; index < args.length; index += 1) {
    const token = args[index];
    if (token === '-c' || token === '--config') {
      const value = args[index + 1];
      if (value === undefined || value.startsWith('-')) {
        return usageError([token], 'cli', wantsJson, sink);
      }
      configOption = value;
      index += 1;
    } else {
      cleaned.push(token);
    }
  }
  if (cleaned.length === 0) {
    sink.out(`${USAGE}\n`);
    return EXIT.OK;
  }

  const context = { configOption, cwd: sink.cwd, env: sink.env, capture: sink.capture };
  const command = cleaned[0];

  if (command === 'init') {
    const tokens = cleaned.slice(1);
    let dir;
    let preset;
    let template;
    let dryRun = false;
    for (let index = 0; index < tokens.length; index += 1) {
      const token = tokens[index];
      if (token === '--preset' || token === '--template') {
        const value = tokens[index + 1];
        if (value === undefined) {
          return usageError([token], command, wantsJson, sink);
        }
        if (token === '--preset') {
          preset = value;
        } else {
          template = value;
        }
        index += 1;
      } else if (token === '--dry-run') {
        dryRun = true;
      } else if (token.startsWith('-')) {
        return usageError([token], command, wantsJson, sink);
      } else if (dir === undefined) {
        dir = token;
      } else {
        return usageError([token], command, wantsJson, sink);
      }
    }
    return emit(runInit({ ...context, dir, preset, template, dryRun }), wantsJson, sink);
  }

  if (command === 'validate') {
    const tokens = cleaned.slice(1);
    if (tokens.length > 1 || tokens.some((token) => token.startsWith('-'))) {
      return usageError(tokens, command, wantsJson, sink);
    }
    const target = tokens[0] ?? resolveConfigPath(configOption, sink.cwd);
    return runEngineCommand(['validate', target], context, 'validate', wantsJson, sink, undefined);
  }

  if (command === 'config') {
    const tokens = cleaned.slice(1);
    if (tokens[0] !== 'check') {
      const error = errorObject(
        'usage_error',
        tokens[0]
          ? `Unknown config subcommand: ${tokens[0]}`
          : 'The config command needs a subcommand: check.',
        { hint: 'Usage: distill-studio config check [path] [--export-schema [<path>]].' },
      );
      return emit(
        { exitCode: EXIT.CONFIG, envelope: failure('config', error, EXIT.CONFIG) },
        wantsJson,
        sink,
      );
    }
    const rest = tokens.slice(1);
    let positional;
    let exportSchema;
    for (let index = 0; index < rest.length; index += 1) {
      const token = rest[index];
      if (token === '--export-schema') {
        const value = rest[index + 1];
        if (value !== undefined && !value.startsWith('-')) {
          exportSchema = value;
          index += 1;
        } else {
          exportSchema = true;
        }
      } else if (token.startsWith('-')) {
        return usageError([token], 'config check', wantsJson, sink);
      } else if (positional === undefined) {
        positional = token;
      } else {
        return usageError([token], 'config check', wantsJson, sink);
      }
    }
    const target = positional ?? resolveConfigPath(configOption, sink.cwd);
    const engineArgs = ['config', 'check', target];
    return runEngineCommand(engineArgs, context, 'config check', wantsJson, sink, exportSchema);
  }

  if (command === 'models') {
    const subcommand = cleaned[1];
    if (subcommand === 'list') {
      if (cleaned.length > 2) {
        return usageError(cleaned.slice(2), 'models list', wantsJson, sink);
      }
      return emit(runModelsList(), wantsJson, sink);
    }
    if (subcommand === 'download-guide') {
      const id = cleaned[2];
      if (id === undefined || id.startsWith('-') || cleaned.length > 3) {
        return usageError(cleaned.slice(2), 'models download-guide', wantsJson, sink);
      }
      return emit(runDownloadGuide({ ...context, id }), wantsJson, sink);
    }
    const error = errorObject(
      'usage_error',
      subcommand
        ? `Unknown models subcommand: ${subcommand}`
        : 'The models command needs a subcommand.',
      { hint: 'Use `models list` or `models download-guide <id>`.' },
    );
    return emit(
      { exitCode: EXIT.CONFIG, envelope: failure('models', error, EXIT.CONFIG) },
      wantsJson,
      sink,
    );
  }

  if (command === 'doctor') {
    if (cleaned.length > 1) {
      return usageError(cleaned.slice(1), command, wantsJson, sink);
    }
    return emit(runDoctor(context), wantsJson, sink);
  }

  if (command === 'serve' || command === 'gateway') {
    return runServerCommand(command, cleaned.slice(1), context, wantsJson, sink);
  }

  const pipelineLabel = engineCommandLabel(command, cleaned[1]);
  if (pipelineLabel !== null) {
    const takesSubcommand = command === 'data' || command === 'providers';
    const rest = cleaned.slice(takesSubcommand ? 2 : 1);
    const parsed = engineArgs(pipelineLabel, rest);
    if (parsed.error) {
      return usageError(rest, pipelineLabel, wantsJson, sink);
    }
    const prefix = takesSubcommand ? [command, cleaned[1]] : [command];
    return runPipelineCommand(pipelineLabel, prefix, parsed.args, context, wantsJson, sink);
  }

  if (command === 'providers') {
    const subcommand = cleaned[1];
    const error = errorObject(
      'usage_error',
      subcommand
        ? `Unknown providers subcommand: ${subcommand}`
        : 'The providers command needs a subcommand.',
      { hint: 'Usage: distill-studio providers list|check [options].' },
    );
    return emit(
      { exitCode: EXIT.CONFIG, envelope: failure('providers', error, EXIT.CONFIG) },
      wantsJson,
      sink,
    );
  }

  if (command === 'data') {
    const subcommand = cleaned[1];
    const error = errorObject(
      'usage_error',
      subcommand
        ? `Unknown data subcommand: ${subcommand}`
        : 'The data command needs a subcommand.',
      { hint: 'Usage: distill-studio data validate|freeze [options].' },
    );
    return emit(
      { exitCode: EXIT.CONFIG, envelope: failure('data', error, EXIT.CONFIG) },
      wantsJson,
      sink,
    );
  }

  if (command === 'status') {
    if (cleaned.length > 1) {
      return usageError(cleaned.slice(1), command, wantsJson, sink);
    }
    return emit(runStatus(context), wantsJson, sink);
  }

  if (wantsJson) {
    const error = errorObject('usage_error', `Unknown command: ${command}`, {
      hint: 'Run `distill-studio --help` to see the supported commands.',
    });
    const payload = envelope({
      ok: false,
      exitCode: EXIT.CONFIG,
      command,
      error,
      next: [error.hint],
    });
    sink.out(`${JSON.stringify(payload)}\n`);
    return EXIT.CONFIG;
  }
  sink.err(`Unknown command: ${command}\n\n${USAGE}\n`);
  return EXIT.CONFIG;
}
