import type { ReactNode, TableHTMLAttributes } from 'react';

export interface TableWrapProps {
  /** Used as the accessible name of the scroll region. */
  label: string;
  children: ReactNode;
  className?: string;
}

/**
 * Horizontally scrollable table container. The container is keyboard focusable
 * so keyboard-only users can scroll wide tables without a pointer.
 */
export function TableWrap({ label, children, className }: TableWrapProps) {
  return (
    <div
      className={['ds-table-wrap', className].filter(Boolean).join(' ')}
      role="region"
      aria-label={`${label}，可横向滚动`}
      tabIndex={0}
    >
      {children}
    </div>
  );
}

export interface TableProps extends TableHTMLAttributes<HTMLTableElement> {
  caption: string;
  captionHidden?: boolean;
  children: ReactNode;
}

export function Table({ caption, captionHidden = true, children, className, ...rest }: TableProps) {
  return (
    <table {...rest} className={['ds-table', className].filter(Boolean).join(' ')}>
      <caption className={captionHidden ? 'sr-only' : undefined}>{caption}</caption>
      {children}
    </table>
  );
}

export function TableEmptyRow({ colSpan, children }: { colSpan: number; children: ReactNode }) {
  return (
    <tr className="ds-table-empty">
      <td colSpan={colSpan}>{children}</td>
    </tr>
  );
}

export interface PaginationProps {
  total: number;
  offset: number;
  limit: number;
  onChange: (offset: number) => void;
  label?: string;
}

export function Pagination({ total, offset, limit, onChange, label = '分页' }: PaginationProps) {
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(1, Math.ceil(total / limit));
  return (
    <div className="ds-row" role="group" aria-label={label} style={{ marginTop: 10 }}>
      <span className="ds-small ds-muted">
        第 {page} / {pages} 页 · 共 {total} 条
      </span>
      <span className="ds-grow" />
      <button
        type="button"
        className="ds-btn"
        data-variant="secondary"
        data-size="sm"
        disabled={offset <= 0}
        onClick={() => onChange(Math.max(0, offset - limit))}
      >
        上一页
      </button>
      <button
        type="button"
        className="ds-btn"
        data-variant="secondary"
        data-size="sm"
        disabled={offset + limit >= total}
        onClick={() => onChange(offset + limit)}
      >
        下一页
      </button>
    </div>
  );
}
