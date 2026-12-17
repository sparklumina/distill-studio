import { describe, expect, it } from 'vitest';
import {
  defaultVersionName,
  ellipsisPath,
  formatBytes,
  formatClock,
  formatCount,
  formatDateTime,
  formatDelta,
  formatDuration,
  formatPp,
  formatRatio,
  shortSha,
} from './format';

describe('format', () => {
  it('keeps missing ratios missing instead of showing zero', () => {
    expect(formatRatio(null)).toBe('未测');
    expect(formatRatio(undefined)).toBe('未测');
    expect(formatRatio(0.86)).toBe('86.0%');
  });

  it('formats signed percentage points', () => {
    expect(formatPp(1.2)).toBe('+1.2pp');
    expect(formatPp(-3)).toBe('-3.0pp');
    expect(formatPp(0)).toBe('±0.0pp');
    expect(formatPp(null)).toBe('—');
  });

  it('formats count deltas with a sign only when positive', () => {
    expect(formatDelta(15)).toBe('+15');
    expect(formatDelta(-3)).toBe('-3');
    expect(formatDelta(0)).toBe('0');
  });

  it('formats durations at three magnitudes', () => {
    expect(formatDuration(42.15)).toBe('42.1s');
    expect(formatDuration(68)).toBe('1m 08s');
    expect(formatDuration(3720)).toBe('1h 02m');
    expect(formatDuration(null)).toBe('—');
  });

  it('formats byte sizes', () => {
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(2048)).toBe('2.0 KB');
    expect(formatBytes(1_610_612_736)).toBe('1.5 GB');
    expect(formatBytes(undefined)).toBe('—');
  });

  it('formats counts and dates', () => {
    expect(formatCount(12345)).toBe('12,345');
    expect(formatDateTime('2026-12-16T21:30:00Z')).toMatch(/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/);
    expect(formatClock('2026-12-16T21:30:05Z')).toMatch(/^\d{2}:\d{2}:\d{2}$/);
    expect(formatDateTime(null)).toBe('—');
  });

  it('shortens shas and paths', () => {
    const sha = 'a'.repeat(64);
    expect(shortSha(sha)).toBe('a'.repeat(12));
    expect(shortSha('abc')).toBe('abc');
    expect(shortSha(null)).toBe('未登记');
    const path = `/very/long/root/${'x'.repeat(60)}/artifacts/adapter_model.safetensors`;
    const shortened = ellipsisPath(path);
    expect(shortened).toContain('…');
    expect(shortened.length).toBeLessThan(path.length);
    expect(ellipsisPath('/tmp/a')).toBe('/tmp/a');
    expect(ellipsisPath(null)).toBe('');
  });

  it('derives a version name from a date', () => {
    expect(defaultVersionName(new Date(2026, 11, 16, 9, 5))).toBe('v20261216-0905');
  });
});
