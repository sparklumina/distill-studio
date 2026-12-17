/**
 * `distill-studio mcp` — a JSON-RPC 2.0 MCP server over stdio.
 *
 * Transport: newline-delimited JSON and LSP-style `Content-Length` frames are
 * both accepted; a response uses the framing of its request. stdout carries
 * only protocol frames. Diagnostics, if any, go to stderr.
 *
 * The 16 tools are declared once in `tools.json` and executed by calling the
 * CLI's `run(argv, io)` with `--json`, so the CLI and the MCP server cannot
 * drift in behaviour. The CLI passes its own `run` in to avoid a module cycle.
 */

import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { readFileSync, readSync, writeSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import { configSettings, readConfigFile, resolveConfigPath } from '../config.js';
import { errorObject, failure, envelope, EXIT } from '../envelope.js';
import { readStateSummary } from '../state.js';
import { VERSION } from '../version.js';

const SCHEMA_PATH = fileURLToPath(new URL('./tools.json', import.meta.url));
const DEFAULT_PROTOCOL_VERSION = '2024-11-05';
const READ_CHUNK = 65536;
const HTTP_SCRIPT = `
const http = require('node:http');
const args = process.argv.slice(1);
const url = args[0];
const method = args[1] || 'GET';
const bodyText = args[2] || '';
const token = process.env.DISTILL_STUDIO_MCP_TOKEN || '';
const timeoutMs = Number(args[3] || 750);
const target = new URL(url);
const headers = { 'content-length': Buffer.byteLength(bodyText) };
if (bodyText) headers['content-type'] = 'application/json';
if (token) headers.authorization = 'Bearer ' + token;
const request = http.request(
  {
    hostname: target.hostname,
    port: target.port,
    path: target.pathname + target.search,
    method,
    headers,
  },
  (response) => {
    const chunks = [];
    response.on('data', (chunk) => chunks.push(chunk));
    response.on('end', () => {
      const text = Buffer.concat(chunks).toString('utf8');
      let body = null;
      try {
        body = JSON.parse(text);
      } catch {
        body = null;
      }
      process.stdout.write(
        JSON.stringify({
          status: response.statusCode,
          body,
          text: body === null ? text.slice(0, 500) : undefined,
        }),
      );
    });
  },
);
request.setTimeout(timeoutMs, () => request.destroy(new Error('timeout')));
request.on('error', (error) => {
  process.stdout.write(JSON.stringify({ error: error.code || error.message }));
});
request.end(bodyText);
`;

/** Load the single-source tool declarations. */
export function loadTools() {
  const document = JSON.parse(readFileSync(SCHEMA_PATH, 'utf8'));
  return { document, tools: document.tools };
}

/**
 * Block the current thread briefly. Used only to retry a non-blocking stdin.
 * @param {number} ms
 */
function sleep(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

/**
 * Read one chunk from a blocking fd, retrying EAGAIN.
 * @param {number} fd
 * @param {Buffer} buffer
 * @returns {number} bytes read, 0 at EOF
 */
function readChunk(fd, buffer) {
  for (;;) {
    try {
      return readSync(fd, buffer, 0, buffer.length, null);
    } catch (error) {
      if (error.code === 'EAGAIN' || error.code === 'EWOULDBLOCK') {
        sleep(5);
        continue;
      }
      if (error.code === 'EOF') {
        return 0;
      }
      throw error;
    }
  }
}

/**
 * Write one frame, retrying partial writes.
 * @param {number} fd
 * @param {object} message
 * @param {'line'|'content'} mode
 * @returns {boolean} false when the peer is gone
 */
function writeFrame(fd, message, mode) {
  const body = JSON.stringify(message);
  const text =
    mode === 'content' ? `Content-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}` : `${body}\n`;
  const buffer = Buffer.from(text, 'utf8');
  let offset = 0;
  while (offset < buffer.length) {
    try {
      offset += writeSync(fd, buffer, offset, buffer.length - offset);
    } catch (error) {
      if (error.code === 'EAGAIN' || error.code === 'EWOULDBLOCK') {
        sleep(5);
        continue;
      }
      if (error.code === 'EPIPE') {
        return false;
      }
      throw error;
    }
  }
  return true;
}

/**
 * Extract every complete frame from the buffer and keep the remainder.
 * @param {{buffer: Buffer}} state
 * @returns {Array<{mode: 'line'|'content', text: string|null, parseError: string|null}>}
 */
function drainFrames(state) {
  const frames = [];
  for (;;) {
    let buffer = state.buffer;
    let start = 0;
    while (
      start < buffer.length &&
      (buffer[start] === 0x20 ||
        buffer[start] === 0x09 ||
        buffer[start] === 0x0a ||
        buffer[start] === 0x0d)
    ) {
      start += 1;
    }
    if (start > 0) {
      buffer = buffer.subarray(start);
      state.buffer = buffer;
    }
    if (buffer.length === 0) {
      return frames;
    }
    const prefix = buffer.subarray(0, Math.min(buffer.length, 15)).toString('latin1');
    if (/^content-length:/i.test(prefix)) {
      const crlf = buffer.indexOf('\r\n\r\n');
      const lf = buffer.indexOf('\n\n');
      const headerEnd = crlf >= 0 ? crlf : lf;
      if (headerEnd < 0) {
        return frames;
      }
      const separator = crlf >= 0 ? 4 : 2;
      const header = buffer.subarray(0, headerEnd).toString('latin1');
      const match = header.match(/content-length:\s*(\d+)/i);
      if (!match) {
        const lineEnd = buffer.indexOf('\n');
        const text = lineEnd < 0 ? null : buffer.subarray(0, lineEnd).toString('utf8');
        if (lineEnd < 0) {
          return frames;
        }
        frames.push({ mode: 'content', text, parseError: 'Missing Content-Length header.' });
        state.buffer = buffer.subarray(lineEnd + 1);
        continue;
      }
      const length = Number(match[1]);
      const bodyStart = headerEnd + separator;
      if (buffer.length < bodyStart + length) {
        return frames;
      }
      const text = buffer.subarray(bodyStart, bodyStart + length).toString('utf8');
      frames.push({ mode: 'content', text, parseError: null });
      state.buffer = buffer.subarray(bodyStart + length);
      continue;
    }
    const newline = buffer.indexOf('\n');
    if (newline < 0) {
      return frames;
    }
    let line = buffer.subarray(0, newline).toString('utf8');
    if (line.endsWith('\r')) {
      line = line.slice(0, -1);
    }
    state.buffer = buffer.subarray(newline + 1);
    if (line.trim() !== '') {
      frames.push({ mode: 'line', text: line, parseError: null });
    }
  }
}

/**
 * Validate tool arguments against the declared JSON schema (the subset used
 * here: string, boolean, number, integer, object, array). Unknown keys are
 * rejected so no undeclared field such as an admin key can sneak in.
 * @param {object} tool
 * @param {object} args
 * @returns {string|null}
 */
function argumentError(tool, args) {
  if (args === null || typeof args !== 'object' || Array.isArray(args)) {
    return 'arguments must be an object';
  }
  const schema = tool.inputSchema ?? {};
  const properties = schema.properties ?? {};
  for (const key of Object.keys(args)) {
    if (!Object.hasOwn(properties, key)) {
      return `Unknown argument: ${key}`;
    }
  }
  for (const key of schema.required ?? []) {
    if (!Object.hasOwn(args, key)) {
      return `Missing required argument: ${key}`;
    }
  }
  for (const [key, value] of Object.entries(args)) {
    if (value === undefined) {
      continue;
    }
    const property = properties[key];
    const type = property.type;
    if (type === 'string' && typeof value !== 'string') {
      return `Argument ${key} must be a string.`;
    }
    if (type === 'boolean' && typeof value !== 'boolean') {
      return `Argument ${key} must be a boolean.`;
    }
    if (type === 'number' && (typeof value !== 'number' || !Number.isFinite(value))) {
      return `Argument ${key} must be a number.`;
    }
    if (type === 'integer' && !Number.isInteger(value)) {
      return `Argument ${key} must be an integer.`;
    }
    if (type === 'object' && (typeof value !== 'object' || Array.isArray(value) || value === null)) {
      return `Argument ${key} must be an object.`;
    }
    if (type === 'array' && !Array.isArray(value)) {
      return `Argument ${key} must be an array.`;
    }
    if (Array.isArray(property.enum) && !property.enum.includes(value)) {
      return `Argument ${key} must be one of: ${property.enum.join(', ')}.`;
    }
  }
  return null;
}

/**
 * Build the CLI argv for a tool call.
 * @param {string} name
 * @param {object} args
 * @param {string|undefined} defaultConfig
 * @returns {string[]}
 */
function invocation(name, args, defaultConfig) {
  const argv = [];
  const config = typeof args.config === 'string' ? args.config : defaultConfig;
  const pushConfig = () => {
    if (config) {
      argv.push('-c', config);
    }
  };
  const pushValue = (flag, value) => {
    if (value !== undefined) {
      argv.push(flag, String(value));
    }
  };
  switch (name) {
    case 'ds_project_init':
      argv.push('init');
      if (typeof args.dir === 'string') {
        argv.push(args.dir);
      }
      pushValue('--preset', args.preset);
      pushValue('--template', args.template);
      if (args.dry_run === true) {
        argv.push('--dry-run');
      }
      break;
    case 'ds_config_validate':
      argv.push('validate');
      if (typeof args.path === 'string') {
        argv.push(args.path);
      }
      pushConfig();
      break;
    case 'ds_doctor':
      argv.push('doctor');
      pushConfig();
      break;
    case 'ds_models_list':
      argv.push('models', 'list');
      break;
    case 'ds_providers_check':
      argv.push('providers', 'check');
      pushValue('--name', args.name);
      pushValue('--timeout', args.timeout);
      pushConfig();
      break;
    case 'ds_synthesize':
      argv.push('synthesize');
      if (args.dry_run === true) {
        argv.push('--dry-run');
      }
      if (args.yes === true) {
        argv.push('--yes');
      }
      if (args.resume === true) {
        argv.push('--resume');
      }
      pushValue('--sample', args.sample);
      pushValue('--run-id', args.run_id);
      pushConfig();
      break;
    case 'ds_data_validate':
      argv.push('data', 'validate');
      pushValue('--source', args.source);
      pushValue('--schema', args.schema);
      pushValue('--merge', args.merge);
      pushConfig();
      break;
    case 'ds_data_freeze':
      argv.push('data', 'freeze', '--name', args.name);
      pushValue('--source', args.source);
      pushValue('--merge', args.merge);
      if (args.include_warnings === true) {
        argv.push('--include-warnings');
      }
      if (args.ignore_errors === true) {
        argv.push('--ignore-errors');
      }
      pushConfig();
      break;
    case 'ds_train':
      argv.push('train');
      if (args.dry_run === true) {
        argv.push('--dry-run');
      }
      pushValue('--adapter', args.adapter);
      pushValue('--preset', args.preset);
      pushValue('--data-version', args.data_version);
      pushValue('--run', args.run_id);
      pushConfig();
      break;
    case 'ds_eval':
      argv.push('eval');
      pushValue('--run', args.run_id);
      pushValue('--target', args.target);
      pushValue('--data-version', args.data_version);
      pushConfig();
      break;
    case 'ds_gate':
      argv.push('gate');
      pushValue('--run', args.run_id);
      pushConfig();
      break;
    case 'ds_report':
      argv.push('report');
      pushValue('--run', args.run_id);
      pushConfig();
      break;
    case 'ds_run':
      argv.push('run');
      pushValue('--from', args.from);
      pushValue('--to', args.to);
      pushValue('--run-id', args.run_id);
      pushValue('--data-version', args.data_version);
      pushValue('--adapter', args.adapter);
      pushValue('--preset', args.preset);
      argv.push('--created-by', typeof args.created_by === 'string' ? args.created_by : 'agent');
      pushConfig();
      break;
    case 'ds_status':
      argv.push('status');
      pushConfig();
      break;
    default:
      break;
  }
  return argv;
}

/**
 * Build a one-line human summary for an envelope.
 * @param {object} payload
 * @returns {string}
 */
function summarise(payload) {
  if (payload.error) {
    return `${payload.error.code}: ${payload.error.message}`;
  }
  const data = payload.data ?? {};
  switch (payload.command) {
    case 'init':
      return Array.isArray(data.planned_paths)
        ? `Dry run: would write ${data.planned_paths.join(', ')}`
        : `Wrote ${data.config_path}`;
    case 'validate':
    case 'config check':
      return `Configuration is valid: ${data.config_path ?? 'ok'}`;
    case 'doctor': {
      const items = data.items ?? [];
      const count = (status) => items.filter((item) => item.status === status).length;
      return `Doctor: ${count('ok')} ok, ${count('warn')} warn, ${count('fail')} fail.`;
    }
    case 'status':
      return `Project ${data.project ?? 'unknown'} (work root: ${data.work_root_path ?? 'unknown'}).`;
    case 'models list':
      return `${(data.presets ?? []).length} model presets.`;
    case 'providers check':
      return `${(data.results ?? []).length} providers checked.`;
    case 'data validate': {
      const summary = data.summary ?? {};
      return `Data: ${summary.total ?? 0} sample(s), ${summary.errors ?? 0} error(s), ${summary.warnings ?? 0} warning(s).`;
    }
    case 'data freeze':
      return `Frozen data version ${data.id} (${data.name}).`;
    case 'run':
      return `Run ${data.run_id ?? 'unknown'}: ${data.status ?? 'unknown'}${
        data.verdict ? ` (verdict ${data.verdict})` : ''
      }.`;
    case 'gateway_action':
      return `Gateway ${data.action} for line ${data.line} accepted.`;
    default:
      return `${payload.command} completed.`;
  }
}

/**
 * Convert a CLI or custom envelope into the unified MCP tool result.
 * @param {object} raw
 * @param {string} toolName
 * @returns {object}
 */
function unified(raw, toolName) {
  const payload = raw && typeof raw === 'object' ? raw : {};
  const error = payload.error ?? null;
  return {
    ok: payload.ok === true,
    exit_code: Number.isInteger(payload.exit_code) ? payload.exit_code : EXIT.FAILED,
    command: typeof payload.command === 'string' ? payload.command : toolName,
    message: error ? `${error.code}: ${error.message}` : summarise(payload),
    next: Array.isArray(payload.next) ? payload.next : [],
    artifact_paths: Array.isArray(payload.artifacts) ? payload.artifacts : [],
    error,
    data: payload.data && typeof payload.data === 'object' ? payload.data : {},
  };
}

/**
 * Build a failed envelope with a structured error.
 * @param {string} command
 * @param {string} code
 * @param {string} message
 * @param {{hint?: string, exitCode?: number, next?: string[], data?: object}} [extra]
 * @returns {object}
 */
function failed(command, code, message, extra = {}) {
  const exitCode = extra.exitCode ?? EXIT.FAILED;
  return unified(
    failure(command, errorObject(code, message, { hint: extra.hint }), exitCode, {
      next: extra.next ?? [],
      data: extra.data ?? {},
    }),
    command,
  );
}

/**
 * Perform a synchronous loopback HTTP request by running a short Node script.
 * @param {string} url
 * @param {{method?: string, body?: object|null, token?: string|null, timeoutMs?: number}} [options]
 * @returns {{status?: number, body?: object|null, text?: string, error?: string}}
 */
function httpRequest(url, options = {}) {
  const method = options.method ?? 'GET';
  const body = options.body ? JSON.stringify(options.body) : '';
  const timeoutMs = options.timeoutMs ?? 750;
  // The token travels through the child environment, never argv: argv is
  // visible to other processes on the same machine.
  const childEnv = { ...process.env };
  if (options.token) {
    childEnv.DISTILL_STUDIO_MCP_TOKEN = options.token;
  } else {
    delete childEnv.DISTILL_STUDIO_MCP_TOKEN;
  }
  const result = spawnSync(
    process.execPath,
    ['-e', HTTP_SCRIPT, url, method, body, String(timeoutMs)],
    { encoding: 'utf8', timeout: timeoutMs + 3000, env: childEnv },
  );
  if (result.error) {
    return { error: result.error.code ?? result.error.message };
  }
  try {
    return JSON.parse(String(result.stdout ?? '').trim());
  } catch {
    return { error: 'invalid_response' };
  }
}

/**
 * `ds_serve_info`: read-only project and loopback service summary.
 * @param {object} args
 * @param {{cwd: string, defaultConfig?: string}} context
 * @returns {object}
 */
function serveInfo(args, context) {
  const command = 'serve_info';
  const configPath = resolveConfigPath(
    typeof args.config === 'string' ? args.config : context.defaultConfig,
    context.cwd,
  );
  const config = readConfigFile(configPath);
  if (!config.exists) {
    return failed(command, 'config_not_found', `Configuration file not found: ${configPath}`, {
      hint: 'Run `distill-studio init` first, or pass the config path.',
      exitCode: EXIT.CONFIG,
      next: ['distill-studio init', 'distill-studio doctor'],
      data: { config_path: configPath },
    });
  }
  if (config.error) {
    return failed(command, 'invalid_value', `Cannot read ${configPath}: ${config.error}`, {
      hint: 'Fix the YAML syntax with `distill-studio validate`.',
      exitCode: EXIT.CONFIG,
      data: { config_path: configPath },
    });
  }
  const settings = configSettings(config.doc, configPath);
  const service = config.doc.service && typeof config.doc.service === 'object' ? config.doc.service : {};
  const host = typeof service.host === 'string' ? service.host : '127.0.0.1';
  const loopback = host === '0.0.0.0' || host === '::' ? '127.0.0.1' : host;
  const timeout = Math.min(Math.max(Number(args.timeout_s ?? 0.75), 0.1), 5) * 1000;
  const serviceBase = `http://${loopback}:${settings.servicePort}`;
  const gatewayBase = `http://${loopback}:${settings.inferencePort}`;

  const studio = httpRequest(`${serviceBase}/api/health`, { timeoutMs: timeout });
  const gateway = httpRequest(`${gatewayBase}/health`, { timeoutMs: timeout });

  const statePath = path.join(settings.workRootPath, 'state.sqlite');
  let stateStore = 'unavailable';
  let dataVersions = 0;
  let runs = [];
  if (existsSync(statePath)) {
    const summary = readStateSummary(statePath);
    if (summary.ok) {
      stateStore = 'sqlite';
      dataVersions = summary.data_versions;
      runs = summary.runs;
    }
  }

  const payload = envelope({
    ok: true,
    exitCode: EXIT.OK,
    command,
    next: [
      studio.error
        ? 'Start the Studio with `distill-studio serve` to use gateway actions.'
        : 'The Studio API is answering; `ds_gateway_action` can switch or reload a line.',
    ],
    data: {
      config_path: configPath,
      config_found: true,
      project: settings.project,
      work_root: settings.workRoot,
      work_root_path: settings.workRootPath,
      work_root_exists: existsSync(settings.workRootPath),
      state_store: stateStore,
      data_versions: dataVersions,
      latest_runs: runs.slice(0, 5),
      service: {
        host,
        port: settings.servicePort,
        base_url: serviceBase,
        reachable: !studio.error && studio.status === 200,
        health: studio.error ? null : studio.body,
        error: studio.error ?? null,
      },
      gateway: {
        base_url: gatewayBase,
        reachable: !gateway.error && gateway.status === 200,
        health: gateway.error ? null : gateway.body,
        error: gateway.error ?? null,
      },
    },
  });
  return unified(payload, command);
}

/**
 * `ds_gateway_action`: ask the running Studio to switch, reload or toggle a
 * line. No admin key is accepted from the caller; the Studio reads it from its
 * own keys file.
 * @param {object} args
 * @param {{cwd: string, env: NodeJS.ProcessEnv, defaultConfig?: string}} context
 * @returns {object}
 */
function gatewayAction(args, context) {
  const command = 'gateway_action';
  const action = args.action;
  const line = args.line;
  if (!/^[A-Za-z0-9._-]+$/.test(line)) {
    return failed(command, 'invalid_arguments', 'Invalid line name.', {
      exitCode: EXIT.CONFIG,
      next: ['Read `inference.lines` in distill.yaml for valid names.'],
    });
  }
  let body;
  if (action === 'switch') {
    if (typeof args.candidate !== 'string' && typeof args.path !== 'string') {
      return failed(command, 'invalid_arguments', 'switch needs `candidate` or `path`.', {
        exitCode: EXIT.CONFIG,
        next: ['List candidates with the Studio API: GET /api/inference/lines/<name>/candidates.'],
      });
    }
    body = args.candidate ? { candidate: args.candidate } : { path: args.path };
  } else if (action === 'reload') {
    body = {};
  } else {
    if (typeof args.enabled !== 'boolean') {
      return failed(command, 'invalid_arguments', 'auto-update needs boolean `enabled`.', {
        exitCode: EXIT.CONFIG,
      });
    }
    body = { enabled: args.enabled };
  }

  const configPath = resolveConfigPath(
    typeof args.config === 'string' ? args.config : context.defaultConfig,
    context.cwd,
  );
  const config = readConfigFile(configPath);
  if (!config.exists) {
    return failed(command, 'config_not_found', `Configuration file not found: ${configPath}`, {
      hint: 'Run `distill-studio init` first, or pass the config path.',
      exitCode: EXIT.CONFIG,
      data: { config_path: configPath },
    });
  }
  const settings = configSettings(config.doc, configPath);
  const url = `http://127.0.0.1:${settings.servicePort}/api/inference/lines/${encodeURIComponent(
    line,
  )}/${action}`;
  const response = httpRequest(url, {
    method: 'POST',
    body,
    token: context.env?.DISTILL_API_TOKEN ?? '',
    timeoutMs: 16000,
  });
  if (response.error) {
    return failed(
      command,
      'studio_unreachable',
      `The Studio API is not reachable at http://127.0.0.1:${settings.servicePort}.`,
      {
        hint: 'Start the Studio with `distill-studio serve`, then retry.',
        exitCode: EXIT.ENV,
        next: [
          'distill-studio serve',
          'Call `ds_serve_info` to confirm the service port and reachability.',
        ],
        data: { action, line, request_url: url, detail: response.error },
      },
    );
  }
  if (response.status < 200 || response.status >= 300) {
    const remote = response.body?.error ?? {};
    const code = typeof remote.code === 'string' ? remote.code : 'studio_error';
    const message =
      typeof remote.message === 'string'
        ? remote.message
        : `The Studio API rejected the request (HTTP ${response.status}).`;
    const exitCode =
      response.status === 400 || response.status === 404
        ? EXIT.CONFIG
        : response.status === 503
          ? EXIT.ENV
          : EXIT.FAILED;
    return failed(command, code, message, {
      hint: typeof remote.hint === 'string' ? remote.hint : 'Check the Studio log and retry.',
      exitCode,
      next: ['distill-studio status', 'Call `ds_serve_info` to check the gateway.'],
      data: { action, line, request_url: url, studio_status: response.status, response: response.body },
    });
  }
  const payload = envelope({
    ok: true,
    exitCode: EXIT.OK,
    command,
    next: ['Call `ds_serve_info` to see the updated line state.'],
    data: {
      action,
      line,
      request_url: url,
      studio_status: response.status,
      gateway: response.body,
    },
  });
  return unified(payload, command);
}

/**
 * Execute one tool call.
 * @param {string} name
 * @param {object} args
 * @param {{cwd: string, env: NodeJS.ProcessEnv, defaultConfig?: string, run?: Function}} context
 * @returns {object} unified envelope
 */
export function callTool(name, args, context) {
  const effective =
    typeof args.cwd === 'string' ? { ...context, cwd: path.resolve(context.cwd, args.cwd) } : context;
  if (name === 'ds_serve_info') {
    return serveInfo(args, effective);
  }
  if (name === 'ds_gateway_action') {
    return gatewayAction(args, effective);
  }
  if (name === 'ds_synthesize' && args.dry_run !== true && args.yes !== true) {
    return failed(
      'synthesize',
      'confirmation_required',
      'Refusing a real synthesis run without explicit consent.',
      {
        hint: 'Set `yes: true` to allow teacher calls, or use `dry_run: true` to estimate first.',
        exitCode: EXIT.CONFIG,
        next: [
          'Call `ds_synthesize` with `dry_run: true` to estimate calls and tokens.',
          'Then call it with `yes: true` once the user approves the teacher calls.',
        ],
      },
    );
  }
  if (typeof effective.run !== 'function') {
    return failed(name, 'tool_failed', 'The CLI runner is unavailable in this process.');
  }
  const argv = invocation(name, args, effective.defaultConfig);
  const out = [];
  const err = [];
  const exitCode = effective.run([...argv, '--json'], {
    out: (text) => out.push(text),
    err: (text) => err.push(text),
    cwd: effective.cwd,
    env: effective.env,
    capture: true,
  });
  let raw = null;
  try {
    raw = JSON.parse(out.join('').trim());
  } catch {
    raw = null;
  }
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    const detail = err.join('').trim().split('\n').slice(-2).join(' ');
    return failed(name, 'tool_failed', 'The command did not return a JSON envelope.', {
      exitCode: Number.isInteger(exitCode) ? exitCode : EXIT.FAILED,
      hint: detail || undefined,
      next: ['Run the same command in the CLI with --json to inspect the failure.'],
    });
  }
  if (raw.ok === true && raw.exit_code === undefined) {
    raw.exit_code = exitCode;
  }
  return unified(raw, name);
}

/**
 * Handle one parsed JSON-RPC message.
 * @param {object} message
 * @param {{cwd: string, env: NodeJS.ProcessEnv, defaultConfig?: string, run?: Function, tools: object[]}} context
 * @returns {object|null} response, or null for notifications
 */
function handleMessage(message, context) {
  const isNotification = message.id === undefined;
  const id = message.id ?? null;
  const respond = (result) => ({ jsonrpc: '2.0', id, result });
  const fail = (code, text) => ({ jsonrpc: '2.0', id, error: { code, message: text } });

  if (isNotification) {
    return null;
  }
  switch (message.method) {
    case 'initialize': {
      const requested = message.params?.protocolVersion;
      return respond({
        protocolVersion:
          typeof requested === 'string' && requested !== '' ? requested : DEFAULT_PROTOCOL_VERSION,
        capabilities: { tools: { listChanged: false } },
        serverInfo: { name: 'distill-studio', version: VERSION },
        instructions:
          'Distill Studio tools. Read `ds_status` first; call `ds_run` with the mock ' +
          'adapter for a safe end-to-end pass. Real teacher synthesis requires `yes: true`.',
      });
    }
    case 'ping':
      return respond({});
    case 'tools/list':
      return respond({ tools: context.tools });
    case 'tools/call': {
      const params = message.params;
      if (!params || typeof params !== 'object' || Array.isArray(params)) {
        return fail(-32602, 'Invalid params: expected an object.');
      }
      const name = params.name;
      if (typeof name !== 'string') {
        return fail(-32602, 'Invalid params: `name` must be a string.');
      }
      const tool = context.tools.find((item) => item.name === name);
      if (!tool) {
        return fail(-32602, `Unknown tool: ${name}`);
      }
      const args = params.arguments ?? {};
      const invalid = argumentError(tool, args);
      if (invalid) {
        return fail(-32602, `Invalid params: ${invalid}`);
      }
      const payload = callTool(name, args, context);
      return respond({
        content: [{ type: 'text', text: JSON.stringify(payload) }],
        structuredContent: payload,
        isError: payload.ok !== true,
      });
    }
    default:
      return fail(-32601, `Method not found: ${message.method}`);
  }
}

/**
 * Run the MCP stdio loop until stdin closes.
 * @param {{cwd?: string, env?: NodeJS.ProcessEnv, inputFd?: number, outputFd?: number,
 *   defaultConfig?: string, run?: Function}} [options]
 * @returns {number} exit code
 */
export function runMcp(options = {}) {
  const inputFd = options.inputFd ?? 0;
  const outputFd = options.outputFd ?? 1;
  const context = {
    cwd: options.cwd ?? process.cwd(),
    env: options.env ?? process.env,
    defaultConfig: options.defaultConfig,
    run: options.run,
    tools: loadTools().tools,
  };
  const state = { buffer: Buffer.alloc(0) };
  const chunk = Buffer.allocUnsafe(READ_CHUNK);

  const respond = (response, mode) => {
    if (!response) {
      return true;
    }
    return writeFrame(outputFd, response, mode);
  };

  for (;;) {
    let read;
    try {
      read = readChunk(inputFd, chunk);
    } catch (error) {
      process.stderr.write(`distill-studio mcp: stdin read failed: ${error.message}\n`);
      return EXIT.FAILED;
    }
    if (read === 0) {
      break;
    }
    state.buffer = Buffer.concat([state.buffer, chunk.subarray(0, read)]);
    for (const frame of drainFrames(state)) {
      let message;
      try {
        if (frame.parseError) {
          throw new Error(frame.parseError);
        }
        message = JSON.parse(frame.text);
      } catch (error) {
        const alive = respond(
          { jsonrpc: '2.0', id: null, error: { code: -32700, message: `Parse error: ${error.message}` } },
          frame.mode,
        );
        if (!alive) {
          return EXIT.OK;
        }
        continue;
      }
      if (
        message === null ||
        typeof message !== 'object' ||
        Array.isArray(message) ||
        message.jsonrpc !== '2.0' ||
        typeof message.method !== 'string'
      ) {
        const alive = respond(
          {
            jsonrpc: '2.0',
            id: message && typeof message === 'object' ? (message.id ?? null) : null,
            error: { code: -32600, message: 'Invalid Request' },
          },
          frame.mode,
        );
        if (!alive) {
          return EXIT.OK;
        }
        continue;
      }
      const response = handleMessage(message, context);
      if (!respond(response, frame.mode)) {
        return EXIT.OK;
      }
    }
  }
  return EXIT.OK;
}
