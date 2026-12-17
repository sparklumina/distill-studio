import { useState } from 'react';
import { copyText } from '../../lib/copy';
import { shortSha } from '../../lib/format';
import { Icon } from '../ui/icons';

export interface CopyButtonProps {
  value: string;
  /** Accessible name, e.g. "复制完整 sha". */
  label: string;
  copiedMs?: number;
  onError?: () => void;
  size?: number;
}

export function CopyButton({ value, label, copiedMs = 1500, onError, size = 14 }: CopyButtonProps) {
  const [copied, setCopied] = useState(false);
  const disabled = !value;
  return (
    <span aria-live="polite">
      <button
        type="button"
        className="ds-icon-btn"
        aria-label={label}
        title={label}
        data-copied={copied ? 'true' : undefined}
        disabled={disabled}
        onClick={async () => {
          if (!value) return;
          const ok = await copyText(value);
          if (!ok) {
            onError?.();
            return;
          }
          setCopied(true);
          setTimeout(() => setCopied(false), copiedMs);
        }}
      >
        <Icon name={copied ? 'check' : 'copy'} size={size} />
      </button>
      <span className="sr-only" role="status">
        {copied ? '已复制到剪贴板' : ''}
      </span>
    </span>
  );
}

export interface ShaTokenProps {
  sha?: string | null;
  length?: number;
  copyLabel?: string;
  onError?: () => void;
}

/** Twelve characters of a sha, monospace, with the full value copyable. */
export function ShaToken({ sha, length = 12, copyLabel = '复制完整 sha', onError }: ShaTokenProps) {
  const value = typeof sha === 'string' ? sha.trim() : '';
  if (!value) return <span className="ds-muted-2">未登记</span>;
  return (
    <span className="ds-sha-token">
      <code translate="no" title={value}>
        {shortSha(value, length)}
      </code>
      <CopyButton value={value} label={copyLabel} onError={onError} size={12} />
    </span>
  );
}
