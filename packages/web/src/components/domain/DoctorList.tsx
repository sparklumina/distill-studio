import type { DoctorItem } from '../../lib/types';
import { toneForStatus } from '../../lib/statusMap';
import { CopyButton } from './CopyButton';
import { StatusDot } from './StatusDot';

export interface DoctorListProps {
  items: DoctorItem[];
  emptyText?: string;
}

/** One row per check; fix commands are copied, never executed. */
export function DoctorList({ items, emptyText }: DoctorListProps) {
  if (items.length === 0) {
    return <div className="ds-empty ds-small">{emptyText ?? '环境自检没有返回任何检查项。'}</div>;
  }
  return (
    <div className="ds-doctor-list">
      {items.map((item) => {
        const tone = toneForStatus(item.status);
        return (
          <div className="ds-doctor-item" key={item.id}>
            <StatusDot
              tone={tone}
              label={item.label ?? item.status}
              raw={tone === 'unknown' ? item.status : undefined}
              size="sm"
            />
            <div className="ds-di-body">
              <div className="ds-di-name">{item.label ?? item.id}</div>
              {item.detail ? <div className="ds-di-detail">{item.detail}</div> : null}
              {item.fix ? (
                <div className="ds-row ds-small">
                  <code className="ds-path" translate="no">
                    {item.fix}
                  </code>
                  <CopyButton value={item.fix} label="复制修复命令" />
                </div>
              ) : null}
            </div>
          </div>
        );
      })}
    </div>
  );
}
