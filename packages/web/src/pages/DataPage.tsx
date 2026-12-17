import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../app/context';
import { AsyncPanel, derivePanelState } from '../components/domain/AsyncPanel';
import { DataAssetNote } from '../components/domain/DataAssetNote';
import { DataImportDrawer } from '../components/domain/DataImportDrawer';
import { SamplePreview } from '../components/domain/SamplePreview';
import { StatusDot } from '../components/domain/StatusDot';
import { ShaToken } from '../components/domain/CopyButton';
import { VersionDiffCard } from '../components/domain/VersionDiffCard';
import { Badge } from '../components/ui/Badge';
import { Banner } from '../components/ui/Banner';
import { Button } from '../components/ui/Button';
import { Card, CardHead } from '../components/ui/Card';
import { Field, Input, Select } from '../components/ui/Field';
import { PageHeader } from '../components/ui/PageHeader';
import { Pagination, Table, TableWrap } from '../components/ui/Table';
import { Tabs } from '../components/ui/Tabs';
import { useToast } from '../components/ui/Toast';
import { formatCount, formatDateTime, isRecord, shortSha } from '../lib/format';
import { listOf, recordOf } from '../lib/normalise';
import { toneForStatus } from '../lib/statusMap';
import type {
  DataVersion,
  DataVersionCreated,
  DataVersionLite,
  GuardItem,
  SamplesPayload,
  VersionDiff,
} from '../lib/types';
import { useAsync } from '../lib/usePolling';
import { intParam, useUrlState } from '../lib/useUrlState';

const PAGE_SIZE = 20;

const VIEWS = [
  { id: 'versions', label: '版本列表' },
  { id: 'compare', label: '版本对比' },
];

const SPLITS = [
  { id: 'train', label: '训练集' },
  { id: 'heldout', label: '评测集' },
  { id: 'corpus', label: '全量' },
];

function versionName(versions: DataVersionLite[], id: string | null): string {
  if (!id) return '';
  return versions.find((version) => version.id === id)?.name ?? id;
}

function asVersion(value: unknown): DataVersion | null {
  const record = recordOf<Record<string, unknown>>(value);
  if (!record) return null;
  if (isRecord(record.version)) return record.version as unknown as DataVersion;
  return record as unknown as DataVersion;
}

function guardValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

