import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../app/context';
import { AsyncPanel, derivePanelState, toPanelError } from '../components/domain/AsyncPanel';
import { ConclusionCard } from '../components/domain/ConclusionCard';
import { GateTable } from '../components/domain/GateTable';
import { IterationBar } from '../components/domain/IterationBar';
import { SamplePreview } from '../components/domain/SamplePreview';
import { Badge } from '../components/ui/Badge';
import { Banner } from '../components/ui/Banner';
import { Button } from '../components/ui/Button';
import { Card, CardHead, Kpi } from '../components/ui/Card';
import { Drawer } from '../components/ui/Dialog';
import { Input } from '../components/ui/Field';
import { PageHeader } from '../components/ui/PageHeader';
import { Pagination } from '../components/ui/Table';
import { Skeleton } from '../components/ui/Skeleton';
import { Icon } from '../components/ui/icons';
import { formatCount, formatRatio, shortSha } from '../lib/format';
import { listOf } from '../lib/normalise';
import { verdictLabel, verdictTone } from '../lib/statusMap';
import type {
  BoardPayload,
  EvalDetail,
  EvalLite,
  EvalSuite,
  FailureSample,
  GateResult,
} from '../lib/types';
import { useAsync } from '../lib/usePolling';
import { useUrlState } from '../lib/useUrlState';

const CompareCurves = lazy(() => import('../components/domain/CompareCurves'));

const FAILURE_PAGE = 20;

interface FailuresPayload {
  total: number;
  offset: number;
  limit: number;
  items: FailureSample[];
}

/** Suite name plus its pass rate, derived when the server sends counts only. */
export function suiteSummary(suite: EvalSuite): { name: string; detail: string } {
  const name = suite.name ?? suite.label ?? suite.id;
  if (typeof suite.passed === 'number' && typeof suite.total === 'number') {
    const rate = suite.rate ?? (suite.total > 0 ? suite.passed / suite.total : Number.NaN);
    return {
      name,
      detail: `${suite.passed}/${suite.total} 通过 · ${formatRatio(rate)}`,
    };
  }
  if (suite.rate !== null && suite.rate !== undefined) {
    return { name, detail: formatRatio(suite.rate) };
  }
  return { name, detail: '未测' };
}

