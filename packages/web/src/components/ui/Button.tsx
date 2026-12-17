import type { ButtonHTMLAttributes, ReactNode, Ref } from 'react';
import { Icon, type IconName } from './icons';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'link';
export type ButtonSize = 'sm' | 'md' | 'lg';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  block?: boolean;
  icon?: IconName;
  iconRight?: IconName;
  /** Shown as the native title when the button is disabled. */
  disabledReason?: string;
  'data-autofocus'?: boolean;
  children?: ReactNode;
}

export function Button({
  variant = 'secondary',
  size = 'md',
  loading = false,
  block = false,
  icon,
  iconRight,
  disabled = false,
  disabledReason,
  className,
  children,
  ...rest
}: ButtonProps) {
  const classes = ['ds-btn', className].filter(Boolean).join(' ');
  return (
    <button
      type="button"
      {...rest}
      className={classes}
      data-variant={variant}
      data-size={size}
      data-block={block ? 'true' : undefined}
      aria-busy={loading || undefined}
      disabled={disabled || loading}
      title={disabled && disabledReason ? disabledReason : rest.title}
    >
      {loading ? (
        <span className="ds-spin" aria-hidden="true" />
      ) : icon ? (
        <Icon name={icon} />
      ) : null}
      {children}
      {iconRight && !loading ? <Icon name={iconRight} /> : null}
    </button>
  );
}

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  /** Required: the icon itself is always hidden from assistive technology. */
  label: string;
  icon: IconName;
  size?: number;
  ref?: Ref<HTMLButtonElement>;
}

export function IconButton({ label, icon, size = 16, className, ref, ...rest }: IconButtonProps) {
  return (
    <button
      type="button"
      {...rest}
      ref={ref}
      className={['ds-icon-btn', className].filter(Boolean).join(' ')}
      aria-label={label}
      title={label}
    >
      <Icon name={icon} size={size} />
    </button>
  );
}

export function Spinner({ label = '加载中…' }: { label?: string }) {
  return (
    <span className="ds-row ds-small ds-muted" role="status">
      <span className="ds-spin" aria-hidden="true" />
      {label}
    </span>
  );
}
