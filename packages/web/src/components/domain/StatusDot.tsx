import { TONE_LABELS, type Tone } from '../../lib/statusMap';

export interface StatusDotProps {
  tone: Tone;
  label?: string;
  /** Raw server value; only used by the `unknown` tone. */
  raw?: string;
  pulse?: boolean;
  size?: 'sm' | 'md';
}

export function statusText(tone: Tone, label: string | undefined, raw?: string): string {
  if (label) return label;
  if (tone === 'unknown') return raw ? `未知状态（${raw}）` : '未知状态';
  return TONE_LABELS[tone];
}

/** Status is always a dot plus readable text, never colour alone. */
export function StatusDot({ tone, label, raw, pulse = false, size = 'md' }: StatusDotProps) {
  const text = statusText(tone, label, raw);
  return (
    <span
      className="ds-status"
      data-tone={tone}
      data-size={size === 'md' ? undefined : size}
      data-pulse={pulse && tone === 'run' ? 'true' : undefined}
    >
      <span className="ds-dot" aria-hidden="true" />
      <span className="ds-status-text">{text}</span>
    </span>
  );
}
