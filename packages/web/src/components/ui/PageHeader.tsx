import type { ReactNode } from 'react';

export interface PageHeaderProps {
  title: ReactNode;
  sub?: ReactNode;
  actions?: ReactNode;
  /** Small label above the title. */
  eyebrow?: string;
}

export function PageHeader({ title, sub, actions, eyebrow }: PageHeaderProps) {
  return (
    <header className="ds-page-header">
      <div className="ds-ph-main">
        {eyebrow ? <div className="ds-eyebrow">{eyebrow}</div> : null}
        <h1>{title}</h1>
        {sub ? <div className="ds-page-sub">{sub}</div> : null}
      </div>
      {actions ? <div className="ds-page-actions">{actions}</div> : null}
    </header>
  );
}
