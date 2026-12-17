import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../app/context';
import { AsyncPanel, derivePanelState, toPanelError } from '../components/domain/AsyncPanel';
import { PathBreadcrumb } from '../components/domain/PathBreadcrumb';
import { StatusDot } from '../components/domain/StatusDot';
import { SwitchModelModal, type SwitchTarget } from '../components/domain/SwitchModelModal';
import { Badge } from '../components/ui/Badge';
import { Banner } from '../components/ui/Banner';
import { Button } from '../components/ui/Button';
import { Card, CardHead } from '../components/ui/Card';
import { ConfirmDialog } from '../components/ui/Dialog';
import { Switch } from '../components/ui/Field';
import { PageHeader } from '../components/ui/PageHeader';
import { useToast } from '../components/ui/Toast';
import { Icon } from '../components/ui/icons';
import { formatDateTime, shortSha } from '../lib/format';
import { ApiError } from '../lib/apiClient';
import { listOf } from '../lib/normalise';
import { gatewayLabel, gatewayTone } from '../lib/statusMap';
import type {
  CandidateItem,
  CandidatesPayload,
  InferenceLine,
  InferenceLinesPayload,
} from '../lib/types';
import { useAsync, usePolling } from '../lib/usePolling';

function normaliseCandidates(value: unknown): CandidateItem[] {
  return listOf<CandidateItem>(value, 'items').map((item) => ({
    ...item,
    current: item.current ?? item.is_current,
    mtime: item.mtime ?? item.created_at ?? null,
  }));
}

