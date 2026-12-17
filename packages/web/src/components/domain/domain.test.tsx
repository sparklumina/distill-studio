// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { CompareCurves } from './CompareCurves';
import { ConclusionCard } from './ConclusionCard';
import { GateTable, gateStatus } from './GateTable';
import { IterationBar } from './IterationBar';
import { MarkdownView } from './MarkdownView';
import { PipelineStages } from './PipelineStages';
import { SamplePreview } from './SamplePreview';
import { SplitDiff, diffLines } from './SplitDiff';
import { StepProgress } from './StepProgress';
import { StatusDot, statusText } from './StatusDot';
import { derivePanelState } from './AsyncPanel';
import { parseInline, parseMarkdown } from '../../lib/markdown';
import type { BoardIteration, GateResult, StageRun } from '../../lib/types';

afterEach(cleanup);

function wrap(ui: React.ReactElement) {
  return render(<MemoryRouter>{ui}</MemoryRouter>);
}

describe('GateTable', () => {
  const gates: GateResult[] = [
    {
      id: 'intent_accuracy',
      label: '意图准确率',
      metric: 'accuracy',
      group: '阻断',
      rate: 0.91,
      passed: 91,
      total: 100,
      threshold: { op: '>=', value: 0.9 },
      status: 'pass',
      delta_pp: 1.2,
      comparable: true,
    },
    {
      id: 'slot_f1',
      label: '槽位 F1',
      metric: 'f1',
      group: '阻断',
      rate: null,
      measured: false,
      status: 'missing',
      delta_pp: null,
      comparable: true,
    },
    {
      id: 'latency',
      label: '延迟',
      metric: 'p95_ms',
      group: '观察',
      status: 'warn',
      measured: true,
      delta_pp: -3,
      comparable: false,
      missing: 2,
    },
  ];

  it('groups rows, shows 未测 for unmeasured gates and hides deltas when incomparable', () => {
    const { container } = wrap(<GateTable gates={gates} comparable />);
    expect(screen.getByText('阻断')).toBeTruthy();
    expect(screen.getByText('观察')).toBeTruthy();
    expect(screen.getAllByText('未测').length).toBeGreaterThan(0);
    // The first gate is comparable, so the delta column exists but only the
    // comparable rows show a value.
    expect(container.textContent).toContain('+1.2pp');
    expect(container.textContent).not.toContain('−3.0pp');
    expect(container.textContent).not.toContain('-3.0pp');
    expect(screen.getByText('缺结果')).toBeTruthy();
  });

  it('hides the whole delta column when the eval is not comparable', () => {
    wrap(<GateTable gates={gates} comparable={false} />);
    expect(screen.queryByText('差值')).toBeNull();
    expect(screen.queryByText('+1.2pp')).toBeNull();
  });

  it('reports unknown status text verbatim', () => {
    expect(gateStatus({ id: 'x', status: 'mystery' })).toMatchObject({
      tone: 'unknown',
      label: '未知状态（mystery）',
    });
    expect(gateStatus({ id: 'x', measured: false })).toMatchObject({ tone: 'idle', label: '未测' });
  });

  it('renders an empty table without inventing rows', () => {
    wrap(<GateTable gates={[]} comparable />);
    expect(screen.getByText(/尚未配置门禁项/)).toBeTruthy();
  });
});

describe('CompareCurves', () => {
  const iterations: BoardIteration[] = Array.from({ length: 8 }, (_, index) => ({
    run_id: `run-${index + 1}`,
    label: `r${index + 1}`,
    index,
    is_current: index === 7,
  }));
  const series = {
    accuracy: iterations.map((iteration, index) => ({
      run_id: iteration.run_id,
      value: 0.5 + index * 0.02,
      percent: (0.5 + index * 0.02) * 100,
      measured: index !== 2,
      comparable: index !== 5,
    })),
  };

  it('caps the selection at six series and refuses a seventh', () => {
    wrap(
      <CompareCurves
        metrics={[{ id: 'accuracy', label: '准确率', unit: 'ratio' }]}
        iterations={iterations}
        series={series}
      />,
    );
    const legend = screen.getAllByRole('button', { pressed: true });
    expect(legend).toHaveLength(6);
    const off = screen.getAllByRole('button', { pressed: false });
    expect(off.length).toBeGreaterThan(0);
    fireEvent.click(off[0]);
    expect(screen.getAllByRole('button', { pressed: true })).toHaveLength(6);
  });

  it('offers the data table with 未测 for unmeasured points', () => {
    wrap(
      <CompareCurves
        metrics={[{ id: 'accuracy', label: '准确率', unit: 'ratio' }]}
        iterations={iterations}
        series={series}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: '查看数据表' }));
    expect(screen.getAllByText('未测').length).toBeGreaterThan(0);
    expect(screen.getByRole('table')).toBeTruthy();
  });

  it('moves the crosshair with arrow keys and renders an empty state', () => {
    const { container } = wrap(
      <CompareCurves
        metrics={[{ id: 'accuracy', label: '准确率', unit: 'ratio' }]}
        iterations={iterations}
        series={series}
      />,
    );
    const plot = container.querySelector<HTMLElement>('.ds-chart-wrap');
    expect(plot?.getAttribute('tabindex')).toBe('0');
    fireEvent.keyDown(plot as HTMLElement, { key: 'ArrowRight' });
    expect(container.querySelector('svg line[stroke="var(--border-strong)"]')).toBeTruthy();

    cleanup();
    wrap(
      <CompareCurves metrics={[{ id: 'accuracy', label: '准确率' }]} iterations={[]} series={{}} />,
    );
    expect(screen.getByText('还没有可对比的评测数据')).toBeTruthy();
  });
});

