// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { ReportsPage } from './ReportsPage';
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

const LIST = {
  reports: [
    {
      id: 'rep-2',
      run_id: 'run-2',
      title: '第 2 轮报告',
      verdict: 'pass',
      status: 'succeeded',
      created_at: '2026-12-16T09:10:00Z',
    },
    {
      id: 'rep-1',
      run_id: 'run-1',
      title: '第 1 轮报告',
      verdict: 'fail',
      status: 'succeeded',
      created_at: '2026-12-15T09:10:00Z',
    },
  ],
};

function report(overrides: Record<string, unknown> = {}) {
  return {
    id: 'rep-2',
    run_id: 'run-2',
    title: '第 2 轮报告',
    verdict: 'pass',
    status: 'succeeded',
    created_at: '2026-12-16T09:10:00Z',
    numbers: [
      { id: 'accuracy', label: '准确率', value: 0.94, unit: '', delta_pp: 1.4 },
      { id: 'latency', label: 'p95 延迟', value: 12.5, unit: 'ms' },
    ],
    markdown: '# 第 2 轮报告\n\n所有阻断门禁通过。',
    links: [
      { label: '运行日志', href: '/train?run=run-2' },
      { label: '外部说明', href: 'https://example.com/report' },
      { label: '坏链接', href: 'javascript:alert(1)' },
    ],
    ...overrides,
  };
}

function renderReports(path = '/reports') {
  return renderWithProviders(
    <>
      <ReportsPage />
      <LocationProbe />
    </>,
    path,
  );
}

