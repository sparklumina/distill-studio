import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, cliFor } from '../../lib/apiClient';
import { formatClock } from '../../lib/format';
import { Banner } from '../ui/Banner';
import { Button } from '../ui/Button';
import { Icon } from '../ui/icons';
import { Skeleton, SkeletonRows } from '../ui/Skeleton';
import { CopyButton } from './CopyButton';

export type PanelState = 'loading' | 'error' | 'empty' | 'stale' | 'success';

export interface PanelError {
  message: string;
  hint?: string;
  cli?: string | null;
  requestId?: string | null;
  fieldPath?: string;
  didYouMean?: string;
}

export interface EmptyState {
  title: string;
  reason?: string;
  actionLabel?: string;
  onAction?: () => void;
  href?: string;
}

export interface AsyncPanelProps {
  state: PanelState;
  /** Human name of the object being loaded, e.g. "概览". */
  label?: string;
  error?: unknown;
  onRetry?: () => void;
  empty?: EmptyState;
  /** Milliseconds since epoch of the data being shown. */
  staleAt?: number | null;
  skeleton?: 'rows' | 'cards' | 'chart' | ReactNode;
  children?: ReactNode;
}

/** Normalise any thrown value into the documented error envelope fields. */
export function toPanelError(error: unknown): PanelError | null {
  if (!error) return null;
  if (error instanceof ApiError) {
    return {
      message: error.message,
      hint: error.hint,
      cli: cliFor(error.code),
      requestId: error.requestId,
      fieldPath: error.fieldPath,
      didYouMean: error.didYouMean,
    };
  }
  if (error instanceof Error) return { message: error.message };
  return { message: String(error) };
}

function PanelSkeleton({ skeleton }: { skeleton: AsyncPanelProps['skeleton'] }) {
  if (skeleton === 'cards') {
    return (
      <div className="ds-kpi-grid" aria-hidden="true">
        {[0, 1, 2].map((key) => (
          <Skeleton key={key} shape="kpi" />
        ))}
      </div>
    );
  }
  if (skeleton === 'chart') {
    return <Skeleton shape="block" label="图表加载中…" />;
  }
  if (skeleton && typeof skeleton !== 'string') return <>{skeleton}</>;
  return <SkeletonRows rows={4} />;
}

/**
 * The five local states every page area can be in. A stale panel keeps the
 * previous content and says when it was fetched instead of blanking the page.
 */
export function AsyncPanel({
  state,
  label = '内容',
  error,
  onRetry,
  empty,
  staleAt,
  skeleton = 'rows',
  children,
}: AsyncPanelProps) {
  const failure = toPanelError(error);

  if (state === 'loading') {
    return (
      <div aria-busy="true">
        <span className="sr-only" role="status">
          {label}加载中…
        </span>
        <PanelSkeleton skeleton={skeleton} />
      </div>
    );
  }

  if (state === 'error') {
    return (
      <div className="ds-errpanel" role="alert">
        <Icon name="alert" size={18} />
        <div className="ds-grow">
          <h3>无法加载{label}</h3>
          <p>{failure?.message ?? '请求失败，请重试。'}</p>
          {failure?.hint ? <p className="ds-small ds-muted">{failure.hint}</p> : null}
          {failure?.cli ? (
            <div className="ds-row ds-small">
              <code className="ds-path" translate="no">
                {failure.cli}
              </code>
              <CopyButton value={failure.cli} label="复制等价命令" />
            </div>
          ) : null}
          {failure?.requestId ? (
            <p className="ds-tiny ds-muted">
              request id：<code translate="no">{failure.requestId}</code>
            </p>
          ) : null}
          {onRetry ? (
            <div className="ds-row" style={{ marginTop: 10 }}>
              <Button variant="secondary" size="sm" icon="refresh" onClick={onRetry}>
                重试
              </Button>
            </div>
          ) : null}
        </div>
      </div>
    );
  }

  if (state === 'empty') {
    return (
      <div className="ds-empty">
        <Icon name="layers" size={22} />
        <h3>{empty?.title ?? '暂无内容'}</h3>
        {empty?.reason ? <p>{empty.reason}</p> : null}
        {empty?.href && empty.actionLabel ? (
          <Link className="ds-btn" data-variant="secondary" to={empty.href}>
            {empty.actionLabel}
          </Link>
        ) : empty?.actionLabel && empty.onAction ? (
          <Button variant="secondary" onClick={empty.onAction}>
            {empty.actionLabel}
          </Button>
        ) : null}
      </div>
    );
  }

  if (state === 'stale') {
    return (
      <div>
        <Banner
          tone="warn"
          title={`显示的是 ${staleAt ? formatClock(staleAt) : '上次'} 的缓存数据`}
          action={
            onRetry ? (
              <Button variant="secondary" size="sm" icon="refresh" onClick={onRetry}>
                重试
              </Button>
            ) : undefined
          }
        />
        <div aria-busy="false">{children}</div>
      </div>
    );
  }

  return <>{children}</>;
}

/** Pick one of the five panel states from the usual async hook outputs. */
export function derivePanelState(args: {
  loading: boolean;
  error: unknown;
  data: unknown;
  isEmpty?: boolean;
  /** Polling failed but previous data is still on screen. */
  stale?: boolean;
}): PanelState {
  if (args.stale) return 'stale';
  const hasData = args.data !== null && args.data !== undefined;
  if (args.loading && !hasData) return 'loading';
  if (args.error && !hasData) return 'error';
  if (args.isEmpty) return 'empty';
  if (args.error) return 'stale';
  return 'success';
}
