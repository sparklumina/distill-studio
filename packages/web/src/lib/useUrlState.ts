/**
 * URL query state for list selection, tabs and comparisons.
 *
 * The router supplied by the app (browser or memory) is the single source of
 * truth, so every view is refreshable and shareable. Hooks here stay generic:
 * pages decide which keys they own.
 */

import { useCallback, useMemo } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';

export type QueryPatch = Record<string, string | number | boolean | null | undefined>;

function toSearch(params: URLSearchParams): string {
  const text = params.toString();
  return text === '' ? '' : `?${text}`;
}

export function readQuery(search: string): URLSearchParams {
  return new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
}

/** Build a query string, dropping empty values. Exported for tests. */
export function buildQuery(patch: QueryPatch, current?: URLSearchParams): string {
  const params = new URLSearchParams(current?.toString() ?? '');
  for (const [key, value] of Object.entries(patch)) {
    if (value === null || value === undefined || value === '') params.delete(key);
    else params.set(key, String(value));
  }
  return toSearch(params);
}

export interface UrlState {
  params: URLSearchParams;
  get: (key: string) => string | null;
  set: (patch: QueryPatch, options?: { replace?: boolean }) => void;
}

export function useUrlState(): UrlState {
  const location = useLocation();
  const navigate = useNavigate();
  const params = useMemo(() => readQuery(location.search), [location.search]);
  const get = useCallback((key: string) => params.get(key), [params]);
  const set = useCallback(
    (patch: QueryPatch, options?: { replace?: boolean }) => {
      const search = buildQuery(patch, params);
      navigate({ pathname: location.pathname, search }, { replace: options?.replace ?? true });
    },
    [location.pathname, navigate, params],
  );
  return { params, get, set };
}

/** Parse a positive integer query value with a fallback. */
export function intParam(value: string | null, fallback: number): number {
  if (value === null || value === '') return fallback;
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed >= 0 ? Math.floor(parsed) : fallback;
}
