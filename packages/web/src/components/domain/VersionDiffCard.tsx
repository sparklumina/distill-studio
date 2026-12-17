import { useState } from 'react';
import type { DataVersionLite, GuardItem, VersionDiff } from '../../lib/types';
import { formatCount, formatDateTime } from '../../lib/format';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Kpi } from '../ui/Card';
import { ShaToken } from './CopyButton';
import { SplitDiff } from './SplitDiff';

export interface VersionDiffCardProps {
  base: DataVersionLite;
  against: DataVersionLite;
  diff?: VersionDiff | null;
}

const COUNT_LABELS: Record<string, string> = {
  train: '训练集',
  heldout: '评测集',
  corpus: '全量',
  removed_duplicates: '已去重',
};

/** The four count cards every comparison shows, in review order. */
const COUNT_ORDER = ['train', 'heldout', 'corpus', 'removed_duplicates'] as const;

function countValue(record: Record<string, { a: number; b: number; delta: number }>, id: string) {
  return record[id];
}

function countDelta(value: { a: number; b: number; delta?: number } | undefined): number | null {
  if (!value) return null;
  if (typeof value.delta === 'number') return value.delta;
  if (typeof value.a === 'number' && typeof value.b === 'number') return value.b - value.a;
  return null;
}

function GuardChips({ guards, sign }: { guards: GuardItem[]; sign: '+' | '−' }) {
  return (
    <div className="ds-chips">
      {guards.map((guard) => (
        <Badge tone={sign === '+' ? 'pass' : 'warn'} key={guard.id}>
          {sign} {guard.label ?? guard.id}
        </Badge>
      ))}
    </div>
  );
}

