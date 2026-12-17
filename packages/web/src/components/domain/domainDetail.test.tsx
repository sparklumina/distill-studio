// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ConfigFieldView } from './ConfigFieldView';
import { CopyButton, ShaToken } from './CopyButton';
import { DoctorList } from './DoctorList';
import { LogTail } from './LogTail';
import { NextActionCard } from './NextActionCard';
import { PathBreadcrumb } from './PathBreadcrumb';
import { ReportNumbers } from './ReportNumbers';
import { VersionDiffCard } from './VersionDiffCard';
import type { ConfigField, DataVersionLite, RunLogLine, VersionDiff } from '../../lib/types';

function wrap(ui: React.ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>);
}

const copyMock = vi.fn(async () => undefined);

beforeEach(() => {
  copyMock.mockClear();
  Object.defineProperty(navigator, 'clipboard', {
    value: { writeText: copyMock },
    configurable: true,
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('DoctorList', () => {
  it('renders one row per check with its status text and fix command', () => {
    const { container } = wrap(
      <DoctorList
        items={[
          { id: 'python', status: 'ok', detail: '3.11.9' },
          {
            id: 'gpu',
            status: 'warn',
            label: 'GPU 可用性',
            detail: '未检测到 GPU',
            fix: 'nvidia-smi',
          },
        ]}
      />,
    );
    expect(screen.getByText('python')).toBeTruthy();
    expect(screen.getByText('3.11.9')).toBeTruthy();
    expect(screen.getAllByText('GPU 可用性').length).toBe(2);
    // The row label doubles as the status text; the tone carries pass/warn.
    expect(container.querySelectorAll('.ds-status')[0].getAttribute('data-tone')).toBe('pass');
    expect(container.querySelectorAll('.ds-status')[1].getAttribute('data-tone')).toBe('warn');
    expect(screen.getByText('nvidia-smi')).toBeTruthy();
    expect(screen.getByRole('button', { name: '复制修复命令' })).toBeTruthy();
  });

  it('keeps an unmapped status visible instead of mapping it to a pass', () => {
    const { container } = wrap(<DoctorList items={[{ id: 'probe', status: 'mystery' }]} />);
    // The raw server value is shown verbatim; nothing is painted as a pass.
    expect(screen.getByText('mystery')).toBeTruthy();
    expect(container.textContent).not.toContain('通过');
    expect(container.querySelector('.ds-status')?.getAttribute('data-tone')).toBe('unknown');
  });

  it('says there are no checks instead of rendering an empty list', () => {
    wrap(<DoctorList items={[]} />);
    expect(screen.getByText('环境自检没有返回任何检查项。')).toBeTruthy();
    wrap(<DoctorList items={[]} emptyText="没有检查项。" />);
    expect(screen.getAllByText('没有检查项。').length).toBe(1);
  });
});

describe('LogTail', () => {
  function lines(count: number): RunLogLine[] {
    return Array.from({ length: count }, (_, index) => ({
      ts: '09:00:01',
      level: index === count - 1 ? 'error' : 'info',
      text: `line ${index + 1}`,
    }));
  }

  it('renders every line of a 200 line tail and marks stderr lines', () => {
    const { container } = wrap(<LogTail lines={lines(200)} label="训练日志" />);
    expect(container.querySelectorAll('.ds-lg')).toHaveLength(200);
    expect(screen.getByText('line 200')).toBeTruthy();
    expect(screen.getByText('[error]')).toBeTruthy();
    expect(container.querySelector('.ds-lg:last-child')?.getAttribute('data-level')).toBe('error');
  });

  it('shows the empty text and the refresh control without inventing lines', () => {
    const onRefresh = vi.fn();
    wrap(<LogTail lines={[]} label="服务日志" onRefresh={onRefresh} />);
    const log = screen.getByRole('log', { name: '服务日志' });
    expect(log.textContent).toContain('暂无日志。');
    fireEvent.click(screen.getByRole('button', { name: '刷新' }));
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  it('uses a caller supplied empty message', () => {
    wrap(<LogTail lines={[]} label="准备日志" emptyText="该阶段还没有日志文件。" />);
    expect(screen.getByText('该阶段还没有日志文件。')).toBeTruthy();
  });
});

describe('ReportNumbers', () => {
  it('renders the server numbers with units, deltas and notes', () => {
    const { container } = wrap(
      <ReportNumbers
        numbers={[
          { id: 'accuracy', label: '准确率', value: 0.94, unit: '', delta_pp: 1.4 },
          { id: 'latency', label: 'p95 延迟', value: 1234.5, unit: 'ms', note: '单条请求' },
        ]}
      />,
    );
    expect(screen.getByText('准确率')).toBeTruthy();
    expect(screen.getByText('0.94')).toBeTruthy();
    expect(screen.getByText('vs 基线 +1.4pp')).toBeTruthy();
    expect(screen.getByText('1,234.5')).toBeTruthy();
    expect(screen.getByText('ms')).toBeTruthy();
    expect(screen.getByText('单条请求')).toBeTruthy();
    expect(container.querySelectorAll('.ds-kpi')).toHaveLength(2);
  });

  it('shows a missing value as a dash and never recomputes it', () => {
    wrap(<ReportNumbers numbers={[{ id: 'f1', label: 'F1', value: null }]} />);
    expect(screen.getByText('—')).toBeTruthy();
    expect(screen.queryByText(/vs 基线/)).toBeNull();
  });

  it('translates every headline number the report pipeline emits', () => {
    // These ids and labels mirror the report stage's numbers list.
    wrap(
      <ReportNumbers
        numbers={[
          { id: 'pass_rate', label: 'Pass rate', value: '93.3%' },
          { id: 'gates_passed', label: 'Gates passed', value: '4/4' },
          { id: 'eval_samples', label: 'Evaluation samples', value: '30' },
          { label: 'Eval samples', value: '30' },
          { id: 'train_steps', label: 'Training steps', value: '20' },
          { id: 'final_loss', label: 'Final loss', value: '1.5500' },
          { id: 'judge_tokens', label: 'Judge tokens', value: '1200 (4 calls)' },
        ]}
      />,
    );
    expect(screen.getByText('通过率')).toBeTruthy();
    expect(screen.getByText('通过门禁')).toBeTruthy();
    expect(screen.getAllByText('评测样本')).toHaveLength(2);
    expect(screen.getByText('训练步数')).toBeTruthy();
    expect(screen.getByText('最终损失')).toBeTruthy();
    expect(screen.getByText('裁判 token')).toBeTruthy();
    expect(screen.queryByText(/Gates passed|Training steps|Final loss/)).toBeNull();
  });

  it('keeps an unknown author label instead of guessing', () => {
    wrap(<ReportNumbers numbers={[{ id: 'custom_metric', label: 'Custom metric', value: 1 }]} />);
    expect(screen.getByText('Custom metric')).toBeTruthy();
  });

  it('renders nothing when the report has no numbers', () => {
    const { container } = wrap(<ReportNumbers numbers={[]} />);
    expect(container.textContent).toBe('');
  });
});

describe('NextActionCard', () => {
  it('renders one titled action with a link target', () => {
    wrap(
      <NextActionCard
        action={{
          title: '开始第一轮训练',
          reason: '已有数据版本。',
          label: '去训练',
          target: '/train',
        }}
      />,
    );
    expect(screen.getByRole('heading', { name: '开始第一轮训练' })).toBeTruthy();
    expect(screen.getByText('已有数据版本。')).toBeTruthy();
    expect(screen.getByRole('link', { name: /去训练/ }).getAttribute('href')).toBe('/train');
  });

  it('prefers the click handler over the link when both are supplied', () => {
    const onAction = vi.fn();
    wrap(
      <NextActionCard
        action={{ title: '重新生成报告', label: '重新生成', target: '/reports' }}
        onAction={onAction}
      />,
    );
    expect(screen.queryByRole('link')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /重新生成/ }));
    expect(onAction).toHaveBeenCalledTimes(1);
  });

  it('renders nothing without an action', () => {
    const { container } = wrap(<NextActionCard action={null} />);
    expect(container.textContent).toBe('');
  });
});

describe('ConfigFieldView', () => {
  const fields: ConfigField[] = [
    { path: 'project.name', key: 'name', value: 'demo', description: '项目名', source: 'file' },
    { path: 'project.token', key: 'token', value: 'secret-value', secret: true },
    { path: 'inference.enabled', key: 'enabled', value: true },
    { path: 'inference.lines', key: 'lines', value: ['default', 'edge'] },
    { path: 'inference.keys_path', key: 'keys_path', value: '/srv/example-keys' },
    { path: 'service.api_key', key: 'api_key', value: '${DEMO_API_KEY}', source: 'env' },
    { path: 'service.api_key_env', key: 'api_key_env', value: 'DEMO_API_KEY_ENV' },
    { path: 'service.log_level', key: 'log_level', value: '${DEMO_LOG_LEVEL}' },
    { path: 'paths.data_dir', key: 'data_dir', value: 'work/data/seed.jsonl' },
    { path: 'project.notes', key: 'notes', value: null },
  ];

  it('groups fields by their first path segment and counts them', () => {
    const { container } = wrap(<ConfigFieldView fields={fields} />);
    const summaries = Array.from(container.querySelectorAll('summary')).map(
      (node) => node.textContent,
    );
    expect(summaries).toEqual(['project3 项', 'inference3 项', 'service3 项', 'paths1 项']);
    expect(screen.getByText('文件显式')).toBeTruthy();
    expect(screen.getByText('环境变量')).toBeTruthy();
  });

  it('never prints a secret value, only whether it is set', () => {
    const { container } = wrap(<ConfigFieldView fields={fields} />);
    expect(screen.getAllByText('已设置').length).toBeGreaterThan(0);
    expect(container.textContent).not.toContain('secret-value');
  });

  it('masks credential and key-path fields instead of echoing them', () => {
    const { container } = wrap(<ConfigFieldView fields={fields} />);
    expect(container.textContent).not.toContain('${DEMO_API_KEY}');
    expect(container.textContent).not.toContain('DEMO_API_KEY_ENV');
    expect(container.textContent).not.toContain('/srv/example-keys');
    // token, api_key, api_key_env and keys_path are all masked.
    expect(screen.getAllByText('••••••（已隐藏）')).toHaveLength(4);
  });

  it('marks environment references, booleans, arrays and missing values', () => {
    wrap(<ConfigFieldView fields={fields} />);
    expect(screen.getByText('环境变量引用')).toBeTruthy();
    expect(screen.getByText('${DEMO_LOG_LEVEL}')).toBeTruthy();
    expect(screen.getByText('开启')).toBeTruthy();
    expect(screen.getByText('default')).toBeTruthy();
    expect(screen.getByText('edge')).toBeTruthy();
    expect(screen.getByText('未设置')).toBeTruthy();
  });

  it('says the config has no readable fields instead of an empty table', () => {
    wrap(<ConfigFieldView fields={[]} />);
    expect(screen.getByText('配置里没有可显示的字段。')).toBeTruthy();
  });
});

describe('PathBreadcrumb and ShaToken', () => {
  it('shortens a long path in the middle but keeps the full value in the title', () => {
    const long = `work/data/${'segment/'.repeat(10)}seed.jsonl`;
    const { container } = wrap(<PathBreadcrumb path={long} headChars={10} tailChars={12} />);
    const code = container.querySelector('code');
    expect(code?.textContent).toContain('…');
    expect(code?.textContent?.startsWith('work/data/')).toBe(true);
    expect(code?.textContent?.endsWith('seed.jsonl')).toBe(true);
    expect(container.querySelector('.ds-path')?.getAttribute('title')).toBe(long);
    expect(screen.getByRole('button', { name: '复制完整路径' })).toBeTruthy();
  });

  it('shows the empty label for a missing path', () => {
    wrap(<PathBreadcrumb path={null} />);
    expect(screen.getByText('路径未登记')).toBeTruthy();
    expect(screen.queryByRole('button', { name: '复制完整路径' })).toBeNull();
  });

  it('renders a short sha with the full value available and 未登记 when missing', () => {
    const sha = 'd'.repeat(64);
    const { container } = wrap(
      <>
        <ShaToken sha={sha} />
        <ShaToken sha={null} />
      </>,
    );
    expect(screen.getByText('d'.repeat(12))).toBeTruthy();
    expect(container.querySelector('code')?.getAttribute('title')).toBe(sha);
    expect(screen.getByText('未登记')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: '复制完整 sha' })).toHaveLength(1);
  });
});

describe('CopyButton', () => {
  it('copies a non-empty value and announces it', async () => {
    wrap(<CopyButton value="distill-studio status" label="复制命令" />);
    fireEvent.click(screen.getByRole('button', { name: '复制命令' }));
    await waitFor(() => expect(copyMock).toHaveBeenCalledWith('distill-studio status'));
    expect(await screen.findByText('已复制到剪贴板')).toBeTruthy();
  });

  it('refuses to copy an empty value', async () => {
    wrap(<CopyButton value="" label="复制命令" />);
    const button = screen.getByRole('button', { name: '复制命令' });
    expect(button).toHaveProperty('disabled', true);
    fireEvent.click(button);
    await Promise.resolve();
    expect(copyMock).not.toHaveBeenCalled();
    expect(screen.queryByText('已复制到剪贴板')).toBeNull();
  });

  it('reports a clipboard failure through onError instead of claiming success', async () => {
    copyMock.mockRejectedValueOnce(new Error('denied'));
    const onError = vi.fn();
    wrap(<CopyButton value="value" label="复制值" onError={onError} />);
    fireEvent.click(screen.getByRole('button', { name: '复制值' }));
    await waitFor(() => expect(onError).toHaveBeenCalledTimes(1));
    expect(screen.queryByText('已复制到剪贴板')).toBeNull();
  });
});

const BASE: DataVersionLite = {
  id: 'dv-2',
  name: 'seed-v2',
  sha: 'a'.repeat(64),
  created_at: '2026-12-16T08:00:00Z',
  source: { type: 'upload' },
  counts: {},
};
const AGAINST: DataVersionLite = {
  id: 'dv-1',
  name: 'seed-v1',
  sha: 'b'.repeat(64),
  created_at: '2026-12-15T08:00:00Z',
  source: { type: 'template' },
  counts: {},
};

function diff(overrides: Partial<VersionDiff> = {}): VersionDiff {
  return {
    base: { id: BASE.id, sha: BASE.sha },
    against: { id: AGAINST.id, sha: AGAINST.sha },
    counts: { train: { a: 900, b: 1200, delta: 300 } },
    guards: { added: [], removed: [], changed: [] },
    meta: {
      sha_changed: true,
      source_changed: true,
      time: { a: AGAINST.created_at, b: BASE.created_at },
    },
    samples: {
      added_count: 1,
      removed_count: 0,
      changed_count: 0,
      added: [{ row: 5, raw: { input: '帮我查天气', label: 'weather' } }],
      removed: [],
      changed: [],
      truncated: false,
    },
    ...overrides,
  };
}

describe('VersionDiffCard', () => {
  it('refuses to compare a version with itself', () => {
    wrap(<VersionDiffCard base={BASE} against={BASE} diff={diff()} />);
    expect(screen.getByText(/同一个版本无法与自身对比/)).toBeTruthy();
    expect(screen.queryByText('计数对比')).toBeNull();
    expect(screen.queryByText('仅列出差异，不代表哪一版更好。')).toBeNull();
  });

  it('falls back to the version identity when the sample diff is absent', () => {
    wrap(<VersionDiffCard base={BASE} against={AGAINST} diff={null} />);
    expect(screen.getByText(/样本级差异未提供/)).toBeTruthy();
    expect(screen.queryByText('计数对比')).toBeNull();
    expect(screen.queryByText('新增 0')).toBeNull();
  });

  it('lists counts, guard changes and sample differences factually', () => {
    wrap(
      <VersionDiffCard
        base={BASE}
        against={AGAINST}
        diff={diff({
          guards: {
            added: [{ id: 'dup', label: '去重', status: 'pass' }],
            removed: [],
            changed: [],
          },
        })}
      />,
    );
    expect(screen.getByText('仅列出差异，不代表哪一版更好。')).toBeTruthy();
    expect(screen.getByText('↑ +300')).toBeTruthy();
    expect(screen.getByText('+ 去重')).toBeTruthy();
    expect(screen.getByText('新增 1')).toBeTruthy();
    expect(screen.getByText(/新增 · 行 5/)).toBeTruthy();
  });

  it('says the versions are identical instead of listing zero deltas', () => {
    wrap(
      <VersionDiffCard
        base={BASE}
        against={AGAINST}
        diff={diff({
          counts: { train: { a: 900, b: 900, delta: 0 } },
          meta: {
            sha_changed: false,
            source_changed: false,
            time: { a: AGAINST.created_at, b: BASE.created_at },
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
        })}
      />,
    );
    expect(screen.getByText('两个版本内容一致。')).toBeTruthy();
    expect(screen.getAllByText('不变').length).toBeGreaterThan(0);
    expect(screen.getByText('新增 0')).toBeTruthy();
  });
});
