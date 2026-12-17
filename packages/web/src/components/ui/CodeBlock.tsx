import { useState } from 'react';
import type { ReactNode } from 'react';
import { copyText } from '../../lib/copy';
import { Icon } from './icons';

export interface CodeBlockProps {
  code: string;
  label: string;
  tone?: 'inset' | 'code';
  children?: ReactNode;
}

/** Read-only monospace block; scrolls horizontally instead of wrapping. */
export function CodeBlock({ code, label, tone = 'inset' }: CodeBlockProps) {
  return (
    <div
      className="ds-codeblock"
      data-tone={tone === 'code' ? 'code' : undefined}
      role="region"
      aria-label={label}
      tabIndex={0}
    >
      <code translate="no">{code}</code>
    </div>
  );
}

export interface TooltipProps {
  label: string;
  children: ReactNode;
}

/**
 * A supplementary hint shown on hover and keyboard focus. The accessible name
 * of the control must not depend on it.
 */
export function Tooltip({ label, children }: TooltipProps) {
  const [open, setOpen] = useState(false);
  return (
    <span
      style={{ position: 'relative', display: 'inline-flex' }}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      onKeyDown={(event) => {
        if (event.key === 'Escape') setOpen(false);
      }}
    >
      {children}
      {open ? (
        <span role="tooltip" className="ds-tooltip">
          {label}
        </span>
      ) : null}
    </span>
  );
}

export interface CopyableCodeProps {
  code: string;
  label: string;
  copyLabel?: string;
  onCopied?: () => void;
  onError?: () => void;
}

/** Monospace block with a copy control in the corner. */
export function CopyableCode({
  code,
  label,
  copyLabel = '复制',
  onCopied,
  onError,
}: CopyableCodeProps) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="ds-code-wrap">
      <CodeBlock code={code} label={label} />
      <button
        type="button"
        className="ds-icon-btn"
        data-copied={copied ? 'true' : undefined}
        aria-label={copyLabel}
        onClick={async () => {
          const ok = await copyText(code);
          if (ok) {
            setCopied(true);
            onCopied?.();
            setTimeout(() => setCopied(false), 1500);
          } else {
            onError?.();
          }
        }}
      >
        <Icon name={copied ? 'check' : 'copy'} />
      </button>
    </div>
  );
}
