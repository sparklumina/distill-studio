/**
 * Polling hook for live pages.
 *
 * Only one request is in flight at a time, polling pauses while the document
 * is hidden, and a failed poll keeps the previous data so the page can show a
 * stale banner instead of an empty state.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

export interface PollingState<T> {
  data: T | null;
  error: Error | null;
  loading: boolean;
  /** When the currently displayed data was fetched. */
  updatedAt: number | null;
  refetch: () => void;
}

export interface PollingOptions {
  intervalMs?: number;
  enabled?: boolean;
  /** Set false to keep the last value on error instead of clearing it. */
  keepOnError?: boolean;
}

export function usePolling<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  options: PollingOptions = {},
): PollingState<T> {
  const { intervalMs = 1000, enabled = true, keepOnError = true } = options;
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState<boolean>(enabled);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [tick, setTick] = useState(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;
  const keepRef = useRef(keepOnError);
  keepRef.current = keepOnError;

  const refetch = useCallback(() => setTick((value) => value + 1), []);

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const controller = new AbortController();
    let first = true;

    const run = async () => {
      if (typeof document !== 'undefined' && document.hidden) {
        timer = setTimeout(run, intervalMs);
        return;
      }
      if (first) setLoading(true);
      try {
        const result = await loaderRef.current(controller.signal);
        if (cancelled) return;
        setData(result);
        setError(null);
        setUpdatedAt(Date.now());
      } catch (caught) {
        if (cancelled) return;
        const failure = caught instanceof Error ? caught : new Error(String(caught));
        setError(failure);
        if (!keepRef.current) setData(null);
      } finally {
        if (!cancelled) {
          first = false;
          setLoading(false);
          timer = setTimeout(run, intervalMs);
        }
      }
    };

    void run();
    return () => {
      cancelled = true;
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [enabled, intervalMs, tick]);

  useEffect(() => {
    if (typeof document === 'undefined') return;
    const onVisible = () => {
      if (!document.hidden && enabled) refetch();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [enabled, refetch]);

  return { data, error, loading, updatedAt, refetch };
}

/** Async loader state for non-polling requests. */
export interface AsyncState<T> {
  data: T | null;
  error: Error | null;
  loading: boolean;
  /** When the currently displayed data was fetched. */
  updatedAt: number | null;
  reload: () => void;
}

export function useAsync<T>(
  loader: (signal: AbortSignal) => Promise<T>,
  deps: readonly unknown[] = [],
  options: { enabled?: boolean } = {},
): AsyncState<T> {
  const enabled = options.enabled ?? true;
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [loading, setLoading] = useState(enabled);
  const [updatedAt, setUpdatedAt] = useState<number | null>(null);
  const [tick, setTick] = useState(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  const reload = useCallback(() => setTick((value) => value + 1), []);

  useEffect(() => {
    if (!enabled) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    setLoading(true);
    loaderRef
      .current(controller.signal)
      .then((result) => {
        if (cancelled) return;
        setData(result);
        setError(null);
        setUpdatedAt(Date.now());
      })
      .catch((caught: unknown) => {
        if (cancelled) return;
        setError(caught instanceof Error ? caught : new Error(String(caught)));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
      controller.abort();
    };
    // `deps` is the caller's explicit dependency list; loaders are read
    // through a ref so they never re-trigger a fetch on their own.
  }, [enabled, tick, ...deps]);

  return { data, error, loading, updatedAt, reload };
}
