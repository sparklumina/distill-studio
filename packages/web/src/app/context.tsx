/**
 * Application context: one API client, one runtime configuration and the
 * `/api/meta` document every page derives its vocabulary from.
 */

import { createContext, useCallback, useContext, useMemo } from 'react';
import type { ReactNode } from 'react';
import { ApiClient } from '../lib/apiClient';
import { useAsync } from '../lib/usePolling';
import type { MetaPayload } from '../lib/types';

export interface RuntimeConfig {
  apiBase: string;
  gatewayBase?: string;
  /** Session token kept in memory only. */
  token?: string | null;
  embed: boolean;
  /** Sanitised embed theme overrides applied on the app root. */
  theme?: Record<string, unknown> | null;
  domainLabel?: string;
  initialPath?: string;
}

export interface AppContextValue {
  api: ApiClient;
  config: RuntimeConfig;
  meta: MetaPayload | null;
  metaLoading: boolean;
  metaError: Error | null;
  reloadMeta: () => void;
}

const AppContext = createContext<AppContextValue | null>(null);

export function readRuntimeConfig(): RuntimeConfig {
  if (typeof window === 'undefined') return { apiBase: '', embed: false };
  const host = window.__DISTILL_CONFIG__ ?? {};
  return {
    apiBase: host.apiBase ?? '',
    gatewayBase: host.gatewayBase,
    embed: false,
  };
}

/** Fetch `/api/meta` once per app instance and share it with every page. */
export function AppProvider({ config, children }: { config: RuntimeConfig; children: ReactNode }) {
  const api = useMemo(
    () => new ApiClient({ baseUrl: config.apiBase, token: config.token ?? null }),
    [config.apiBase, config.token],
  );
  const loader = useCallback(
    (signal: AbortSignal) => api.get<MetaPayload>('/api/meta', { signal }),
    [api],
  );
  const state = useAsync(loader, [api]);

  const value: AppContextValue = {
    api,
    config,
    meta: state.data,
    metaLoading: state.loading,
    metaError: state.error,
    reloadMeta: state.reload,
  };

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useApp(): AppContextValue {
  const value = useContext(AppContext);
  if (!value) throw new Error('useApp must be used inside AppProvider');
  return value;
}

/** Gateway base URL: explicit config first, then meta, then the API host. */
export function useGatewayBase(): string {
  const { api, config, meta } = useApp();
  if (config.gatewayBase) return config.gatewayBase;
  if (meta?.gateway_base) return meta.gateway_base;
  if (api.baseUrl) {
    try {
      const url = new URL(api.baseUrl);
      url.port = '8440';
      return url.origin;
    } catch {
      return api.baseUrl;
    }
  }
  return '';
}
