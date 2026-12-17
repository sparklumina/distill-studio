import { describe, expect, it } from 'vitest';
import { parseShellWords } from './shellWords';

describe('parseShellWords', () => {
  it('splits on whitespace', () => {
    expect(parseShellWords('python3 train.py --out out')).toEqual([
      'python3',
      'train.py',
      '--out',
      'out',
    ]);
  });

  it('keeps quoted arguments together', () => {
    expect(parseShellWords(`python3 -c "print('hi there')"`)).toEqual([
      'python3',
      '-c',
      "print('hi there')",
    ]);
    expect(parseShellWords(`echo 'a b' c`)).toEqual(['echo', 'a b', 'c']);
  });

  it('honours backslash escapes outside single quotes only', () => {
    expect(parseShellWords('run a\\ b')).toEqual(['run', 'a b']);
    expect(parseShellWords('run "a \\"b\\""')).toEqual(['run', 'a "b"']);
    expect(parseShellWords("run 'a \\n'")).toEqual(['run', 'a \\n']);
  });

  it('keeps empty quoted arguments', () => {
    expect(parseShellWords('cmd "" end')).toEqual(['cmd', '', 'end']);
  });

  it('returns null for an unterminated quote', () => {
    expect(parseShellWords(`cmd "unterminated`)).toBeNull();
    expect(parseShellWords(`cmd 'unterminated`)).toBeNull();
  });

  it('returns an empty list for blank input', () => {
    expect(parseShellWords('   ')).toEqual([]);
  });
});
