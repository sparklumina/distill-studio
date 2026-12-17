import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { formatDateTime, formatPp } from '../../lib/format';
import { verdictLabel, verdictTone } from '../../lib/statusMap';
import { Banner } from '../ui/Banner';
import { Badge } from '../ui/Badge';
import { Skeleton } from '../ui/Skeleton';
import { Icon } from '../ui/icons';

export interface ConclusionAction {
  label: string;
  onClick?: () => void;
  href?: string;
}

export interface ConclusionCardProps {
  identity: {
    runId: string;
    label?: string;
    preset?: string;
    dataVersion?: string;
    createdAt?: string | null;
  };
  verdict: string | null | undefined;
  verdictReason?: string | null;
  baseline?: { runId: string; label?: string } | null;
  deltaPp?: number | null;
  comparable?: boolean;
  primaryAction?: ConclusionAction | null;
  secondaryAction?: ConclusionAction | null;
  loading?: boolean;
}

function ActionButton({ action, primary }: { action: ConclusionAction; primary: boolean }) {
  const className = 'ds-btn';
  const variant = primary ? 'primary' : 'secondary';
  const content: ReactNode = (
    <>
      {action.label}
      <Icon name="arrowRight" size={14} />
    </>
  );
  if (action.href) {
    return (
      <Link className={className} data-variant={variant} to={action.href}>
        {content}
      </Link>
    );
  }
  return (
    <button type="button" className={className} data-variant={variant} onClick={action.onClick}>
      {content}
    </button>
  );
}

/** The server's verdict, repeated verbatim; never derived from gates here. */
export function ConclusionCard({
  identity,
  verdict,
  verdictReason,
  baseline,
  deltaPp,
  comparable = true,
  primaryAction,
  secondaryAction,
  loading = false,
}: ConclusionCardProps) {
  if (loading) {
    return (
      <div className="ds-card" aria-busy="true">
        <Skeleton shape="line" />
        <Skeleton shape="block" />
      </div>
    );
  }

  const tone = verdict ? verdictTone(verdict) : 'idle';
  const label = verdict ? verdictLabel(verdict) : '尚未完成评测';
  const bannerTone = tone === 'pass' || tone === 'fail' || tone === 'warn' ? tone : 'info';

  return (
    <div className="ds-conclusion">
      <div className="ds-identity">
        <span className="ds-run-id" translate="no">
          {identity.runId}
        </span>
        {identity.label ? <span className="ds-muted">{identity.label}</span> : null}
        {identity.preset ? <Badge tone="neutral">{identity.preset}</Badge> : null}
        {identity.dataVersion ? <Badge tone="neutral">{identity.dataVersion}</Badge> : null}
        <span className="ds-grow" />
        {identity.createdAt ? (
          <span className="ds-small ds-muted">{formatDateTime(identity.createdAt)}</span>
        ) : null}
      </div>
      <Banner tone={bannerTone} title={label}>
        {verdictReason ? <div className="ds-small">{verdictReason}</div> : undefined}
      </Banner>
      {verdict !== null && verdict !== undefined ? (
        <div className="ds-row ds-small ds-muted">
          {!comparable ? (
            <span>与基线口径不同，不可比</span>
          ) : baseline ? (
            <>
              <span>
                基线：<code translate="no">{baseline.label ?? baseline.runId}</code>
              </span>
              {deltaPp !== null && deltaPp !== undefined ? (
                <span
                  className="ds-delta"
                  data-direction={deltaPp > 0 ? 'up' : deltaPp < 0 ? 'down' : 'zero'}
                >
                  {deltaPp > 0 ? '↑ ' : deltaPp < 0 ? '↓ ' : ''}
                  {formatPp(deltaPp)}
                </span>
              ) : null}
            </>
          ) : (
            <span>无基线可比</span>
          )}
        </div>
      ) : null}
      {primaryAction || secondaryAction ? (
        <div className="ds-row" style={{ marginTop: 12 }}>
          {primaryAction ? <ActionButton action={primaryAction} primary /> : null}
          {secondaryAction ? <ActionButton action={secondaryAction} primary={false} /> : null}
        </div>
      ) : null}
    </div>
  );
}
