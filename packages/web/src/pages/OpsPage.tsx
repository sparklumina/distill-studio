import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { useApp } from '../app/context';
import { AsyncPanel, derivePanelState, toPanelError } from '../components/domain/AsyncPanel';
import { ConfigFieldView } from '../components/domain/ConfigFieldView';
import { CopyButton } from '../components/domain/CopyButton';
import { DoctorList } from '../components/domain/DoctorList';
import { LogTail } from '../components/domain/LogTail';
import { PathBreadcrumb } from '../components/domain/PathBreadcrumb';
import { SplitDiff } from '../components/domain/SplitDiff';
import { Badge } from '../components/ui/Badge';
import { Banner } from '../components/ui/Banner';
import { Button } from '../components/ui/Button';
import { Card, CardHead } from '../components/ui/Card';
import { Dialog } from '../components/ui/Dialog';
import { Select, Textarea } from '../components/ui/Field';
import { PageHeader } from '../components/ui/PageHeader';
import { Tabs } from '../components/ui/Tabs';
import { useToast } from '../components/ui/Toast';
import { Icon } from '../components/ui/icons';
import { ApiError } from '../lib/apiClient';
import { applyDidYouMean } from '../lib/configFix';
import { downloadText } from '../lib/download';
import { NOT_RECORDED, formatClock, shortSha } from '../lib/format';
import type {
  ConfigPayload,
  ConfigSaveResult,
  DoctorPayload,
  ServiceLogs,
  ValidateResult,
  ValidationIssue,
} from '../lib/types';
import { useAsync, usePolling } from '../lib/usePolling';
import { useUrlState } from '../lib/useUrlState';

const TABS = [
  { id: 'config', label: '配置' },
  { id: 'doctor', label: '环境自检' },
  { id: 'service', label: '服务与日志' },
  { id: 'advanced', label: '高级编辑' },
] as const;

type TabId = (typeof TABS)[number]['id'];

function isTab(value: string | null): value is TabId {
  return value !== null && TABS.some((tab) => tab.id === value);
}

function targetLabel(target: string): string {
  if (target === 'studio') return 'Studio 服务';
  if (target === 'gateway') return '推理网关';
  if (target === 'supervisor') return '守护进程';
  if (target.startsWith('run:')) return `运行 ${shortSha(target.slice(4), 14)}`;
  return target;
}

function issuesFromFailure(error: unknown): ValidationIssue[] {
  if (!(error instanceof ApiError)) return [];
  if (!Array.isArray(error.errors)) return [];
  return error.errors.filter(
    (item): item is ValidationIssue => typeof item === 'object' && item !== null,
  );
}

/** Names of the inference lines declared by the saved configuration. */
function inferenceLineNames(parsed: Record<string, unknown> | undefined): string[] {
  const inference = parsed?.inference;
  if (typeof inference !== 'object' || inference === null) return [];
  const lines = (inference as Record<string, unknown>).lines;
  if (!Array.isArray(lines)) return [];
  const names: string[] = [];
  for (const line of lines) {
    if (typeof line !== 'object' || line === null) continue;
    const name = (line as Record<string, unknown>).name;
    if (typeof name === 'string' && name.trim() !== '') names.push(name);
  }
  return names;
}

/** Internal targets a click would navigate to; external and file links are left alone. */
function internalHref(target: EventTarget | null): string | null {
  const element = target as Element | null;
  const anchor =
    element && typeof element.closest === 'function' ? element.closest('a[href]') : null;
  if (!(anchor instanceof HTMLAnchorElement)) return null;
  if (anchor.target && anchor.target !== '_self') return null;
  if (anchor.hasAttribute('download') || (anchor.getAttribute('rel') ?? '').includes('external')) {
    return null;
  }
  const href = anchor.getAttribute('href');
  if (!href || !href.startsWith('/') || href.startsWith('//')) return null;
  return href;
}

