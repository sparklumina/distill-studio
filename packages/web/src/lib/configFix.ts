/**
 * Conservative text fixes for configuration validation errors.
 *
 * The API reports a full dotted `field_path` plus a corrected `did_you_mean`
 * path. We only rewrite the final YAML key when it appears exactly once at the
 * start of a line, so an ambiguous or quoted occurrence is left for the user.
 */

export interface ConfigFix {
  next: string;
  /** The key that was replaced. */
  key: string;
  /** The suggested key. */
  suggestion: string;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function lastSegment(path: string | null | undefined): string | null {
  if (!path) return null;
  const parts = path.split('.').filter((part) => part !== '');
  const last = parts[parts.length - 1];
  if (!last || /^\d+$/.test(last)) return null;
  return last;
}

/** Replace a misspelled YAML key when the fix is unambiguous. */
export function applyDidYouMean(
  raw: string,
  fieldPath: string | null | undefined,
  didYouMean: string | null | undefined,
): ConfigFix | null {
  if (!raw || !didYouMean) return null;
  const key = lastSegment(fieldPath);
  const suggestion = lastSegment(didYouMean);
  if (!key || !suggestion || key === suggestion) return null;

  const pattern = new RegExp(`^(\\s*)(${escapeRegExp(key)})(\\s*:)`, 'gm');
  let matches = 0;
  const next = raw.replace(pattern, (_line, indent: string, _word: string, colon: string) => {
    matches += 1;
    return `${indent}${suggestion}${colon}`;
  });
  if (matches !== 1) return null;
  return { next, key, suggestion };
}