export function ModelsPage() {
  const { api } = useApp();
  const toast = useToast();

  const linesState = usePolling(
    (signal) => api.get<InferenceLinesPayload>('/api/inference/lines', { signal }),
    { intervalMs: 10_000 },
  );
  const payload = linesState.data;
  const lines = payload?.lines ?? [];

  const [switchLineName, setSwitchLineName] = useState<string | null>(null);
  const [switching, setSwitching] = useState(false);
  const [switchError, setSwitchError] = useState<unknown>(null);

  const candidatesState = useAsync(
    (signal) =>
      switchLineName
        ? api.get<CandidatesPayload>(
            `/api/inference/lines/${encodeURIComponent(switchLineName)}/candidates`,
            { signal },
          )
        : Promise.resolve(null),
    [api, switchLineName],
    { enabled: Boolean(switchLineName) },
  );
  const candidates = normaliseCandidates(candidatesState.data);
  const switchLine = lines.find((line) => line.name === switchLineName) ?? null;

  const [reloadTarget, setReloadTarget] = useState<string | null>(null);
  const [reloading, setReloading] = useState(false);
  const [reloadError, setReloadError] = useState<unknown>(null);
  const [autoBusy, setAutoBusy] = useState<string | null>(null);

  const openSwitch = (name: string) => {
    setSwitchError(null);
    setSwitchLineName(name);
  };

  const submitSwitch = async (target: SwitchTarget) => {
    if (!switchLineName) return;
    setSwitching(true);
    setSwitchError(null);
    try {
      await api.post(
        `/api/inference/lines/${encodeURIComponent(switchLineName)}/switch`,
        target.kind === 'candidate' ? { candidate: target.value } : { path: target.value },
      );
      setSwitchLineName(null);
      toast.push('模型切换请求已提交，正在重载。');
      linesState.refetch();
      candidatesState.reload();
    } catch (caught) {
      setSwitchError(caught);
    } finally {
      setSwitching(false);
    }
  };

  const submitReload = async () => {
    if (!reloadTarget) return;
    setReloading(true);
    setReloadError(null);
    try {
      await api.post(`/api/inference/lines/${encodeURIComponent(reloadTarget)}/reload`, {});
      setReloadTarget(null);
      toast.push('已提交重载请求。');
      linesState.refetch();
    } catch (caught) {
      setReloadError(caught);
    } finally {
      setReloading(false);
    }
  };

  const toggleAutoUpdate = async (line: InferenceLine) => {
    setAutoBusy(line.name);
    try {
      await api.post(`/api/inference/lines/${encodeURIComponent(line.name)}/auto-update`, {
        enabled: !line.auto_update,
      });
      toast.push(`已${line.auto_update ? '关闭' : '开启'} ${line.name} 的自动更新。`);
      linesState.refetch();
    } catch (caught) {
      const failure = toPanelError(caught);
      toast.push(failure?.message ?? '自动更新设置失败。', 'error');
    } finally {
      setAutoBusy(null);
    }
  };

  const panel = derivePanelState({
    loading: linesState.loading,
    error: linesState.error,
    data: payload,
    isEmpty: payload !== null && lines.length === 0,
    stale: Boolean(payload) && Boolean(linesState.error),
  });
  const reloadFailure = toPanelError(reloadError);
  // A failed switch keeps the dialog open; when the server rolled the pointer
  // back, the dialog must say which model is serving now.
  const switchRollback =
    switchError instanceof ApiError && switchError.rolledBack ? (switchError.previous ?? {}) : null;

  return (
    <>
      <PageHeader
        eyebrow="服务"
        title="模型"
        sub={
          <>
            网关地址与状态由 Studio 服务汇总；管理密钥只保存在服务端。
            {payload?.gateway_base ? (
              <code className="ds-small" translate="no">
                {payload.gateway_base}
              </code>
            ) : null}
          </>
        }
        actions={
          <Button
            variant="secondary"
            icon="refresh"
            loading={linesState.loading && Boolean(payload)}
            onClick={linesState.refetch}
          >
            刷新
          </Button>
        }
      />

      {payload && !payload.reachable ? (
        <Banner
          tone="warn"
          title="推理网关当前不可达"
          live="status"
          action={
            <Button variant="secondary" size="sm" icon="refresh" onClick={linesState.refetch}>
              重试
            </Button>
          }
        >
          <span className="ds-small">
            下面显示的是配置中的模型线。启动网关后，状态与模型信息会自动更新；也可以到
            <Link to="/ops">运维</Link> 查看服务日志。
          </span>
        </Banner>
      ) : null}

      <AsyncPanel
        state={panel}
        label="模型线"
        error={linesState.error}
        onRetry={linesState.refetch}
        staleAt={linesState.updatedAt}
        skeleton="cards"
        empty={{
          title: '配置中没有模型线',
          reason: '在 distill.yaml 的 inference.lines 中定义至少一条模型线。',
          actionLabel: '打开配置',
          href: '/ops',
        }}
      >
        <div className="ds-stack" style={{ gap: 16 }}>
          {lines.map((line) => {
            const tone = gatewayTone(line.status);
            return (
              <Card key={line.name}>
                <CardHead
                  title={
                    <span className="ds-row">
                      {line.name}
                      <StatusDot
                        tone={tone}
                        label={gatewayLabel(line.status)}
                        raw={line.status}
                        size="sm"
                        pulse
                      />
                      {line.active ? <Badge tone="accent">默认</Badge> : null}
                      <Badge tone="neutral" mono>
                        {line.mode}
                      </Badge>
                    </span>
                  }
                  sub={
                    line.model_name || line.model ? (
                      <code translate="no">{line.model_name ?? line.model}</code>
                    ) : undefined
                  }
                  actions={
                    <div className="ds-row">
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => openSwitch(line.name)}
                        disabled={!payload?.reachable}
                        disabledReason="推理网关不可达"
                      >
                        切换模型
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        icon="refresh"
                        onClick={() => {
                          setReloadError(null);
                          setReloadTarget(line.name);
                        }}
                        disabled={!payload?.reachable}
                        disabledReason="推理网关不可达"
                      >
                        重载
                      </Button>
                    </div>
                  }
                />

                {line.last_error ? (
                  <Banner tone="fail" title="最近一次推理错误" live="off">
                    <span className="ds-small">{line.last_error}</span>
                  </Banner>
                ) : null}
                {line.detail ? (
                  <p className="ds-small ds-muted" style={{ marginTop: 6 }}>
                    {line.detail}
                  </p>
                ) : null}

                <dl className="ds-kv" style={{ marginTop: 12 }}>
                  <dt className="ds-k">当前模型</dt>
                  <dd className="ds-v">
                    <code translate="no">{line.model_name ?? line.model ?? '未登记'}</code>
                  </dd>
                  <dt className="ds-k">检查点</dt>
                  <dd className="ds-v">
                    <PathBreadcrumb path={line.ckpt_path} headChars={30} tailChars={28} />
                  </dd>
                  <dt className="ds-k">sha</dt>
                  <dd className="ds-v">
                    {line.sha ? (
                      <code translate="no">{shortSha(line.sha, 20)}</code>
                    ) : (
                      <span className="ds-muted">未登记</span>
                    )}
                  </dd>
                  <dt className="ds-k">端口 / GPU</dt>
                  <dd className="ds-v">
                    {line.port ?? '—'} / {line.gpu ?? '—'}
                  </dd>
                  <dt className="ds-k">候选检查点</dt>
                  <dd className="ds-v">
                    {typeof line.candidates_count === 'number' ? line.candidates_count : '—'} 个
                  </dd>
                  <dt className="ds-k">最近切换</dt>
                  <dd className="ds-v">
                    {line.last_switch_at ? formatDateTime(line.last_switch_at) : '未登记'}
                  </dd>
                  <dt className="ds-k">自动更新</dt>
                  <dd className="ds-v">
                    <Switch
                      checked={Boolean(line.auto_update)}
                      label={`${line.name} 自动更新`}
                      onChange={() => toggleAutoUpdate(line)}
                      disabled={!payload?.reachable || autoBusy === line.name}
                    />
                    {autoBusy === line.name ? (
                      <span className="ds-small ds-muted"> 正在保存…</span>
                    ) : null}
                  </dd>
                </dl>
              </Card>
            );
          })}

          <Card>
            <CardHead title="相关入口" />
            <div className="ds-row" style={{ flexWrap: 'wrap' }}>
              <Link className="ds-btn" data-variant="secondary" to="/playground">
                <Icon name="playground" size={14} />
                去试跑
              </Link>
              <Link className="ds-btn" data-variant="ghost" to="/ops">
                <Icon name="ops" size={14} />
                运维与日志
              </Link>
            </div>
          </Card>
        </div>
      </AsyncPanel>

      <SwitchModelModal
        open={switchLineName !== null}
        line={switchLine}
        candidates={candidates}
        candidatesLoading={candidatesState.loading}
        candidatesError={candidatesState.error}
        onRetryCandidates={candidatesState.reload}
        busy={switching}
        error={switchError}
        rollback={switchRollback}
        onClose={() => setSwitchLineName(null)}
        onConfirm={submitSwitch}
      />

      <ConfirmDialog
        open={reloadTarget !== null}
        title={`重载 ${reloadTarget ?? ''} 线`}
        description="重载会让该模型线短暂不可用；正在进行的请求可能失败。"
        confirmLabel="重载"
        busy={reloading}
        onCancel={() => setReloadTarget(null)}
        onConfirm={submitReload}
      >
        {reloadFailure ? (
          <Banner tone="fail" title={reloadFailure.message} live="alert">
            {reloadFailure.hint ? <div className="ds-small">{reloadFailure.hint}</div> : null}
          </Banner>
        ) : null}
      </ConfirmDialog>
    </>
  );
}