function IssueList({
  issues,
  tone,
  raw,
  onApply,
}: {
  issues: ValidationIssue[];
  tone: 'fail' | 'warn';
  /** Current editor text; enables one-click fixes for unambiguous typos. */
  raw?: string;
  onApply?: (next: string) => void;
}) {
  if (issues.length === 0) return null;
  return (
    <ul className="ds-issue-list">
      {issues.map((issue, index) => {
        const fix =
          tone === 'fail' && raw !== undefined && onApply
            ? applyDidYouMean(raw, issue.field_path, issue.did_you_mean)
            : null;
        return (
          <li className="ds-issue" data-tone={tone} key={`${issue.code ?? 'issue'}-${index}`}>
            <div className="ds-row" style={{ flexWrap: 'wrap' }}>
              {issue.code ? (
                <Badge tone={tone} mono>
                  {issue.code}
                </Badge>
              ) : null}
              {issue.field_path ? (
                <code className="ds-small" translate="no">
                  {issue.field_path}
                </code>
              ) : null}
            </div>
            <div className="ds-small">{issue.message ?? '配置校验未通过。'}</div>
            {issue.hint ? <div className="ds-tiny ds-muted">{issue.hint}</div> : null}
            {issue.did_you_mean ? (
              <div className="ds-row ds-tiny" style={{ flexWrap: 'wrap' }}>
                <span>
                  建议：<code translate="no">{issue.did_you_mean}</code>
                </span>
                {fix ? (
                  <Button variant="ghost" size="sm" onClick={() => onApply?.(fix.next)}>
                    一键应用
                  </Button>
                ) : null}
              </div>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

export function OpsPage() {
  const { api, meta } = useApp();
  const { get, set } = useUrlState();
  const navigate = useNavigate();
  const location = useLocation();
  const toast = useToast();

  const requestedTab = get('tab');
  const tab: TabId = isTab(requestedTab) ? requestedTab : 'config';

  useEffect(() => {
    // Only own the query string while this page is the active route; leaving
    // for another page must not append `?tab=config` to it.
    if (location.pathname !== '/ops') return;
    if (!isTab(requestedTab)) set({ tab: 'config' });
  }, [location.pathname, requestedTab, set]);

  const configState = useAsync(
    (signal) => api.get<ConfigPayload>('/api/config', { signal }),
    [api],
  );
  const config = configState.data;

  const [rawDraft, setRawDraft] = useState<string | null>(null);
  const [expectedSha, setExpectedSha] = useState<string | null>(null);
  const lastRawRef = useRef<string | null>(null);
  const [validation, setValidation] = useState<ValidateResult | null>(null);
  const [validatedRaw, setValidatedRaw] = useState<string | null>(null);
  const [validating, setValidating] = useState(false);
  const [validateError, setValidateError] = useState<unknown>(null);
  const validateSeqRef = useRef(0);

  useEffect(() => {
    if (!config) return;
    setRawDraft((current) =>
      current === null || current === lastRawRef.current ? config.raw : current,
    );
    lastRawRef.current = config.raw;
    setExpectedSha(config.sha);
  }, [config]);

  const runValidate = useCallback(
    async (raw: string) => {
      const seq = validateSeqRef.current + 1;
      validateSeqRef.current = seq;
      setValidating(true);
      setValidateError(null);
      try {
        const result = await api.post<ValidateResult>('/api/config/validate', { raw });
        if (validateSeqRef.current !== seq) return;
        setValidation(result);
        setValidatedRaw(raw);
      } catch (caught) {
        if (validateSeqRef.current !== seq) return;
        if (caught instanceof ApiError && caught.code === 'aborted') return;
        setValidateError(caught);
      } finally {
        if (validateSeqRef.current === seq) setValidating(false);
      }
    },
    [api],
  );

  useEffect(() => {
    if (tab !== 'advanced' || rawDraft === null) return;
    const timer = window.setTimeout(() => void runValidate(rawDraft), 600);
    return () => window.clearTimeout(timer);
  }, [tab, rawDraft, runValidate]);

  useEffect(() => {
    if (tab !== 'advanced') return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== 's') return;
      event.preventDefault();
      if (rawDraft !== null) void runValidate(rawDraft);
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [tab, rawDraft, runValidate]);

  const currentValid = validation?.valid === true && validatedRaw === rawDraft;
  const dirty = rawDraft !== null && config !== null && rawDraft !== config.raw;
  const lineNames = inferenceLineNames(config?.parsed);
  const editorText = rawDraft ?? '';
  const lineCount = editorText === '' ? 1 : editorText.split('\n').length;
  const gutterRef = useRef<HTMLPreElement>(null);

  const [pendingHref, setPendingHref] = useState<string | null>(null);

  // A reload or a tab close would discard an unsaved draft; ask first.
  useEffect(() => {
    if (!dirty) return;
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, [dirty]);

  // BrowserRouter has no route blocker, so intercept in-app anchor clicks
  // during the capture phase and show the confirmation instead of navigating.
  useEffect(() => {
    if (!dirty) return;
    const onClick = (event: MouseEvent) => {
      if (event.defaultPrevented) return;
      if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
        return;
      }
      const href = internalHref(event.target);
      if (!href) return;
      event.preventDefault();
      event.stopPropagation();
      setPendingHref(href);
    };
    document.addEventListener('click', onClick, true);
    return () => document.removeEventListener('click', onClick, true);
  }, [dirty]);

  const leaveWithoutSaving = () => {
    const href = pendingHref;
    setPendingHref(null);
    if (!href) return;
    setRawDraft(null);
    setValidation(null);
    setValidatedRaw(null);
    setSaveError(null);
    navigate(href);
  };

  const [saveOpen, setSaveOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<unknown>(null);
  const [conflictSha, setConflictSha] = useState<string | null>(null);
  const [saveResult, setSaveResult] = useState<ConfigSaveResult | null>(null);
  const [reloadingLine, setReloadingLine] = useState<string | null>(null);
  const [reloadedLines, setReloadedLines] = useState<string[]>([]);

  const saveFailure = toPanelError(saveError);
  const saveIssues = issuesFromFailure(saveError);

  const doSave = async () => {
    if (rawDraft === null || expectedSha === null) return;
    setSaving(true);
    setSaveError(null);
    setConflictSha(null);
    try {
      const result = await api.post<ConfigSaveResult>('/api/config/raw', {
        raw: rawDraft,
        expected_sha: expectedSha,
      });
      setExpectedSha(result.sha);
      setValidatedRaw(rawDraft);
      setValidation({ valid: true, errors: [], warnings: [] });
      setSaveResult(result);
      setReloadedLines([]);
      setSaveOpen(false);
      toast.push(result.message ?? '配置已保存，重启服务后生效。', 'success');
      configState.reload();
    } catch (caught) {
      setSaveError(caught);
      const issues = issuesFromFailure(caught);
      if (issues.length > 0) {
        setValidation({ valid: false, errors: issues, warnings: [] });
        setValidatedRaw(rawDraft);
      }
      if (caught instanceof ApiError && caught.conflictSha !== null) {
        setConflictSha(caught.conflictSha);
        setSaveOpen(false);
      }
    } finally {
      setSaving(false);
    }
  };

  const reloadGatewayLine = async (name: string) => {
    setReloadingLine(name);
    try {
      await api.post(`/api/inference/lines/${encodeURIComponent(name)}/reload`, {});
      setReloadedLines((current) => (current.includes(name) ? current : [...current, name]));
      toast.push(`已提交 ${name} 线的重载请求。`, 'success');
    } catch (caught) {
      toast.push(toPanelError(caught)?.message ?? '重载请求失败，请稍后重试。', 'error');
    } finally {
      setReloadingLine(null);
    }
  };

  const reloadFromDisk = () => {
    setRawDraft(null);
    setValidation(null);
    setValidatedRaw(null);
    setValidateError(null);
    setSaveError(null);
    setConflictSha(null);
    setSaveResult(null);
    setReloadedLines([]);
    setExpectedSha(null);
    configState.reload();
    toast.push('已重新读取磁盘上的配置。');
  };

  const doctorState = useAsync(
    (signal) => api.get<DoctorPayload>('/api/doctor', { signal }),
    [api, tab],
    { enabled: tab === 'doctor' },
  );
  const doctor = doctorState.data;

  const [serviceTarget, setServiceTarget] = useState(() => get('target') ?? 'studio');
  const [logCopyCount, setLogCopyCount] = useState('100');
  const targetParam = get('target');
  useEffect(() => {
    const next = serviceTarget === 'studio' ? null : serviceTarget;
    if ((targetParam ?? null) !== next) set({ target: next });
  }, [serviceTarget, targetParam, set]);

  const logsState = usePolling(
    (signal) =>
      api.get<ServiceLogs>(
        `/api/service/logs?target=${encodeURIComponent(serviceTarget)}&tail=200`,
        { signal },
      ),
    { intervalMs: 2000, enabled: tab === 'service' },
  );
  const logs = logsState.data;

  const changeTarget = (next: string) => {
    setServiceTarget(next);
    logsState.refetch();
  };

  const configPanel = derivePanelState({
    loading: configState.loading,
    error: configState.error,
    data: config,
    stale: Boolean(config) && Boolean(configState.error),
  });
  const doctorPanel = derivePanelState({
    loading: doctorState.loading,
    error: doctorState.error,
    data: doctor,
    stale: Boolean(doctor) && Boolean(doctorState.error),
  });
  const logsPanel = derivePanelState({
    loading: logsState.loading,
    error: logsState.error,
    data: logs,
    stale: Boolean(logs) && Boolean(logsState.error),
  });

  const serviceLineText = (logs?.lines ?? [])
    .map((line) => `${line.ts ? `${line.ts} ` : ''}${line.text}`)
    .join('\n');

  const logCopyLimit = Number(logCopyCount);
  const lastLogLines = (logs?.lines ?? [])
    .slice(-logCopyLimit)
    .map((line) => `${line.ts ? `${line.ts} ` : ''}${line.text}`)
    .join('\n');

  const quickCommands = Object.entries(meta?.commands ?? {});

  return (
    <>
      <PageHeader
        eyebrow="运维"
        title="配置与运维"
        sub={
          <>
            配置以磁盘文件为准；写回采用 sha 乐观锁，冲突时不会覆盖。
            {config ? (
              <span className="ds-row ds-small ds-muted">
                <PathBreadcrumb path={config.path} headChars={24} tailChars={26} />
                <span>
                  sha <code translate="no">{shortSha(config.sha, 12)}</code>
                </span>
              </span>
            ) : null}
          </>
        }
        actions={
          <span className="ds-row">
            {config ? (
              <Badge tone={config.valid ? 'pass' : 'fail'}>
                {config.valid ? '配置校验通过' : '配置校验未通过'}
              </Badge>
            ) : null}
            <Button
              variant="secondary"
              icon="refresh"
              loading={configState.loading && Boolean(config)}
              onClick={configState.reload}
            >
              重新读取配置
            </Button>
          </span>
        }
      />

      {conflictSha ? (
        <Banner tone="warn" title="配置文件已被外部修改，请先重新加载" live="alert">
          <div className="ds-small">
            磁盘上的配置 sha 现在是 <code translate="no">{shortSha(conflictSha, 12)}</code>
            ；你的编辑仍保留在编辑器中，重新加载会丢弃它。
          </div>
          <Button variant="secondary" size="sm" style={{ marginTop: 8 }} onClick={reloadFromDisk}>
            重新加载
          </Button>
        </Banner>
      ) : null}

      <Tabs
        tabs={TABS.map((item) => ({ id: item.id, label: item.label }))}
        value={tab}
        onChange={(id) => set({ tab: id })}
        label="运维视图"
      />

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} tabIndex={0}>
        {tab === 'config' ? (
          <AsyncPanel
            state={configPanel}
            label="项目配置"
            error={configState.error}
            onRetry={configState.reload}
            staleAt={configState.updatedAt}
            skeleton="rows"
          >
            {config ? (
              <div className="ds-stack" style={{ gap: 16 }}>
                {!config.exists ? (
                  <Banner tone="warn" title="配置文件尚未生成">
                    <span className="ds-small">
                      先完成向导，或在
                      <Link to="/wizard">向导</Link>
                      中生成项目配置。
                    </span>
                  </Banner>
                ) : null}
                <Card>
                  <CardHead
                    title="校验状态"
                    sub={
                      <span className="ds-row">
                        <code translate="no">{config.path}</code>
                        <span>sha {shortSha(config.sha, 12)}</span>
                      </span>
                    }
                    actions={
                      <span className="ds-row">
                        <Badge tone={config.valid ? 'pass' : 'fail'}>
                          {config.valid ? '通过' : '未通过'}
                        </Badge>
                        <Button
                          variant="secondary"
                          size="sm"
                          icon="file"
                          onClick={() => set({ tab: 'advanced' })}
                        >
                          编辑原始配置
                        </Button>
                      </span>
                    }
                  />
                  {config.errors.length > 0 ? (
                    <IssueList issues={config.errors} tone="fail" />
                  ) : null}
                  {config.warnings.length > 0 ? (
                    <IssueList issues={config.warnings} tone="warn" />
                  ) : null}
                  {config.valid && config.warnings.length === 0 ? (
                    <p className="ds-small ds-muted">没有发现错误或警告。</p>
                  ) : null}
                </Card>

                <Card>
                  <CardHead
                    title="配置字段"
                    sub={`${config.fields.length} 个可读字段；默认展开 project / inference / service / training 四组。`}
                  />
                  <ConfigFieldView
                    fields={config.fields}
                    defaultOpenGroups={['project', 'inference', 'service', 'training']}
                  />
                  <details className="ds-cfg-group" style={{ marginTop: 12 }}>
                    <summary>
                      <span>原始 YAML</span>
                      <span className="ds-cnt">只读</span>
                    </summary>
                    <pre className="ds-codeblock" aria-label="原始 YAML" translate="no">
                      {config.raw}
                    </pre>
                  </details>
                </Card>
              </div>
            ) : null}
          </AsyncPanel>
        ) : null}

        {tab === 'doctor' ? (
          <AsyncPanel
            state={doctorPanel}
            label="环境自检"
            error={doctorState.error}
            onRetry={doctorState.reload}
            staleAt={doctorState.updatedAt}
            skeleton="rows"
          >
            {doctor ? (
              <div className="ds-stack" style={{ gap: 16 }}>
                <Card>
                  <CardHead
                    title="自检汇总"
                    actions={
                      <Button
                        variant="secondary"
                        size="sm"
                        icon="refresh"
                        loading={doctorState.loading}
                        onClick={doctorState.reload}
                      >
                        重新自检
                      </Button>
                    }
                  />
                  <div className="ds-chips">
                    {(['ok', 'warn', 'fail', 'skip'] as const).map((key) => (
                      <Badge
                        key={key}
                        tone={
                          key === 'ok'
                            ? 'pass'
                            : key === 'warn'
                              ? 'warn'
                              : key === 'fail'
                                ? 'fail'
                                : 'idle'
                        }
                      >
                        {key} · {doctor.summary[key] ?? 0}
                      </Badge>
                    ))}
                  </div>
                </Card>
                <Card>
                  <CardHead title="检查项" sub={`${doctor.items.length} 项`} />
                  <DoctorList items={doctor.items} />
                </Card>
              </div>
            ) : null}
          </AsyncPanel>
        ) : null}

        {tab === 'service' ? (
          <div className="ds-stack" style={{ gap: 16 }}>
            <Card>
              <CardHead
                title="服务状态"
                sub="登记值来自 /api/meta；没有提供的项目显示未登记，不做估算。"
              />
              <dl className="ds-kv">
                <dt className="ds-k">Studio API</dt>
                <dd className="ds-v">
                  <Badge tone="pass">在线</Badge>
                </dd>
                <dt className="ds-k">版本</dt>
                <dd className="ds-v">
                  <code translate="no">{String(meta?.version ?? NOT_RECORDED)}</code>
                </dd>
                <dt className="ds-k">推理网关</dt>
                <dd className="ds-v">
                  <code translate="no">{meta?.gateway_base ?? NOT_RECORDED}</code>
                </dd>
                <dt className="ds-k">模型线</dt>
                <dd className="ds-v">{meta ? `${meta.model_lines.length} 条` : NOT_RECORDED}</dd>
                <dt className="ds-k">运行时长</dt>
                <dd className="ds-v">{NOT_RECORDED}</dd>
                <dt className="ds-k">vLLM / supervisor</dt>
                <dd className="ds-v">{NOT_RECORDED}</dd>
              </dl>
            </Card>

            <Card>
              <CardHead title="快捷命令" sub="复制后在终端运行；Studio 不会自动执行。" />
              {quickCommands.length === 0 ? (
                <p className="ds-small ds-muted">
                  服务端没有提供快捷命令。可在项目目录运行{' '}
                  <code translate="no">distill-studio --help</code> 查看可用子命令。
                </p>
              ) : (
                <div className="ds-stack" style={{ gap: 8 }}>
                  {quickCommands.map(([key, command]) => (
                    <div className="ds-row ds-small" key={key} style={{ gap: 8 }}>
                      <span className="ds-muted" style={{ width: 64 }}>
                        {key === 'serve' ? 'Studio' : key === 'gateway' ? '网关' : '自检'}
                      </span>
                      <code className="ds-path" translate="no" style={{ flex: 1 }}>
                        {command}
                      </code>
                      <CopyButton value={command} label="复制命令" />
                    </div>
                  ))}
                </div>
              )}
            </Card>

            <Card>
              <CardHead
                title="服务日志"
                sub={
                  <span className="ds-small ds-muted">
                    每 2 秒刷新，最近 200 行{logs?.truncated ? '（已截断）' : ''}
                    {logsState.updatedAt ? ` · ${formatClock(logsState.updatedAt)}` : ''}
                  </span>
                }
                actions={
                  <div className="ds-row">
                    <label className="sr-only" htmlFor="ds-ops-log-target">
                      日志目标
                    </label>
                    <Select
                      id="ds-ops-log-target"
                      value={serviceTarget}
                      onChange={(event) => changeTarget(event.target.value)}
                    >
                      {(logs?.available_targets ?? ['studio', 'gateway', 'supervisor']).map(
                        (target) => (
                          <option key={target} value={target}>
                            {targetLabel(target)}
                          </option>
                        ),
                      )}
                    </Select>
                    <label className="sr-only" htmlFor="ds-ops-log-copy-count">
                      复制行数
                    </label>
                    <Select
                      id="ds-ops-log-copy-count"
                      value={logCopyCount}
                      onChange={(event) => setLogCopyCount(event.target.value)}
                    >
                      {['50', '100', '200'].map((count) => (
                        <option key={count} value={count}>
                          最后 {count} 行
                        </option>
                      ))}
                    </Select>
                    <CopyButton value={lastLogLines} label="复制日志" />
                    <Button
                      variant="ghost"
                      size="sm"
                      icon="download"
                      disabled={serviceLineText === ''}
                      disabledReason="暂无可下载的日志"
                      onClick={() =>
                        downloadText(
                          `service-${serviceTarget.replace(/[^A-Za-z0-9._-]+/g, '-')}.log`,
                          serviceLineText,
                          'text/plain',
                        )
                      }
                    >
                      下载
                    </Button>
                  </div>
                }
              />
              <AsyncPanel
                state={logsPanel}
                label="日志内容"
                error={logsState.error}
                onRetry={logsState.refetch}
                staleAt={logsState.updatedAt}
                skeleton="rows"
              >
                {logs && !logs.available ? (
                  <Banner tone="info" title="该目标的日志尚不可用" live="off">
                    <span className="ds-small">服务启动或运行产生日志后，这里会自动出现内容。</span>
                  </Banner>
                ) : null}
                <LogTail
                  lines={logs?.lines ?? []}
                  label={targetLabel(logs?.target ?? serviceTarget)}
                  loading={logsState.loading}
                  onRefresh={logsState.refetch}
                  emptyText="暂无日志。"
                />
              </AsyncPanel>
            </Card>
          </div>
        ) : null}

        {tab === 'advanced' ? (
          <div className="ds-stack" style={{ gap: 16 }}>
            <Banner tone="warn" title="高级编辑：改动会原样写回配置文件">
              <span className="ds-small">
                这里的文本不会自动保存，保存前会先校验；写回后需要重载网关才生效。不确定时请回到
                「配置」页核对字段，离开页面前保存或放弃修改。
              </span>
            </Banner>

            {saveResult ? (
              <Banner
                tone={saveResult.reload_required ? 'warn' : 'pass'}
                title={saveResult.reload_required ? '配置已写回，需要重载网关' : '配置已写回'}
                live="status"
              >
                <div className="ds-small">
                  {saveResult.message ?? '配置已写回磁盘。'}
                  {saveResult.backup ? (
                    <span className="ds-muted">
                      {' '}
                      备份：<code translate="no">{saveResult.backup}</code>
                    </span>
                  ) : null}
                </div>
                {saveResult.reload_required ? (
                  lineNames.length > 0 ? (
                    <div className="ds-row" style={{ marginTop: 8, flexWrap: 'wrap' }}>
                      {lineNames.map((name) => {
                        const done = reloadedLines.includes(name);
                        return (
                          <Button
                            key={name}
                            variant="secondary"
                            size="sm"
                            icon="refresh"
                            loading={reloadingLine === name}
                            disabled={done}
                            disabledReason="已提交重载"
                            onClick={() => void reloadGatewayLine(name)}
                          >
                            重载 {name} 线
                          </Button>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="ds-small ds-muted">
                      配置里没有可识别的推理线；请在「模型」页选择对应的线并重载。
                    </div>
                  )
                ) : null}
              </Banner>
            ) : null}

            <Card>
              <CardHead
                title="原始配置"
                sub={
                  <span className="ds-row ds-small ds-muted">
                    <code translate="no">{config?.path ?? 'distill.yaml'}</code>
                    {dirty ? <Badge tone="warn">未保存的修改</Badge> : null}
                  </span>
                }
                actions={
                  <div className="ds-row">
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        if (config) {
                          setRawDraft(config.raw);
                          setValidation(null);
                          setValidatedRaw(null);
                          setSaveError(null);
                        }
                      }}
                      disabled={!dirty}
                      disabledReason="没有修改"
                    >
                      放弃修改
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      icon="check"
                      loading={validating}
                      onClick={() => rawDraft !== null && void runValidate(rawDraft)}
                    >
                      校验
                    </Button>
                    <Button
                      variant="primary"
                      size="sm"
                      icon="lock"
                      disabled={!currentValid || !dirty}
                      disabledReason={
                        !dirty ? '没有修改' : validating ? '正在校验' : '校验通过后才能保存'
                      }
                      onClick={() => {
                        setSaveError(null);
                        setSaveOpen(true);
                      }}
                    >
                      保存并写回
                    </Button>
                  </div>
                }
              />

              <div className="ds-row ds-small" aria-live="polite">
                {validating ? (
                  <span className="ds-muted">正在校验…</span>
                ) : validation ? (
                  validation.valid ? (
                    <Badge tone="pass">校验通过</Badge>
                  ) : (
                    <Badge tone="fail">{validation.errors.length} 个错误</Badge>
                  )
                ) : (
                  <span className="ds-muted">输入后会防抖校验；Ctrl/Cmd+S 也会触发校验。</span>
                )}
                {validatedRaw !== null && rawDraft !== null && validatedRaw !== rawDraft ? (
                  <span className="ds-muted">内容已修改，等待重新校验。</span>
                ) : null}
                {validation && validation.warnings.length > 0 ? (
                  <span className="ds-muted">{validation.warnings.length} 个警告</span>
                ) : null}
              </div>

              <label className="sr-only" htmlFor="ds-ops-raw">
                原始配置文本
              </label>
              <div className="ds-raw-wrap">
                <pre className="ds-raw-gutter" aria-hidden="true" ref={gutterRef}>
                  {Array.from({ length: lineCount }, (_, index) => index + 1).join('\n')}
                </pre>
                <Textarea
                  id="ds-ops-raw"
                  className="ds-raw-editor"
                  value={editorText}
                  spellCheck={false}
                  autoComplete="off"
                  wrap="off"
                  aria-describedby="ds-ops-raw-hint"
                  onScroll={(event) => {
                    const gutter = gutterRef.current;
                    if (gutter) gutter.scrollTop = event.currentTarget.scrollTop;
                  }}
                  onChange={(event) => {
                    setRawDraft(event.target.value);
                    setSaveError(null);
                    setSaveResult(null);
                  }}
                  rows={24}
                />
              </div>
              <p id="ds-ops-raw-hint" className="ds-fhint">
                不会自动保存。保存采用读取时的 sha 做乐观锁；文件被外部修改时会提示重新加载。
              </p>

              {validateError ? (
                <Banner tone="fail" title="校验请求失败" live="alert">
                  <div className="ds-small">{toPanelError(validateError)?.message}</div>
                  <Button
                    variant="secondary"
                    size="sm"
                    style={{ marginTop: 8 }}
                    onClick={() => rawDraft !== null && void runValidate(rawDraft)}
                  >
                    重试
                  </Button>
                </Banner>
              ) : null}

              {saveError && conflictSha === null ? (
                <Banner tone="fail" title={saveFailure?.message ?? '保存失败'} live="alert">
                  {saveFailure?.hint ? (
                    <div className="ds-small ds-muted">{saveFailure.hint}</div>
                  ) : null}
                  {saveIssues.length > 0 ? (
                    <IssueList
                      issues={saveIssues}
                      tone="fail"
                      raw={rawDraft ?? undefined}
                      onApply={(next) => setRawDraft(next)}
                    />
                  ) : null}
                </Banner>
              ) : null}

              {validation ? (
                <div className="ds-stack" style={{ gap: 8 }}>
                  <IssueList
                    issues={validation.errors}
                    tone="fail"
                    raw={rawDraft ?? undefined}
                    onApply={(next) => setRawDraft(next)}
                  />
                  <IssueList issues={validation.warnings} tone="warn" />
                </div>
              ) : null}
            </Card>

            <Card>
              <CardHead title="写回说明" />
              <ul className="ds-small ds-muted" style={{ margin: 0, paddingLeft: 18 }}>
                <li>服务端会先校验；不通过时不会写入磁盘。</li>
                <li>覆盖前会生成带时间戳的备份文件，文件名在保存成功后返回。</li>
                <li>保存成功后需要重启服务，服务级设置才会生效。</li>
              </ul>
              <div className="ds-row" style={{ marginTop: 10 }}>
                <Link className="ds-btn" data-variant="ghost" data-size="sm" to="/wizard">
                  <Icon name="wizard" size={14} />
                  用向导重新生成
                </Link>
                <Button variant="ghost" size="sm" onClick={reloadFromDisk}>
                  从磁盘重新加载
                </Button>
              </div>
            </Card>
          </div>
        ) : null}
      </div>

      <Dialog
        open={pendingHref !== null}
        title="有未保存的修改"
        description="离开后，高级编辑里的草稿会丢失。"
        onClose={() => setPendingHref(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setPendingHref(null)}>
              继续编辑
            </Button>
            <Button variant="primary" onClick={leaveWithoutSaving}>
              放弃修改并离开
            </Button>
          </>
        }
      >
        <p className="ds-small">
          当前草稿尚未写回磁盘。选择「继续编辑」保留草稿，或「放弃修改并离开」前往
          <code translate="no"> {pendingHref ?? ''} </code>。
        </p>
      </Dialog>

      <Dialog
        open={saveOpen}
        title="确认写回配置"
        description="保存会覆盖当前配置文件，并先创建一个时间戳备份。"
        busy={saving}
        size="lg"
        onClose={() => setSaveOpen(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setSaveOpen(false)} disabled={saving}>
              取消
            </Button>
            <Button variant="primary" loading={saving} onClick={() => void doSave()}>
              确认保存
            </Button>
          </>
        }
      >
        {config && rawDraft !== null ? (
          <SplitDiff before={config.raw} after={rawDraft} label="配置修改对比" />
        ) : null}
        {saveError && conflictSha === null && saveIssues.length === 0 ? (
          <Banner tone="fail" title={saveFailure?.message ?? '保存失败'} live="alert">
            {saveFailure?.hint ? <div className="ds-small">{saveFailure.hint}</div> : null}
          </Banner>
        ) : null}
      </Dialog>
    </>
  );
}
