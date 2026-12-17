/** Number, time and identifier formatting shared by every page. */

export const NOT_MEASURED = '未测';
export const NOT_RECORDED = '未登记';
export const EMPTY_VALUE = '—';

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

/** Ratio (0–1) as a percentage with one decimal. Missing values stay missing. */
export function formatRatio(value: number | null | undefined, digits = 1): string {
  if (!isFiniteNumber(value)) return NOT_MEASURED;
  return `${(value * 100).toFixed(digits)}%`;
}

/** Percentage points with a sign and one decimal, e.g. `+1.2pp`. */
export function formatPp(value: number | null | undefined, digits = 1): string {
  if (!isFiniteNumber(value)) return EMPTY_VALUE;
  const rounded = Number(value.toFixed(digits));
  if (rounded === 0) return `±${Math.abs(rounded).toFixed(digits)}pp`;
  const sign = rounded > 0 ? '+' : '-';
  return `${sign}${Math.abs(rounded).toFixed(digits)}pp`;
}

/** Signed integer delta for counts. */
export function formatDelta(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return EMPTY_VALUE;
  if (value === 0) return '0';
  return `${value > 0 ? '+' : ''}${value}`;
}

/** Compact duration: `42.1s`, `1m 08s`, `1h 02m`. */
export function formatDuration(seconds: number | null | undefined): string {
  if (!isFiniteNumber(seconds) || seconds < 0) return EMPTY_VALUE;
  if (seconds < 60) return `${seconds.toFixed(1)}s`;
  const whole = Math.round(seconds);
  if (whole < 3600) {
    const minutes = Math.floor(whole / 60);
    const rest = whole % 60;
    return `${minutes}m ${String(rest).padStart(2, '0')}s`;
  }
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  return `${hours}h ${String(minutes).padStart(2, '0')}m`;
}

/** Human readable byte size using binary units. */
export function formatBytes(value: number | null | undefined): string {
  if (!isFiniteNumber(value) || value < 0) return EMPTY_VALUE;
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  const digits = size >= 100 || unit === 0 ? 0 : 1;
  return `${size.toFixed(digits)} ${units[unit]}`;
}

export function formatCount(value: number | null | undefined): string {
  if (!isFiniteNumber(value)) return EMPTY_VALUE;
  return new Intl.NumberFormat('zh-CN').format(value);
}

function parseDate(value: string | number | Date | null | undefined): Date | null {
  if (value === null || value === undefined || value === '') return null;
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** Local clock time `HH:mm:ss`; used by the stale-data banner. */
export function formatClock(value: string | number | Date | null | undefined): string {
  const date = parseDate(value);
  if (!date) return EMPTY_VALUE;
  return new Intl.DateTimeFormat('zh-CN', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date);
}

/** Local date and time `YYYY-MM-DD HH:mm`. */
export function formatDateTime(value: string | number | Date | null | undefined): string {
  const date = parseDate(value);
  if (!date) return EMPTY_VALUE;
  const parts = new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).formatToParts(date);
  const pick = (type: string) => parts.find((part) => part.type === type)?.value ?? '';
  return `${pick('year')}-${pick('month')}-${pick('day')} ${pick('hour')}:${pick('minute')}`;
}

/** Twelve character short sha, or the empty marker when absent. */
export function shortSha(value: string | null | undefined, length = 12): string {
  if (!value) return NOT_RECORDED;
  return value.length <= length ? value : value.slice(0, length);
}

/** Middle-ellipsis for long filesystem paths (head 26 + … + tail 30 by default). */
export function ellipsisPath(path: string | null | undefined, head = 26, tail = 30): string {
  if (!path) return '';
  if (path.length <= head + tail + 1) return path;
  return `${path.slice(0, head)}…${path.slice(-tail)}`;
}

/** Derive a version name such as `v20261216-2130` from the clock. */
export function defaultVersionName(now: Date = new Date()): string {
  const pad = (value: number) => String(value).padStart(2, '0');
  return `v${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(
    now.getHours(),
  )}${pad(now.getMinutes())}`;
}

/** Format an unknown status value for display without inventing a state. */
export function rawLabel(value: unknown): string {
  if (typeof value === 'string' && value.trim() !== '') return value;
  return NOT_RECORDED;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

export function stringValue(value: unknown): string | null {
  return typeof value === 'string' && value !== '' ? value : null;
}
