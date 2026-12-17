import type { ConfigField } from '../../lib/types';
import { Badge } from '../ui/Badge';
import { PathBreadcrumb } from './PathBreadcrumb';

export interface ConfigFieldViewProps {
  fields: ConfigField[];
  emptyText?: string;
  /** Groups opened on first render; omit to open every group. */
  defaultOpenGroups?: string[];
}

const SOURCE_LABELS: Record<string, string> = {
  file: '文件显式',
  default: '默认值',
  wizard: '由向导生成',
  env: '环境变量',
};

const ENV_PATTERN = /^\$\{[A-Za-z_][A-Za-z0-9_]*\}$/;

/**
 * Credentials and key locations are readable in the YAML file, but a reader
 * view must not echo them back. The value is replaced with a fixed mask; only
 * whether it is set stays informative.
 */
const SENSITIVE_KEY =
  /(?:^|\.)(?:api_key|api_key_env|keys?_(?:path|file)|token|secret|password|passwd|credentials?|auth(?:_token)?)$/i;

export function isSensitiveField(field: ConfigField): boolean {
  return field.secret === true || field.type === 'secret' || SENSITIVE_KEY.test(field.path);
}

function renderValue(field: ConfigField) {
  if (isSensitiveField(field)) {
    const present = field.value !== null && field.value !== undefined && field.value !== '';
    if (!present) return <Badge tone="idle">未设置</Badge>;
    return (
      <span className="ds-chips">
        <span className="ds-masked" title="敏感值不在此处展示">
          ••••••（已隐藏）
        </span>
        <Badge tone="pass">已设置</Badge>
      </span>
    );
  }
  const value = field.value;
  if (value === null || value === undefined || value === '') {
    return <span className="ds-muted-2">未设置</span>;
  }
  if (typeof value === 'boolean') {
    return <Badge tone={value ? 'pass' : 'neutral'}>{value ? '开启' : '关闭'}</Badge>;
  }
  if (typeof value === 'string' && ENV_PATTERN.test(value)) {
    return (
      <span className="ds-chips">
        <Badge tone="neutral" mono>
          环境变量引用
        </Badge>
        <code translate="no">{value}</code>
      </span>
    );
  }
  if (Array.isArray(value)) {
    return (
      <span className="ds-chips">
        {value.map((item, index) => (
          <Badge tone="neutral" mono key={index}>
            {typeof item === 'object' ? JSON.stringify(item) : String(item)}
          </Badge>
        ))}
      </span>
    );
  }
  if (typeof value === 'object') {
    return (
      <code translate="no" className="ds-small">
        {JSON.stringify(value)}
      </code>
    );
  }
  if (
    typeof value === 'string' &&
    /(?:^|\.)(?:path|dir|root|file)$/i.test(field.path) &&
    value.includes('/')
  ) {
    return <PathBreadcrumb path={value} headChars={18} tailChars={22} />;
  }
  return <code translate="no">{String(value)}</code>;
}

/** Read-only configuration rows, grouped by the first path segment. */
export function ConfigFieldView({ fields, emptyText, defaultOpenGroups }: ConfigFieldViewProps) {
  if (fields.length === 0) {
    return <div className="ds-empty ds-small">{emptyText ?? '配置里没有可显示的字段。'}</div>;
  }
  const groups = new Map<string, ConfigField[]>();
  for (const field of fields) {
    const group = field.path.split('.')[0] || 'root';
    const list = groups.get(group);
    if (list) list.push(field);
    else groups.set(group, [field]);
  }
  return (
    <div>
      {Array.from(groups.entries()).map(([group, list]) => (
        <details
          className="ds-cfg-group"
          key={group}
          open={defaultOpenGroups === undefined || defaultOpenGroups.includes(group)}
        >
          <summary>
            <span translate="no">{group}</span>
            <span className="ds-cnt">{list.length} 项</span>
          </summary>
          {list.map((field) => (
            <div className="ds-cfg-field" key={field.path}>
              <div className="ds-cf-key" translate="no">
                {field.key}
              </div>
              <div className="ds-cf-val">{renderValue(field)}</div>
              <div className="ds-cf-desc">
                {field.description ?? ''}
                {field.source ? (
                  <span className="ds-src">{SOURCE_LABELS[field.source] ?? field.source}</span>
                ) : null}
              </div>
            </div>
          ))}
        </details>
      ))}
    </div>
  );
}
