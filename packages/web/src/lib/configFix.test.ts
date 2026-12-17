import { describe, expect, it } from 'vitest';
import { applyDidYouMean } from './configFix';

const BASE = [
  'project:',
  '  name: demo',
  'inference:',
  '  lines:',
  '    - name: default',
  '      mode: mock',
  '      model_nmae: demo-model',
  '',
].join('\n');

describe('applyDidYouMean', () => {
  it('rewrites a single unambiguous key', () => {
    const fix = applyDidYouMean(
      BASE,
      'inference.lines.0.model_nmae',
      'inference.lines.0.model_name',
    );
    expect(fix).not.toBeNull();
    expect(fix?.key).toBe('model_nmae');
    expect(fix?.suggestion).toBe('model_name');
    expect(fix?.next).toContain('model_name: demo-model');
    expect(fix?.next).not.toContain('model_nmae');
  });

  it('refuses when the key appears more than once', () => {
    const raw = ['a:', '  mode: mock', 'b:', '  mode: mock', ''].join('\n');
    expect(applyDidYouMean(raw, 'a.mode', 'a.model')).toBeNull();
  });

  it('refuses when there is nothing to rewrite', () => {
    expect(applyDidYouMean(BASE, 'inference.lines.0.mode', 'inference.lines.0.mode')).toBeNull();
    expect(applyDidYouMean('', 'a.b', 'a.c')).toBeNull();
    expect(applyDidYouMean(BASE, null, 'a.c')).toBeNull();
    expect(applyDidYouMean(BASE, 'a.b', null)).toBeNull();
  });

  it('ignores numeric path segments', () => {
    expect(applyDidYouMean(BASE, 'inference.lines.0', 'inference.lines.1')).toBeNull();
  });

  it('keeps indentation and the colon', () => {
    const raw = 'root:\n    modle_name: x\n';
    const fix = applyDidYouMean(raw, 'root.modle_name', 'root.model_name');
    expect(fix?.next).toBe('root:\n    model_name: x\n');
  });
});
