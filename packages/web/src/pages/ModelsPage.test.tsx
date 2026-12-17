// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ModelsPage } from './ModelsPage';
import {
  META,
  deferred,
  fetchCount,
  jsonResponse,
  lastRequestBody,
  mockFetch,
  renderWithProviders,
} from '../test/helpers';

const LINE = {
  name: 'demo-line',
  mode: 'mock',
  status: 'online',
  model_name: 'demo-model-v2',
  sha: 'a'.repeat(64),
  ckpt_path: 'work/runs/run-2/ckpt',
  port: 8441,
  gpu: 0,
  candidates_count: 2,
  auto_update: false,
  last_switch_at: '2026-12-16T09:00:00Z',
};

const LINES = { reachable: true, gateway_base: 'http://gateway.test:8440', lines: [LINE] };

const CANDIDATES = {
  ckpt_root: 'work/runs',
  items: [
    {
      name: 'ckpt-2',
      path: 'work/runs/run-2/ckpt',
      current: true,
      mtime: '2026-12-16T09:00:00Z',
      bytes: 1024,
    },
    {
      name: 'ckpt-1',
      path: 'work/runs/run-1/ckpt',
      mtime: '2026-12-15T09:00:00Z',
      bytes: 2048,
    },
  ],
};

function baseRoutes() {
  return {
    'GET /api/meta': META,
    'GET /api/inference/lines': LINES,
    'GET /api/inference/lines/demo-line/candidates': CANDIDATES,
    'POST /api/inference/lines/demo-line/switch': { ok: true },
    'POST /api/inference/lines/demo-line/reload': { ok: true },
    'POST /api/inference/lines/demo-line/auto-update': { ok: true },
  };
}

function renderModels() {
  return renderWithProviders(<ModelsPage />, '/models');
}

/** Open the switch dialog and select the second candidate. */
async function openSwitchAndPick() {
  fireEvent.click(await screen.findByRole('button', { name: '切换模型' }));
  await screen.findByText('ckpt-1');
  fireEvent.click(screen.getByRole('radio', { name: /ckpt-1/ }));
  fireEvent.click(screen.getByRole('button', { name: '确认切换' }));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('ModelsPage states', () => {
  it('shows a busy panel while loading, then the line facts', async () => {
    const held = deferred<Response>();
    mockFetch({ ...baseRoutes(), 'GET /api/inference/lines': { handler: () => held.promise } });

    const view = renderModels();
    expect(view.container.querySelector('[aria-busy="true"]')).toBeTruthy();
    expect(screen.getAllByRole('status').some((node) => node.textContent === '模型线加载中…')).toBe(
      true,
    );
    expect(screen.queryByText('配置中没有模型线')).toBeNull();

    held.resolve(jsonResponse(LINES));
    expect(await screen.findByText('demo-line')).toBeTruthy();
    expect(screen.getByText('在线')).toBeTruthy();
    expect(screen.getAllByText('demo-model-v2').length).toBeGreaterThan(0);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the empty state without inventing a line', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': { reachable: true, lines: [] },
    });
    renderModels();
    expect(await screen.findByText('配置中没有模型线')).toBeTruthy();
    expect(screen.queryByText('demo-line')).toBeNull();
    expect(screen.queryByRole('button', { name: '切换模型' })).toBeNull();
  });

  it('renders a list failure as an error and recovers on retry', async () => {
    let failing = true;
    mockFetch({
      ...baseRoutes(),
      'GET /api/inference/lines': {
        handler: () =>
          failing
            ? jsonResponse({ error: { code: 'internal_error', message: '读取模型线失败。' } }, 500)
            : jsonResponse(LINES),
      },
    });
    renderModels();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载模型线');
    expect(screen.queryByText('配置中没有模型线')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('demo-line')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('disables switch and reload while the gateway is unreachable, and says why', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/inference/lines': { reachable: false, lines: [LINE] },
    });
    renderModels();
    await screen.findByText('推理网关当前不可达');
    const switchButton = screen.getByRole('button', { name: '切换模型' });
    expect(switchButton).toHaveProperty('disabled', true);
    expect(switchButton.getAttribute('title')).toBe('推理网关不可达');
    expect(screen.getByRole('button', { name: '重载' })).toHaveProperty('disabled', true);
  });
});

