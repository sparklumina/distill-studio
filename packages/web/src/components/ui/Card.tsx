import type { HTMLAttributes, ReactNode } from 'react';

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  padding?: 'normal' | 'tight' | 'none';
  children?: ReactNode;
}

export function Card({ padding = 'normal', className, children, ...rest }: CardProps) {
  return (
    <div
      {...rest}
      className={['ds-card', className].filter(Boolean).join(' ')}
      data-padding={padding === 'normal' ? undefined : padding}
    >
      {children}
    </div>
  );
}

export interface CardHeadProps {
  title: ReactNode;
  sub?: ReactNode;
  actions?: ReactNode;
  headingLevel?: 2 | 3;
}

export function CardHead({ title, sub, actions, headingLevel = 2 }: CardHeadProps) {
  const Heading = headingLevel === 2 ? 'h2' : 'h3';
  return (
    <div className="ds-card-head">
      <Heading>{title}</Heading>
      {sub ? <span className="ds-sub">{sub}</span> : null}
      <span className="ds-spacer" />
      {actions}
    </div>
  );
}

export interface KpiProps {
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  href?: string;
  testId?: string;
}

export function Kpi({ label, value, sub, href, testId }: KpiProps) {
  const body = (
    <>
      <div className="ds-kpi-label">{label}</div>
      <div className="ds-kpi-value">{value}</div>
      {sub ? <div className="ds-kpi-sub">{sub}</div> : null}
    </>
  );
  if (href) {
    return (
      <a className="ds-kpi" href={href} data-testid={testId}>
        {body}
      </a>
    );
  }
  return (
    <div className="ds-kpi" data-testid={testId}>
      {body}
    </div>
  );
}
