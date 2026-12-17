// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { OverviewPage } from './OverviewPage';
import {
  META,
  deferred,
  fetchCount,
  jsonResponse,
  mockFetch,
  renderWithProviders,
} from '../test/helpers';

const HEALTH = {
  status: 'ok',
  version: '0.0.1',
  config_valid: true,
  work_root: { path: 'work', writable: true },
  gateway: { reachable: true, lines_online: 1, lines_total: 1 },
};

const VERSION = {
  id: 'dv-2',
  name: 'toy-nlu-v2',
  sha: 'a'.repeat(64),
  created_at: '2026-12-16T08:00:00Z',
  source: { type: 'template' },
  counts: { train: 1200, heldout: 200 },
  train_count: 1200,
  heldout_count: 200,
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
  data_version: 'dv-2',
  current_stage: null,
};

function overview(overrides: Record<string, unknown> = {}) {
  return {
    project: { name: 'demo-project' },
    latest_data_version: VERSION,
    data_versions_count: 2,
    latest_run: RUN,
    next_action: null,
    recent_runs: [RUN],
    recent_versions: [VERSION],
    conclusion: { baseline_run_id: 'run-20261215-01', delta_pp: 1.5, comparable: true },
    generated_at: '2026-12-16T09:05:00Z',
    ...overrides,
  };
}

function renderOverview() {
  return renderWithProviders(<OverviewPage />, '/');
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('OverviewPage', () => {
  it('shows a busy panel while the overview is loading, then the success content', async () => {
    const held = deferred<Response>();
    mockFetch({
      'GET /api/meta': META,
      'GET /api/health': HEALTH,
      'GET /api/overview': { handler: () => held.promise },
    });

    const view = renderOverview();
    const busy = view.container.querySelector('[aria-busy="true"]');
    expect(busy).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe('概览加载中…');
    expect(screen.queryByText('数据版本')).toBeNull();

    held.resolve(jsonResponse(overview()));
    expect((await screen.findAllByText('toy-nlu-v2')).length).toBeGreaterThan(0);
    expect(screen.getAllByText('run-20261216-01').length).toBeGreaterThan(0);
    expect(screen.getByText('最近一轮已通过门禁')).toBeTruthy();
    expect(screen.getByText('最近运行')).toBeTruthy();
    expect(screen.getByText('环境与连接')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the empty state without inventing runs or versions', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/health': HEALTH,
      'GET /api/overview': overview({
        latest_data_version: null,
        data_versions_count: 0,
        latest_run: null,
        recent_runs: [],
        recent_versions: [],
        conclusion: {},
      }),
    });

    renderOverview();
    expect(await screen.findByText('还没有运行记录。导入数据后即可开始第一轮。')).toBeTruthy();
    expect(screen.getByText('还没有数据版本。')).toBeTruthy();
    expect(screen.getByText('导入第一份数据')).toBeTruthy();
    // Header row plus the explicit empty row; nothing is made up.
    expect(screen.getAllByRole('row')).toHaveLength(2);
    expect(screen.queryByText('toy-nlu-v2')).toBeNull();
  });

  it('renders a load failure as an error, never as empty, and retries successfully', async () => {
    let failing = true;
    mockFetch({
      'GET /api/meta': META,
      'GET /api/health': HEALTH,
      'GET /api/overview': {
        handler: () =>
          failing
            ? jsonResponse(
                {
                  error: {
                    code: 'internal_error',
                    message: '概览读取失败。',
                    hint: '检查 Studio 服务日志。',
                  },
                },
                500,
              )
            : jsonResponse(overview()),
      },
    });

    renderOverview();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载概览');
    expect(alert.textContent).toContain('概览读取失败。');
    expect(screen.queryByText('还没有项目概览')).toBeNull();
    expect(screen.queryByText('还没有运行记录。')).toBeNull();
    expect(screen.queryByText('还没有数据版本。')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect((await screen.findAllByText('toy-nlu-v2')).length).toBeGreaterThan(0);
    expect(screen.queryByRole('alert')).toBeNull();
    expect(fetchCount('GET /api/overview')).toBeGreaterThanOrEqual(2);
  });
});

describe('OverviewPage review details', () => {
  it('reads the KPI set, environment facts and the latest three data versions', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/health': HEALTH,
      'GET /api/overview': overview({
        health: { device: 'mock', disk_free_bytes: 10 * 1024 ** 3, providers_count: 2 },
        recent_versions: [
          VERSION,
          { ...VERSION, id: 'dv-1', name: 'toy-nlu-v1' },
          { ...VERSION, id: 'dv-0', name: 'toy-nlu-v0' },
          { ...VERSION, id: 'dv-x', name: 'toy-nlu-x' },
        ],
      }),
      'GET /api/eval/runs': {
        runs: [
          {
            run_id: RUN.id,
            status: 'succeeded',
            verdict: 'pass',
            completed_at: '2026-12-16T09:02:00Z',
            suites: [],
            pass_rate: 0.9,
            gates_passed: 4,
            gates_total: 5,
            comparable: true,
            baseline_run_id: null,
          },
        ],
      },
    });
    renderOverview();

    expect(await screen.findByText('最新数据版本')).toBeTruthy();
    expect(screen.getAllByText('门禁通过').length).toBeGreaterThan(0);
    expect(screen.getByText('4/5')).toBeTruthy();
    expect(screen.getByText('通过率 90.0%')).toBeTruthy();
    expect(screen.getByText('当前服务线')).toBeTruthy();
    expect(screen.getByText('1/1')).toBeTruthy();

    expect(screen.getByText('mock 适配器')).toBeTruthy();
    expect(screen.getByText('10.0 GB')).toBeTruthy();
    expect(screen.getByText('2 个')).toBeTruthy();
    expect(screen.getByRole('link', { name: '进入训练监控' })).toBeTruthy();
    expect(screen.getByText('最多显示 3 个版本')).toBeTruthy();
    expect(screen.getAllByRole('link', { name: /toy-nlu-v/ })).toHaveLength(3);
    expect(screen.queryByText('toy-nlu-x')).toBeNull();
  });

  it('shows the server next action in product wording instead of English', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/health': HEALTH,
      'GET /api/overview': overview({
        next_action: {
          id: 'open_playground',
          title: 'Try the served model',
          reason: 'The latest evaluation passed its gates.',
          target: '/playground',
          label: 'Open Playground',
        },
      }),
    });
    renderOverview();
    expect(await screen.findByText('试用当前模型线')).toBeTruthy();
    expect(screen.getByText('打开试跑')).toBeTruthy();
    expect(screen.queryByText('Try the served model')).toBeNull();
  });
});
