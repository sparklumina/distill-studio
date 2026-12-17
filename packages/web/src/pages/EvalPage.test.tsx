// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { EvalPage } from './EvalPage';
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

const ITERATIONS = [
  { run_id: 'run-1', label: '第 1 轮', index: 0, verdict: 'fail' },
  { run_id: 'run-2', label: '第 2 轮', index: 1, verdict: 'pass', is_current: true },
];

const EVALS = {
  runs: [
    {
      run_id: 'run-2',
      status: 'succeeded',
      verdict: 'pass',
      completed_at: '2026-12-16T09:00:00Z',
      suites: ['nlu'],
      pass_rate: 0.94,
      gates_passed: 2,
      gates_total: 2,
      comparable: true,
      baseline_run_id: 'run-1',
    },
    {
      run_id: 'run-1',
      status: 'succeeded',
      verdict: 'fail',
      completed_at: '2026-12-15T09:00:00Z',
      suites: ['nlu'],
      pass_rate: 0.8,
      gates_passed: 0,
      gates_total: 1,
      comparable: true,
      baseline_run_id: null,
    },
  ],
};

const BOARD = {
  metrics: [
    { id: 'accuracy', label: '准确率', unit: 'ratio' },
    { id: 'f1', label: 'F1', unit: 'ratio' },
  ],
  baseline: { run_id: 'run-1' },
  iterations: ITERATIONS,
  series: {
    accuracy: [
      { run_id: 'run-1', value: 0.8, percent: 80, measured: true, comparable: true },
      { run_id: 'run-2', value: 0.94, percent: 94, measured: true, comparable: true },
    ],
    f1: [
      { run_id: 'run-1', value: 0.7, percent: 70, measured: true, comparable: true },
      { run_id: 'run-2', value: null, percent: null, measured: false, comparable: true },
    ],
  },
  comparability_note: '两轮使用同一评测集。',
};

function detail(overrides: Record<string, unknown> = {}) {
  return {
    run_id: 'run-2',
    status: 'succeeded',
    verdict: 'pass',
    verdict_reason: '所有阻断门禁通过。',
    baseline_run_id: 'run-1',
    comparable: true,
    delta_pp: 1.4,
    completed_at: '2026-12-16T09:00:00Z',
    suites: [{ id: 'nlu', label: '意图识别', total: 100, passed: 94, rate: 0.94 }],
    gates: [
      {
        id: 'accuracy',
        label: '意图准确率',
        metric: 'accuracy',
        group: '阻断',
        rate: 0.94,
        measured: true,
        status: 'pass',
        delta_pp: 1.4,
        comparable: true,
        threshold: { op: '>=', value: 0.9 },
      },
    ],
    failure_summary: { total: 6, by_suite: [{ suite: 'nlu', failed: 6 }] },
    failures: { total: 0, offset: 0, limit: 20, items: [] },
    ...overrides,
  };
}

function renderEval(path = '/eval') {
  return renderWithProviders(
    <>
      <EvalPage />
      <LocationProbe />
    </>,
    path,
  );
}

