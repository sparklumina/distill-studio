import { useCallback } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../app/context';
import { AsyncPanel, derivePanelState } from '../components/domain/AsyncPanel';
import { ConclusionCard } from '../components/domain/ConclusionCard';
import { NextActionCard, type NextAction } from '../components/domain/NextActionCard';
import { PathBreadcrumb } from '../components/domain/PathBreadcrumb';
import { PipelineStages } from '../components/domain/PipelineStages';
import { StatusDot } from '../components/domain/StatusDot';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { Card, CardHead, Kpi } from '../components/ui/Card';
import { PageHeader } from '../components/ui/PageHeader';
import { Table, TableEmptyRow, TableWrap } from '../components/ui/Table';
import { Icon } from '../components/ui/icons';
import {
  formatBytes,
  formatCount,
  formatDateTime,
  formatDuration,
  formatRatio,
  shortSha,
} from '../lib/format';
import { listOf } from '../lib/normalise';
import { runStatusLabel, toneForStatus, verdictLabel, verdictTone } from '../lib/statusMap';
import type {
  DataVersionLite,
  EvalLite,
  HealthPayload,
  OverviewPayload,
  RunLite,
} from '../lib/types';
import { useAsync } from '../lib/usePolling';

function fallbackAction(overview: OverviewPayload): NextAction | null {
  const run = overview.latest_run;
  if (!overview.latest_data_version && overview.data_versions_count === 0) {
    return {
      title: '导入第一份数据',
      reason: '还没有冻结的数据版本；向导会带你完成导入与校验。',
      label: '导入数据',
      target: '/wizard?step=3',
      icon: 'data',
    };
  }
  if (!run) {
    return {
      title: '数据已就绪，开始第一轮训练',
      reason: '选择一个数据版本与模型预设，流水线会依次执行各阶段。',
      label: '去训练',
      target: '/train',
      icon: 'train',
    };
  }
  if (run.verdict === 'fail') {
    return {
      title: '最近一轮未通过门禁',
      reason: '查看失败样例与门禁明细，再决定改数据还是改配方。',
      label: '看失败样例',
      target: `/eval?run=${encodeURIComponent(run.id)}`,
      icon: 'eval',
    };
  }
  if (run.status === 'running' || run.verdict === 'partial') {
    return {
      title: run.status === 'running' ? '训练正在进行' : '评测结果不完整',
      reason: '进度与日志来自服务端，关闭页面不会中断训练。',
      label: '查看进度',
      target: `/train?run=${encodeURIComponent(run.id)}`,
      icon: 'train',
    };
  }
  if (run.verdict === 'pass') {
    return {
      title: '最近一轮已通过门禁',
      reason: '在试跑页用真实请求验证当前模型线的输出。',
      label: '打开试跑',
      target: '/playground',
      icon: 'playground',
    };
  }
  return null;
}

const ACTION_TEXT: Record<string, { title: string; reason: string; label: string }> = {
  resume_wizard: {
    title: '完成设置向导',
    reason: '还没有数据版本；先完成向导再继续。',
    label: '打开向导',
  },
  import_data: {
    title: '导入你的数据',
    reason: '项目还没有冻结的数据版本。',
    label: '导入数据',
  },
  start_run: {
    title: '开始第一轮训练',
    reason: '数据已就绪，但还没有流水线运行。',
    label: '去训练',
  },
  view_failures: {
    title: '查看最近一轮的问题',
    reason: '最近一轮没有成功完成，先定位原因。',
    label: '查看运行',
  },
  open_playground: {
    title: '试用当前模型线',
    reason: '最近一轮评测已通过门禁。',
    label: '打开试跑',
  },
  view_report: {
    title: '阅读本次报告',
    reason: '最近一轮已结束，报告可以查看。',
    label: '打开报告',
  },
};

const CONCLUSION_TEXT: Record<string, string> = {
  'All gates passed': '全部门禁通过',
  'Some gates did not pass': '部分门禁未通过',
  'Results are incomplete': '评测结果未完整',
  'No verdict recorded': '尚无评测结论',
};

/** Server action text is English; known ids map to the product's wording. */
function localiseAction(
  action: OverviewPayload['next_action'],
  overview: OverviewPayload,
): NextAction | null {
  if (!action) return fallbackAction(overview);
  const text = action.id ? ACTION_TEXT[action.id] : undefined;
  if (text) return { ...action, ...text };
  return fallbackAction(overview);
}

