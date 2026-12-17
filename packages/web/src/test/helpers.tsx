import { render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { vi } from 'vitest';
import { AppProvider, type RuntimeConfig } from '../app/context';
import { ToastProvider } from '../components/ui/Toast';

export const TEST_CONFIG: RuntimeConfig = { apiBase: 'http://studio.test:8427', embed: false };

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

export interface MockRoute {
  body?: unknown;
  status?: number;
  /** Handler wins over `body` when present. */
  handler?: (init: RequestInit | undefined, url: URL) => Response | Promise<Response>;
}

/**
 * Install a `fetch` stub keyed by `METHOD pathname`. Unmatched requests fail
 * loudly so a test never silently depends on a route it did not declare.
 */
export function mockFetch(routes: Record<string, MockRoute | unknown>): ReturnType<typeof vi.fn> {
  const impl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://studio.test');
    const method = (init?.method ?? 'GET').toUpperCase();
    const key = `${method} ${url.pathname}`;
    if (!(key in routes)) {
      throw new Error(`Unexpected request ${key}`);
    }
    const entry = routes[key] as MockRoute;
    if (entry && typeof entry === 'object' && 'handler' in entry && entry.handler) {
      return entry.handler(init, url);
    }
    if (entry && typeof entry === 'object' && 'body' in entry) {
      return jsonResponse((entry as MockRoute).body ?? null, (entry as MockRoute).status ?? 200);
    }
    return jsonResponse(entry);
  });
  vi.stubGlobal('fetch', impl);
  return impl;
}

export const META = {
  project: { name: 'demo-project', version: 1 },
  stages: [
    { id: 'prepare', label: '准备' },
    { id: 'train', label: '训练' },
  ],
  model_lines: [],
  wizard: {
    status: 'not_started',
    current_step: 1,
    completed_steps: [],
    skipped_steps: [],
    has_service_config: false,
    has_keys: false,
  },
  templates: [
    {
      id: 'toy-nlu',
      name: '意图识别示例',
      description: '小型合成意图数据。',
      available: true,
      recommended: true,
    },
  ],
  presets: [
    {
      id: 'base-0.8b',
      display_name: 'Base 0.8B',
      present: true,
      license_verified: true,
      recommended_for: '边缘默认',
    },
  ],
};

export function renderWithProviders(ui: ReactNode, path = '/') {
  return render(
    <AppProvider config={TEST_CONFIG}>
      <ToastProvider>
        <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
      </ToastProvider>
    </AppProvider>,
  );
}

/** A promise plus its settle functions, for holding a route open. */
export function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

/**
 * Renders the router's current URL so a test can assert what the page wrote.
 * Pair with `renderWithProviders`, which supplies the `MemoryRouter`.
 */
export function LocationProbe(): ReactNode {
  const location = useLocation();
  return (
    <output data-testid="location" hidden>
      {location.pathname}
      {location.search}
    </output>
  );
}

/** Current `pathname?search` string from a rendered `LocationProbe`. */
export function currentLocation(): string {
  return screen.getByTestId('location').textContent ?? '';
}

/** Query parameters of the rendered location. */
export function currentParams(): URLSearchParams {
  const value = currentLocation();
  const index = value.indexOf('?');
  return new URLSearchParams(index === -1 ? '' : value.slice(index + 1));
}

/** Count fetches that hit a given `METHOD pathname`. */
export function fetchCount(methodAndPath: string): number {
  const calls = (fetch as unknown as { mock?: { calls: unknown[][] } }).mock?.calls ?? [];
  return calls.filter((call) => {
    const url = new URL(String(call[0]), 'http://studio.test');
    const method = ((call[1] as RequestInit | undefined)?.method ?? 'GET').toUpperCase();
    return `${method} ${url.pathname}` === methodAndPath;
  }).length;
}

/** JSON body of the most recent request to `METHOD pathname`, if any. */
export function lastRequestBody(methodAndPath: string): unknown {
  const calls = (fetch as unknown as { mock?: { calls: unknown[][] } }).mock?.calls ?? [];
  const matches = calls.filter((call) => {
    const url = new URL(String(call[0]), 'http://studio.test');
    const method = ((call[1] as RequestInit | undefined)?.method ?? 'GET').toUpperCase();
    return `${method} ${url.pathname}` === methodAndPath;
  });
  const body = (matches.at(-1)?.[1] as RequestInit | undefined)?.body;
  return typeof body === 'string' ? JSON.parse(body) : null;
}