function baseRoutes() {
  return {
    'GET /api/meta': META,
    'GET /api/reports': LIST,
    'GET /api/reports/rep-2': report(),
    'GET /api/reports/rep-1': report({
      id: 'rep-1',
      run_id: 'run-1',
      title: '第 1 轮报告',
      verdict: 'fail',
      numbers: [],
      markdown: '',
    }),
  };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('ReportsPage states', () => {
  it('shows a busy panel while loading, then the report body and numbers', async () => {
    const held = deferred<Response>();
    mockFetch({ ...baseRoutes(), 'GET /api/reports': { handler: () => held.promise } });

    const view = renderReports();
    expect(view.container.querySelector('[aria-busy="true"]')).toBeTruthy();
    expect(
      screen.getAllByRole('status').some((node) => node.textContent === '报告列表加载中…'),
    ).toBe(true);
    expect(screen.queryByText('还没有报告')).toBeNull();

    held.resolve(jsonResponse(LIST));
    expect(await screen.findByText('所有阻断门禁通过。')).toBeTruthy();
    expect(screen.getByText('准确率')).toBeTruthy();
    expect(screen.getByText('12.5')).toBeTruthy();
    expect(screen.getByText('2 份报告')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the empty state without inventing a report', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/reports': { reports: [] },
    });
    renderReports();
    expect(await screen.findByText('还没有报告')).toBeTruthy();
    expect(screen.getByRole('link', { name: '查看运行' })).toBeTruthy();
    expect(screen.queryByText('全部报告')).toBeNull();
    expect(fetchCount('GET /api/reports/rep-2')).toBe(0);
  });

  it('renders a list failure as an error and recovers on retry', async () => {
    let failing = true;
    mockFetch({
      ...baseRoutes(),
      'GET /api/reports': {
        handler: () =>
          failing
            ? jsonResponse(
                { error: { code: 'internal_error', message: '读取报告列表失败。' } },
                500,
              )
            : jsonResponse(LIST),
      },
    });
    renderReports();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载报告列表');
    expect(screen.queryByText('还没有报告')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('所有阻断门禁通过。')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('warns instead of fabricating a body when the markdown is empty', async () => {
    mockFetch(baseRoutes());
    renderReports('/reports?id=rep-1');
    expect(await screen.findByText('报告将在 gate 阶段完成后生成')).toBeTruthy();
    const download = screen.getByRole('button', { name: '下载 .md' });
    expect(download).toHaveProperty('disabled', true);
    expect(download.getAttribute('title')).toBe('报告将在 gate 阶段完成后生成');
  });

  it('switches between the formatted report and its markdown source', async () => {
    mockFetch(baseRoutes());
    const view = renderReports('/reports?id=rep-2');
    expect(await screen.findByText('所有阻断门禁通过。')).toBeTruthy();
    expect(view.container.querySelector('.ds-codeblock')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Markdown 源码' }));
    const source = view.container.querySelector('.ds-codeblock')?.textContent ?? '';
    expect(source).toContain('# 第 2 轮报告');
    expect(source).toContain('所有阻断门禁通过。');

    fireEvent.click(screen.getByRole('button', { name: 'Formatted' }));
    expect(await screen.findByText('所有阻断门禁通过。')).toBeTruthy();
  });

  it('explains an unknown report id and falls back to the list', async () => {
    mockFetch(baseRoutes());
    renderReports('/reports?id=rep-missing');
    expect(await screen.findByText('未找到该记录，已回到列表')).toBeTruthy();
    // The address is left alone so the user can correct it.
    expect(currentParams().get('id')).toBe('rep-missing');
    expect(await screen.findByText('所有阻断门禁通过。')).toBeTruthy();
    expect(screen.queryByText(/Report .* does not exist/)).toBeNull();
  });

  it('drops unsafe report links but keeps site and https links', async () => {
    mockFetch(baseRoutes());
    renderReports('/reports?report=rep-2');
    expect(await screen.findByRole('link', { name: '运行日志' })).toBeTruthy();
    expect(screen.getByRole('link', { name: /外部说明/ })).toBeTruthy();
    expect(screen.queryByText('坏链接')).toBeNull();
    expect(screen.queryByRole('link', { name: /坏链接/ })).toBeNull();
  });
});

describe('ReportsPage URL state', () => {
  it('reads the report id from the URL and writes it back when missing', async () => {
    mockFetch(baseRoutes());
    renderReports('/reports');
    await waitFor(() => expect(currentParams().get('id')).toBe('rep-2'));
    await waitFor(() => expect(fetchCount('GET /api/reports/rep-2')).toBe(1));
  });

  it('keeps the canonical id parameter and rewrites the legacy spelling', async () => {
    mockFetch(baseRoutes());
    renderReports('/reports?id=rep-1');
    await waitFor(() => expect(fetchCount('GET /api/reports/rep-1')).toBe(1));
    expect(currentParams().get('id')).toBe('rep-1');
    expect(currentParams().get('report')).toBeNull();

    cleanup();
    renderReports('/reports?report=rep-1');
    await waitFor(() => expect(currentParams().get('id')).toBe('rep-1'));
    expect(currentParams().get('report')).toBeNull();
  });

  it('selects another report from the list', async () => {
    mockFetch(baseRoutes());
    renderReports('/reports?id=rep-2');
    const button = await screen.findByRole('button', { name: /第 1 轮报告/ });
    fireEvent.click(button);
    await waitFor(() => expect(currentParams().get('id')).toBe('rep-1'));
    expect(await screen.findByText('报告将在 gate 阶段完成后生成')).toBeTruthy();
  });
});

describe('ReportsPage reading aids', () => {
  it('builds a table of contents that links to the rendered headings', async () => {
    mockFetch({
      ...baseRoutes(),
      'GET /api/reports/rep-2': report({
        markdown: '# 总览\n\n通过。\n\n## 结论\n\n全部通过。\n\n### 细节\n\n更多。',
      }),
    });
    renderReports();
    const toc = await screen.findByRole('navigation', { name: '报告目录' });
    expect(toc.textContent).toContain('结论');
    expect(toc.textContent).toContain('细节');
    const link = within(toc).getByRole('link', { name: '结论' });
    const href = link.getAttribute('href') ?? '';
    expect(href.startsWith('#md-h-')).toBe(true);
    expect(document.getElementById(href.slice(1))?.textContent).toBe('结论');
  });

  it('prints the report and picks another one from the narrow-screen select', async () => {
    const print = vi.fn();
    vi.stubGlobal('print', print);
    mockFetch(baseRoutes());
    renderReports();
    fireEvent.click(await screen.findByRole('button', { name: '打印 / PDF' }));
    expect(print).toHaveBeenCalledTimes(1);

    const picker = screen.getByLabelText('选择报告') as HTMLSelectElement;
    fireEvent.change(picker, { target: { value: 'rep-1' } });
    await waitFor(() => expect(currentParams().get('id')).toBe('rep-1'));
  });

  it('shows known report metrics with Chinese labels', async () => {
    mockFetch({
      ...baseRoutes(),
      'GET /api/reports/rep-2': report({
        numbers: [{ id: 'pass_rate', value: 0.9 }],
      }),
    });
    renderReports();
    expect(await screen.findByText('通过率')).toBeTruthy();
  });
});