describe('ConclusionCard', () => {
  it.each([
    ['pass', '门禁通过'],
    ['fail', '门禁未通过'],
    ['partial', '部分结果缺失'],
  ])('renders verdict %s', (verdict, label) => {
    const { container } = wrap(
      <ConclusionCard
        identity={{ runId: 'run-1' }}
        verdict={verdict}
        baseline={{ runId: 'run-0' }}
        deltaPp={1.5}
        comparable
      />,
    );
    expect(screen.getByText(label)).toBeTruthy();
    expect(container.textContent).toContain('↑ +1.5pp');
  });

  it('never paints a null verdict as success', () => {
    const { container } = wrap(<ConclusionCard identity={{ runId: 'run-1' }} verdict={null} />);
    expect(screen.getByText('尚未完成评测')).toBeTruthy();
    expect(container.querySelector('[data-tone="pass"]')).toBeNull();
  });

  it('hides deltas and says so when incomparable', () => {
    const { container } = wrap(
      <ConclusionCard
        identity={{ runId: 'run-2' }}
        verdict="partial"
        comparable={false}
        baseline={{ runId: 'run-1' }}
        deltaPp={4}
      />,
    );
    expect(screen.getByText('与基线口径不同，不可比')).toBeTruthy();
    expect(container.textContent).not.toContain('pp');
  });
});

describe('PipelineStages', () => {
  const stages: StageRun[] = [
    { id: 'prepare', label: '准备', status: 'succeeded' },
    {
      id: 'train',
      label: '训练',
      status: 'failed',
      error: { message: '退出码 1', code: 'exit_1' },
    },
    { id: 'eval', label: '评测', status: 'idle' },
  ];

  it('shows failed nodes with their error and only retries failures', () => {
    function Harness() {
      const [active, setActive] = useState<string | null>(null);
      return (
        <PipelineStages
          stages={stages}
          showArtifacts
          activeStageId={active}
          onSelect={setActive}
          onRetry={() => undefined}
        />
      );
    }
    wrap(<Harness />);
    expect(screen.getByText('退出码 1')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /训练/ }));
    expect(screen.getByRole('button', { name: '重试本阶段' })).toBeTruthy();
  });

  it('uses the server timestamps, not local guesses, for progress text', () => {
    wrap(
      <PipelineStages
        stages={[
          { id: 'train', label: '训练', status: 'running', progress: { step: 3, total_steps: 10 } },
        ]}
      />,
    );
    expect(screen.getByText(/运行中 · 3\/10/)).toBeTruthy();
  });
});

describe('SamplePreview', () => {
  it('renders bubbles, toggles raw JSON and handles keyboard navigation', () => {
    const onPrev = vi.fn();
    const onNext = vi.fn();
    const { container } = wrap(
      <SamplePreview
        sample={{ messages: [{ role: 'user', content: '你好' }] }}
        onPrev={onPrev}
        onNext={onNext}
        index={0}
        total={3}
      />,
    );
    expect(screen.getByText('你好')).toBeTruthy();
    expect(screen.getByText('1 / 3')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: '原始 JSON' }));
    expect(container.querySelector('.ds-codeblock, pre')).toBeTruthy();
    fireEvent.keyDown(container.querySelector('.ds-sample-card') as HTMLElement, {
      key: 'ArrowLeft',
    });
    expect(onPrev).toHaveBeenCalled();
    fireEvent.keyDown(container.querySelector('.ds-sample-card') as HTMLElement, {
      key: 'ArrowRight',
    });
    expect(onNext).toHaveBeenCalled();
  });

  it('shows the deleted-sample message', () => {
    wrap(<SamplePreview sample={null} />);
    expect(screen.getByText('样例不存在或已删除。')).toBeTruthy();
  });
});

