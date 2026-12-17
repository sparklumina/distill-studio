/**
 * Embeddable entry point.
 *
 * The public shape is fixed by the PRD:
 * `mount(el, { baseUrl, token?, initialPath?, theme? }) -> { unmount }`.
 *
 * The embed renders the same application shell as the standalone app, with
 * `data-embed="true"`: no SideNav or TopBar, a compact horizontal subnav
 * instead. The host supplies the API origin; the token stays in memory for the
 * lifetime of the mount and is never written to storage or the URL.
 */

import { StrictMode, createElement } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { StudioApp, StudioRoutes } from './App';
import type { RuntimeConfig } from './app/context';
import { sanitiseTheme } from './lib/theme';
import tokensCss from './styles/tokens.css?inline';
import appCss from './styles/app.css?inline';

export type EmbedTheme = 'light' | 'dark' | 'auto';

/** Host-supplied overrides; only whitelisted keys survive `sanitiseTheme`. */
export type EmbedThemeOverrides = Record<string, unknown>;

export interface EmbedOptions {
  /** Base URL of a running Distill Studio server, e.g. http://127.0.0.1:8427 */
  baseUrl: string;
  /** Optional session token. Never persisted; kept in memory only. */
  token?: string;
  /** Route to open first, e.g. "/runs". */
  initialPath?: string;
  /**
   * `light` keeps the shipped theme; `dark`/`auto` are accepted but resolve to
   * the light token set. An object applies whitelisted custom-property
   * overrides (raw `--accent-clay` keys or the short aliases
   * `accent`/`font`/`radius`).
   */
  theme?: EmbedTheme | EmbedThemeOverrides;
}

export interface EmbedHandle {
  unmount: () => void;
}

const mounted = new WeakMap<HTMLElement, EmbedHandle>();

/**
 * Styles are injected once per document. Every rule is scoped under
 * `.distill-studio-root`, so a host page keeps its own cascade.
 */
const STYLE_ID = 'distill-studio-embed-style';
let styleConsumers = 0;

function retainStyles(): void {
  if (typeof document === 'undefined') return;
  styleConsumers += 1;
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement('style');
  style.id = STYLE_ID;
  style.textContent = `${tokensCss}\n${appCss}`;
  document.head.appendChild(style);
}

function releaseStyles(): void {
  if (typeof document === 'undefined') return;
  styleConsumers = Math.max(0, styleConsumers - 1);
  if (styleConsumers > 0) return;
  document.getElementById(STYLE_ID)?.remove();
}

function normaliseBaseUrl(value: unknown): string {
  if (typeof value !== 'string' || value.trim() === '') {
    throw new TypeError('mount(el, options) requires options.baseUrl');
  }
  return value.trim().replace(/\/+$/, '');
}

/** Accept only same-document paths so a host cannot be redirected off-site. */
export function normaliseInitialPath(value: unknown): string {
  if (typeof value !== 'string' || value === '') return '/';
  if (!value.startsWith('/') || value.startsWith('//')) return '/';
  return value;
}

/**
 * Theme overrides are applied on `.distill-studio-root`, which declares the
 * token block; an inherited value on an outer wrapper would lose to it.
 */
function themeRecord(theme: EmbedOptions['theme']): EmbedThemeOverrides | null {
  if (!theme || typeof theme !== 'object') return null;
  return sanitiseTheme(theme);
}

export function mount(el: HTMLElement, options: EmbedOptions): EmbedHandle {
  if (!el || typeof el !== 'object' || typeof el.appendChild !== 'function') {
    throw new TypeError('mount(el, options) requires a container element');
  }
  const apiBase = normaliseBaseUrl(options?.baseUrl);

  // Mounting twice into the same node replaces the previous instance instead
  // of stacking roots.
  mounted.get(el)?.unmount();

  retainStyles();

  const wrapper = document.createElement('div');
  wrapper.className = 'ds-embed-mount';
  wrapper.dataset.dsEmbedMount = 'true';
  el.appendChild(wrapper);

  el.dataset.distillStudioEmbedded = 'true';
  el.dataset.distillStudioBaseUrl = apiBase;
  if (typeof options.theme === 'string') el.dataset.distillStudioTheme = options.theme;
  else delete el.dataset.distillStudioTheme;

  const initialPath = normaliseInitialPath(options.initialPath);
  const config: RuntimeConfig = {
    apiBase,
    token: options.token ?? null,
    embed: true,
    initialPath,
    theme: themeRecord(options.theme),
  };

  const root = createRoot(wrapper);
  root.render(
    createElement(
      StrictMode,
      null,
      createElement(
        StudioApp,
        { config },
        createElement(MemoryRouter, { initialEntries: [initialPath] }, createElement(StudioRoutes)),
      ),
    ),
  );

  let disposed = false;
  const handle: EmbedHandle = {
    unmount: () => {
      if (disposed) return;
      disposed = true;
      root.unmount();
      wrapper.remove();
      mounted.delete(el);
      releaseStyles();
      delete el.dataset.distillStudioEmbedded;
      delete el.dataset.distillStudioBaseUrl;
      delete el.dataset.distillStudioTheme;
    },
  };
  mounted.set(el, handle);
  return handle;
}