export function EvalPage() {
  const { api } = useApp();
  const { get, set } = useUrlState();

  const evalsState = useAsync((signal) => api.get<unknown>('/api/eval/runs', { signal }), [api]);
  const evals = listOf<EvalLite>(evalsState.data, 'runs');
  const boardState = useAsync((signal) => api.get<BoardPayload>('/api/board', { signal }), [api]);
  const board = boardState.data;

  const requested = get('run');
  const fallbackRun =
    evals[0]?.run_id ?? board?.iterations[board.iterations.length - 1]?.run_id ?? null;
  const selectedRunId =
    requested && (evals.length === 0 || evals.some((item) => item.run_id === requested))
      ? requested
      : fallbackRun;

  useEffect(() => {
    if (selectedRunId && requested !== selectedRunId) set({ run: selectedRunId });
  }, [selectedRunId, requested, set]);

  const detailState = useAsync(
    (signal) =>
      selectedRunId
        ? api.get<EvalDetail>(`/api/eval/runs/${encodeURIComponent(selectedRunId)}`, { signal })
        : Promise.resolve(null),
    [api, selectedRunId],
    { enabled: Boolean(selectedRunId) },
  );
  const detail = detailState.data;

  // ------------------------------------------------------------- failures
  const [failureOpen, setFailureOpen] = useState(false);
  const [suiteFilter, setSuiteFilter] = useState('');
  const [failureQuery, setFailureQuery] = useState('');
  const [failureOffset, setFailureOffset] = useState(0);
  const [activeGate, setActiveGate] = useState<string | null>(null);

  const failureParams = new URLSearchParams({
    only_fail: 'true',
    offset: String(failureOffset),
    limit: String(FAILURE_PAGE),
  });
  if (suiteFilter !== '') failureParams.set('suite', suiteFilter);
  if (failureQuery.trim() !== '') failureParams.set('q', failureQuery.trim());

  const failuresState = useAsync(
    (signal) =>
      selectedRunId && failureOpen
        ? api.get<FailuresPayload>(
            `/api/eval/runs/${encodeURIComponent(selectedRunId)}/failures?${failureParams.toString()}`,
            { signal },
          )
        : Promise.resolve(null),
    [api, selectedRunId, failureOpen, suiteFilter, failureQuery, failureOffset],
    { enabled: Boolean(selectedRunId && failureOpen) },
  );

  const openFailures = (suite: string, gateId?: string) => {
    setSuiteFilter(suite);
    setFailureQuery('');
    setFailureOffset(0);
    setActiveGate(gateId ?? null);
    setFailureOpen(true);
  };

  const onGateFailure = (gate: GateResult) => {
    openFailures(gate.suite ?? '', gate.id);
  };

  // `?sample=1&suite=` is the shareable link to a failed-sample preview.
  const sampleRequested = get('sample');
  const suiteParam = get('suite') ?? '';
  const openedSample = useRef(false);
  useEffect(() => {
    if (!sampleRequested || openedSample.current) return;
    openedSample.current = true;
    openFailures(suiteParam);
  }, [sampleRequested, suiteParam, openFailures]);

  const reloadAll = () => {
    evalsState.reload();
    boardState.reload();
    detailState.reload();
  };

  const detailPanel = derivePanelState({
    loading: detailState.loading,
    error: detailState.error,
    data: detail,
    stale: Boolean(detail) && Boolean(detailState.error),
  });
  const failurePanel = toPanelError(failuresState.error);
  const failures = failuresState.data?.items ?? [];
  const selectedSample = failures[0] ?? null;
  const evalsPanel = derivePanelState({
    loading: evalsState.loading,
    error: evalsState.error,
    data: evalsState.data,
    isEmpty: evalsState.data !== null && evals.length === 0,
  });
  const failedGates =
    detail?.gates.filter((gate) => gate.status === 'fail' || gate.status === 'failed').length ?? 0;

  return (
    <>
      <PageHeader
        eyebrow="工作台"
        title="评测"
        sub={
          <>
            结论、门禁与差值均由服务端给出；未测项不会显示为通过。
            {detail?.comparable === false ? (
              <span className="ds-small ds-warn-text">本次与基线不可比</span>
            ) : null}
          </>
        }
        actions={
          <Button variant="secondary" icon="refresh" onClick={reloadAll}>
            刷新
          </Button>
        }
      />

      <AsyncPanel
        state={evalsPanel}
        label="评测记录"
        error={evalsState.error}
        onRetry={evalsState.reload}
        staleAt={evalsState.updatedAt}
        empty={{
          title: '还没有评测记录',
          reason: '完成一次训练运行后，评测阶段会自动写入结果。',
          actionLabel: '去训练',
          href: '/train',
        }}
      >
        <div className="ds-stack" style={{ gap: 16 }}>
          {board && board.iterations.length > 0 ? (
            <Card padding="tight">
              <div className="ds-row" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
                <CardHead title="迭代" headingLevel={2} />
              </div>
              <IterationBar
                iterations={board.iterations}
                selectedRunId={selectedRunId}
                onSelect={(runId) => set({ run: runId })}
              />
              {board.comparability_note ? (
                <p className="ds-chart-note">{board.comparability_note}</p>
              ) : null}
            </Card>
          ) : null}

          <AsyncPanel
            state={detailPanel}
            label="评测详情"
            error={detailState.error}
            onRetry={detailState.reload}
            staleAt={detailState.updatedAt}
            skeleton="cards"
          >
            {detail ? (
              <div className="ds-stack" style={{ gap: 16 }}>
                <div className="ds-kpi-grid">
                  <Kpi
                    label="评测集"
                    value={detail.suites.length}
                    sub={
                      detail.suites.length > 0
                        ? detail.suites.map((suite) => suite.label ?? suite.id).join(' · ')
                        : '未登记评测集'
                    }
                  />
                  <Kpi
                    label="未通过"
                    value={failedGates}
                    sub={`${detail.gates.filter((gate) => gate.status === 'pass').length} / ${detail.gates.length} 项通过`}
                  />
                  <Kpi
                    label="失败样例"
                    value={formatCount(detail.failure_summary?.total ?? null)}
                    sub={
                      detail.failure_summary?.by_suite && detail.failure_summary.by_suite.length > 0
                        ? detail.failure_summary.by_suite
                            .slice(0, 2)
                            .map((item) => `${item.suite} ${item.failed}`)
                            .join(' · ')
                        : undefined
                    }
                  />
                  <Kpi
                    label="结论"
                    value={
                      detail.verdict ? (
                        <Badge tone={verdictTone(detail.verdict)}>
                          {verdictLabel(detail.verdict)}
                        </Badge>
                      ) : (
                        '—'
                      )
                    }
                    sub={detail.completed_at ?? undefined}
                  />
                </div>

                <ConclusionCard
                  identity={{
                    runId: detail.run_id,
                    label: detail.verdict_reason ?? undefined,
                    createdAt: detail.completed_at,
                  }}
                  verdict={detail.verdict}
                  verdictReason={detail.verdict_reason}
                  baseline={detail.baseline_run_id ? { runId: detail.baseline_run_id } : null}
                  deltaPp={detail.delta_pp}
                  comparable={detail.comparable}
                  primaryAction={{
                    label: '查看失败样例',
                    onClick: () => openFailures(''),
                  }}
                  secondaryAction={{
                    label: '运行报告',
                    href: `/reports?id=${encodeURIComponent(detail.run_id)}`,
                  }}
                />

                <Card>
                  <CardHead
                    title="门禁明细"
                    sub={
                      detail.baseline_run_id
                        ? `基线 ${shortSha(detail.baseline_run_id, 20)}`
                        : '无基线'
                    }
                    actions={
                      <Button
                        variant="secondary"
                        size="sm"
                        icon="alert"
                        disabled={!detail.failure_summary || detail.failure_summary.total === 0}
                        disabledReason="本次没有失败样例"
                        onClick={() => openFailures('')}
                      >
                        失败样例
                      </Button>
                    }
                  />
                  <GateTable
                    gates={detail.gates}
                    comparable={detail.comparable}
                    baselineLabel={detail.baseline_run_id ?? undefined}
                    activeGateId={activeGate}
                    onFailureClick={onGateFailure}
                  />
                </Card>

                {detail.suites.length > 0 ? (
                  <Card>
                    <CardHead title="评测集" />
                    <div className="ds-chips">
                      {detail.suites.map((suite) => {
                        const summary = suiteSummary(suite);
                        return (
                          <button
                            key={suite.id}
                            type="button"
                            className="ds-badge"
                            data-wrap="true"
                            onClick={() => openFailures(suite.id)}
                            title={`查看 ${summary.name} 的失败样例`}
                          >
                            {summary.name} · {summary.detail}
                          </button>
                        );
                      })}
                    </div>
                  </Card>
                ) : null}

                <Card>
                  <CardHead
                    title="指标趋势"
                    sub="不同评测集或目标的结果不可比，图例会标注。"
                    actions={
                      board?.metrics?.length ? (
                        <Badge tone="neutral">{board.metrics.length} 个指标</Badge>
                      ) : undefined
                    }
                  />
                  {board && board.metrics.length > 0 ? (
                    <Suspense
                      fallback={
                        <div aria-busy="true">
                          <Skeleton shape="block" label="图表加载中…" />
                        </div>
                      }
                    >
                      <CompareCurves
                        metrics={board.metrics}
                        iterations={board.iterations}
                        series={board.series}
                        baseline={board.baseline}
                        note={board.comparability_note}
                      />
                    </Suspense>
                  ) : (
                    <div className="ds-empty ds-small">
                      <Icon name="eval" size={18} />
                      <p>还没有可用于对比的指标。</p>
                    </div>
                  )}
                </Card>
              </div>
            ) : null}
          </AsyncPanel>
        </div>
      </AsyncPanel>

      <Drawer
        open={failureOpen}
        title={suiteFilter ? `失败样例 · ${suiteFilter}` : '失败样例'}
        description="只列出服务端标记为失败的样例；可切换样例查看原始字段。"
        onClose={() => setFailureOpen(false)}
        footer={
          failuresState.data ? (
            <Pagination
              total={failuresState.data.total}
              offset={failuresState.data.offset}
              limit={failuresState.data.limit || FAILURE_PAGE}
              label="失败样例分页"
              onChange={(next) => setFailureOffset(next)}
            />
          ) : undefined
        }
      >
        <div className="ds-stack" style={{ gap: 12 }}>
          <div className="ds-row">
            <label className="sr-only" htmlFor="ds-failure-search">
              搜索失败样例
            </label>
            <Input
              id="ds-failure-search"
              type="search"
              value={failureQuery}
              placeholder="按输入内容筛选"
              onChange={(event) => {
                setFailureQuery(event.target.value);
                setFailureOffset(0);
              }}
            />
            <Button variant="ghost" size="sm" onClick={() => setFailureQuery('')}>
              清除
            </Button>
          </div>

          {failurePanel ? (
            <Banner tone="fail" title={failurePanel.message} live="alert">
              {failurePanel.hint ? <div className="ds-small">{failurePanel.hint}</div> : null}
              <Button
                variant="secondary"
                size="sm"
                onClick={failuresState.reload}
                style={{ marginTop: 8 }}
              >
                重试
              </Button>
            </Banner>
          ) : null}

          {failuresState.loading && failures.length === 0 ? (
            <Skeleton shape="block" label="失败样例加载中…" />
          ) : failures.length === 0 ? (
            <div className="ds-empty ds-small">
              <Icon name="check" size={18} />
              <p>{failureQuery ? '没有匹配的失败样例。' : '这个范围内没有失败样例。'}</p>
            </div>
          ) : (
            <>
              <SamplePreview
                sample={
                  selectedSample
                    ? {
                        raw: selectedSample.input,
                        predicted: selectedSample.predicted,
                        reference: selectedSample.reference,
                        reason: selectedSample.reason,
                        meta: {
                          suite: selectedSample.suite,
                          status: selectedSample.status,
                          row: selectedSample.row,
                        },
                      }
                    : null
                }
                index={0}
                total={failures.length}
              />
              <div className="ds-stack ds-small">
                {failures.slice(1, 6).map((item) => (
                  <div key={item.id} className="ds-row" style={{ justifyContent: 'space-between' }}>
                    <span>
                      <Badge tone="fail">{item.suite}</Badge> {item.reason ?? item.id}
                    </span>
                    <span className="ds-tiny ds-muted">
                      {item.row !== undefined ? `行 ${item.row}` : ''}
                    </span>
                  </div>
                ))}
                {failures.length > 6 ? (
                  <span className="ds-tiny ds-muted">还有 {failures.length - 6} 条在下一页。</span>
                ) : null}
              </div>
            </>
          )}

          {selectedRunId ? (
            <Link
              className="ds-btn"
              data-variant="ghost"
              data-size="sm"
              to={`/train?run=${encodeURIComponent(selectedRunId)}`}
              onClick={() => setFailureOpen(false)}
            >
              查看运行日志
            </Link>
          ) : null}
        </div>
      </Drawer>
    </>
  );
}
