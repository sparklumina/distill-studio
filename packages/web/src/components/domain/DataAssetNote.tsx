import { formatCount, formatDateTime } from '../../lib/format';
import { Badge } from '../ui/Badge';
import { ShaToken } from './CopyButton';

export interface AssetCounts {
  train?: number | null;
  heldout?: number | null;
  corpus?: number | null;
}

export interface DataAssetNoteProps {
  source?: string | null;
  sourceLabel?: string;
  sha?: string | null;
  runId?: string | null;
  teacherModel?: string | null;
  createdAt?: string | null;
  counts?: AssetCounts | null;
  note?: string;
  compact?: boolean;
}

const SOURCE_LABELS: Record<string, string> = {
  template: '模板种子',
  seed: '模板种子',
  upload: '本地上传',
  dir: '目录导入',
  teacher: '老师生成',
};

function sourceDescription(source: string, teacherModel?: string | null): string {
  if (source === 'teacher' && teacherModel) return `由云端老师 ${teacherModel} 生成`;
  if (source === 'template' || source === 'seed') return '来自模板的种子数据';
  if (source === 'upload') return '本地上传';
  if (source === 'dir') return '目录导入';
  return `来源：${source}`;
}

/** Factual lineage only; nothing here is inferred or scored. */
export function DataAssetNote({
  source,
  sourceLabel,
  sha,
  runId,
  teacherModel,
  createdAt,
  counts,
  note,
  compact = false,
}: DataAssetNoteProps) {
  const rawSource = typeof source === 'string' ? source.trim() : '';
  const label = sourceLabel ?? (rawSource ? (SOURCE_LABELS[rawSource] ?? rawSource) : null);
  const countParts: string[] = [];
  if (counts?.train !== undefined && counts.train !== null) {
    countParts.push(`train ${formatCount(counts.train)}`);
  }
  if (counts?.heldout !== undefined && counts.heldout !== null) {
    countParts.push(`heldout ${formatCount(counts.heldout)}`);
  }
  if (counts?.corpus !== undefined && counts.corpus !== null) {
    countParts.push(`corpus ${formatCount(counts.corpus)}`);
  }

  const hasAnything = Boolean(label || sha || runId || createdAt || note || countParts.length);
  if (!hasAnything) {
    return <div className="ds-asset-note ds-muted-2">来源信息未登记</div>;
  }

  return (
    <div className="ds-asset-note" data-compact={compact ? 'true' : undefined}>
      {label ? <Badge tone="neutral">{label}</Badge> : null}
      {rawSource && sourceDescription(rawSource, teacherModel) ? (
        <span className="ds-small ds-muted">{sourceDescription(rawSource, teacherModel)}</span>
      ) : null}
      {countParts.length ? <span className="ds-small num">{countParts.join(' · ')}</span> : null}
      {sha ? <ShaToken sha={sha} copyLabel="复制数据版本 sha" /> : null}
      {runId ? (
        <span className="ds-small ds-muted">
          run <code translate="no">{runId}</code>
        </span>
      ) : null}
      {createdAt ? <span className="ds-small ds-muted">{formatDateTime(createdAt)}</span> : null}
      {note ? <span className="ds-small ds-muted">{note}</span> : null}
    </div>
  );
}
