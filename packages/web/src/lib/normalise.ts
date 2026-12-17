/** Small readers for list endpoints that may return an array or an envelope. */

export function listOf<T>(value: unknown, key: string): T[] {
  if (Array.isArray(value)) return value as T[];
  if (typeof value === 'object' && value !== null) {
    const candidate = (value as Record<string, unknown>)[key];
    if (Array.isArray(candidate)) return candidate as T[];
  }
  return [];
}

export function recordOf<T>(value: unknown): T | null {
  return typeof value === 'object' && value !== null ? (value as T) : null;
}
