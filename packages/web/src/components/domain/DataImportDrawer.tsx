import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../../app/context';
import { formatCount } from '../../lib/format';
import type { DataValidatePayload, DataVersionCreated } from '../../lib/types';
import { Badge } from '../ui/Badge';
import { Banner } from '../ui/Banner';
import { Button } from '../ui/Button';
import { Drawer } from '../ui/Dialog';
import { Field, Input, Select, Textarea } from '../ui/Field';
import { toPanelError } from './AsyncPanel';

type SourceType = 'dir' | 'content';

export interface DataImportDrawerProps {
  open: boolean;
  onClose: () => void;
  onCreated: (version: DataVersionCreated) => void;
}

/**
 * Import flow from the Data page. It mirrors the wizard's validate-then-freeze
 * contract so both entry points produce the same immutable data version.
 */
export function DataImportDrawer({ open, onClose, onCreated }: DataImportDrawerProps) {
  const { api } = useApp();
  const [sourceType, setSourceType] = useState<SourceType>('dir');
  const [dir, setDir] = useState('');
  const [content, setContent] = useState('');
  const [name, setName] = useState('');
  const [validation, setValidation] = useState<DataValidatePayload | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [validating, setValidating] = useState(false);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    if (!open) return;
    setValidation(null);
    setError(null);
  }, [open]);

  const sourceSpec = (): Record<string, unknown> =>
    sourceType === 'dir' ? { type: 'dir', dir: dir.trim() } : { type: 'upload', content };

  const sourceReady = sourceType === 'dir' ? dir.trim() !== '' : content.trim() !== '';
  const failure = toPanelError(error);

  const resetValidation = () => {
    setValidation(null);
    setError(null);
  };

  const runValidate = async () => {
    setValidating(true);
    setError(null);
    try {
      const result = await api.post<DataValidatePayload>('/api/data/validate', {
        source: sourceSpec(),
      });
      setValidation(result);
    } catch (caught) {
      setError(caught);
    } finally {
      setValidating(false);
    }
  };

  const createVersion = async () => {
    if (!validation?.valid) return;
    setCreating(true);
    setError(null);
    try {
      const source = validation.upload_id
        ? { type: 'upload', upload_id: validation.upload_id }
        : sourceSpec();
      const created = await api.post<DataVersionCreated>('/api/data/versions', {
        name: name.trim() === '' ? 'imported-data' : name.trim(),
        source,
        include_warnings: false,
        ignore_errors: false,
        ignore_errors_ack: false,
      });
      onCreated(created);
    } catch (caught) {
      setError(caught);
    } finally {
      setCreating(false);
    }
  };

  return (
    <Drawer
      open={open}
      title="导入数据"
      description="先校验来源，再冻结为不可变的数据版本。冻结后如需修改，请导入新版本。"
      busy={creating}
      onClose={onClose}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={creating}>
            取消
          </Button>
          <Button
            variant="primary"
            loading={creating}
            disabled={validation?.valid !== true}
            disabledReason="校验通过后才能生成版本"
            onClick={() => void createVersion()}
          >
            生成数据版本
          </Button>
        </>
      }
    >
      <div className="ds-stack" style={{ gap: 14 }}>
        <div className="ds-form-grid">
          <Field label="数据来源" htmlFor="ds-import-source">
            <Select
              id="ds-import-source"
              value={sourceType}
              onChange={(event) => {
                setSourceType(event.target.value as SourceType);
                resetValidation();
              }}
            >
              <option value="dir">本地目录</option>
              <option value="content">粘贴 JSONL</option>
            </Select>
          </Field>
          <Field label="版本名称" htmlFor="ds-import-name" hint="留空时使用 imported-data。">
            <Input
              id="ds-import-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          </Field>
        </div>

        {sourceType === 'dir' ? (
          <Field label="目录" htmlFor="ds-import-dir" hint="相对项目目录或绝对路径。">
            <Input
              id="ds-import-dir"
              value={dir}
              spellCheck={false}
              onChange={(event) => {
                setDir(event.target.value);
                resetValidation();
              }}
            />
          </Field>
        ) : (
          <Field label="JSONL 内容" htmlFor="ds-import-content" hint="每行一个 JSON 对象。">
            <Textarea
              id="ds-import-content"
              rows={10}
              value={content}
              spellCheck={false}
              className="ds-raw-editor"
              onChange={(event) => {
                setContent(event.target.value);
                resetValidation();
              }}
              placeholder='{"messages":[{"role":"user","content":"..."}]}'
            />
          </Field>
        )}

        <div className="ds-row">
          <Button
            variant="secondary"
            loading={validating}
            disabled={!sourceReady}
            disabledReason="先填写数据来源"
            onClick={() => void runValidate()}
          >
            校验数据
          </Button>
          {validation ? (
            <Badge tone={validation.valid ? 'pass' : 'fail'}>
              {validation.valid ? '校验通过' : '存在错误'}
            </Badge>
          ) : null}
        </div>

        {failure ? (
          <Banner tone="fail" title="数据处理失败" live="alert">
            <div className="ds-small">{failure.message}</div>
            {failure.hint ? <div className="ds-tiny ds-muted">{failure.hint}</div> : null}
          </Banner>
        ) : null}

        {validation ? (
          <div className="ds-stack" style={{ gap: 10 }}>
            <div className="ds-chips">
              {Object.entries(validation.summary).map(([key, value]) => (
                <Badge key={key} tone="neutral">
                  {key} · {formatCount(typeof value === 'number' ? value : Number(value))}
                </Badge>
              ))}
            </div>
            {validation.issues.length > 0 ? (
              <ul className="ds-issue-list">
                {validation.issues.slice(0, 20).map((issue, index) => (
                  <li className="ds-issue" data-tone="fail" key={index}>
                    <div className="ds-small">
                      {issue.row ?? '—'} · <code translate="no">{issue.code ?? '—'}</code> ·{' '}
                      {issue.message ?? '—'}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="ds-small ds-muted">没有发现问题。</p>
            )}
          </div>
        ) : null}

        <p className="ds-tiny ds-muted">
          需要模板数据或完整的阶段配置时，也可以
          <Link to="/wizard?step=3"> 打开设置向导 </Link>
          导入。
        </p>
      </div>
    </Drawer>
  );
}
