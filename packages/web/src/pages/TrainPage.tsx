import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../app/context';
import { AsyncPanel, derivePanelState, toPanelError } from '../components/domain/AsyncPanel';
import { LossChart } from '../components/domain/LossChart';
import { LogTail } from '../components/domain/LogTail';
import { PipelineStages } from '../components/domain/PipelineStages';
import { StatusDot } from '../components/domain/StatusDot';
import { Badge } from '../components/ui/Badge';
import { Banner } from '../components/ui/Banner';
import { Button } from '../components/ui/Button';
import { Card, CardHead, Kpi } from '../components/ui/Card';
import { Dialog } from '../components/ui/Dialog';
import { Field, Select } from '../components/ui/Field';
import { PageHeader } from '../components/ui/PageHeader';
import { Table, TableEmptyRow, TableWrap } from '../components/ui/Table';
import { Tabs } from '../components/ui/Tabs';
import { useToast } from '../components/ui/Toast';
import { Icon } from '../components/ui/icons';
import { ApiError } from '../lib/apiClient';
import {
  formatBytes,
  formatCount,
  formatDateTime,
  formatDuration,
  rawLabel,
  shortSha,
} from '../lib/format';
import { listOf } from '../lib/normalise';
import { runStatusLabel, toneForStatus, verdictLabel, verdictTone } from '../lib/statusMap';
import type { DataVersionLite, RunDetail, RunLite, RunLogs, StageArtifact } from '../lib/types';
import { useAsync, usePolling } from '../lib/usePolling';
import { useUrlState } from '../lib/useUrlState';

const ADAPTERS = ['mock', 'sft', 'command'];

function stageName(stages: Array<{ id: string; label?: string }>, id: string): string {
  return stages.find((stage) => stage.id === id)?.label ?? rawLabel(id);
}

interface NewRunForm {
  dataVersion: string;
  preset: string;
  adapter: string;
}

