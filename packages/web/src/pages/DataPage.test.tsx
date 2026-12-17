// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { DataPage } from './DataPage';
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

const V1 = {
  id: 'dv-1',
  name: 'seed-v1',
  sha: 'a'.repeat(64),
  created_at: '2026-12-15T08:00:00Z',
  source: { type: 'template' },
  counts: { train: 900, heldout: 100 },
  train_count: 900,
  heldout_count: 100,
};
const V2 = {
  id: 'dv-2',
  name: 'seed-v2',
  sha: 'b'.repeat(64),
  created_at: '2026-12-16T08:00:00Z',
  source: { type: 'upload' },
  counts: { train: 1200, heldout: 200 },
  train_count: 1200,
  heldout_count: 200,
};

function detail(version: typeof V1 | typeof V2, overrides: Record<string, unknown> = {}) {
  return {
    ...version,
    parent_id: null,
    frozen: true,
    format: 'jsonl',
    path: 'work/data/seed.jsonl',
    guards: [
      { id: 'schema', label: '字段结构', status: 'pass', value: 'ok', threshold: 'required' },
    ],
    ...overrides,
  };
}

function samplesPayload(overrides: Record<string, unknown> = {}) {
  return {
    total: 1,
    offset: 0,
    limit: 20,
    split: 'train',
    samples: [{ row: 1, raw: { input: '帮我查天气', label: 'weather' }, meta: { split: 'train' } }],
    ...overrides,
  };
}

function diffPayload(overrides: Record<string, unknown> = {}) {
  return {
    base: { id: 'dv-2', sha: V2.sha },
    against: { id: 'dv-1', sha: V1.sha },
    counts: { train: { a: 900, b: 1200, delta: 300 } },
    guards: { added: [], removed: [], changed: [] },
    meta: {
      sha_changed: true,
      source_changed: true,
      time: { a: V1.created_at, b: V2.created_at },
    },
    samples: {
      added_count: 0,
      removed_count: 0,
      changed_count: 0,
      added: [],
      removed: [],
      changed: [],
      truncated: false,
    },
    ...overrides,
  };
}

function renderData(path = '/data') {
  return renderWithProviders(
    <>
      <DataPage />
      <LocationProbe />
    </>,
    path,
  );
}

function fullRoutes() {
  return {
    'GET /api/meta': META,
    'GET /api/data/versions': { versions: [V1, V2] },
    'GET /api/data/versions/dv-1': detail(V1),
    'GET /api/data/versions/dv-2': detail(V2),
    'GET /api/data/versions/dv-1/samples': samplesPayload(),
    'GET /api/data/versions/dv-2/samples': samplesPayload(),
    'GET /api/data/versions/dv-2/diff': diffPayload(),
  };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('DataPage states', () => {
  it('shows a busy panel while the version list loads, then the selected version', async () => {
    const held = deferred<Response>();
    mockFetch({
      'GET /api/meta': META,
      'GET /api/data/versions': { handler: () => held.promise },
      'GET /api/data/versions/dv-1': detail(V1),
      'GET /api/data/versions/dv-1/samples': samplesPayload(),
    });

    const view = renderData();
    expect(view.container.querySelector('[aria-busy="true"]')).toBeTruthy();
    expect(
      screen.getAllByRole('status').some((node) => node.textContent === '数据版本加载中…'),
    ).toBe(true);
    expect(screen.queryByText('还没有数据版本')).toBeNull();

    held.resolve(jsonResponse({ versions: [V1, V2] }));
    expect(await screen.findByText('seed-v1')).toBeTruthy();
    expect(await screen.findByText('帮我查天气')).toBeTruthy();
    expect(screen.getByText('2 个版本')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('shows the empty state without inventing versions or samples', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/data/versions': { versions: [] },
    });

    renderData();
    expect(await screen.findByText('还没有数据版本')).toBeTruthy();
    expect(screen.getByRole('link', { name: '打开导入向导' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /seed-v/ })).toBeNull();
    expect(screen.queryByLabelText('样例预览')).toBeNull();
    expect(fetchCount('GET /api/data/versions/dv-1')).toBe(0);
  });

  it('renders a list failure as an error, never as empty, and retries successfully', async () => {
    let failing = true;
    mockFetch({
      'GET /api/meta': META,
      'GET /api/data/versions': {
        handler: () =>
          failing
            ? jsonResponse(
                { error: { code: 'internal_error', message: '读取数据版本失败。' } },
                500,
              )
            : jsonResponse({ versions: [V1] }),
      },
      'GET /api/data/versions/dv-1': detail(V1),
      'GET /api/data/versions/dv-1/samples': samplesPayload(),
    });

    renderData();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载数据版本');
    expect(alert.textContent).toContain('读取数据版本失败。');
    expect(screen.queryByText('还没有数据版本')).toBeNull();

    failing = false;
    fireEvent.click(screen.getByRole('button', { name: '重试' }));
    expect(await screen.findByText('seed-v1')).toBeTruthy();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(fetchCount('GET /api/data/versions')).toBeGreaterThanOrEqual(2);
  });

  it('shows an empty sample split without a fabricated preview', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/data/versions': { versions: [V1] },
      'GET /api/data/versions/dv-1': detail(V1),
      'GET /api/data/versions/dv-1/samples': samplesPayload({ total: 0, samples: [] }),
    });

    renderData();
    expect(await screen.findByText('该分片没有样例')).toBeTruthy();
    expect(screen.queryByLabelText('样例预览')).toBeNull();
  });
  it('orders the guard columns as 校验项 / 结果 / 门槛 / 状态 / 说明', async () => {
    mockFetch({
      ...fullRoutes(),
      'GET /api/data/versions/dv-1': detail(V1, {
        guards: [
          {
            id: 'schema',
            label: '字段结构',
            status: 'pass',
            value: 'ok',
            threshold: 'required',
            message: '全部字段齐全',
          },
        ],
      }),
    });
    renderData('/data?sel=dv-1');
    const headers = (await screen.findAllByRole('columnheader')).map((node) => node.textContent);
    expect(headers).toEqual(['校验项', '结果', '门槛', '状态', '说明']);
    expect(screen.getByText('全部字段齐全')).toBeTruthy();
  });
});

