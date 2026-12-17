import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useApp } from '../../app/context';
import { usePolling } from '../../lib/usePolling';
import { gatewayTone, toneForStatus } from '../../lib/statusMap';
import type { HealthPayload, InferenceLinesPayload } from '../../lib/types';
import { formatPp } from '../../lib/format';
import { StatusDot } from '../domain/StatusDot';
import { IconButton } from '../ui/Button';
import { Icon } from '../ui/icons';

interface StatusItem {
  key: string;
  tone: ReturnType<typeof toneForStatus>;
  label: string;
  detail: string;
  raw?: string;
}

function humanError(error: Error | null): string {
  return error ? error.message : '';
}

/** Four compact health items, polled every ten seconds while visible. */
export function StatusBar() {
  const { api, config, meta } = useApp();
  const health = usePolling((signal) => api.get<HealthPayload>('/api/health', { signal }), {
    intervalMs: 10_000,
  });
  const lines = usePolling(
    (signal) => api.get<InferenceLinesPayload>('/api/inference/lines', { signal }),
    { intervalMs: 10_000 },
  );
  const [open, setOpen] = useState(false);
  const [apiSlow, setApiSlow] = useState(false);
  const [gatewaySlow, setGatewaySlow] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popRef = useRef<HTMLDivElement>(null);

  const apiPending = !health.data && !health.error;
  const gatewayPending = !lines.data && !lines.error;

  useEffect(() => {
    setApiSlow(false);
    if (!apiPending) return;
    const timer = window.setTimeout(() => setApiSlow(true), 2000);
    return () => window.clearTimeout(timer);
  }, [apiPending]);

  useEffect(() => {
    setGatewaySlow(false);
    if (!gatewayPending) return;
    const timer = window.setTimeout(() => setGatewaySlow(true), 2000);
    return () => window.clearTimeout(timer);
  }, [gatewayPending]);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    const onPointer = (event: MouseEvent) => {
      const target = event.target as Node | null;
      if (target && popRef.current?.contains(target)) return;
      if (target && triggerRef.current?.contains(target)) return;
      setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onPointer);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onPointer);
    };
  }, [open]);

  const apiItem: StatusItem = health.data
    ? {
        key: 'api',
        tone: 'pass',
        label: '已连接',
        detail: `Studio API ${health.data.status ?? 'ok'}${health.data.version ? ` · v${health.data.version}` : ''}`,
      }
    : health.error
      ? { key: 'api', tone: 'fail', label: '断开', detail: humanError(health.error) }
      : apiSlow
        ? {
            key: 'api',
            tone: 'warn',
            label: '响应较慢',
            detail: 'Studio API 在 2 秒内没有响应，仍在等待。',
          }
        : { key: 'api', tone: 'run', label: '检测中', detail: '正在检查 Studio API…' };

  const lineList = lines.data?.lines ?? [];
  const gatewayItem: StatusItem = (() => {
    if (lines.error && !lines.data) {
      return { key: 'gateway', tone: 'fail', label: '断开', detail: humanError(lines.error) };
    }
    if (!lines.data) {
      return gatewaySlow
        ? {
            key: 'gateway',
            tone: 'warn',
            label: '响应较慢',
            detail: '推理网关在 2 秒内没有响应，仍在等待。',
          }
        : { key: 'gateway', tone: 'run', label: '检测中', detail: '正在检查推理网关…' };
    }
    if (lineList.length === 0) {
      return { key: 'gateway', tone: 'idle', label: '未配置', detail: '尚未配置推理模型线。' };
    }
    const tones = lineList.map((line) => gatewayTone(line.status));
    if (tones.includes('fail')) {
      return {
        key: 'gateway',
        tone: 'fail',
        label: '异常',
        detail: '至少一条模型线处于异常状态。',
      };
    }
    if (tones.includes('unknown')) {
      const raw = lineList.find((line) => gatewayTone(line.status) === 'unknown')?.status;
      return {
        key: 'gateway',
        tone: 'unknown',
        label: '未知',
        detail: `存在未识别的模型线状态：${String(raw)}`,
        raw: String(raw),
      };
    }
    if (tones.includes('run')) {
      return { key: 'gateway', tone: 'warn', label: '加载中', detail: '推理网关正在加载模型。' };
    }
    const online = lineList.filter((line) => gatewayTone(line.status) === 'pass').length;
    return {
      key: 'gateway',
      tone: 'pass',
      label: '在线',
      detail: `${online}/${lineList.length} 条模型线在线。`,
    };
  })();

  const activeRun = meta?.active_run ?? null;
  const items: StatusItem[] = [apiItem, gatewayItem];
  if (activeRun) {
    items.push({
      key: 'run',
      tone: 'run',
      label: activeRun.stage ? `训练中 · ${activeRun.stage}` : '训练中',
      detail: `运行中的 run：${activeRun.id}`,
    });
  }

  const healthRecord = (health.data ?? {}) as Record<string, unknown>;
  const device =
    typeof healthRecord.device === 'string' && healthRecord.device !== ''
      ? healthRecord.device
      : null;
  if (health.data) {
    if (health.data.config_valid === false) {
      items.push({
        key: 'env',
        tone: 'warn',
        label: '需处理',
        detail: '配置文件校验失败，请到运维页查看。',
      });
    } else {
      items.push({
        key: 'env',
        tone: device ? 'pass' : 'idle',
        label: device ?? '未上报',
        detail: device ? `训练设备：${device}` : '服务端未上报训练设备。',
      });
    }
  }

  return (
    <div className="ds-statusbar">
      {items.map((item) => (
        <span key={item.key} className="ds-status-chip" title={item.detail} aria-label={item.label}>
          <StatusDot tone={item.tone} label={item.label} raw={item.raw} size="sm" pulse />
        </span>
      ))}
      <IconButton
        ref={triggerRef}
        label="系统状态详情"
        icon="info"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((value) => !value)}
      />
      {open ? (
        <div
          className="ds-status-pop"
          role="dialog"
          aria-label="系统状态详情"
          ref={popRef}
          tabIndex={-1}
        >
          <div className="ds-row" style={{ justifyContent: 'space-between' }}>
            <strong>系统状态</strong>
            <Icon name="info" size={14} />
          </div>
          <ul className="ds-status-pop-list">
            {items.map((item) => (
              <li key={item.key}>
                <StatusDot tone={item.tone} label={item.label} raw={item.raw} size="sm" />
                <span className="ds-small ds-muted">{item.detail}</span>
              </li>
            ))}
            {health.error ? (
              <li>
                <span className="ds-small ds-fail-text">
                  Studio API：{humanError(health.error)}
                </span>
              </li>
            ) : null}
            {lines.error ? (
              <li>
                <span className="ds-small ds-fail-text">推理网关：{humanError(lines.error)}</span>
              </li>
            ) : null}
          </ul>
          {config.apiBase ? (
            <div className="ds-tiny ds-muted ds-path" translate="no">
              {config.apiBase}
            </div>
          ) : null}
          <div className="ds-row">
            <button
              type="button"
              className="ds-btn"
              data-variant="secondary"
              data-size="sm"
              onClick={() => {
                health.refetch();
                lines.refetch();
              }}
            >
              <Icon name="refresh" size={14} />
              重新检测
            </button>
            <Link className="ds-btn" data-variant="ghost" data-size="sm" to="/ops">
              查看运维
            </Link>
          </div>
        </div>
      ) : null}
      <span className="sr-only" aria-live="polite">
        {health.error ? `Studio API 断开：${health.error.message}` : ''}
      </span>
    </div>
  );
}

/** Small helper used by pages that show a delta next to a status. */
export function statusDelta(delta: number | null | undefined, comparable: boolean): string {
  if (!comparable || delta === null || delta === undefined) return '';
  return formatPp(delta);
}
