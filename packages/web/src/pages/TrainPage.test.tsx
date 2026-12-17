// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { TrainPage } from './TrainPage';
import {
  META,
  deferred,
  fetchCount,
  jsonResponse,
  mockFetch,
  renderWithProviders,
  LocationProbe,
  currentParams,
} from '../test/helpers';

const VERSION = {
  id: 'dv-1',
  name: 'seed-v1',
  sha: 'a'.repeat(64),
  created_at: '2026-12-15T08:00:00Z',
  source: { type: 'template' },
  counts: { train: 900, heldout: 100 },
  train_count: 900,
  heldout_count: 100,
};

const RUN = {
  id: 'run-20261216-01',
  status: 'succeeded',
  verdict: 'pass',
  started_at: '2026-12-16T09:00:00Z',
  finished_at: '2026-12-16T09:02:00Z',
  duration_s: 120,
  adapter: 'mock',
  preset: 'base-0.8b',
  data_version: 'dv-1',
  current_stage: null,
};

const DETAIL = {
  id: RUN.id,
  status: 'succeeded',
  verdict: 'pass',
  created_at: '2026-12-16T09:00:00Z',
  started_at: '2026-12-16T09:00:00Z',
  finished_at: '2026-12-16T09:02:00Z',
  duration_s: 120,
  run_sha: 'c'.repeat(64),
  data_version: { id: VERSION.id, name: VERSION.name, sha: VERSION.sha },
  training: { adapter: 'mock', preset: 'base-0.8b' },
  stages: [
    { id: 'prepare', label: '准备', status: 'succeeded' },
    { id: 'train', label: '训练', status: 'succeeded' },
  ],
  train: {
    step: 40,
    total_steps: 40,
    loss: [
      { step: 1, loss: 0.92 },
      { step: 40, loss: 0.21 },
    ],
    progress: 1,
    final_loss: 0.21,
    device: 'cpu',
  },
  artifacts: [],
  error: null,
  links: { eval: '/eval?run=run-20261216-01' },
};

function logsPayload(overrides: Record<string, unknown> = {}) {
  return {
    stage: 'train',
    lines: [
      { ts: '09:00:01', level: 'info', text: '开始训练' },
      { ts: '09:00:02', level: 'error', text: 'loss spiked' },
    ],
    truncated: true,
    available: true,
    ...overrides,
  };
}

const RUNS = { runs: [RUN] };

function renderTrain(path = '/train') {
  return renderWithProviders(
    <>
      <TrainPage />
      <LocationProbe />
    </>,
    path,
  );
}

function baseRoutes() {
  return {
    'GET /api/meta': META,
    'GET /api/runs': RUNS,
    'GET /api/data/versions': { versions: [VERSION] },
    'GET /api/runs/run-20261216-01': DETAIL,
    'GET /api/runs/run-20261216-01/logs': logsPayload(),
    'GET /api/runs/run-20261216-01/artifacts': { artifacts: [] },
  };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('TrainPage states', () => {
  it('shows a busy run list while loading, then the run and its detail', async () => {
    const held = deferred<Response>();
    const routes = baseRoutes();
    mockFetch({ ...routes, 'GET /api/runs': { handler: () => held.promise } });

    const view = renderTrain();
    expect(view.container.querySelector('[aria-busy="true"]')).toBeTruthy();
    expect(screen.queryByText('还没有运行记录')).toBeNull();

    held.resolve(jsonResponse(RUNS));
    expect(await screen.findByText('开始训练')).toBeTruthy();
    expect(await screen.findByText('0.210')).toBeTruthy();
    expect(screen.getAllByText('已完成').length).toBeGreaterThan(0);
    expect(screen.getByText('仅显示末尾 200 行。')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the empty list without inventing a run or a detail panel', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/runs': { runs: [] },
      'GET /api/data/versions': { versions: [VERSION] },
    });

    renderTrain();
    expect(await screen.findByText('还没有运行记录')).toBeTruthy();
    expect(screen.getByText('还没有可查看的运行')).toBeTruthy();
    expect(screen.queryByText(/Loss 曲线/)).toBeNull();
    expect(fetchCount('GET /api/runs/run-20261216-01')).toBe(0);
  });

  it('renders a run list failure as an error and recovers on retry', async () => {
    let failing = true;
    const routes = baseRoutes();
    mockFetch({
      ...routes,
      'GET /api/runs': {
        handler: () =>
          failing
            ? jsonResponse(
                { error: { code: 'internal_error', message: '读取运行记录失败。' } },
                500,
              )
            : jsonResponse(RUNS),
      },
    });

    renderTrain();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载运行记录');
    expect(alert.textContent).toContain('读取运行记录失败。');
    expect(screen.queryByText('还没有运行记录')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('开始训练')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows an empty log tail and an empty artifact table', async () => {
    mockFetch({
      ...baseRoutes(),
      'GET /api/runs/run-20261216-01/logs': logsPayload({ lines: [], available: false }),
    });
    renderTrain();
    expect(await screen.findByText('该阶段还没有日志文件。')).toBeTruthy();
    expect(screen.getByText('还没有产物。')).toBeTruthy();
    expect(screen.getByRole('log', { name: /阶段/ })).toBeTruthy();
  });
});

describe('TrainPage URL state', () => {
  it('reads the run id from the URL and keeps it there', async () => {
    mockFetch(baseRoutes());
    renderTrain('/train?run=run-20261216-01');
    expect(await screen.findByText('开始训练')).toBeTruthy();
    await waitFor(() => expect(currentParams().get('run')).toBe('run-20261216-01'));
    expect(fetchCount('GET /api/runs/run-20261216-01')).toBeGreaterThan(0);
  });

  it('writes the first run into the URL when none was given', async () => {
    mockFetch(baseRoutes());
    renderTrain('/train');
    await screen.findByText('开始训练');
    await waitFor(() => expect(currentParams().get('run')).toBe('run-20261216-01'));
    expect(fetchCount('GET /api/runs/run-20261216-01/logs')).toBeGreaterThan(0);
  });

  it('keeps an unknown run id in the URL and explains the fallback', async () => {
    mockFetch(baseRoutes());
    renderTrain('/train?run=run-missing');
    expect(await screen.findByText('未找到该运行')).toBeTruthy();
    expect(currentParams().get('run')).toBe('run-missing');
    expect(await screen.findByText('开始训练')).toBeTruthy();
  });

  it('opens the create dialog from ?new=1 and drops the one-shot parameter', async () => {
    mockFetch(baseRoutes());
    renderTrain('/train?new=1');
    const dialog = await screen.findByRole('dialog', { name: '新建运行' });
    expect(dialog.textContent).toContain('开始运行');
    await waitFor(() => expect(currentParams().get('new')).toBeNull());
  });
});