describe('StepProgress', () => {
  it('marks current, done, skipped and blocks unreached steps', () => {
    const onNavigate = vi.fn();
    wrap(
      <StepProgress
        steps={Array.from({ length: 7 }, (_, index) => ({
          id: `s${index + 1}`,
          label: `第${index + 1}步`,
        }))}
        current={3}
        completed={[1, 2]}
        skipped={[2]}
        onNavigate={onNavigate}
      />,
    );
    const buttons = screen.getAllByRole('button');
    expect(buttons).toHaveLength(7);
    expect(buttons[0]).toHaveProperty('disabled', false);
    expect(buttons[2].closest('li')?.getAttribute('aria-current')).toBe('step');
    expect(buttons[3]).toHaveProperty('disabled', true);
    fireEvent.click(buttons[0]);
    expect(onNavigate).toHaveBeenCalledWith(1);
  });
});

describe('SplitDiff', () => {
  it('computes an LCS diff and prefixes every line', () => {
    const lines = diffLines('a\nb\nc', 'a\nc\nd');
    expect(lines).toEqual([
      { kind: 'ctx', text: 'a' },
      { kind: 'del', text: 'b' },
      { kind: 'ctx', text: 'c' },
      { kind: 'add', text: 'd' },
    ]);
  });

  it('renders read prefixes for deletions and additions', () => {
    const { container } = wrap(
      <SplitDiff before={'one\ntwo'} after={'one\nthree'} label="配置差异" />,
    );
    const lines = container.querySelectorAll('.ds-diff-line');
    expect(Array.from(lines).some((line) => line.getAttribute('data-prefix') === '−')).toBe(true);
    expect(Array.from(lines).some((line) => line.getAttribute('data-prefix') === '+')).toBe(true);
    expect(screen.getByText('删除行：')).toBeTruthy();
    expect(screen.getByText('新增行：')).toBeTruthy();
  });
});

describe('MarkdownView', () => {
  it('renders raw HTML as literal text', () => {
    const { container } = wrap(
      <MarkdownView markdown={'# 标题\n\n<script>alert(1)</script>\n\n**加粗**'} />,
    );
    expect(container.querySelector('h1')?.textContent).toBe('标题');
    expect(container.querySelector('script')).toBeNull();
    expect(container.textContent).toContain('<script>alert(1)</script>');
    expect(container.querySelector('strong')?.textContent).toBe('加粗');
  });

  it('drops unsafe link schemes but keeps safe ones', () => {
    const nodes = parseInline('[坏](javascript:alert(1)) [好](https://example.com)');
    expect(nodes.some((node) => node.type === 'link' && node.href.startsWith('javascript'))).toBe(
      false,
    );
    expect(nodes.some((node) => node.type === 'link' && node.href === 'https://example.com')).toBe(
      true,
    );
    expect(parseMarkdown('# 标题').length).toBe(1);
  });
});

describe('IterationBar', () => {
  it('selects with arrow keys and writes through onSelect', () => {
    const onSelect = vi.fn();
    wrap(
      <IterationBar
        iterations={[
          { run_id: 'r1', label: 'r1', index: 0 },
          { run_id: 'r2', label: 'r2', index: 1, is_current: true },
          { run_id: 'r3', label: 'r3', index: 2 },
        ]}
        selectedRunId="r2"
        onSelect={onSelect}
      />,
    );
    const tabs = screen.getAllByRole('tab');
    expect(tabs[1].getAttribute('aria-selected')).toBe('true');
    fireEvent.keyDown(tabs[1], { key: 'ArrowRight' });
    expect(onSelect).toHaveBeenCalledWith('r3');
    fireEvent.keyDown(tabs[1], { key: 'End' });
    expect(onSelect).toHaveBeenCalledWith('r3');
  });
});

describe('StatusDot and AsyncPanel', () => {
  it('shows unknown status with its raw value', () => {
    expect(statusText('unknown', undefined, 'mystery')).toBe('未知状态（mystery）');
    expect(statusText('unknown', undefined)).toBe('未知状态');
    render(<StatusDot tone="unknown" raw="mystery" />);
    expect(screen.getByText('未知状态（mystery）')).toBeTruthy();
  });

  it('derives the five panel states without turning errors into empty', () => {
    expect(derivePanelState({ loading: true, error: null, data: null })).toBe('loading');
    expect(derivePanelState({ loading: false, error: new Error('x'), data: null })).toBe('error');
    expect(derivePanelState({ loading: false, error: null, data: [], isEmpty: true })).toBe(
      'empty',
    );
    expect(derivePanelState({ loading: true, error: new Error('x'), data: [1] })).toBe('stale');
    expect(derivePanelState({ loading: false, error: null, data: [1] })).toBe('success');
  });
});