/** Never paste an English conclusion into the overview; map the known ones. */
function conclusionReason(conclusion: OverviewPayload['conclusion']): string | undefined {
  const summary = conclusion?.summary ?? null;
  if (summary && /[\u3400-\u9fff]/.test(summary)) return summary;
  const headline = conclusion?.headline;
  return headline ? CONCLUSION_TEXT[headline] : undefined;
}

function RunVerdict({ verdict }: { verdict: string | null }) {
  if (verdict === null) return <span className="ds-muted">未评测</span>;
  return <StatusDot tone={verdictTone(verdict)} label={verdictLabel(verdict)} size="sm" />;
}

export function OverviewPage() {
  const { api, meta } = useApp();
  const overviewState = useAsync(
    (signal) => api.get<OverviewPayload>('/api/overview', { signal }),
    [api],
  );
  const healthState = useAsync(
    (signal) => api.get<HealthPayload>('/api/health', { signal }),
    [api],
  );
  const overview = overviewState.data;
  const evalState = useAsync((signal) => api.get<unknown>('/api/eval/runs', { signal }), [api]);
  const evals = listOf<EvalLite>(evalState.data, 'runs');
  const reload = useCallback(() => {
    overviewState.reload();
    healthState.reload();
  }, [overviewState, healthState]);

  const panel = derivePanelState({
    loading: overviewState.loading,
    error: overviewState.error,
    data: overview,
  });
  const action = overview ? localiseAction(overview.next_action, overview) : null;
  const recentRuns = overview?.recent_runs ?? [];
  const recentVersions = overview?.recent_versions ?? [];
  const health = healthState.data;
  const latest = overview?.latest_run ?? null;
  const latestStages = latest?.stages ?? [];
  const latestEval = latest ? (evals.find((item) => item.run_id === latest.id) ?? null) : null;
  const envHealth = overview?.health ?? {};
  const device = typeof envHealth.device === 'string' ? envHealth.device : null;
  const diskFree = typeof envHealth.disk_free_bytes === 'number' ? envHealth.disk_free_bytes : null;
  const providers =
    typeof envHealth.providers_count === 'number' ? envHealth.providers_count : null;

  return (
    <>
      <PageHeader
        eyebrow="本地工作台"
        title="概览"
        sub={
          <>
            {overview?.project?.name ?? meta?.project?.name ?? '未命名项目'}
            <span aria-hidden="true">·</span>
            <PathBreadcrumb
              path={meta?.project?.config_path ?? null}
              headChars={26}
              tailChars={24}
            />
            {overview?.generated_at ? (
              <span className="ds-tiny ds-muted">
                更新于 {formatDateTime(overview.generated_at)}
              </span>
            ) : null}
          </>
        }
        actions={
          <span className="ds-row">
            {latest ? (
              <Link
                className="ds-btn"
                data-variant="secondary"
                data-size="sm"
                to={`/train?run=${encodeURIComponent(latest.id)}`}
              >
                <Icon name="train" size={14} />
                进入训练监控
              </Link>
            ) : null}
            <Button
              variant="secondary"
              icon="refresh"
              loading={overviewState.loading && Boolean(overview)}
              onClick={reload}
            >
              刷新
            </Button>
          </span>
        }
      />

      <AsyncPanel
        state={panel}
        label="概览"
        error={overviewState.error}
        onRetry={reload}
        staleAt={overview ? Date.now() : null}
        skeleton="cards"
        empty={{
          title: '还没有项目概览',
          reason: '确认 Studio 服务已启动，并初始化一个项目。',
          actionLabel: '打开向导',
          href: '/wizard',
        }}
      >
        {overview ? (
          <div className="ds-stack" style={{ gap: 16 }}>
            <NextActionCard action={action} />

            <div className="ds-kpi-grid">
              <Kpi
                label="最新数据版本"
                value={overview.latest_data_version?.name ?? '—'}
                sub={`共 ${formatCount(overview.data_versions_count)} 个版本`}
              />
              <Kpi
                label="最新 run"
                value={
                  latest ? (
                    <span className="ds-row">
                      <StatusDot
                        tone={toneForStatus(latest.status)}
                        label={runStatusLabel(latest.status)}
                        raw={latest.status}
                        size="sm"
                        pulse
                      />
                    </span>
                  ) : (
                    '—'
                  )
                }
                sub={latest ? <code translate="no">{latest.id}</code> : '还没有运行记录'}
              />
              <Kpi
                label="门禁通过"
                value={latestEval ? `${latestEval.gates_passed}/${latestEval.gates_total}` : '—'}
                sub={latestEval ? `通过率 ${formatRatio(latestEval.pass_rate)}` : '等待评测结果'}
              />
              <Kpi
                label="当前服务线"
                value={
                  health?.gateway
                    ? `${health.gateway.lines_online ?? 0}/${health.gateway.lines_total ?? 0}`
                    : '—'
                }
                sub={health?.gateway?.reachable ? '推理网关在线' : '推理网关未连接'}
              />
            </div>

            <div className="ds-cols">
              <div className="ds-stack" style={{ gap: 16 }}>
                <Card>
                  <CardHead
                    title="最近一次运行"
                    sub={latest ? <code translate="no">{latest.id}</code> : undefined}
                    actions={
                      latest ? (
                        <Link
                          className="ds-btn"
                          data-variant="ghost"
                          data-size="sm"
                          to={`/train?run=${encodeURIComponent(latest.id)}`}
                        >
                          查看详情
                          <Icon name="arrowRight" size={13} />
                        </Link>
                      ) : undefined
                    }
                  />
                  {latest ? (
                    <>
                      <PipelineStages
                        stages={latestStages}
                        activeStageId={latest.current_stage}
                        onSelect={() => undefined}
                      />
                      <div style={{ marginTop: 12 }}>
                        <ConclusionCard
                          identity={{
                            runId: latest.id,
                            preset: latest.preset,
                            dataVersion: latest.data_version ?? undefined,
                            createdAt: latest.started_at,
                          }}
                          verdict={latest.verdict}
                          verdictReason={conclusionReason(overview.conclusion)}
                          baseline={
                            overview.conclusion?.baseline_run_id
                              ? { runId: overview.conclusion.baseline_run_id }
                              : null
                          }
                          deltaPp={overview.conclusion?.delta_pp ?? null}
                          comparable={overview.conclusion?.comparable !== false}
                          primaryAction={
                            latest.verdict === 'fail'
                              ? {
                                  label: '看失败样例',
                                  href: `/eval?run=${encodeURIComponent(latest.id)}`,
                                }
                              : {
                                  label: '查看运行',
                                  href: `/train?run=${encodeURIComponent(latest.id)}`,
                                }
                          }
                        />
                      </div>
                    </>
                  ) : (
                    <div className="ds-empty ds-small">
                      <Icon name="train" size={20} />
                      <p>还没有运行记录。导入数据后即可开始第一轮。</p>
                      <Link className="ds-btn" data-variant="secondary" to="/train">
                        去训练
                      </Link>
                    </div>
                  )}
                </Card>

                <Card padding="none">
                  <div style={{ padding: '14px 16px 0' }}>
                    <CardHead
                      title="最近运行"
                      actions={
                        <Link className="ds-btn" data-variant="ghost" data-size="sm" to="/train">
                          全部
                        </Link>
                      }
                    />
                  </div>
                  <TableWrap label="最近运行">
                    <Table caption="最近运行、状态、结论、预设、用时">
                      <thead>
                        <tr>
                          <th scope="col">run</th>
                          <th scope="col">状态</th>
                          <th scope="col">结论</th>
                          <th scope="col">预设</th>
                          <th scope="col" data-align="right">
                            用时
                          </th>
                          <th scope="col">操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {recentRuns.length === 0 ? (
                          <TableEmptyRow colSpan={6}>还没有运行记录。</TableEmptyRow>
                        ) : (
                          recentRuns.slice(0, 8).map((run: RunLite) => (
                            <tr key={run.id}>
                              <td>
                                <code translate="no">{shortSha(run.id, 20)}</code>
                              </td>
                              <td>
                                <StatusDot
                                  tone={toneForStatus(run.status)}
                                  label={runStatusLabel(run.status)}
                                  raw={run.status}
                                  size="sm"
                                />
                              </td>
                              <td>
                                <RunVerdict verdict={run.verdict} />
                              </td>
                              <td>
                                <Badge tone="neutral" mono>
                                  {run.preset}
                                </Badge>
                              </td>
                              <td data-align="right">{formatDuration(run.duration_s)}</td>
                              <td>
                                <Link
                                  className="ds-btn"
                                  data-variant="ghost"
                                  data-size="sm"
                                  to={`/train?run=${encodeURIComponent(run.id)}`}
                                >
                                  查看
                                </Link>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </Table>
                  </TableWrap>
                </Card>
              </div>

              <div className="ds-stack" style={{ gap: 16 }}>
                <Card>
                  <CardHead
                    title="环境与连接"
                    actions={
                      <Link className="ds-btn" data-variant="ghost" data-size="sm" to="/ops">
                        运维
                      </Link>
                    }
                  />
                  <div className="ds-stack" style={{ gap: 0 }}>
                    <div className="ds-health-row">
                      <span>Studio API</span>
                      <StatusDot
                        tone={health ? 'pass' : healthState.error ? 'fail' : 'run'}
                        label={health ? '已连接' : healthState.error ? '断开' : '检测中'}
                        size="sm"
                      />
                    </div>
                    <div className="ds-health-row">
                      <span>配置校验</span>
                      <StatusDot
                        tone={
                          health?.config_valid === false
                            ? 'fail'
                            : health?.config_valid
                              ? 'pass'
                              : 'unknown'
                        }
                        label={
                          health?.config_valid === false
                            ? '有错误'
                            : health?.config_valid
                              ? '有效'
                              : '未知'
                        }
                        size="sm"
                      />
                    </div>
                    <div className="ds-health-row">
                      <span>工作目录</span>
                      <StatusDot
                        tone={
                          health?.work_root
                            ? health.work_root.writable
                              ? 'pass'
                              : 'fail'
                            : 'unknown'
                        }
                        label={
                          health?.work_root
                            ? health.work_root.writable
                              ? '可写'
                              : '不可写'
                            : '未知'
                        }
                        size="sm"
                      />
                    </div>
                    <div className="ds-health-row">
                      <span>训练设备</span>
                      <span className="ds-small">
                        {device === null
                          ? '未知'
                          : device === 'mock'
                            ? 'mock 适配器'
                            : device.toUpperCase()}
                      </span>
                    </div>
                    <div className="ds-health-row">
                      <span>磁盘剩余</span>
                      <span className="ds-small">{formatBytes(diskFree)}</span>
                    </div>
                    <div className="ds-health-row">
                      <span>Provider</span>
                      <span className="ds-small">
                        {providers === null ? '—' : `${providers} 个`}
                      </span>
                    </div>
                    <div className="ds-health-row">
                      <span>推理网关</span>
                      <StatusDot
                        tone={health?.gateway?.reachable ? 'pass' : 'idle'}
                        label={
                          health?.gateway?.reachable
                            ? `${health.gateway.lines_online ?? 0}/${health.gateway.lines_total ?? 0} 在线`
                            : '未连接'
                        }
                        size="sm"
                      />
                    </div>
                  </div>
                  {health?.version ? (
                    <p className="ds-tiny ds-muted" style={{ marginTop: 8 }}>
                      服务版本 {health.version}
                    </p>
                  ) : null}
                </Card>
              </div>
            </div>

            <Card>
              <CardHead
                title="最近数据版本"
                sub="最多显示 3 个版本"
                actions={
                  <Link className="ds-btn" data-variant="ghost" data-size="sm" to="/data">
                    全部
                  </Link>
                }
              />
              {recentVersions.length === 0 ? (
                <p className="ds-small ds-muted">还没有数据版本。</p>
              ) : (
                <div className="ds-vlist">
                  {recentVersions.slice(0, 3).map((version: DataVersionLite) => (
                    <Link
                      className="ds-vitem"
                      key={version.id}
                      to={`/data?sel=${encodeURIComponent(version.id)}`}
                    >
                      <span className="ds-vt">{version.name}</span>
                      <span className="ds-vs">
                        <code translate="no">{shortSha(version.sha)}</code>
                        <span>{formatCount(version.train_count ?? null)} 训练</span>
                        <span>{formatCount(version.heldout_count ?? null)} 评测</span>
                      </span>
                    </Link>
                  ))}
                </div>
              )}
            </Card>
          </div>
        ) : null}
      </AsyncPanel>
    </>
  );
}

/** Exported for pages that receive `recent_versions` in another envelope. */
export function versionsFrom(value: unknown): DataVersionLite[] {
  return listOf<DataVersionLite>(value, 'versions');
}
