/**
 * Playground infer key storage.
 *
 * The key lives in a module-level variable and, mirroring the ratified design,
 * in `sessionStorage['ds_pg_api_key']` so a reload of this tab keeps it. It is
 * never written to `localStorage`, the URL, or any log.
 */

export const SESSION_KEY = 'ds_pg_api_key';

let memoryKey: string | null = null;

function storage(): Storage | null {
  try {
    return globalThis.sessionStorage ?? null;
  } catch {
    return null;
  }
}

/** Restore the key for this tab, preferring the in-memory value. */
export function readKey(): string {
  if (memoryKey !== null) return memoryKey;
  const store = storage();
  try {
    const stored = store?.getItem(SESSION_KEY) ?? '';
    memoryKey = stored === '' ? null : stored;
    return stored;
  } catch {
    return '';
  }
}

/** Store the key in memory and in this tab's session storage only. */
export function writeKey(value: string): void {
  memoryKey = value === '' ? null : value;
  const store = storage();
  try {
    if (value === '') store?.removeItem(SESSION_KEY);
    else store?.setItem(SESSION_KEY, value);
  } catch {
    // Storage may be blocked (private mode); the in-memory value still works.
  }
}

/** Clear both copies of the key. */
export function clearKey(): void {
  memoryKey = null;
  try {
    storage()?.removeItem(SESSION_KEY);
  } catch {
    // ignore
  }
}

/** Test helper: forget the cached value without touching session storage. */
export function resetMemoryKeyForTests(): void {
  memoryKey = null;
}
