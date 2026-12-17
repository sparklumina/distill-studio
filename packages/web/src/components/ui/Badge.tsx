import type { HTMLAttributes, ReactNode } from 'react';
import type { Tone } from '../../lib/statusMap';

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: Tone | 'accent' | 'neutral';
  mono?: boolean;
  children?: ReactNode;
}

export function Badge({
  tone = 'neutral',
  mono = false,
  className,
  children,
  ...rest
}: BadgeProps) {
  return (
    <span
      {...rest}
      className={['ds-badge', className].filter(Boolean).join(' ')}
      data-tone={tone}
      data-mono={mono ? 'true' : undefined}
      title={rest.title ?? (typeof children === 'string' ? children : undefined)}
    >
      {children}
    </span>
  );
}

export interface ToggleChipProps {
  pressed: boolean;
  onToggle: () => void;
  children: ReactNode;
  disabled?: boolean;
  disabledReason?: string;
}

/** A filter chip; unlike Badge it is interactive (`aria-pressed`). */
export function ToggleChip({
  pressed,
  onToggle,
  children,
  disabled,
  disabledReason,
}: ToggleChipProps) {
  return (
    <button
      type="button"
      className="ds-badge"
      aria-pressed={pressed}
      onClick={onToggle}
      disabled={disabled}
      title={disabled ? disabledReason : undefined}
    >
      {children}
    </button>
  );
}
