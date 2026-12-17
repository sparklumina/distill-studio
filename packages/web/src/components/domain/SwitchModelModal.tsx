import { useState } from 'react';
import { Link } from 'react-router-dom';
import type { CandidateItem, InferenceLine } from '../../lib/types';
import { formatBytes, formatDateTime } from '../../lib/format';
import { Banner } from '../ui/Banner';
import { Button } from '../ui/Button';
import { Dialog } from '../ui/Dialog';
import { Field, Input } from '../ui/Field';
import { ShaToken } from './CopyButton';
import { toPanelError, type PanelError } from './AsyncPanel';
import { Icon } from '../ui/icons';

export interface SwitchTarget {
  kind: 'candidate' | 'path';
  value: string;
}

export interface SwitchModelModalProps {
  open: boolean;
  line: InferenceLine | null;
  candidates: CandidateItem[];
  candidatesLoading?: boolean;
  candidatesError?: unknown;
  onRetryCandidates?: () => void;
  busy?: boolean;
  error?: unknown;
  rollback?: { model?: string | null; sha?: string | null } | null;
  onClose: () => void;
  onConfirm: (target: SwitchTarget) => void;
}

const BUSY_STEPS = ['写入指针', '重载服务', '预热模型', '校验 /v1/models'];

/** Change one line's checkpoint. The server owns the pointer and the reload. */
export function SwitchModelModal({
  open,
  line,
  candidates,
  candidatesLoading = false,
  candidatesError,
  onRetryCandidates,
  busy = false,
  error,
  rollback,
  onClose,
  onConfirm,
}: SwitchModelModalProps) {
  const [selected, setSelected] = useState<string>('');
  const [manualPath, setManualPath] = useState('');
  const [query, setQuery] = useState('');
  const [pathError, setPathError] = useState<string | null>(null);
  const failure: PanelError | null = toPanelError(error);

  if (!line) return null;
  const filtered = candidates.filter(
    (candidate) =>
      query.trim() === '' ||
      candidate.name.toLowerCase().includes(query.trim().toLowerCase()) ||
      candidate.path.toLowerCase().includes(query.trim().toLowerCase()),
  );

  const submit = () => {
    if (manualPath.trim() !== '') {
      if (/\s/.test(manualPath.trim())) {
        setPathError('路径不能包含空白字符。');
        return;
      }
      onConfirm({ kind: 'path', value: manualPath.trim() });
      return;
    }
    if (selected !== '') {
      onConfirm({ kind: 'candidate', value: selected });
      return;
    }
    setPathError('请选择一个候选检查点，或手动输入路径。');
  };

  return (
    <Dialog
      open={open}
      title={`切换 ${line.name} 线的模型`}
      onClose={onClose}
      busy={busy}
      size="lg"
      description="Studio 服务端持有网关管理权限；浏览器不会接触管理员密钥。"
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={busy}>
            取消
          </Button>
          <Button variant="primary" onClick={submit} loading={busy} disabled={busy}>
            确认切换
          </Button>
        </>
      }
    >
      <div className="ds-stack">
        <dl className="ds-kv">
          <dt className="ds-k">当前模型</dt>
          <dd className="ds-v">
            <code translate="no">{line.model_name ?? line.model ?? '未登记'}</code>
          </dd>
          <dt className="ds-k">当前 sha</dt>
          <dd className="ds-v">
            <ShaToken sha={line.sha ?? null} />
          </dd>
          <dt className="ds-k">检查点路径</dt>
          <dd className="ds-v">
            <code translate="no">{line.ckpt_path ?? '未登记'}</code>
          </dd>
        </dl>

        {busy ? (
          <div aria-busy="true">
            <Banner tone="info" title="正在切换模型…" live="status">
              <span className="ds-small">服务端将依次执行以下步骤，期间推理服务短暂不可用。</span>
            </Banner>
            <ol className="ds-small ds-muted" style={{ paddingLeft: 20, marginTop: 8 }}>
              {BUSY_STEPS.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
          </div>
        ) : null}

        {failure ? (
          <Banner tone="fail" title="切换失败" live="alert">
            <div className="ds-small">{failure.message}</div>
            {failure.hint ? <div className="ds-small ds-muted">{failure.hint}</div> : null}
            {rollback ? (
              <div className="ds-small">
                已回滚到上一模型：
                <code translate="no">
                  {rollback.model ?? '未登记'} ·{' '}
                  {rollback.sha ? rollback.sha.slice(0, 12) : '未登记'}
                </code>
              </div>
            ) : null}
          </Banner>
        ) : null}

        <Field label="搜索候选" htmlFor="ds-switch-search" hint="按检查点名称或路径过滤。">
          <Input
            id="ds-switch-search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索检查点"
            disabled={busy}
          />
        </Field>

        <div role="radiogroup" aria-label="候选检查点" className="ds-stack">
          {candidatesLoading ? (
            <div className="ds-small ds-muted" role="status">
              正在加载候选检查点…
            </div>
          ) : candidatesError ? (
            <div className="ds-errpanel" role="alert">
              <Icon name="alert" size={16} />
              <div className="ds-grow">
                <div className="ds-small">{toPanelError(candidatesError)?.message}</div>
                {onRetryCandidates ? (
                  <Button variant="secondary" size="sm" onClick={onRetryCandidates}>
                    重试
                  </Button>
                ) : null}
              </div>
            </div>
          ) : filtered.length === 0 ? (
            <div className="ds-empty ds-small">
              没有可用检查点。检查点目录：<code translate="no">{line.ckpt_path ?? '未登记'}</code>
              <Link className="ds-btn" data-variant="secondary" data-size="sm" to="/train">
                去训练新建
              </Link>
            </div>
          ) : (
            filtered.map((candidate) => (
              <label className="ds-doctor-item" key={`${candidate.name}-${candidate.path}`}>
                <input
                  type="radio"
                  name="ds-switch-candidate"
                  value={candidate.name}
                  checked={selected === candidate.name}
                  disabled={busy}
                  onChange={() => {
                    setSelected(candidate.name);
                    setManualPath('');
                    setPathError(null);
                  }}
                />
                <span className="ds-di-body">
                  <span className="ds-di-name">
                    {candidate.name}
                    {candidate.current ? <span className="ds-badge">当前</span> : null}
                  </span>
                  <span className="ds-di-detail">
                    <code translate="no">{candidate.path}</code>
                  </span>
                  <span className="ds-small ds-muted">
                    {candidate.mtime ? formatDateTime(candidate.mtime) : '时间未登记'}
                    {candidate.bytes !== null && candidate.bytes !== undefined
                      ? ` · ${formatBytes(candidate.bytes)}`
                      : ''}
                    {candidate.run_id ? ` · run ${candidate.run_id}` : ''}
                  </span>
                </span>
              </label>
            ))
          )}
        </div>

        <Field
          label="或手动输入路径"
          htmlFor="ds-switch-path"
          hint="留空则使用上方选中的候选。"
          error={pathError}
        >
          <Input
            id="ds-switch-path"
            value={manualPath}
            disabled={busy}
            aria-invalid={pathError ? true : undefined}
            aria-describedby={pathError ? 'ds-switch-path-error' : undefined}
            onChange={(event) => {
              setManualPath(event.target.value);
              if (event.target.value !== '') setSelected('');
              setPathError(null);
            }}
            placeholder="检查点目录的绝对路径"
          />
        </Field>

        <Banner tone="warn" title="切换期间推理服务约 10–30 秒不可用。">
          <span className="ds-small">切换成功后，新请求才会使用新模型。</span>
        </Banner>
      </div>
    </Dialog>
  );
}
