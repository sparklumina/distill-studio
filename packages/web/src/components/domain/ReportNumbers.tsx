import { formatPp } from '../../lib/format';
import type { ReportNumber } from '../../lib/types';

/**
 * Report payloads may come from an English pipeline. Known metric names are
 * shown in Chinese; anything else keeps the author's label verbatim rather
 * than being guessed at.
 */
const LABELS: Record<string, string> = {
  'pass rate': '通过率',
  pass_rate: '通过率',
  'gates passed': '通过门禁',
  gates_passed: '通过门禁',
  'evaluation samples': '评测样本',
  'eval samples': '评测样本',
  eval_samples: '评测样本',
  'training steps': '训练步数',
  train_steps: '训练步数',
  'final loss': '最终损失',
  final_loss: '最终损失',
  'judge tokens': '裁判 token',
  judge_tokens: '裁判 token',
  accuracy: '准确率',
  'exact match': '精确匹配',
  exact_match: '精确匹配',
  f1: 'F1',
  score: '分数',
  loss: '损失',
  'train loss': '训练损失',
  train_loss: '训练损失',
  'eval loss': '评测损失',
  eval_loss: '评测损失',
  perplexity: '困惑度',
  latency: '延迟',
  'p95 latency': 'p95 延迟',
  p95_latency: 'p95 延迟',
  throughput: '吞吐',
};

function labelFor(number: ReportNumber): string {
  const raw = number.label ?? number.id ?? '指标';
  const byLabel = LABELS[raw.trim().toLowerCase()];
  const byId = number.id ? LABELS[number.id.toLowerCase()] : undefined;
  return byLabel ?? byId ?? raw;
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return '—';
    return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(value);
  }
  return String(value);
}

/** The report's own headline numbers; nothing is recomputed here. */
export function ReportNumbers({ numbers }: { numbers: ReportNumber[] }) {
  if (numbers.length === 0) return null;
  return (
    <div className="ds-rnum-grid">
      {numbers.map((number, index) => (
        <div className="ds-kpi" key={number.id ?? `${number.label ?? 'number'}-${index}`}>
          <div className="ds-kpi-label">{labelFor(number)}</div>
          <div className="ds-kpi-value">
            {displayValue(number.value)}
            {number.unit ? <span className="ds-small ds-muted"> {number.unit}</span> : null}
          </div>
          {number.delta_pp !== null && number.delta_pp !== undefined ? (
            <div className="ds-tiny ds-muted">vs 基线 {formatPp(number.delta_pp)}</div>
          ) : null}
          {number.note ? <div className="ds-tiny ds-muted">{number.note}</div> : null}
        </div>
      ))}
    </div>
  );
}
