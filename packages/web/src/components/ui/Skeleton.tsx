import type { ReactNode } from 'react';

export type SkeletonShape = 'line' | 'block' | 'kpi' | 'row';

export interface SkeletonProps {
  shape?: SkeletonShape;
  count?: number;
  label?: string;
}

export function Skeleton({ shape = 'line', count = 1, label = '加载中…' }: SkeletonProps) {
  return (
    <div aria-busy="true" aria-live="polite">
      <span className="sr-only" role="status">
        {label}
      </span>
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="ds-sk" data-shape={shape} aria-hidden="true" />
      ))}
    </div>
  );
}

export function SkeletonRows({ rows = 3 }: { rows?: number }): ReactNode {
  return <Skeleton shape="row" count={rows} label="正在加载表格…" />;
}