function rawJson(value: Record<string, unknown>): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/** Four factual sections plus the optional sample-level diff. */
export function VersionDiffCard({ base, against, diff }: VersionDiffCardProps) {
  const [showAll, setShowAll] = useState(false);
  if (base.id === against.id) {
    return (
      <div className="ds-card">
        <p className="ds-small ds-muted">
          同一个版本无法与自身对比。请选择另一个版本：<code translate="no">{base.id}</code>。
        </p>
      </div>
    );
  }
  if (!diff) {
    return (
      <div className="ds-card">
        <p className="ds-small ds-muted">
          样本级差异未提供。仅显示版本身份：<code translate="no">{base.id}</code> →{' '}
          <code translate="no">{against.id}</code>。
        </p>
      </div>
    );
  }

  const countIds = Object.keys(diff.counts ?? {});
  const ordered = [
    ...['train', 'heldout', 'corpus', 'removed_duplicates'].filter((id) => countIds.includes(id)),
    ...countIds.filter((id) => !['train', 'heldout', 'corpus', 'removed_duplicates'].includes(id)),
  ];
  const guardDiff = diff.guards;
  const hasGuardChanges =
    guardDiff &&
    (guardDiff.added.length > 0 || guardDiff.removed.length > 0 || guardDiff.changed.length > 0);
  const sampleDiff = diff.samples;
  const samplesAvailable =
    sampleDiff &&
    (sampleDiff.added_count > 0 || sampleDiff.removed_count > 0 || sampleDiff.changed_count > 0);
  const identical =
    ordered.every((id) => (countValue(diff.counts, id)?.delta ?? 0) === 0) &&
    !hasGuardChanges &&
    !samplesAvailable &&
    !diff.meta.sha_changed &&
    !diff.meta.source_changed;

  return (
    <div className="ds-card">
      <div className="ds-identity" style={{ marginBottom: 12 }}>
        <span className="ds-run-id" translate="no">
          {base.name}
        </span>
        <span className="ds-muted">→</span>
        <span className="ds-run-id" translate="no">
          {against.name}
        </span>
        <span className="ds-grow" />
        <span className="ds-small ds-muted">{formatDateTime(diff.meta?.time?.b)}</span>
      </div>

      {identical ? (
        <p className="ds-small">两个版本内容一致。</p>
      ) : (
        <p className="ds-small ds-muted">仅列出差异，不代表哪一版更好。</p>
      )}

      <h3 className="ds-small" style={{ marginTop: 14 }}>
        计数对比
      </h3>
      <div className="ds-kpi-grid">
        {COUNT_ORDER.map((id) => {
          const value = countValue(diff.counts, id);
          const delta = countDelta(value);
          return (
            <Kpi
              key={id}
              label={COUNT_LABELS[id]}
              value={value ? formatCount(value.b) : '—'}
              sub={
                <span>
                  基准 {value ? formatCount(value.a) : '—'}
                  {delta === null ? null : delta === 0 ? (
                    <span className="ds-muted"> · 不变</span>
                  ) : (
                    <>
                      {' · '}
                      <span className="ds-delta" data-direction={delta > 0 ? 'up' : 'down'}>
                        {delta > 0 ? '↑ +' : '↓ '}
                        {delta}
                      </span>
                    </>
                  )}
                </span>
              }
            />
          );
        })}
      </div>
      <p className="ds-chart-note">仅数量变化，不代表质量。</p>

      {guardDiff ? (
        <section style={{ marginTop: 14 }}>
          <h3 className="ds-small">校验项变化</h3>
          {hasGuardChanges ? (
            <div className="ds-stack">
              {guardDiff.added.length > 0 ? <GuardChips guards={guardDiff.added} sign="+" /> : null}
              {guardDiff.removed.length > 0 ? (
                <GuardChips guards={guardDiff.removed} sign="−" />
              ) : null}
              {guardDiff.changed.map((change) => (
                <div className="ds-small" key={change.id}>
                  <code translate="no">{change.id}</code>: {change.from.status ?? '未知'} →{' '}
                  {change.to.status ?? '未知'}
                </div>
              ))}
            </div>
          ) : (
            <p className="ds-small ds-muted">校验项无变化。</p>
          )}
        </section>
      ) : null}

      <section style={{ marginTop: 14 }}>
        <h3 className="ds-small">元信息</h3>
        <dl className="ds-kv">
          <dt className="ds-k">sha</dt>
          <dd className="ds-v">
            <ShaToken sha={base.sha} /> → <ShaToken sha={against.sha} />
            {diff.meta?.sha_changed ? (
              <Badge tone="warn">已变化</Badge>
            ) : (
              <Badge tone="neutral">不变</Badge>
            )}
          </dd>
          <dt className="ds-k">来源</dt>
          <dd className="ds-v">{diff.meta?.source_changed ? '已变化' : '不变'}</dd>
          <dt className="ds-k">创建时间</dt>
          <dd className="ds-v">
            {formatDateTime(diff.meta?.time?.a)} → {formatDateTime(diff.meta?.time?.b)}
          </dd>
        </dl>
      </section>

      <section style={{ marginTop: 14 }}>
        <h3 className="ds-small">样本差异</h3>
        {!sampleDiff ? (
          <p className="ds-small ds-muted">样本级差异未提供。</p>
        ) : (
          <>
            <div className="ds-chips">
              <Badge tone="pass">新增 {formatCount(sampleDiff.added_count)}</Badge>
              <Badge tone="warn">移除 {formatCount(sampleDiff.removed_count)}</Badge>
              <Badge tone="neutral">变化 {formatCount(sampleDiff.changed_count)}</Badge>
            </div>
            <div className="ds-stack" style={{ marginTop: 8 }}>
              {sampleDiff.added.slice(0, showAll ? undefined : 5).map((sample) => (
                <details key={`add-${sample.row}`}>
                  <summary className="ds-small">
                    <span className="ds-pass-text">+</span> 新增 · 行 {sample.row}
                  </summary>
                  <pre className="ds-diff-view" translate="no">
                    {rawJson(sample.raw)}
                  </pre>
                </details>
              ))}
              {sampleDiff.removed.slice(0, showAll ? undefined : 5).map((sample) => (
                <details key={`del-${sample.row}`}>
                  <summary className="ds-small">
                    <span className="ds-warn-text">−</span> 移除 · 行 {sample.row}
                  </summary>
                  <pre className="ds-diff-view" translate="no">
                    {rawJson(sample.raw)}
                  </pre>
                </details>
              ))}
              {sampleDiff.changed.slice(0, showAll ? undefined : 5).map((sample, index) => (
                <details key={`chg-${index}`}>
                  <summary className="ds-small">
                    <span className="ds-warn-text">~</span> 内容变化 · 第 {index + 1} 条
                  </summary>
                  <SplitDiff
                    before={rawJson(sample.a)}
                    after={rawJson(sample.b)}
                    label={`第 ${index + 1} 条样本差异`}
                  />
                </details>
              ))}
              {!showAll &&
              sampleDiff.added.length + sampleDiff.removed.length + sampleDiff.changed.length >
                5 ? (
                <Button variant="link" size="sm" onClick={() => setShowAll(true)}>
                  查看全部{' '}
                  {sampleDiff.added.length + sampleDiff.removed.length + sampleDiff.changed.length}{' '}
                  条
                </Button>
              ) : null}
              {sampleDiff.truncated ? (
                <p className="ds-chart-note">服务端截断了样本差异列表。</p>
              ) : null}
            </div>
          </>
        )}
      </section>
    </div>
  );
}
