/**
 * Engine-backed pipeline commands.
 *
 * The Python engine owns the behaviour; the Node CLI only turns tokens into an
 * engine argv, passes the JSON envelope and exit code through unchanged, and
 * renders a short human summary.
 */

/** Options that take a value, per command. */
const VALUE_OPTIONS = Object.freeze({
  'data validate': ['--source', '--schema', '--merge'],
  'data freeze': ['--source', '--name', '--merge'],
  train: ['--run', '--adapter', '--preset', '--data-version'],
  eval: ['--run', '--target', '--data-version'],
  gate: ['--run'],
  report: ['--run'],
  run: ['--from', '--to', '--run-id', '--data-version', '--adapter', '--preset', '--created-by'],
  synthesize: ['--sample', '--run-id'],
  'providers list': ['--name'],
  'providers check': ['--name', '--timeout'],
});

/** Boolean options, per command. */
const FLAG_OPTIONS = Object.freeze({
  'data validate': [],
  'data freeze': ['--include-warnings', '--ignore-errors'],
  train: ['--dry-run'],
  eval: [],
  gate: [],
  report: [],
  run: [],
  synthesize: ['--dry-run', '--yes', '--resume'],
  'providers list': [],
  'providers check': [],
});

/** Commands forwarded to the engine, mapped to their subcommands. */
export const ENGINE_COMMANDS = Object.freeze({
  data: ['validate', 'freeze'],
  train: [],
  eval: [],
  gate: [],
  report: [],
  run: [],
  synthesize: [],
  providers: ['list', 'check'],
});

/**
 * Whether a command (plus its subcommand) is engine-backed.
 * @param {string} command
 * @param {string|undefined} subcommand
 * @returns {string|null} the engine command label, or null
 */
export function engineCommandLabel(command, subcommand) {
  const subcommands = ENGINE_COMMANDS[command];
  if (subcommands === undefined) {
    return null;
  }
  if (subcommands.length === 0) {
    return command;
  }
  return subcommands.includes(subcommand) ? `${command} ${subcommand}` : null;
}

/**
 * Parse the tokens of one engine command into engine argv.
 * @param {string} label e.g. "data freeze"
 * @param {string[]} tokens
 * @returns {{args: string[], error: string|null}}
 */
export function engineArgs(label, tokens) {
  const values = VALUE_OPTIONS[label] ?? [];
  const flags = FLAG_OPTIONS[label] ?? [];
  const args = [];
  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index];
    if (flags.includes(token)) {
      args.push(token);
      continue;
    }
    if (values.includes(token)) {
      const value = tokens[index + 1];
      if (value === undefined || value.startsWith('-')) {
        return { args: [], error: `${token} needs a value.` };
      }
      args.push(token, value);
      index += 1;
      continue;
    }
    return { args: [], error: `Unexpected argument: ${token}` };
  }
  return { args, error: null };
}

/**
 * Validate the extra tokens of `serve` and `gateway`.
 *
 * `--static-dir <dir>` belongs to `serve` only; the gateway keeps rejecting it
 * so an accidental flag surfaces as a usage error instead of being forwarded.
 * @param {string[]} tokens
 * @param {'serve'|'gateway'} [mode]
 * @returns {{apply: boolean, passthrough: string[], staticDir: string|undefined, error: string|null}}
 */
export function serverOptions(tokens, mode = 'serve') {
  let apply = false;
  let staticDir;
  const passthrough = [];
  for (let index = 0; index < tokens.length; index += 1) {
    const token = tokens[index];
    if (token === '--apply') {
      apply = true;
      continue;
    }
    if (token === '--port' || token === '--host') {
      const value = tokens[index + 1];
      if (value === undefined || value.startsWith('-')) {
        return { apply, passthrough: [], staticDir, error: `${token} needs a value.` };
      }
      passthrough.push(token, value);
      index += 1;
      continue;
    }
    if (token === '--static-dir') {
      if (mode !== 'serve') {
        return { apply, passthrough: [], staticDir, error: `Unexpected argument: ${token}` };
      }
      const value = tokens[index + 1];
      if (value === undefined || value.startsWith('-')) {
        return { apply, passthrough: [], staticDir, error: `${token} needs a value.` };
      }
      staticDir = value;
      passthrough.push(token, value);
      index += 1;
      continue;
    }
    return { apply, passthrough: [], staticDir, error: `Unexpected argument: ${token}` };
  }
  return { apply, passthrough, staticDir, error: null };
}

/**
 * Render a `run` or single-stage envelope as text.
 * @param {object} payload envelope
 * @param {{out: Function, err: Function}} sink
 */
