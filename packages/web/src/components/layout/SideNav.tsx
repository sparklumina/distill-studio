import { NavLink } from 'react-router-dom';
import { useApp } from '../../app/context';
import { NAV_ITEMS, navGroups } from '../../app/nav';
import { Icon, Logo } from '../ui/icons';

export interface SideNavProps {
  onNavigate?: () => void;
  id?: string;
}

export function SideNav({ onNavigate, id }: SideNavProps) {
  const { config, meta } = useApp();
  const domainLabel = config.domainLabel ?? meta?.embed?.domain_label;
  return (
    <nav className="ds-sidenav" aria-label="主导航" id={id}>
      <NavLink to="/" className="ds-brand" onClick={onNavigate} aria-label="Distill Studio 首页">
        <Logo size={24} />
        <span>Distill Studio</span>
      </NavLink>
      {navGroups(NAV_ITEMS).map((group) => (
        <div key={group.group} role="group" aria-label={group.group}>
          <div className="ds-nav-sep">{group.group}</div>
          {group.items.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              end={item.path === '/'}
              className="ds-nav-item"
              onClick={onNavigate}
            >
              <Icon name={item.icon} size={17} />
              <span className="ds-nav-label">{item.label}</span>
            </NavLink>
          ))}
        </div>
      ))}
      <div className="ds-nav-spacer" />
      {domainLabel ? (
        <div className="ds-nav-domain">
          <span className="ds-nav-domain-k">领域</span>
          <span className="ds-nav-domain-v" translate="no">
            {domainLabel}
          </span>
        </div>
      ) : null}
      <div className="ds-nav-sep">本地优先 · 无遥测</div>
    </nav>
  );
}
