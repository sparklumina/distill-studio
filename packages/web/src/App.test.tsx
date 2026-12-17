// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { StudioApp, StudioRoutes } from './App';
import type { RuntimeConfig } from './app/context';

const config: RuntimeConfig = { apiBase: 'http://studio.test:8427', embed: false };

const META = {
  project: { name: 'demo-project', version: 1 },
  stages: [{ id: 'prepare', label: '准备' }],
  model_lines: [],
  wizard: { status: 'complete', completed_steps: [], skipped_steps: [] },
};

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

let routes: Record<string, unknown>;

beforeEach(() => {
  routes = {
    '/api/meta': META,
    '/api/health': { status: 'ok' },
    '/api/inference/lines': { reachable: true, lines: [] },
    '/api/overview': {
      project: { name: 'demo-project' },
      latest_data_version: null,
      data_versions_count: 0,
      latest_run: null,
      next_action: null,
      recent_runs: [],
      recent_versions: [],
      conclusion: {},
    },
  };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input));
      const body = routes[url.pathname];
      if (body === undefined)
        return json({ error: { code: 'not_found', message: 'missing' } }, 404);
      return json(body);
    }),
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderAt(path: string) {
  return render(
    <StudioApp config={config}>
      <MemoryRouter initialEntries={[path]}>
        <StudioRoutes />
      </MemoryRouter>
    </StudioApp>,
  );
}

describe('App routes', () => {
  it('renders the shell and the overview at /', async () => {
    renderAt('/');
    expect(await screen.findByRole('heading', { level: 1, name: /概览|总览|概览/ })).toBeTruthy();
    expect(screen.getByRole('navigation', { name: '主导航' })).toBeTruthy();
    expect(screen.getByRole('link', { name: '跳到主要内容' })).toBeTruthy();
    expect(screen.getByRole('link', { name: '配置向导' })).toBeTruthy();
    expect(screen.getByRole('link', { name: '帮助与环境自检' })).toBeTruthy();
  });

  it('keeps the domain label in the navigation footer', async () => {
    routes['/api/meta'] = { ...META, embed: { domain_label: 'toy-nlu' } };
    renderAt('/wizard');
    expect(await screen.findByText('领域')).toBeTruthy();
    expect(screen.getByText('toy-nlu')).toBeTruthy();
  });

  it('gives every nav item a route', async () => {
    for (const path of [
      '/wizard',
      '/data',
      '/train',
      '/eval',
      '/reports',
      '/models',
      '/playground',
      '/ops',
    ]) {
      const view = renderAt(path);
      await waitFor(() => expect(view.container.querySelector('.ds-page-header')).toBeTruthy());
      view.unmount();
    }
  });

  it('falls back to a 404 page', () => {
    renderAt('/does-not-exist');
    expect(screen.getByRole('heading', { level: 1, name: '页面不存在' })).toBeTruthy();
  });
});

it('opens the wizard once for a project that has not started setup', async () => {
  routes['/api/meta'] = {
    ...META,
    wizard: { status: 'not_started', completed_steps: [], skipped_steps: [] },
  };
  renderAt('/');
  expect(await screen.findByRole('heading', { level: 1, name: '设置向导' })).toBeTruthy();

  fireEvent.click(screen.getByRole('link', { name: '概览' }));
  expect(await screen.findByRole('heading', { level: 1, name: '概览' })).toBeTruthy();
});

describe('Narrow navigation drawer', () => {
  it('opens a modal dialog with the main navigation, and Escape restores focus', async () => {
    renderAt('/');
    const trigger = screen.getByRole('button', { name: '打开导航' });
    fireEvent.click(trigger);

    const dialog = await screen.findByRole('dialog', { name: '导航' });
    expect(dialog.getAttribute('aria-modal')).toBe('true');
    expect(within(dialog).getByRole('navigation', { name: '主导航' })).toBeTruthy();
    // Overlays render inside the token root so the drawer keeps its tokens.
    const overlay = dialog.parentElement as HTMLElement;
    expect(overlay.classList.contains('ds-drawer-overlay')).toBe(true);
    expect(overlay.closest('.distill-studio-root')).toBeTruthy();
    await waitFor(() => expect(dialog.contains(document.activeElement)).toBe(true));

    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(document.activeElement).toBe(trigger);
    expect(trigger.getAttribute('aria-expanded')).toBe('false');
  });

  it('closes when the overlay is pressed and when a nav item navigates', async () => {
    renderAt('/');
    fireEvent.click(screen.getByRole('button', { name: '打开导航' }));
    let dialog = await screen.findByRole('dialog', { name: '导航' });
    fireEvent.mouseDown(dialog.parentElement as HTMLElement);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    fireEvent.click(screen.getByRole('button', { name: '打开导航' }));
    dialog = await screen.findByRole('dialog', { name: '导航' });
    fireEvent.click(within(dialog).getByRole('link', { name: '数据' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });
});