export function renderPipeline(payload, sink) {
  const data = payload.data ?? {};
  const command = payload.command ?? '';
  if (payload.error && command !== 'providers check') {
    return;
  }
  if (command === 'data validate') {
    const summary = data.summary ?? {};
    sink.out(
      `data source: ${summary.total ?? 0} sample(s), ${summary.errors ?? 0} error(s), ` +
        `${summary.warnings ?? 0} warning(s)\n`,
    );
    for (const issue of data.issues ?? []) {
      sink.out(`  [${issue.code}] ${issue.message}\n`);
    }
    return;
  }
  if (command === 'data freeze') {
    const counts = data.counts ?? {};
    const guards = data.guards_summary ?? {};
    sink.out(`data version ${data.id} (${data.name})\n`);
    sink.out(`  sha256: ${data.sha}\n`);
    sink.out(`  counts: train=${counts.train} heldout=${counts.heldout} corpus=${counts.corpus}\n`);
    sink.out(
      `  guards: pass=${guards.pass ?? 0} warn=${guards.warn ?? 0} fail=${guards.fail ?? 0}\n`,
    );
    sink.out(`  path: ${data.path}\n`);
    return;
  }
  if (command === 'providers list') {
    const rows = data.providers ?? [];
    if (rows.length === 0) {
      sink.out('No providers configured.\n');
      return;
    }
    for (const row of rows) {
      const state = row.mock ? 'not needed' : row.key_present ? 'present' : 'missing';
      sink.out(`${row.name}: model=${row.model} key=${row.api_key_env ?? 'none'} (${state})\n`);
      sink.out(`  roles: ${(row.roles ?? []).join(', ')}\n`);
      sink.out(`  base_url: ${row.base_url}\n`);
    }
    return;
  }
  if (command === 'providers check') {
    for (const row of data.results ?? []) {
      if (row.reachable) {
        sink.out(`${row.name}: reachable (${row.latency_ms ?? 0} ms)\n`);
      } else {
        const error = row.error ?? {};
        sink.err(`${row.name}: unreachable [${error.kind ?? 'unknown'}]\n`);
        if (error.message) {
          sink.err(`  ${error.message}\n`);
        }
        if (error.hint) {
          sink.err(`  hint: ${error.hint}\n`);
        }
      }
    }
    return;
  }
  if (command === 'synthesize') {
    if (data.dry_run) {
      sink.out(
        `synthesize dry run: ${data.estimated_calls} call(s), ` +
          `~${data.estimated_tokens} token(s), teacher=${data.teacher}\n`,
      );
      const budget = data.budget ?? {};
      sink.out(
        `  budget: calls<=${budget.max_calls} tokens<=${budget.max_tokens} ` +
          `concurrency=${budget.concurrency} fits=${data.fits_budget}\n`,
      );
      return;
    }
    sink.out(
      `synthesize ${data.run_id}: calls=${data.calls} accepted=${data.accepted} ` +
        `rejected=${data.rejected} stopped=${data.stopped_reason}\n`,
    );
    sink.out(
      `  tokens: prompt=${data.prompt_tokens} completion=${data.completion_tokens} ` +
        `total=${data.total_tokens}\n`,
    );
    for (const path of payload.artifacts ?? []) {
      sink.out(`  wrote ${path}\n`);
    }
    return;
  }
  if (command === 'run') {
    sink.out(`run ${data.run_id}: ${data.status}`);
    sink.out(data.verdict ? ` (verdict ${data.verdict})\n` : '\n');
    for (const stage of data.stages ?? []) {
      const duration =
        typeof stage.duration_s === 'number' ? ` ${stage.duration_s.toFixed(2)}s` : '';
      sink.out(`  [${stage.status}] ${stage.id}${duration}\n`);
    }
    renderGates(data.gate, sink);
    return;
  }
  if (command === 'train' && data.dry_run) {
    sink.out(`dry run: adapter=${data.adapter} preset=${data.preset}\n`);
    sink.out(`  dataset: ${data.dataset} (${data.samples} sample(s))\n`);
    return;
  }
  const result = data.result ?? data;
  sink.out(`${command} (run ${data.run_id ?? 'unknown'})\n`);
  if (typeof result.adapter === 'string') {
    sink.out(`  adapter: ${result.adapter}\n`);
  }
  if (typeof result.pass_rate === 'number') {
    sink.out(
      `  pass rate: ${(result.pass_rate * 100).toFixed(1)}% ` +
        `(${result.passed ?? 0}/${result.total ?? 0})\n`,
    );
  }
  if (typeof result.verdict === 'string') {
    sink.out(`  verdict: ${result.verdict}\n`);
  }
  renderGates(data.gate ?? (Array.isArray(result.gates) ? { gates: result.gates } : null), sink);
}

/**
 * Print a gate table when a gate result is present.
 * @param {object|null} gate
 * @param {{out: Function}} sink
 */
function renderGates(gate, sink) {
  if (!gate || !Array.isArray(gate.gates)) {
    return;
  }
  for (const item of gate.gates) {
    const measured =
      item.rate === null || item.rate === undefined
        ? 'not measured'
        : item.unit === 'ratio'
          ? `${(item.rate * 100).toFixed(1)}%`
          : String(item.rate);
    sink.out(`  gate ${item.id}: ${item.status} (${measured} vs ${item.op} ${item.value})\n`);
  }
  if (typeof gate.verdict === 'string') {
    sink.out(`  gate verdict: ${gate.verdict}\n`);
  }
}
