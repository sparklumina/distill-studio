import { useState } from 'react';
import type { KeyboardEvent } from 'react';
import { CodeBlock } from '../ui/CodeBlock';
import { Button } from '../ui/Button';
import { CopyButton } from './CopyButton';

export interface PreviewSample {
  raw?: Record<string, unknown>;
  messages?: Array<{ role: string; content: string }>;
  predicted?: unknown;
  reference?: unknown;
  reason?: string;
  meta?: Record<string, unknown>;
}

export interface SamplePreviewProps {
  sample: PreviewSample | null;
  mode?: 'bubble' | 'raw';
  onChangeMode?: (mode: 'bubble' | 'raw') => void;
  onPrev?: () => void;
  onNext?: () => void;
  index?: number;
  total?: number;
  compact?: boolean;
}

function displayValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function isJsonLike(value: unknown): boolean {
  return typeof value === 'object' && value !== null;
}

/** One evaluation sample in bubble or raw-JSON form. */
export function SamplePreview({
  sample,
  mode,
  onChangeMode,
  onPrev,
  onNext,
  index,
  total,
  compact = false,
}: SamplePreviewProps) {
  const [localMode, setLocalMode] = useState<'bubble' | 'raw'>('bubble');
  const current = mode ?? localMode;
  const setMode = (next: 'bubble' | 'raw') => {
    if (mode === undefined) setLocalMode(next);
    onChangeMode?.(next);
  };

  if (!sample) {
    return <div className="ds-empty ds-small">样例不存在或已删除。</div>;
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const target = event.target as HTMLElement;
    if (target.closest('button, input, textarea, a')) return;
    if (event.key === 'ArrowLeft' && onPrev) {
      event.preventDefault();
      onPrev();
    } else if (event.key === 'ArrowRight' && onNext) {
      event.preventDefault();
      onNext();
    }
  };

  const rawJson = JSON.stringify(sample, null, 2);
  const raw = sample.raw ?? {};

  return (
    <div className="ds-sample-card" onKeyDown={onKeyDown} tabIndex={0} aria-label="样例预览">
      <div className="ds-sc-head">
        {!compact ? (
          <span className="ds-seg" role="group" aria-label="样例视图">
            <button
              type="button"
              aria-pressed={current === 'bubble'}
              onClick={() => setMode('bubble')}
            >
              结构化
            </button>
            <button type="button" aria-pressed={current === 'raw'} onClick={() => setMode('raw')}>
              原始 JSON
            </button>
          </span>
        ) : null}
        {index !== undefined && total !== undefined ? (
          <span className="num">
            {index + 1} / {total}
          </span>
        ) : null}
        <span className="ds-grow" />
        {!compact && onPrev ? (
          <Button variant="ghost" size="sm" onClick={onPrev} aria-label="上一条样例">
            上一条
          </Button>
        ) : null}
        {!compact && onNext ? (
          <Button variant="ghost" size="sm" onClick={onNext} aria-label="下一条样例">
            下一条
          </Button>
        ) : null}
        <CopyButton value={rawJson} label="复制样例 JSON" />
      </div>

      {current === 'raw' ? (
        <CodeBlock code={rawJson} label="样例原始 JSON" />
      ) : (
        <div className="ds-stack">
          {sample.messages && sample.messages.length > 0 ? (
            sample.messages.map((message, key) => (
              <div
                className="ds-bubble"
                data-role={message.role === 'user' ? 'user' : 'assistant'}
                key={key}
              >
                {message.content}
              </div>
            ))
          ) : Object.keys(raw).length > 0 ? (
            <dl className="ds-kv">
              {Object.entries(raw).map(([key, value]) => (
                <div key={key} style={{ display: 'contents' }}>
                  <dt className="ds-k">{key}</dt>
                  <dd className="ds-v">
                    {isJsonLike(value) ? (
                      <code translate="no">{displayValue(value)}</code>
                    ) : (
                      displayValue(value)
                    )}
                  </dd>
                </div>
              ))}
            </dl>
          ) : (
            <span className="ds-muted ds-small">样例没有可显示的字段。</span>
          )}

          {(sample.predicted !== undefined || sample.reference !== undefined) && (
            <div className="ds-sidebyside">
              <div>
                <div className="ds-tiny ds-muted">预测</div>
                {isJsonLike(sample.predicted) ? (
                  <CodeBlock code={displayValue(sample.predicted)} label="预测值" />
                ) : (
                  <div className="ds-answer-box">{displayValue(sample.predicted)}</div>
                )}
              </div>
              <div>
                <div className="ds-tiny ds-muted">参考</div>
                {isJsonLike(sample.reference) ? (
                  <CodeBlock code={displayValue(sample.reference)} label="参考值" />
                ) : (
                  <div className="ds-answer-box">{displayValue(sample.reference)}</div>
                )}
              </div>
            </div>
          )}
          {sample.reason ? <div className="ds-small ds-muted">{sample.reason}</div> : null}
        </div>
      )}
    </div>
  );
}