describe('DataPage URL state', () => {
  it('reads sel and against from the URL and shows that comparison', async () => {
    mockFetch(fullRoutes());
    renderData('/data?sel=dv-2&against=dv-1');

    expect((await screen.findAllByText('seed-v2')).length).toBeGreaterThan(0);
    await waitFor(() => expect(fetchCount('GET /api/data/versions/dv-2/diff')).toBe(1));
    expect((await screen.findAllByText('训练集')).length).toBeGreaterThan(0);
    expect(screen.getByText('↑ +300')).toBeTruthy();
    for (const label of ['评测集', '全量', '已去重']) {
      expect(screen.getAllByText(label).length).toBeGreaterThan(0);
    }
    expect(currentParams().get('sel')).toBe('dv-2');
    expect(currentParams().get('against')).toBe('dv-1');
    await waitFor(() => expect(currentParams().get('view')).toBe('compare'));
  });

  it('switches between the version list and the comparison view', async () => {
    mockFetch(fullRoutes());
    renderData('/data');
    expect(await screen.findByText('seed-v1')).toBeTruthy();
    expect(screen.queryByLabelText('基准版本')).toBeNull();

    fireEvent.click(screen.getByRole('tab', { name: '版本对比' }));
    await waitFor(() => expect(currentParams().get('view')).toBe('compare'));
    expect(await screen.findByLabelText('基准版本')).toBeTruthy();
    expect(screen.getByLabelText('对比版本')).toBeTruthy();

    fireEvent.click(screen.getByRole('tab', { name: '版本列表' }));
    await waitFor(() => expect(currentParams().get('view')).toBe('versions'));
    expect(screen.queryByLabelText('基准版本')).toBeNull();
  });

  it('writes sel when another version is chosen and clears against', async () => {
    mockFetch(fullRoutes());
    renderData('/data?sel=dv-2&against=dv-1');
    const buttons = await screen.findAllByRole('button', { name: /seed-v/ });
    const older = buttons.find((button) => button.textContent?.includes('seed-v1'));
    fireEvent.click(older as HTMLElement);
    await waitFor(() => expect(currentParams().get('sel')).toBe('dv-1'));
    expect(currentParams().get('against')).toBeNull();
  });

  it('writes and clears against through the comparison select', async () => {
    mockFetch(fullRoutes());
    renderData('/data?sel=dv-2&view=compare');
    const select = (await screen.findByLabelText('对比版本')) as HTMLSelectElement;
    await waitFor(() => expect(select.value).toBe(''));
    fireEvent.change(select, { target: { value: 'dv-1' } });
    await waitFor(() => expect(currentParams().get('against')).toBe('dv-1'));
    expect(await screen.findByText('仅列出差异，不代表哪一版更好。')).toBeTruthy();
    fireEvent.change(select, { target: { value: '' } });
    await waitFor(() => expect(currentParams().get('against')).toBeNull());
  });

  it('never offers the selected version as its own comparison', async () => {
    mockFetch(fullRoutes());
    renderData('/data?sel=dv-2&view=compare');
    const select = (await screen.findByLabelText('对比版本')) as HTMLSelectElement;
    await waitFor(() =>
      expect(Array.from(select.options).map((option) => option.value)).toEqual([
        '',
        'dv-1',
        'dv-2',
      ]),
    );
    const baseOption = Array.from(select.options).find((option) => option.value === 'dv-2');
    expect(baseOption?.disabled).toBe(true);
    expect(baseOption?.textContent).toBe('seed-v2（当前基准）');
  });

  it('explains an unknown sel instead of rewriting it silently', async () => {
    mockFetch(fullRoutes());
    renderData('/data?sel=dv-missing');
    expect(await screen.findByText('未找到该数据版本，已展示第一个版本')).toBeTruthy();
    expect(currentParams().get('sel')).toBe('dv-missing');
    expect((await screen.findAllByText('seed-v1')).length).toBeGreaterThan(0);
  });

  it('opens the import drawer from the URL and freezes a validated version', async () => {
    mockFetch({
      ...fullRoutes(),
      'POST /api/data/validate': {
        valid: true,
        summary: { total: 2, errors: 0, warnings: 0 },
        issues: [],
        preview: [],
      },
      'POST /api/data/versions': {
        id: 'dv-3',
        name: 'imported-v1',
        sha: 'c'.repeat(64),
        created_at: '2026-12-17T08:00:00Z',
        frozen: true,
      },
    });
    renderData('/data?import=1');
    expect(await screen.findByRole('dialog', { name: '导入数据' })).toBeTruthy();
    expect(currentParams().get('import')).toBe('1');

    fireEvent.change(screen.getByLabelText('目录'), {
      target: { value: 'work/data/example.jsonl' },
    });
    fireEvent.change(screen.getByLabelText('版本名称'), {
      target: { value: 'imported-v1' },
    });
    fireEvent.click(screen.getByRole('button', { name: '校验数据' }));
    expect(await screen.findByText('校验通过')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: '生成数据版本' }));
    await waitFor(() => expect(fetchCount('POST /api/data/versions')).toBe(1));
    await waitFor(() => expect(currentParams().get('import')).toBeNull());
    await waitFor(() => expect(currentParams().get('sel')).toBe('dv-3'));
  });
});

