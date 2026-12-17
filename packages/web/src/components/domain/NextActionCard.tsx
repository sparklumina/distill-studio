import { Link } from 'react-router-dom';
import { Icon, type IconName } from '../ui/icons';

export interface NextAction {
  title: string;
  reason?: string;
  label?: string;
  target?: string;
  icon?: IconName;
}

export interface NextActionCardProps {
  action: NextAction | null;
  /** Optional click handler; otherwise `target` is used as a link. */
  onAction?: () => void;
}

/** One contextual next step, never more than one primary action. */
export function NextActionCard({ action, onAction }: NextActionCardProps) {
  if (!action) return null;
  const label = action.label ?? '继续';
  return (
    <section className="ds-next-action" aria-labelledby="ds-next-action-title">
      <span className="ds-na-ico" aria-hidden="true">
        <Icon name={action.icon ?? 'sparkle'} size={20} />
      </span>
      <div className="ds-grow">
        <h2 id="ds-next-action-title">{action.title}</h2>
        {action.reason ? <p>{action.reason}</p> : null}
      </div>
      {onAction ? (
        <button type="button" className="ds-btn" data-variant="primary" onClick={onAction}>
          {label}
          <Icon name="arrowRight" size={14} />
        </button>
      ) : action.target ? (
        <Link className="ds-btn" data-variant="primary" to={action.target}>
          {label}
          <Icon name="arrowRight" size={14} />
        </Link>
      ) : null}
    </section>
  );
}