function GuardRows({ guards }: { guards: GuardItem[] }) {
  if (guards.length === 0) {
    return <p className="ds-small ds-muted">该版本没有登记的校验项。</p>;
  }
  return (
    <TableWrap label="数据校验项">
      <Table caption="数据校验项、结果、门槛、状态与说明">
        <thead>
          <tr>
            <th scope="col">校验项</th>
            <th scope="col">结果</th>
            <th scope="col">门槛</th>
            <th scope="col">状态</th>
            <th scope="col">说明</th>
          </tr>
        </thead>
        <tbody>
          {guards.map((guard) => (
            <tr key={guard.id}>
              <td data-wrap="true">
                <div style={{ fontWeight: 600 }}>{guard.label ?? guard.id}</div>
                {guard.label && guard.label !== guard.id ? (
                  <div className="ds-tiny ds-muted" translate="no">
                    {guard.id}
                  </div>
                ) : null}
              </td>
              <td data-wrap="true">{guardValue(guard.value)}</td>
              <td data-wrap="true">{guardValue(guard.threshold)}</td>
              <td>
                <StatusDot
                  tone={toneForStatus(guard.status)}
                  raw={typeof guard.status === 'string' ? guard.status : undefined}
                  size="sm"
                />
              </td>
              <td data-wrap="true" className="ds-small ds-muted">
                {guard.message ?? '—'}
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
    </TableWrap>
  );
}

export function DataPage() {
  const { api } = useApp();
  const { get, set } = useUrlState();
  const toast = useToast();
  const versionsState = useAsync(
    (signal) => api.get<unknown>('/api/data/versions', { signal }),
    [api],
  );
  const versions = useMemo(
    () => listOf<DataVersionLite>(versionsState.data, 'versions'),
    [versionsState.data],
  );

  const requested = get('sel');
  const missing =
    requested !== null &&
    requested !== '' &&
    versions.length > 0 &&
    !versions.some((version) => version.id === requested);
  const selectedId =
    requested === null || requested === '' || missing ? (versions[0]?.id ?? null) : requested;

  useEffect(() => {
    if (versions.length === 0 || missing) return;
    if (requested !== selectedId) set({ sel: selectedId });
  }, [versions, requested, selectedId, missing, set]);

  const splitParam = get('split');
  const split = SPLITS.some((item) => item.id === splitParam) ? (splitParam as string) : 'train';
  const offset = intParam(get('offset'), 0);
  const query = get('q') ?? '';
  const [searchDraft, setSearchDraft] = useState(query);
  useEffect(() => setSearchDraft(query), [query]);
  const [activeSample, setActiveSample] = useState(0);
  useEffect(() => setActiveSample(0), [selectedId, split, offset, query]);

  const detailState = useAsync(
    (signal) =>
      selectedId
        ? api.get<unknown>(`/api/data/versions/${encodeURIComponent(selectedId)}`, { signal })
        : Promise.resolve(null),
    [api, selectedId],
    { enabled: Boolean(selectedId) },
  );
  const detail = asVersion(detailState.data);

  const samplesParams = new URLSearchParams({
    split,
    offset: String(offset),
    limit: String(PAGE_SIZE),
  });
  if (query !== '') samplesParams.set('q', query);
  const samplesState = useAsync(
    (signal) =>
      selectedId
        ? api.get<SamplesPayload>(
            `/api/data/versions/${encodeURIComponent(selectedId)}/samples?${samplesParams.toString()}`,
            { signal },
          )
        : Promise.resolve(null),
    [api, selectedId, split, offset, query],
    { enabled: Boolean(selectedId) },
  );

  const viewParam = get('view');
  const againstParam = get('against');
  const againstId = againstParam !== null && againstParam !== '' ? againstParam : null;
  const view =
    viewParam === 'compare' || (viewParam === null && againstId !== null) ? 'compare' : 'versions';
  useEffect(() => {
    if (view === 'compare' && viewParam !== 'compare') set({ view: 'compare' });
  }, [view, viewParam, set]);

  const baseVersion = versions.find((version) => version.id === selectedId) ?? null;
  const againstVersion = againstId
    ? (versions.find((version) => version.id === againstId) ?? null)
    : null;
  const againstMissing = againstId !== null && versions.length > 0 && againstVersion === null;
  const againstIsBase = againstId !== null && againstId === selectedId;
  const against = againstVersion && !againstIsBase ? againstId : null;

  const importOpen = get('import') === '1';
  const diffState = useAsync(
    (signal) =>
      selectedId && against
        ? api.get<VersionDiff>(
            `/api/data/versions/${encodeURIComponent(selectedId)}/diff?against=${encodeURIComponent(against)}`,
            { signal },
          )
        : Promise.resolve(null),
    [api, selectedId, against],
    { enabled: Boolean(selectedId && against) },
  );

  const reloadAll = () => {
    versionsState.reload();
    detailState.reload();
    samplesState.reload();
    diffState.reload();
  };

  const samples = samplesState.data;
  const sampleItems = samples?.samples ?? [];
  const currentSample = sampleItems[activeSample] ?? sampleItems[0] ?? null;
  const detailPanel = derivePanelState({
    loading: detailState.loading,
    error: detailState.error,
    data: detail,
  });
  const samplesPanel = derivePanelState({
    loading: samplesState.loading,
    error: samplesState.error,
    data: samples,
    isEmpty: samples !== null && sampleItems.length === 0,
  });
  const guardCount = detail?.guards?.length ?? 0;
  const failingGuards = (detail?.guards ?? []).filter(
    (guard) => toneForStatus(guard.status) === 'fail',
  ).length;

  const handleCreated = (created: DataVersionCreated) => {
    toast.push(`数据版本 ${created.name ?? created.id} 已生成。`, 'success');
    set({ import: null, sel: created.id, against: null, view: 'versions', offset: 0 });
    versionsState.reload();
  };

  const versionList = (
    <Card padding="tight">
      <CardHead title="版本" headingLevel={2} />
      <div className="ds-vlist">
        {versions.map((version) => (
          <button
            key={version.id}
            type="button"
            className="ds-vitem"
            aria-current={version.id === selectedId ? 'true' : undefined}
            onClick={() => set({ sel: version.id, against: null, offset: 0 })}
          >
            <span className="ds-vt">
              {version.name}
              {version.id === versions[0]?.id ? <Badge tone="neutral">最新</Badge> : null}
            </span>
            <span className="ds-vs">
              <code translate="no">{shortSha(version.sha)}</code>
              <span>{formatCount(version.train_count ?? null)} 训练</span>
              <span>{formatCount(version.heldout_count ?? null)} 评测</span>
            </span>
            <span className="ds-vs">{formatDateTime(version.created_at)}</span>
          </button>
        ))}
      </div>
    </Card>
  );

  return (
    <>
      <PageHeader
        eyebrow="工作台"
        title="数据"
        sub={
          <>
            冻结的数据版本不可原地修改；任何改动都会产生新版本。
            {versions.length > 0 ? (
              <span className="ds-small ds-muted">{versions.length} 个版本</span>
            ) : null}
          </>
        }
        actions={
          <>
            <Button variant="secondary" icon="refresh" onClick={reloadAll}>
              刷新
            </Button>
            <Button variant="primary" icon="plus" onClick={() => set({ import: '1' })}>
              导入数据
            </Button>
          </>
        }
      />

      <Tabs
        label="数据视图"
        value={view}
        onChange={(id) => set({ view: id, offset: id === 'versions' ? get('offset') : null })}
        tabs={VIEWS}
      />

      <AsyncPanel
        state={derivePanelState({
          loading: versionsState.loading,
          error: versionsState.error,
          data: versionsState.data,
          isEmpty: versionsState.data !== null && versions.length === 0,
        })}
        label="数据版本"
        error={versionsState.error}
        onRetry={versionsState.reload}
        staleAt={versionsState.updatedAt}
        empty={{
          title: '还没有数据版本',
          reason: '通过向导导入并校验数据，冻结后即可用于训练与评测。',
          actionLabel: '打开导入向导',
          href: '/wizard?step=3',
        }}
      >
        {missing ? (
          <Banner tone="warn" title="未找到该数据版本，已展示第一个版本" live="status">
            <span className="ds-small">
              数据版本列表中没有 <code translate="no">{requested}</code>
              ；地址保持不变，可以从左侧列表重新选择。
            </span>
          </Banner>
        ) : null}

        {view === 'versions' ? (
          <div className="ds-data-layout">
            {versionList}

            <div className="ds-stack" style={{ gap: 16 }}>
              <AsyncPanel
                state={detailPanel}
                label="数据版本详情"
                error={detailState.error}
                onRetry={detailState.reload}
                staleAt={detailState.updatedAt}
              >
                {detail ? (
                  <Card>
                    <CardHead
                      title={detail.name}
                      sub={<code translate="no">{detail.id}</code>}
                      actions={
                        <div className="ds-row">
                          <Badge tone={detail.frozen ? 'pass' : 'warn'}>
                            {detail.frozen ? '已冻结' : '未冻结'}
                          </Badge>
                          {detail.format ? <Badge tone="neutral">{detail.format}</Badge> : null}
                        </div>
                      }
                    />
                    <DataAssetNote
                      source={typeof detail.source?.type === 'string' ? detail.source.type : null}
                      sha={detail.sha}
                      createdAt={detail.created_at}
                      counts={{
                        train: detail.counts?.train as number | undefined,
                        heldout: detail.counts?.heldout as number | undefined,
                        corpus: detail.counts?.corpus as number | undefined,
                      }}
                    />
                    <dl className="ds-kv" style={{ marginTop: 14 }}>
                      <dt className="ds-k">版本 id</dt>
                      <dd className="ds-v">
                        <code translate="no">{detail.id}</code>
                      </dd>
                      <dt className="ds-k">sha</dt>
                      <dd className="ds-v">
                        <ShaToken sha={detail.sha} copyLabel="复制数据版本 sha" />
                      </dd>
                      <dt className="ds-k">父版本</dt>
                      <dd className="ds-v">
                        {detail.parent_id ? (
                          <Link to={`/data?sel=${encodeURIComponent(detail.parent_id)}`}>
                            {versionName(versions, detail.parent_id)}
                          </Link>
                        ) : (
                          <span className="ds-muted">无（初始版本）</span>
                        )}
                      </dd>
                      <dt className="ds-k">登记路径</dt>
                      <dd className="ds-v">
                        {detail.path ? (
                          <code translate="no">{detail.path}</code>
                        ) : (
                          <span className="ds-muted">路径未登记</span>
                        )}
                      </dd>
                      <dt className="ds-k">校验项</dt>
                      <dd className="ds-v">
                        {guardCount === 0 ? (
                          <span className="ds-muted">未登记</span>
                        ) : failingGuards > 0 ? (
                          <span className="ds-fail-text">
                            {guardCount} 项中 {failingGuards} 项未通过
                          </span>
                        ) : (
                          <span>{guardCount} 项全部通过</span>
                        )}
                      </dd>
                    </dl>

                    <details open style={{ marginTop: 16 }}>
                      <summary className="ds-small" style={{ cursor: 'pointer', fontWeight: 600 }}>
                        校验项明细
                      </summary>
                      <div style={{ marginTop: 8 }}>
                        <GuardRows guards={detail.guards ?? []} />
                      </div>
                    </details>
                  </Card>
                ) : null}
              </AsyncPanel>

              <Card>
                <CardHead
                  title="样例"
                  sub={
                    samples
                      ? `共 ${formatCount(samples.total)} 条 · 每页 ${samples.limit} 条`
                      : undefined
                  }
                />
                <div className="ds-row" style={{ flexWrap: 'wrap', marginBottom: 10 }}>
                  <Tabs
                    label="数据分片"
                    value={split}
                    onChange={(next) => set({ split: next, offset: 0 })}
                    tabs={SPLITS.map((item) => ({ id: item.id, label: item.label }))}
                  />
                  <span className="ds-grow" />
                  <form
                    className="ds-row ds-search-form"
                    role="search"
                    onSubmit={(event) => {
                      event.preventDefault();
                      set({ q: searchDraft.trim() === '' ? null : searchDraft.trim(), offset: 0 });
                    }}
                  >
                    <label className="sr-only" htmlFor="ds-sample-search">
                      搜索样例内容
                    </label>
                    <Input
                      id="ds-sample-search"
                      type="search"
                      value={searchDraft}
                      placeholder="搜索样例内容"
                      onChange={(event) => setSearchDraft(event.target.value)}
                    />
                    <Button type="submit" variant="secondary" size="sm" icon="search">
                      搜索
                    </Button>
                  </form>
                </div>
                {query ? (
                  <div className="ds-row ds-small" style={{ marginBottom: 8 }}>
                    <span className="ds-muted">
                      筛选：<code translate="no">{query}</code>
                    </span>
                    <Button variant="ghost" size="sm" onClick={() => set({ q: null, offset: 0 })}>
                      清除
                    </Button>
                  </div>
                ) : null}

                <AsyncPanel
                  state={samplesPanel}
                  label="样例"
                  error={samplesState.error}
                  onRetry={samplesState.reload}
                  staleAt={samplesState.updatedAt}
                  skeleton="rows"
                  empty={{
                    title: query ? '没有匹配的样例' : '该分片没有样例',
                    reason: query ? '换一个关键词，或清除筛选。' : '确认数据版本包含这一分片。',
                    actionLabel: query ? '清除筛选' : undefined,
                    onAction: query ? () => set({ q: null, offset: 0 }) : undefined,
                  }}
                >
                  {samples ? (
                    <div className="ds-stack" style={{ gap: 10 }}>
                      <SamplePreview
                        sample={currentSample}
                        index={sampleItems.length > 0 ? activeSample : undefined}
                        total={sampleItems.length}
                        onPrev={
                          activeSample > 0 ? () => setActiveSample((value) => value - 1) : undefined
                        }
                        onNext={
                          activeSample < sampleItems.length - 1
                            ? () => setActiveSample((value) => value + 1)
                            : undefined
                        }
                      />
                      <Pagination
                        total={samples.total}
                        offset={samples.offset}
                        limit={samples.limit}
                        label="样例分页"
                        onChange={(next) => set({ offset: next === 0 ? null : next })}
                      />
                    </div>
                  ) : null}
                </AsyncPanel>
              </Card>
            </div>
          </div>
        ) : (
          <div className="ds-data-layout">
            {versionList}
            <div className="ds-stack" style={{ gap: 16 }}>
              <Card>
                <CardHead title="版本对比" sub="只显示差异；不代表哪一版更好。" />
                <div
                  className="ds-row"
                  style={{ flexWrap: 'wrap', alignItems: 'flex-start', gap: 12 }}
                >
                  <Field label="基准版本" htmlFor="ds-diff-base">
                    <Select
                      id="ds-diff-base"
                      className="ds-compare-select"
                      value={selectedId ?? ''}
                      onChange={(event) => {
                        const next = event.target.value;
                        const nextAgainst = againstId === next ? null : againstId;
                        set({
                          sel: next,
                          against: nextAgainst,
                        });
                      }}
                    >
                      {versions.map((version) => (
                        <option key={version.id} value={version.id}>
                          {version.name}
                        </option>
                      ))}
                    </Select>
                  </Field>
                  <Field label="对比版本" htmlFor="ds-diff-against">
                    <Select
                      id="ds-diff-against"
                      className="ds-compare-select"
                      value={againstId ?? ''}
                      onChange={(event) =>
                        set({ against: event.target.value === '' ? null : event.target.value })
                      }
                    >
                      <option value="">不对比</option>
                      {versions.map((version) => (
                        <option
                          key={version.id}
                          value={version.id}
                          disabled={version.id === selectedId}
                        >
                          {version.name}
                          {version.id === selectedId ? '（当前基准）' : ''}
                        </option>
                      ))}
                    </Select>
                  </Field>
                </div>

                {againstMissing ? (
                  <Banner tone="warn" title="未找到对比版本" live="status">
                    <span className="ds-small">
                      数据版本列表中没有 <code translate="no">{againstId}</code>
                      ；请重新选择。
                    </span>
                  </Banner>
                ) : null}

                {againstIsBase ? (
                  <Banner tone="warn" title="同一版本不能对比" live="status">
                    <span className="ds-small">请选择一个与基准版本不同的对比版本。</span>
                  </Banner>
                ) : null}

                {!againstId ? (
                  <p className="ds-small ds-muted">
                    选择两个不同的版本，查看计数、校验项、元信息与样本级差异。
                  </p>
                ) : against ? (
                  <AsyncPanel
                    state={
                      diffState.loading
                        ? 'loading'
                        : diffState.error
                          ? 'error'
                          : derivePanelState({
                              loading: false,
                              error: null,
                              data: diffState.data,
                            })
                    }
                    label="版本差异"
                    error={diffState.error}
                    onRetry={diffState.reload}
                    staleAt={diffState.updatedAt}
                    skeleton="rows"
                  >
                    {diffState.data && baseVersion && againstVersion ? (
                      <VersionDiffCard
                        base={baseVersion}
                        against={againstVersion}
                        diff={diffState.data}
                      />
                    ) : null}
                  </AsyncPanel>
                ) : null}
              </Card>
            </div>
          </div>
        )}
      </AsyncPanel>

      <DataImportDrawer
        open={importOpen}
        onClose={() => set({ import: null })}
        onCreated={handleCreated}
      />
    </>
  );
}
