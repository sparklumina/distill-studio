import type { ReactNode } from 'react';
import { Icon, type IconName } from './icons';

export type BannerTone = 'info' | 'pass' | 'warn' | 'fail' | 'accent';

export interface BannerProps {
  tone?: BannerTone;
  title?: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  /** `alert` for dynamically appearing failures, `status` otherwise. */
  live?: 'alert' | 'status' | 'off';
  icon?: IconName;
  className?: string;
}

const ICONS: Record<BannerTone, IconName> = {
  info: 'info',
  pass: 'check',
  warn: 'alert',
  fail: 'x',
  accent: 'sparkle',
};

export function Banner({
  tone = 'info',
  title,
  children,
  action,
  live = 'off',
  icon,
  className,
}: BannerProps) {
  const role = live === 'alert' ? 'alert' : live === 'status' ? 'status' : undefined;
  return (
    <div
      className={['ds-banner', className].filter(Boolean).join(' ')}
      data-tone={tone}
      role={role}
      aria-live={live === 'off' ? undefined : live === 'alert' ? 'assertive' : 'polite'}
    >
      <Icon name={icon ?? ICONS[tone]} />
      <div className="ds-b-body">
        {title ? <div className="ds-b-title">{title}</div> : null}
        {children}
      </div>
      {action}
    </div>
  );
}