function baseRoutes() {
  return {
    'GET /api/meta': META,
    'GET /api/eval/runs': EVALS,
    'GET /api/board': BOARD,
    'GET /api/eval/runs/run-2': detail(),
    'GET /api/eval/runs/run-1': detail({
      run_id: 'run-1',
      verdict: 'fail',
      verdict_reason: '准确率低于门槛。',
      delta_pp: null,
      completed_at: '2026-12-15T09:00:00Z',
    }),
    'GET /api/eval/runs/run-2/failures': {
      total: 1,
      offset: 0,
      limit: 20,
      items: [
        {
          id: 'f-1',
          suite: 'nlu',
          input: { text: '明天会下雨吗' },
          predicted: 'weather',
          reference: 'weather',
          reason: '标签不匹配',
          status: 'fail',
          row: 12,
        },
      ],
    },
  };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('EvalPage states', () => {
  it('shows a busy panel while loading, then gates and the conclusion', async () => {
    const held = deferred<Response>();
    mockFetch({ ...baseRoutes(), 'GET /api/eval/runs': { handler: () => held.promise } });

    const view = renderEval();
    expect(view.container.querySelector('[aria-busy="true"]')).toBeTruthy();
    expect(
      screen.getAllByRole('status').some((node) => node.textContent === '评测记录加载中…'),
    ).toBe(true);
    expect(screen.queryByText('还没有评测记录')).toBeNull();

    held.resolve(jsonResponse(EVALS));
    expect((await screen.findAllByText('门禁通过')).length).toBeGreaterThan(0);
    expect(screen.getAllByText('所有阻断门禁通过。').length).toBeGreaterThan(0);
    expect(screen.getAllByText('意图识别').length).toBeGreaterThan(0);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the empty state without inventing eval rows', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/eval/runs': { runs: [] },
      'GET /api/board': { metrics: [], baseline: null, iterations: [], series: {} },
    });
    renderEval();
    expect(await screen.findByText('还没有评测记录')).toBeTruthy();
    expect(screen.getByRole('link', { name: '去训练' })).toBeTruthy();
    expect(screen.queryByText('门禁明细')).toBeNull();
    expect(fetchCount('GET /api/eval/runs/run-2')).toBe(0);
  });

  it('renders a list failure as an error and recovers on retry', async () => {
    let failing = true;
    mockFetch({
      ...baseRoutes(),
      'GET /api/eval/runs': {
        handler: () =>
          failing
            ? jsonResponse(
                { error: { code: 'internal_error', message: '读取评测记录失败。' } },
                500,
              )
            : jsonResponse(EVALS),
      },
    });
    renderEval();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载评测记录');
    expect(screen.queryByText('还没有评测记录')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect((await screen.findAllByText('门禁通过')).length).toBeGreaterThan(0);
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('labels each suite with its pass count and rate from the server payload', async () => {
    mockFetch({
      ...baseRoutes(),
      'GET /api/eval/runs/run-2': detail({
        suites: [{ id: 'nlu', name: '意图识别', total: 100, passed: 94, failed: 6 }],
      }),
    });
    renderEval('/eval?run=run-2');
    const chip = await screen.findByRole('button', { name: '意图识别 · 94/100 通过 · 94.0%' });
    // Suite chips opt out of the 220px badge cap so the rate stays visible.
    expect(chip.getAttribute('data-wrap')).toBe('true');
    expect(chip.textContent).toContain('94.0%');
    expect(screen.queryByText(/意图识别 · 未测/)).toBeNull();
  });

  it('opens the failure drawer and lists failed samples without inventing any', async () => {
    mockFetch(baseRoutes());
    renderEval('/eval?run=run-2');
    expect((await screen.findAllByText('门禁通过')).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole('button', { name: '失败样例' }));
    expect(await screen.findByText('标签不匹配')).toBeTruthy();
    expect(screen.getByText('明天会下雨吗')).toBeTruthy();
    expect(screen.getByRole('dialog')).toBeTruthy();
    expect(fetchCount('GET /api/eval/runs/run-2/failures')).toBe(1);
  });
});

describe('EvalPage URL state', () => {
  it('reads the run from the URL and writes the fallback run back', async () => {
    mockFetch(baseRoutes());
    renderEval('/eval');
    expect((await screen.findAllByText('门禁通过')).length).toBeGreaterThan(0);
    await waitFor(() => expect(currentParams().get('run')).toBe('run-2'));
    expect(fetchCount('GET /api/eval/runs/run-2')).toBeGreaterThan(0);
  });

  it('switches iterations through the bar and updates the URL', async () => {
    mockFetch(baseRoutes());
    renderEval('/eval?run=run-2');
    const tabs = await screen.findAllByRole('tab');
    fireEvent.click(tabs[0]);
    await waitFor(() => expect(currentParams().get('run')).toBe('run-1'));
    expect((await screen.findAllByText('准确率低于门槛。')).length).toBeGreaterThan(0);
    expect(fetchCount('GET /api/eval/runs/run-1')).toBeGreaterThan(0);
  });

  it('opens the failed-sample drawer from ?sample=1&suite=', async () => {
    mockFetch(baseRoutes());
    renderEval('/eval?run=run-2&sample=1&suite=nlu');
    const dialog = await screen.findByRole('dialog', { name: /失败样例 · nlu/ });
    expect(dialog.textContent).toContain('只列出服务端标记为失败的样例');
    expect(await screen.findByText('标签不匹配')).toBeTruthy();
  });

  it('switches the compared metric without reloading the page', async () => {
    mockFetch(baseRoutes());
    const view = renderEval('/eval?run=run-2');
    expect((await screen.findAllByText('门禁通过')).length).toBeGreaterThan(0);
    const select = (await screen.findByLabelText('指标')) as HTMLSelectElement;
    const plot = await waitFor(() => view.container.querySelector('.ds-chart-wrap'));
    expect(plot?.getAttribute('aria-label')).toContain('准确率');
    expect(plot?.getAttribute('aria-label')).toContain('共 2 个 run');

    fireEvent.change(select, { target: { value: 'f1' } });
    await waitFor(() =>
      expect(view.container.querySelector('.ds-chart-wrap')?.getAttribute('aria-label')).toContain(
        'F1',
      ),
    );
    // Unmeasured points stay unmeasured after the switch.
    fireEvent.click(screen.getByRole('button', { name: '查看数据表' }));
    expect(screen.getAllByText('未测').length).toBeGreaterThan(0);
    expect(currentParams().get('run')).toBe('run-2');
  });
});