export function TrainPage() {
  const { api, meta } = useApp();
  const { get, set } = useUrlState();
  const toast = useToast();

  const runsState = usePolling((signal) => api.get<unknown>('/api/runs', { signal }), {
    intervalMs: 3000,
  });
  const runs = useMemo(() => listOf<RunLite>(runsState.data, 'runs'), [runsState.data]);
  const versionsState = useAsync(
    (signal) => api.get<unknown>('/api/data/versions', { signal }),
    [api],
  );
  const versions = listOf<DataVersionLite>(versionsState.data, 'versions');

  const requestedRun = get('run');
  const runMissing =
    Boolean(requestedRun) && runs.length > 0 && !runs.some((run) => run.id === requestedRun);
  const selectedRunId =
    requestedRun && runs.some((run) => run.id === requestedRun)
      ? requestedRun
      : (runs[0]?.id ?? requestedRun ?? null);
  useEffect(() => {
    if (runs.length === 0) return;
    // A missing id keeps the URL as the user wrote it and shows a banner; only
    // the initial selection (or a later manual pick) writes the fallback back.
    if (runMissing) return;
    if (requestedRun !== selectedRunId) set({ run: selectedRunId });
  }, [runs.length, requestedRun, selectedRunId, runMissing, set]);

  const detailState = usePolling(
    (signal) =>
      selectedRunId
        ? api.get<RunDetail>(`/api/runs/${encodeURIComponent(selectedRunId)}`, { signal })
        : Promise.resolve(null),
    { intervalMs: 1000, enabled: Boolean(selectedRunId) },
  );
  const detail = detailState.data;

  const pipelineStages: Array<{ id: string; label?: string }> = (
    detail?.stages?.length ? detail.stages : (meta?.stages ?? [])
  ).map((stage: { id: string; label?: string }) => ({ id: stage.id, label: stage.label }));

  const stageParam = get('stage');
  const stageId =
    stageParam && pipelineStages.some((stage) => stage.id === stageParam)
      ? stageParam
      : (pipelineStages[0]?.id ?? null);

  const logsState = usePolling(
    (signal) =>
      selectedRunId
        ? api.get<RunLogs>(
            `/api/runs/${encodeURIComponent(selectedRunId)}/logs?tail=200${
              stageId ? `&stage=${encodeURIComponent(stageId)}` : ''
            }`,
            { signal },
          )
        : Promise.resolve(null),
    { intervalMs: 1000, enabled: Boolean(selectedRunId) },
  );

  const artifactsState = useAsync(
    (signal) =>
      selectedRunId
        ? api.get<unknown>(`/api/runs/${encodeURIComponent(selectedRunId)}/artifacts`, { signal })
        : Promise.resolve(null),
    [api, selectedRunId],
    { enabled: Boolean(selectedRunId) },
  );
  const artifacts = listOf<StageArtifact>(artifactsState.data, 'artifacts');

  const runningLocally = runs.find((run) => run.status === 'running' || run.status === 'queued');

  // ------------------------------------------------------------ create run
  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState<NewRunForm>({ dataVersion: '', preset: '', adapter: 'mock' });
  const [creating, setCreating] = useState(false);
  const [createError, setCreateError] = useState<unknown>(null);
  const lastPreset = meta?.presets?.[0]?.id ?? '';
  const lastAdapter = runs[0]?.adapter || 'mock';

  const openCreate = () => {
    setForm({
      dataVersion: versions[0]?.id ?? '',
      preset: lastPreset,
      adapter: ADAPTERS.includes(lastAdapter) ? lastAdapter : 'mock',
    });
    setCreateError(null);
    setCreateOpen(true);
  };

  // `?new=1` is the deep link the wizard and Overview use for "start a run".
  // The ref keeps the one-shot open from repeating while the URL clears.
  const newRequested = get('new') === '1';
  const openedNew = useRef(false);
  useEffect(() => {
    if (!newRequested || openedNew.current) return;
    openedNew.current = true;
    openCreate();
    set({ new: null });
  }, [newRequested, openCreate, set]);

  const submitCreate = async () => {
    setCreating(true);
    setCreateError(null);
    try {
      const body: Record<string, string> = { adapter: form.adapter };
      if (form.dataVersion !== '') body.data_version = form.dataVersion;
      if (form.preset !== '') body.preset = form.preset;
      const created = await api.post<{ id: string }>('/api/runs', body);
      setCreateOpen(false);
      set({ run: created.id, stage: null });
      toast.push('已提交运行，进度会自动刷新。');
      runsState.refetch();
    } catch (caught) {
      setCreateError(caught);
    } finally {
      setCreating(false);
    }
  };

  // ------------------------------------------------------------- retry stage
  const [retryStage, setRetryStage] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [retryError, setRetryError] = useState<unknown>(null);

  const submitRetry = async () => {
    if (!selectedRunId || !retryStage) return;
    setRetrying(true);
    setRetryError(null);
    try {
      await api.post(
        `/api/runs/${encodeURIComponent(selectedRunId)}/stages/${encodeURIComponent(retryStage)}/run`,
        {},
      );
      setRetryStage(null);
      toast.push(`已重新提交阶段 ${retryStage}。`);
      detailState.refetch();
      logsState.refetch();
      runsState.refetch();
    } catch (caught) {
      setRetryError(caught);
    } finally {
      setRetrying(false);
    }
  };

  const reloadAll = () => {
    runsState.refetch();
    detailState.refetch();
    logsState.refetch();
    artifactsState.reload();
  };

  const detailPanel = derivePanelState({
    loading: detailState.loading,
    error: detailState.error,
    data: detail,
    stale: Boolean(detail) && Boolean(detailState.error),
  });
  const runsPanel = derivePanelState({
    loading: runsState.loading,
    error: runsState.error,
    data: runsState.data,
    isEmpty: runsState.data !== null && runs.length === 0,
    stale: Boolean(runsState.data) && Boolean(runsState.error),
  });
  const createFailure = toPanelError(createError);
  const retryFailure = toPanelError(retryError);
  const train = detail?.train ?? null;
  const finalLoss =
    train?.final_loss ??
    (train && train.loss.length > 0 ? train.loss[train.loss.length - 1].loss : null);

  return (
    <>
      <PageHeader
        eyebrow="工作台"
        title="训练"
        sub={
          <>
            运行由本机流水线执行；关闭页面不会中断。
            {meta?.active_run || runningLocally ? (
              <span className="ds-small ds-muted">有运行正在进行</span>
            ) : null}
          </>
        }
        actions={
          <>
            <Button variant="secondary" icon="refresh" onClick={reloadAll}>
              刷新
            </Button>
            <Button variant="primary" icon="plus" onClick={openCreate}>
              新建运行
            </Button>
          </>
        }
      />

      {runMissing ? (
        <Banner
          tone="warn"
          title="未找到该运行"
          live="status"
          action={
            <Button variant="secondary" size="sm" onClick={() => set({ run: selectedRunId })}>
              查看最近运行
            </Button>
          }
        >
          <span className="ds-small">
            运行 “{requestedRun}” 不在当前列表中；下面显示最近的运行，地址保持不变。
          </span>
        </Banner>
      ) : null}

      <div className="ds-data-layout">
        <Card padding="tight">
          <CardHead title="运行记录" headingLevel={2} />
          <AsyncPanel
            state={runsPanel}
            label="运行记录"
            error={runsState.error}
            onRetry={runsState.refetch}
            staleAt={runsState.updatedAt}
            empty={{
              title: '还没有运行记录',
              reason: '选择数据版本与预设后即可开始第一轮训练。',
              actionLabel: '新建运行',
              onAction: openCreate,
            }}
          >
            <div className="ds-vlist">
              {runs.map((run) => (
                <button
                  key={run.id}
                  type="button"
                  className="ds-vitem"
                  aria-current={run.id === selectedRunId ? 'true' : undefined}
                  onClick={() => set({ run: run.id, stage: null })}
                >
                  <span className="ds-vt">
                    <StatusDot
                      tone={toneForStatus(run.status)}
                      label={runStatusLabel(run.status)}
                      raw={run.status}
                      size="sm"
                      pulse
                    />
                    <code translate="no">{shortSha(run.id, 18)}</code>
                  </span>
                  <span className="ds-vs">
                    {run.verdict ? (
                      <StatusDot
                        tone={verdictTone(run.verdict)}
                        label={verdictLabel(run.verdict)}
                        size="sm"
                      />
                    ) : (
                      <span>未评测</span>
                    )}
                    <span>{run.preset || '默认预设'}</span>
                    <span>{formatDuration(run.duration_s)}</span>
                  </span>
                  <span className="ds-vs">{formatDateTime(run.started_at ?? null)}</span>
                </button>
              ))}
            </div>
          </AsyncPanel>
        </Card>

        <div className="ds-stack" style={{ gap: 16 }}>
          {!selectedRunId ? (
            <Card>
              <div className="ds-empty">
                <Icon name="train" size={22} />
                <h3>还没有可查看的运行</h3>
                <p>选择数据版本与预设后提交一次运行。</p>
                <Button variant="primary" icon="plus" onClick={openCreate}>
                  新建运行
                </Button>
              </div>
            </Card>
          ) : (
            <AsyncPanel
              state={detailPanel}
              label="运行详情"
              error={detailState.error}
              onRetry={detailState.refetch}
              staleAt={detailState.updatedAt}
              skeleton="cards"
            >
              {detail ? (
                <Card>
                  <CardHead
                    title={
                      <span className="ds-row">
                        <code translate="no">{detail.id}</code>
                        <StatusDot
                          tone={toneForStatus(detail.status)}
                          label={runStatusLabel(detail.status)}
                          raw={detail.status}
                          size="sm"
                          pulse
                        />
                      </span>
                    }
                    sub={`${formatDateTime(detail.started_at ?? detail.created_at)} · ${
                      detail.training.adapter || '适配器未登记'
                    }`}
                    actions={
                      <div className="ds-row">
                        <Badge tone="neutral" mono>
                          {detail.training.preset || '默认预设'}
                        </Badge>
                        {detail.data_version ? (
                          <Badge tone="neutral">
                            {detail.data_version.name || detail.data_version.id}
                          </Badge>
                        ) : null}
                      </div>
                    }
                  />

                  {detail.error?.message ? (
                    <Banner tone="fail" title={detail.error.message} live="alert">
                      {detail.error.code ? (
                        <span className="ds-small">
                          <code translate="no">{detail.error.code}</code>
                        </span>
                      ) : undefined}
                    </Banner>
                  ) : null}

                  <div className="ds-kpi-grid" style={{ marginTop: 12 }}>
                    <Kpi
                      label="进度"
                      value={
                        train?.step !== null && train?.step !== undefined
                          ? `${formatCount(train.step)}${train.total_steps ? ` / ${formatCount(train.total_steps)}` : ''}`
                          : '—'
                      }
                      sub={
                        train?.progress !== null && train?.progress !== undefined
                          ? `${(train.progress * 100).toFixed(0)}%`
                          : undefined
                      }
                    />
                    <Kpi
                      label="最终 loss"
                      value={finalLoss !== null ? finalLoss.toFixed(3) : '—'}
                      sub={train?.downsampled ? '曲线已降采样' : undefined}
                    />
                    <Kpi
                      label="用时"
                      value={formatDuration(detail.duration_s)}
                      sub={
                        train?.eta_s !== null && train?.eta_s !== undefined
                          ? `预计剩余 ${formatDuration(train.eta_s)}`
                          : undefined
                      }
                    />
                    <Kpi
                      label="结论"
                      value={
                        detail.verdict ? (
                          <StatusDot
                            tone={verdictTone(detail.verdict)}
                            label={verdictLabel(detail.verdict)}
                            size="sm"
                          />
                        ) : (
                          '—'
                        )
                      }
                      sub={
                        detail.links?.eval ? (
                          <Link to={detail.links.eval}>查看评测</Link>
                        ) : undefined
                      }
                    />
                  </div>

                  <div className="ds-meta-grid" style={{ marginTop: 12 }}>
                    {train?.lr !== null && train?.lr !== undefined ? (
                      <span className="ds-small ds-muted">lr {train.lr}</span>
                    ) : null}
                    {train?.tokens_per_s !== null && train?.tokens_per_s !== undefined ? (
                      <span className="ds-small ds-muted">
                        {formatCount(Math.round(train.tokens_per_s))} tokens/s
                      </span>
                    ) : null}
                    {train?.device ? (
                      <span className="ds-small ds-muted">device {train.device}</span>
                    ) : null}
                    {detail.run_sha ? (
                      <span className="ds-small ds-muted">
                        run sha <code translate="no">{shortSha(detail.run_sha)}</code>
                      </span>
                    ) : null}
                  </div>

                  {detail.stages.length > 0 ? (
                    <div style={{ marginTop: 16 }}>
                      <PipelineStages
                        stages={detail.stages}
                        activeStageId={stageId}
                        showArtifacts
                        onSelect={(id) => set({ stage: id })}
                        onViewLogs={(id) => set({ stage: id })}
                        onRetry={(id) => {
                          setRetryError(null);
                          setRetryStage(id);
                        }}
                      />
                    </div>
                  ) : (
                    <p className="ds-small ds-muted" style={{ marginTop: 12 }}>
                      流水线尚未写入阶段记录；日志会在引擎开始后出现。
                    </p>
                  )}
                </Card>
              ) : null}
            </AsyncPanel>
          )}

          {selectedRunId ? (
            <div className="ds-monitor-grid">
              <Card>
                <CardHead
                  title="Loss 曲线"
                  sub={train?.total_steps ? `总步数 ${formatCount(train.total_steps)}` : undefined}
                />
                <AsyncPanel
                  state={
                    detailState.loading && !detail
                      ? 'loading'
                      : detailState.error && !detail
                        ? 'error'
                        : 'success'
                  }
                  label="Loss 曲线"
                  error={detail ? null : detailState.error}
                  onRetry={detailState.refetch}
                  skeleton="chart"
                >
                  {train ? (
                    <LossChart
                      loss={train.loss}
                      downsampled={train.downsampled}
                      totalSteps={train.total_steps}
                    />
                  ) : (
                    <div className="ds-empty ds-small">
                      <Icon name="train" size={18} />
                      <p>还没有训练曲线数据。</p>
                    </div>
                  )}
                </AsyncPanel>
              </Card>

              <Card>
                <CardHead
                  title="日志"
                  actions={
                    <Tabs
                      label="日志阶段"
                      value={stageId ?? ''}
                      onChange={(id) => set({ stage: id })}
                      tabs={pipelineStages.map((stage) => ({
                        id: stage.id,
                        label: stage.label ?? rawLabel(stage.id),
                      }))}
                    />
                  }
                />
                <LogTail
                  lines={logsState.data?.lines ?? []}
                  label={`阶段 ${stageId ? stageName(pipelineStages, stageId) : '运行'} 日志`}
                  loading={logsState.loading}
                  onRefresh={logsState.refetch}
                  emptyText={
                    logsState.data && !logsState.data.available
                      ? '该阶段还没有日志文件。'
                      : '暂无日志。'
                  }
                />
                {logsState.data?.truncated ? (
                  <p className="ds-chart-note">仅显示末尾 200 行。</p>
                ) : null}
                {logsState.error ? (
                  <p className="ds-chart-note ds-warn-text">
                    {toPanelError(logsState.error)?.message ?? '日志刷新失败'}
                  </p>
                ) : null}
              </Card>
            </div>
          ) : null}

          {selectedRunId ? (
            <Card padding="none">
              <div style={{ padding: '14px 16px 0' }}>
                <CardHead
                  title="产物"
                  sub={artifacts.length > 0 ? `${artifacts.length} 个文件` : undefined}
                  actions={
                    <Button
                      variant="ghost"
                      size="sm"
                      icon="refresh"
                      loading={artifactsState.loading}
                      onClick={artifactsState.reload}
                    >
                      刷新
                    </Button>
                  }
                />
              </div>
              <TableWrap label="运行产物">
                <Table caption="运行产物名称、路径、大小与 sha">
                  <thead>
                    <tr>
                      <th scope="col">名称</th>
                      <th scope="col">sha</th>
                      <th scope="col" data-align="right">
                        大小
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {artifacts.length === 0 ? (
                      <TableEmptyRow colSpan={3}>还没有产物。</TableEmptyRow>
                    ) : (
                      artifacts.map((artifact) => (
                        <tr key={`${artifact.name}-${artifact.sha}`}>
                          <td data-wrap="true">
                            <div>{artifact.name || '未命名'}</div>
                            <div className="ds-tiny ds-muted">
                              <code translate="no">{artifact.path}</code>
                            </div>
                          </td>
                          <td>
                            <code translate="no">{shortSha(artifact.sha)}</code>
                          </td>
                          <td data-align="right">{formatBytes(artifact.bytes)}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </Table>
              </TableWrap>
            </Card>
          ) : null}
        </div>
      </div>

      <Dialog
        open={createOpen}
        title="新建运行"
        description="运行在当前项目的工作目录中执行，可随时关闭页面；进度与日志会从服务端刷新。"
        onClose={() => setCreateOpen(false)}
        busy={creating}
        footer={
          <>
            <Button variant="ghost" onClick={() => setCreateOpen(false)} disabled={creating}>
              取消
            </Button>
            <Button variant="primary" loading={creating} onClick={submitCreate}>
              开始运行
            </Button>
          </>
        }
      >
        <div className="ds-stack">
          {createFailure ? (
            <Banner tone="fail" title={createFailure.message} live="alert">
              {createFailure.hint ? <div className="ds-small">{createFailure.hint}</div> : null}
              {createFailure.fieldPath ? (
                <div className="ds-tiny">
                  字段：<code translate="no">{createFailure.fieldPath}</code>
                </div>
              ) : null}
              {createError instanceof ApiError && createError.conflictRunId ? (
                <div style={{ marginTop: 8 }}>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => {
                      const activeId = createError.conflictRunId as string;
                      setCreateOpen(false);
                      set({ run: activeId, stage: null });
                    }}
                  >
                    查看正在运行的 run
                  </Button>
                </div>
              ) : null}
            </Banner>
          ) : null}
          <Field
            label="数据版本"
            htmlFor="ds-run-data"
            hint="只列出已冻结的版本；运行开始后不再改变。"
          >
            <Select
              id="ds-run-data"
              value={form.dataVersion}
              onChange={(event) => setForm({ ...form, dataVersion: event.target.value })}
            >
              <option value="">使用配置中的默认数据</option>
              {versions.map((version) => (
                <option key={version.id} value={version.id}>
                  {version.name} · {shortSha(version.sha)}
                </option>
              ))}
            </Select>
          </Field>
          <Field
            label="模型预设"
            htmlFor="ds-run-preset"
            hint="预设来自项目配置；未下载的预设可能无法用于真实 adapter。"
          >
            <Select
              id="ds-run-preset"
              value={form.preset}
              onChange={(event) => setForm({ ...form, preset: event.target.value })}
            >
              <option value="">使用配置中的默认预设</option>
              {(meta?.presets ?? []).map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.display_name ?? preset.id}
                  {preset.present === false ? '（未下载）' : ''}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="训练适配器" htmlFor="ds-run-adapter">
            <Select
              id="ds-run-adapter"
              value={form.adapter}
              onChange={(event) => setForm({ ...form, adapter: event.target.value })}
            >
              {ADAPTERS.map((adapter) => (
                <option key={adapter} value={adapter}>
                  {adapter}
                </option>
              ))}
            </Select>
          </Field>
          <Banner tone="info" title="同名步骤由配置决定">
            阶段顺序、门禁与超时都来自项目配置；这个表单只提交数据版本、预设和适配器。
          </Banner>
        </div>
      </Dialog>

      <Dialog
        open={retryStage !== null}
        title={`重试阶段 ${retryStage ? stageName(pipelineStages, retryStage) : ''}`}
        description="只会重新执行这一个阶段；前置阶段必须已完成或跳过。"
        onClose={() => setRetryStage(null)}
        busy={retrying}
        size="sm"
        footer={
          <>
            <Button variant="ghost" onClick={() => setRetryStage(null)} disabled={retrying}>
              取消
            </Button>
            <Button variant="primary" loading={retrying} onClick={submitRetry}>
              重试阶段
            </Button>
          </>
        }
      >
        {retryFailure ? (
          <Banner tone="fail" title={retryFailure.message} live="alert">
            {retryFailure.hint ? <div className="ds-small">{retryFailure.hint}</div> : null}
          </Banner>
        ) : (
          <p className="ds-small ds-muted">若前置阶段未完成，服务端会拒绝这次重试并说明原因。</p>
        )}
      </Dialog>
    </>
  );
}
