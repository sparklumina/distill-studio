/**
 * Server status values to presentation tones.
 *
 * The mapping is intentionally lossy in one direction only: every unknown
 * value becomes `unknown`, never `pass`. Callers must render the raw value so
 * a new server enum is visible instead of silently green.
 */

export type Tone = 'pass' | 'run' | 'warn' | 'fail' | 'idle' | 'unknown';

export const TONE_LABELS: Record<Tone, string> = {
  pass: '通过',
  run: '运行中',
  warn: '警告',
  fail: '失败',
  idle: '未开始',
  unknown: '未知状态',
};

const PASS = new Set(['pass', 'passed', 'ok', 'online', 'ready', 'succeeded', 'success', 'done']);
const RUN = new Set(['run', 'running', 'loading', 'queued', 'pending', 'in_progress']);
const WARN = new Set(['warn', 'warning', 'skip', 'skipped', 'partial', 'degraded']);
const FAIL = new Set(['fail', 'failed', 'error', 'errored', 'offline']);
const IDLE = new Set(['idle', 'stopped', 'not_started', 'not-started', 'new', 'disabled']);

function token(value: unknown): string {
  return typeof value === 'string' ? value.trim().toLowerCase() : '';
}

/** Generic status mapping for stages, doctor items, guards and services. */
export function toneForStatus(status: unknown): Tone {
  const value = token(status);
  if (value === '') return 'unknown';
  if (PASS.has(value)) return 'pass';
  if (WARN.has(value)) return 'warn';
  if (FAIL.has(value)) return 'fail';
  if (RUN.has(value)) return 'run';
  if (IDLE.has(value)) return 'idle';
  return 'unknown';
}

/**
 * Gateway line status: `online|loading|error|stopped|unknown` (Q5).
 * `stopped` is idle, not a failure; every unrecognised value stays unknown.
 */
export function gatewayTone(status: unknown): Tone {
  const value = token(status);
  if (value === 'online') return 'pass';
  if (value === 'loading') return 'run';
  if (value === 'error') return 'fail';
  if (value === 'stopped') return 'idle';
  return 'unknown';
}

export function gatewayLabel(status: unknown): string {
  const value = token(status);
  if (value === 'online') return '在线';
  if (value === 'loading') return '加载中';
  if (value === 'error') return '异常';
  if (value === 'stopped') return '已停止';
  return unknownLabel(status);
}

/** Evaluation verdict: only an explicit `pass` is green. */
export function verdictTone(verdict: unknown): Tone {
  const value = token(verdict);
  if (value === 'pass') return 'pass';
  if (value === 'fail') return 'fail';
  if (value === 'partial') return 'warn';
  return 'idle';
}

export function verdictLabel(verdict: unknown): string {
  const value = token(verdict);
  if (value === 'pass') return '门禁通过';
  if (value === 'fail') return '门禁未通过';
  if (value === 'partial') return '部分结果缺失';
  return '尚未完成评测';
}

/** Stage status mapping, with the labels the design dictionary uses. */
export function stageTone(status: unknown): Tone {
  return toneForStatus(status);
}

export function stageLabel(status: unknown): string {
  const value = token(status);
  if (value === 'succeeded') return '已完成';
  if (value === 'running') return '运行中';
  if (value === 'failed') return '失败';
  if (value === 'skipped') return '已跳过';
  if (value === 'idle' || value === '') return '未开始';
  return unknownLabel(status);
}

/** Run-level status labels; unknown values keep their raw text. */
export function runStatusLabel(status: unknown): string {
  const value = token(status);
  if (value === 'succeeded' || value === 'success' || value === 'done') return '已完成';
  if (value === 'running') return '运行中';
  if (value === 'queued' || value === 'pending') return '排队中';
  if (value === 'failed' || value === 'error') return '失败';
  if (value === 'cancelled' || value === 'canceled') return '已取消';
  if (value === 'idle' || value === '') return '未开始';
  return unknownLabel(status);
}

/** A gate row is pass/fail/warn/skip or not measured (`idle`). */
export function gateTone(gate: { status?: unknown; measured?: unknown; rate?: unknown }): Tone {
  if (gate.measured === false) return 'idle';
  if (gate.rate === null && gate.status === undefined) return 'idle';
  return toneForStatus(gate.status);
}

export function isUnknown(tone: Tone): boolean {
  return tone === 'unknown';
}

/** `未知状态（raw）` for unmapped server values, `未知状态` when empty. */
export function unknownLabel(raw: unknown): string {
  const value = typeof raw === 'string' ? raw.trim() : '';
  return value === '' ? '未知状态' : `未知状态（${value}）`;
}

/** Whether a polling failure should keep showing the previous value. */
export function staleLabel(at: string): string {
  return `显示的是 ${at} 的缓存数据`;
}