describe('DataPage differences', () => {
  it('falls back to a factual identity card when the sample diff is missing', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/data/versions': { versions: [V1, V2] },
      'GET /api/data/versions/dv-2': detail(V2),
      'GET /api/data/versions/dv-2/samples': samplesPayload(),
      'GET /api/data/versions/dv-2/diff': diffPayload({ samples: undefined }),
    });
    renderData('/data?sel=dv-2&against=dv-1');
    expect(await screen.findByText('样本级差异未提供。')).toBeTruthy();
    expect(screen.queryByText('新增 0')).toBeNull();
  });

  it('shows a diff failure as an error instead of an empty result', async () => {
    mockFetch({
      'GET /api/meta': META,
      'GET /api/data/versions': { versions: [V1, V2] },
      'GET /api/data/versions/dv-2': detail(V2),
      'GET /api/data/versions/dv-2/samples': samplesPayload(),
      'GET /api/data/versions/dv-2/diff': {
        status: 500,
        body: { error: { code: 'internal_error', message: '差异计算失败。' } },
      },
    });
    renderData('/data?sel=dv-2&against=dv-1');
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toContain('无法加载版本差异');
    expect(alert.textContent).toContain('差异计算失败。');
    expect(screen.queryByText(/样本级差异未提供/)).toBeNull();
  });
});