describe('ModelsPage switch flow', () => {
  it('shows the four busy steps and blocks Escape and the overlay until the request settles', async () => {
    const held = deferred<Response>();
    mockFetch({
      ...baseRoutes(),
      'POST /api/inference/lines/demo-line/switch': { handler: () => held.promise },
    });
    renderModels();
    await openSwitchAndPick();

    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('正在切换模型…')).toBeTruthy();
    const steps = within(dialog)
      .getAllByRole('listitem')
      .map((item) => item.textContent);
    expect(steps).toEqual(['写入指针', '重载服务', '预热模型', '校验 /v1/models']);
    expect(within(dialog).getByRole('button', { name: '确认切换' })).toHaveProperty(
      'disabled',
      true,
    );

    fireEvent.keyDown(document, { key: 'Escape' });
    fireEvent.mouseDown(document.querySelector('.ds-overlay') as Element);
    expect(screen.getByRole('dialog')).toBeTruthy();

    held.resolve(jsonResponse({ ok: true, model: 'demo-model-v2' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    // Success is reported only after the server answered.
    expect(screen.getByText('模型切换请求已提交，正在重载。')).toBeTruthy();
    expect(lastRequestBody('POST /api/inference/lines/demo-line/switch')).toEqual({
      candidate: 'ckpt-1',
    });
  });

  it('keeps the dialog open on failure and names the model the server rolled back to', async () => {
    mockFetch({
      ...baseRoutes(),
      'POST /api/inference/lines/demo-line/switch': {
        status: 500,
        body: {
          error: {
            code: 'engine_failed',
            message: '新检查点预热失败。',
            hint: '检查 GPU 显存与模型目录。',
          },
          rolled_back: true,
          previous: {
            model: 'demo-model-v1',
            sha: 'b'.repeat(64),
            ckpt_path: 'work/runs/run-1/ckpt',
          },
        },
      },
    });
    renderModels();
    await openSwitchAndPick();

    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('切换失败');
    expect(within(dialog).getByText('新检查点预热失败。')).toBeTruthy();
    expect(within(dialog).getByText('检查 GPU 显存与模型目录。')).toBeTruthy();
    expect(within(dialog).getByText(/已回滚到上一模型/)).toBeTruthy();
    expect(within(dialog).getByText(/demo-model-v1/)).toBeTruthy();
    expect(within(dialog).getByText(new RegExp('b'.repeat(12)))).toBeTruthy();

    // No success toast, and the dialog is still open for a retry.
    expect(screen.queryByText('模型切换请求已提交，正在重载。')).toBeNull();
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(within(dialog).getByRole('button', { name: '确认切换' })).toHaveProperty(
      'disabled',
      false,
    );
  });

  it('shows the failure without a rollback claim when the server did not roll back', async () => {
    mockFetch({
      ...baseRoutes(),
      'POST /api/inference/lines/demo-line/switch': {
        status: 503,
        body: {
          error: { code: 'line_unavailable', message: '该模型线暂不可用。' },
          rolled_back: false,
        },
      },
    });
    renderModels();
    await openSwitchAndPick();
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('切换失败');
    expect(within(dialog).queryByText(/已回滚到上一模型/)).toBeNull();
    expect(screen.queryByText('模型切换请求已提交，正在重载。')).toBeNull();
  });

  it('reports a reload failure inside the confirm dialog instead of closing it', async () => {
    mockFetch({
      ...baseRoutes(),
      'POST /api/inference/lines/demo-line/reload': {
        status: 500,
        body: { error: { code: 'engine_failed', message: '重载超时。' } },
      },
    });
    renderModels();
    fireEvent.click(await screen.findByRole('button', { name: '重载' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(within(dialog).getByRole('button', { name: '重载' }));
    await within(dialog).findByText('重载超时。');
    expect(screen.queryByText('已提交重载请求。')).toBeNull();
    expect(fetchCount('POST /api/inference/lines/demo-line/reload')).toBe(1);
  });
});
