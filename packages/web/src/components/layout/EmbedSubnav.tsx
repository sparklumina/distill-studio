import { NavLink, useLocation } from 'react-router-dom';
import { useApp } from '../../app/context';
import { NAV_ITEMS, isActivePath } from '../../app/nav';

/** Compact horizontal navigation shown instead of SideNav and TopBar in embeds. */
export function EmbedSubnav() {
  const location = useLocation();
  const { config, meta } = useApp();
  const label = config.domainLabel ?? meta?.embed?.domain_label;
  // The first-run wizard is a full-page setup flow, not a workspace view.
  const items = NAV_ITEMS.filter((item) => item.path !== '/wizard');
  return (
    <nav className="ds-embed-subnav" aria-label="嵌入导航">
      {label ? <span className="ds-embed-label">{label}</span> : null}
      {items.map((item) => (
        <NavLink
          key={item.path}
          to={item.path}
          end={item.path === '/'}
          aria-current={isActivePath(item, location.pathname) ? 'page' : undefined}
        >
          {item.label}
        </NavLink>
      ))}
    </nav>
  );
}
