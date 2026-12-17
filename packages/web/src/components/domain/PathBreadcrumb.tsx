import { ellipsisPath } from '../../lib/format';
import { CopyButton } from './CopyButton';

export interface PathBreadcrumbProps {
  path?: string | null;
  headChars?: number;
  tailChars?: number;
  copyable?: boolean;
  emptyLabel?: string;
}

/** A long path shortened in the middle, with the full value copyable. */
export function PathBreadcrumb({
  path,
  headChars = 26,
  tailChars = 30,
  copyable = true,
  emptyLabel = '路径未登记',
}: PathBreadcrumbProps) {
  const full = typeof path === 'string' ? path.trim() : '';
  if (full === '') return <span className="ds-muted-2">{emptyLabel}</span>;
  return (
    <span className="ds-path" title={full}>
      <code translate="no">{ellipsisPath(full, headChars, tailChars)}</code>
      {copyable ? <CopyButton value={full} label="复制完整路径" size={12} /> : null}
    </span>
  );
}
