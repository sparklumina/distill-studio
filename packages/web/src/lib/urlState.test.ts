import { describe, expect, it } from 'vitest';
import { buildQuery, intParam, readQuery } from './useUrlState';
import { reportFileName } from './download';

describe('useUrlState helpers', () => {
  it('builds a query string, dropping empty values', () => {
    expect(buildQuery({ run: 'r1', suite: null, sample: undefined, view: '' })).toBe('?run=r1');
  });

  it('merges into an existing query without losing other keys', () => {
    const current = readQuery('?view=versions&sel=v1');
    expect(buildQuery({ against: 'v2' }, current)).toBe('?view=versions&sel=v1&against=v2');
  });

  it('deletes an explicitly null key from the current query', () => {
    const current = readQuery('?run=r1&suite=default');
    expect(buildQuery({ run: null }, current)).toBe('?suite=default');
  });

  it('parses integers with a fallback', () => {
    expect(intParam('12', 1)).toBe(12);
    expect(intParam('-2', 1)).toBe(1);
    expect(intParam('abc', 1)).toBe(1);
    expect(intParam(null, 3)).toBe(3);
  });
});

describe('download helpers', () => {
  it('sanitises the report file name', () => {
    expect(reportFileName('run-20261216-04')).toBe('REPORT-run-20261216-04.md');
    expect(reportFileName('run/../x y')).toBe('REPORT-run-.-x-y.md');
  });
});
