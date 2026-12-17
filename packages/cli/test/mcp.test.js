import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { cpSync, existsSync, readFileSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';

import { tempDir } from './helpers.js';
import { findPipelinePython } from './python.js';
import { TEMPLATE_IDS } from '../src/templates.js';

const BIN = fileURLToPath(new URL('../bin/distill-studio.js', import.meta.url));
const REPO_ROOT = fileURLToPath(new URL('../../../', import.meta.url));
const TOOLS = JSON.parse(readFileSync(path.join(REPO_ROOT, 'mcp/tools.json'), 'utf8'));
const PACKAGED_TOOLS = JSON.parse(
  readFileSync(path.join(REPO_ROOT, 'packages/cli/src/mcp/tools.json'), 'utf8'),
);

test('the packaged tool schema is byte-identical to mcp/tools.json', () => {
  assert.equal(
    readFileSync(path.join(REPO_ROOT, 'packages/cli/src/mcp/tools.json'), 'utf8'),
    readFileSync(path.join(REPO_ROOT, 'mcp/tools.json'), 'utf8'),
  );
  assert.deepEqual(PACKAGED_TOOLS, TOOLS);
});

test('ds_project_init advertises every project template', () => {
  const tool = TOOLS.tools.find((entry) => entry.name === 'ds_project_init');
  const advertised = tool.inputSchema.properties.template;
  assert.deepEqual([...advertised.enum].sort(), [...TEMPLATE_IDS].sort());
  assert.match(advertised.description, /toy-nlu/);
  assert.doesNotMatch(advertised.description, /Only `minimal`/);
});

const TOOL_NAMES = [
  'ds_project_init',
  'ds_config_validate',
  'ds_doctor',
  'ds_models_list',
  'ds_providers_check',
  'ds_synthesize',
  'ds_data_validate',
  'ds_data_freeze',
  'ds_train',
  'ds_eval',
  'ds_gate',
  'ds_report',
  'ds_run',
  'ds_status',
  'ds_serve_info',
  'ds_gateway_action',
];

function lineFrame(message) {
  return `${JSON.stringify(message)}\n`;
}

function contentFrame(message) {
  const body = JSON.stringify(message);
  return `Content-Length: ${Buffer.byteLength(body)}\r\n\r\n${body}`;
}

/** Parse a mixed stream of newline and Content-Length frames. */
function parseFrames(text) {
  const frames = [];
  let buffer = text;
  while (buffer.length > 0) {
    if (buffer.trim() === '') {
      break;
    }
    if (/^Content-Length:/i.test(buffer)) {
      const headerEnd = buffer.indexOf('\r\n\r\n');
      const newlineEnd = buffer.indexOf('\n\n');
      const index = headerEnd >= 0 ? headerEnd : newlineEnd;
      assert.ok(index >= 0, `unterminated header in ${JSON.stringify(buffer)}`);
      const separator = headerEnd >= 0 ? 4 : 2;
      const header = buffer.slice(0, index);
      const match = header.match(/content-length:\s*(\d+)/i);
      assert.ok(match, `missing Content-Length in ${JSON.stringify(header)}`);
      const length = Number(match[1]);
      const start = index + separator;
      const body = buffer.slice(start, start + length);
      assert.equal(Buffer.byteLength(body), length, 'short Content-Length frame');
      frames.push({ mode: 'content', message: JSON.parse(body) });
      buffer = buffer.slice(start + length);
      continue;
    }
    const newline = buffer.indexOf('\n');
    assert.ok(newline >= 0, `unterminated line frame in ${JSON.stringify(buffer)}`);
    const line = buffer.slice(0, newline).trim();
    buffer = buffer.slice(newline + 1);
    if (line !== '') {
      frames.push({ mode: 'line', message: JSON.parse(line) });
    }
  }
  return frames;
}

function session(input, options = {}) {
  const result = spawnSync(process.execPath, [BIN, 'mcp'], {
    input,
    cwd: options.cwd ?? process.cwd(),
    env: { ...process.env, ...(options.env ?? {}) },
    encoding: 'utf8',
    timeout: 120000,
  });
  return {
    status: result.status,
    stdout: result.stdout,
    stderr: result.stderr,
    frames: result.stdout ? parseFrames(result.stdout) : [],
  };
}

function callTool(name, args, options = {}) {
  const input =
    lineFrame({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2024-11-05' } }) +
    lineFrame({ jsonrpc: '2.0', method: 'notifications/initialized' }) +
    lineFrame({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name, arguments: args } });
  const result = session(input, options);
  assert.equal(result.frames.length, 2, result.stdout);
  const response = result.frames[1].message;
  assert.equal(response.id, 2, result.stdout);
  if (response.error) {
    return { response, payload: null, result };
  }
  const payload = JSON.parse(response.result.content[0].text);
  return { response, payload, result };
}

function freePort() {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

/**
 * Start a separate Node process that answers requests with 200 and prints one
 * JSON line per request (method, path, authorization). It must be a child
 * process because `session()` blocks this event loop with spawnSync.
 */
function recordingServer() {
  const script = `
const http = require('node:http');
const server = http.createServer((req, res) => {
  req.resume();
  req.on('end', () => {
    process.stdout.write(JSON.stringify({
      method: req.method,
      path: req.url,
      authorization: req.headers.authorization || null,
    }) + '\\n');
    res.writeHead(200, { 'content-type': 'application/json' });
    res.end(JSON.stringify({ line: 'default', state: 'ready' }));
  });
});
server.listen(0, '127.0.0.1', () => {
  process.stdout.write(JSON.stringify({ port: server.address().port }) + '\\n');
});
`;
  const child = spawn(process.execPath, ['-e', script], {
    stdio: ['ignore', 'pipe', 'inherit'],
  });
  child.stdout.setEncoding('utf8');
  const queued = [];
  const waiters = [];
  let buffer = '';
  let resolvePort;
  let rejectPort;
  const portPromise = new Promise((resolve, reject) => {
    resolvePort = resolve;
    rejectPort = reject;
  });
  child.once('error', rejectPort);
  child.stdout.on('data', (chunk) => {
    buffer += chunk;
    let index;
    while ((index = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, index).trim();
      buffer = buffer.slice(index + 1);
      if (line === '') {
        continue;
      }
      const message = JSON.parse(line);
      if (typeof message.port === 'number') {
        resolvePort(message.port);
      } else {
        const waiter = waiters.shift();
        if (waiter) {
          waiter(message);
        } else {
          queued.push(message);
        }
      }
    }
  });
  return {
    child,
    portPromise,
    nextRequest() {
      if (queued.length > 0) {
        return Promise.resolve(queued.shift());
      }
      return new Promise((resolve) => waiters.push(resolve));
    },
  };
}

function writeProject(extra = '') {
  const dir = tempDir('distill-mcp-');
  writeFileSync(
    path.join(dir, 'distill.yaml'),
    `project: demo
version: 1
paths:
  work_root: ./work
stages:
  - { id: ingest, kind: builtin }
  - { id: train, kind: adapter, adapter: mock }
training:
  adapter: mock
  preset: qwen3.5-0.8b
${extra}`,
    'utf8',
  );
  return dir;
}

test('initialize negotiates and lists exactly the tools in tools.json', () => {
  const input =
    lineFrame({
      jsonrpc: '2.0',
      id: 1,
      method: 'initialize',
      params: { protocolVersion: '2024-11-05', capabilities: {}, clientInfo: { name: 'test' } },
    }) +
    lineFrame({ jsonrpc: '2.0', method: 'notifications/initialized' }) +
    lineFrame({ jsonrpc: '2.0', id: 2, method: 'tools/list' }) +
    lineFrame({ jsonrpc: '2.0', id: 3, method: 'ping' });
  const result = session(input);

  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stderr, '', result.stderr);
  assert.equal(result.frames.length, 3, result.stdout);

  const init = result.frames[0].message;
  assert.equal(init.jsonrpc, '2.0');
  assert.equal(init.id, 1);
  assert.equal(init.result.serverInfo.name, 'distill-studio');
  assert.equal(init.result.protocolVersion, '2024-11-05');
  assert.equal(init.result.capabilities.tools.listChanged, false);

  const listed = result.frames[1].message.result.tools;
  assert.deepEqual(
    listed.map((tool) => tool.name),
    TOOL_NAMES,
  );
  assert.deepEqual(listed, TOOLS.tools);
  for (const tool of listed) {
    assert.equal(tool.inputSchema.type, 'object', tool.name);
  }

  assert.deepEqual(result.frames[2].message.result, {});
});

test('tools/call ds_status returns the unified envelope', () => {
  const cwd = writeProject();
  const { response, payload } = callTool('ds_status', {}, { cwd });

  assert.equal(response.result.isError, false);
  assert.deepEqual(Object.keys(payload).sort(), [
    'artifact_paths',
    'command',
    'data',
    'error',
    'exit_code',
    'message',
    'next',
    'ok',
  ]);
  assert.equal(payload.ok, true);
  assert.equal(payload.exit_code, 0);
  assert.equal(payload.command, 'status');
  assert.equal(payload.error, null);
  assert.deepEqual(payload.artifact_paths, []);
  assert.equal(payload.data.project, 'demo');
  assert.match(payload.message, /demo/);
});

test('ds_project_init writes a project and reports artifact paths', () => {
  const cwd = tempDir('distill-mcp-init-');
  const { payload } = callTool('ds_project_init', {}, { cwd });

  assert.equal(payload.ok, true);
  assert.ok(existsSync(path.join(cwd, 'distill.yaml')));
  assert.deepEqual(payload.artifact_paths, [path.join(cwd, 'distill.yaml')]);

  const second = callTool('ds_project_init', {}, { cwd });
  assert.equal(second.payload.ok, false);
  assert.equal(second.payload.error.code, 'file_exists');
});

test('ds_synthesize refuses a real call without yes', () => {
  const cwd = writeProject();
  const { response, payload } = callTool(
    'ds_synthesize',
    { dry_run: false },
    { cwd },
  );

  assert.equal(response.result.isError, true);
  assert.equal(payload.ok, false);
  assert.equal(payload.exit_code, 2);
  assert.equal(payload.error.code, 'confirmation_required');
  assert.ok(payload.next.length > 0);

  const dry = callTool('ds_synthesize', { dry_run: true }, { cwd });
  assert.notEqual(dry.payload.error?.code, 'confirmation_required');
});

test('unknown methods and tools report JSON-RPC errors', () => {
  const input =
    lineFrame({ jsonrpc: '2.0', id: 1, method: 'resources/list' }) +
    lineFrame({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'ds_nope', arguments: {} } });
  const result = session(input);

  assert.equal(result.frames[0].message.error.code, -32601);
  assert.equal(result.frames[1].message.error.code, -32602);
  assert.match(result.frames[1].message.error.message, /ds_nope/);
});

test('a malformed frame yields a parse error and the session continues', () => {
  const input = `${JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'ping' }).slice(0, -2)}\n` +
    lineFrame({ jsonrpc: '2.0', id: 2, method: 'ping' });
  const result = session(input);

  assert.equal(result.frames.length, 2, result.stdout);
  assert.equal(result.frames[0].message.error.code, -32700);
  assert.equal(result.frames[0].message.id, null);
  assert.deepEqual(result.frames[1].message.result, {});
});

test('Content-Length framing is parsed and answered in kind', () => {
  const input =
    contentFrame({
      jsonrpc: '2.0',
      id: 1,
      method: 'initialize',
      params: { protocolVersion: '2025-03-26', capabilities: {} },
    }) +
    contentFrame({ jsonrpc: '2.0', id: 2, method: 'tools/list' });
  const result = session(input);

  assert.equal(result.frames.length, 2, result.stdout);
  assert.equal(result.frames[0].mode, 'content');
  assert.equal(result.frames[1].mode, 'content');
  assert.equal(result.frames[0].message.result.protocolVersion, '2025-03-26');
  assert.equal(result.frames[1].message.result.tools.length, TOOL_NAMES.length);
});

test('stdout carries only JSON-RPC frames', () => {
  const cwd = writeProject();
  const input =
    lineFrame({ jsonrpc: '2.0', id: 1, method: 'initialize', params: {} }) +
    lineFrame({ jsonrpc: '2.0', id: 2, method: 'tools/call', params: { name: 'ds_doctor', arguments: {} } });
  const result = session(input, { cwd, env: { DISTILL_STUDIO_PYTHON: '/nonexistent/python' } });

  assert.equal(result.frames.length, 2);
  for (const line of result.stdout.split('\n')) {
    if (line.trim() !== '') {
      assert.equal(line.trimStart().startsWith('{'), true, line);
    }
  }
  assert.equal(result.frames[1].message.id, 2);
});

test('ds_gateway_action never accepts an admin key and explains an unreachable Studio', async () => {
  const port = await freePort();
  const cwd = writeProject(`service:\n  host: 127.0.0.1\n  port: ${port}\n`);

  const withKey = callTool(
    'ds_gateway_action',
    { action: 'reload', line: 'default', admin_key: 'not-accepted' },
    { cwd },
  );
  assert.equal(withKey.response.error.code, -32602);
  assert.match(withKey.response.error.message, /admin_key/);

  const unreachable = callTool(
    'ds_gateway_action',
    { action: 'reload', line: 'default' },
    { cwd },
  );
  assert.equal(unreachable.response.result.isError, true);
  assert.equal(unreachable.payload.ok, false);
  assert.equal(unreachable.payload.error.code, 'studio_unreachable');
  assert.equal(unreachable.payload.exit_code, 4);
  assert.ok(unreachable.payload.next.length > 0);
});

test('ds_gateway_action forwards DISTILL_API_TOKEN as a bearer header and omits it when unset', async () => {
  const server = recordingServer();
  try {
    const port = await server.portPromise;
    const cwd = writeProject(`service:\n  host: 127.0.0.1\n  port: ${port}\n`);

    const authed = callTool(
      'ds_gateway_action',
      { action: 'reload', line: 'default' },
      { cwd, env: { DISTILL_API_TOKEN: 'test-token' } },
    );
    assert.equal(authed.payload.ok, true, JSON.stringify(authed.payload));
    const withToken = await server.nextRequest();
    assert.equal(withToken.method, 'POST');
    assert.equal(withToken.path, '/api/inference/lines/default/reload');
    assert.equal(withToken.authorization, 'Bearer test-token');

    const anonymous = callTool(
      'ds_gateway_action',
      { action: 'reload', line: 'default' },
      { cwd, env: { DISTILL_API_TOKEN: '' } },
    );
    assert.equal(anonymous.payload.ok, true, JSON.stringify(anonymous.payload));
    const withoutToken = await server.nextRequest();
    assert.equal(withoutToken.authorization, null);
  } finally {
    server.child.kill();
  }
});

test('ds_gateway_action validates switch and auto-update arguments', () => {
  const cwd = writeProject();
  const missingCandidate = callTool(
    'ds_gateway_action',
    { action: 'switch', line: 'default' },
    { cwd },
  );
  assert.equal(missingCandidate.payload.error.code, 'invalid_arguments');

  const missingEnabled = callTool(
    'ds_gateway_action',
    { action: 'auto-update', line: 'default' },
    { cwd },
  );
  assert.equal(missingEnabled.payload.error.code, 'invalid_arguments');
});

test('ds_serve_info reports configuration and loopback probes', async () => {
  const port = await freePort();
  const gatewayPort = await freePort();
  const cwd = writeProject(
    `service:\n  host: 127.0.0.1\n  port: ${port}\n` +
      `inference:\n  port: ${gatewayPort}\n`,
  );
  const { payload } = callTool('ds_serve_info', {}, { cwd });

  assert.equal(payload.ok, true);
  const data = payload.data;
  assert.equal(data.config_path, path.join(cwd, 'distill.yaml'));
  assert.equal(data.project, 'demo');
  assert.equal(data.service.port, port);
  assert.equal(data.service.reachable, false);
  assert.equal(data.gateway.base_url, `http://127.0.0.1:${gatewayPort}`);
  assert.equal(data.gateway.reachable, false);
  assert.ok(Array.isArray(data.latest_runs));
  assert.ok(['sqlite', 'unavailable'].includes(data.state_store));
});

test('toy project end-to-end through MCP tools', (t) => {
  const python = findPipelinePython();
  if (!python) {
    t.skip('no Python 3.10+ interpreter with distill_studio_pipeline available');
    return;
  }
  const cwd = tempDir('distill-mcp-e2e-');
  const env = { DISTILL_STUDIO_PYTHON: python };

  const init = callTool('ds_project_init', {}, { cwd, env });
  assert.equal(init.payload.ok, true, JSON.stringify(init.payload));

  cpSync(path.join(REPO_ROOT, 'examples/toy-nlu'), path.join(cwd, 'domain'), {
    recursive: true,
  });
  const freeze = callTool(
    'ds_data_freeze',
    { name: 'toy', source: 'template:toy-nlu' },
    { cwd, env },
  );
  assert.equal(freeze.payload.ok, true, JSON.stringify(freeze.payload));

  const run = callTool(
    'ds_run',
    { from: 'render', to: 'report', created_by: 'agent' },
    { cwd, env },
  );
  assert.equal(run.payload.ok, true, JSON.stringify(run.payload));
  assert.ok(run.payload.artifact_paths.some((item) => item.endsWith('report.json')));
  assert.equal(run.payload.data.verdict, 'pass');
});
