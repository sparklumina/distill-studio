import { useEffect, useRef, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';
import { useApp } from '../../app/context';
import { useContainerBreakpoint } from '../../app/useContainerBreakpoint';
import { themeStyle } from '../../lib/theme';
import { Drawer } from '../ui/Dialog';
import { EmbedSubnav } from './EmbedSubnav';
import { SideNav } from './SideNav';
import { TopBar } from './TopBar';

export function AppShell() {
  const { config, meta } = useApp();
  const rootRef = useRef<HTMLDivElement>(null);
  const navTriggerRef = useRef<HTMLButtonElement>(null);
  const restoreNavFocus = useRef(false);
  const location = useLocation();
  const navigate = useNavigate();
  const autoWizardDone = useRef(false);
  const [navOpen, setNavOpen] = useState(false);
  useContainerBreakpoint(rootRef);
  const overrides = themeStyle(config.theme);

  useEffect(() => {
    setNavOpen(false);
  }, [location.pathname]);

  // A brand-new project lands on the wizard once per session; afterwards the
  // overview stays reachable without being bounced back.
  useEffect(() => {
    if (config.embed || autoWizardDone.current) return;
    if (meta?.wizard?.status !== 'not_started') return;
    if (location.pathname !== '/') return;
    autoWizardDone.current = true;
    navigate('/wizard', { replace: true });
  }, [config.embed, meta, location.pathname, navigate]);

  // Closing the drawer returns focus to the hamburger that opened it. The
  // shared modal restores focus first; this effect runs after that cleanup.
  useEffect(() => {
    if (navOpen || !restoreNavFocus.current) return;
    restoreNavFocus.current = false;
    navTriggerRef.current?.focus();
  }, [navOpen]);

  const closeNav = () => {
    restoreNavFocus.current = true;
    setNavOpen(false);
  };

  return (
    <div
      className="distill-studio-root"
      ref={rootRef}
      data-embed={config.embed ? 'true' : undefined}
      data-nav-open={navOpen ? 'true' : undefined}
      style={Object.keys(overrides).length > 0 ? overrides : undefined}
    >
      <a className="skip-link" href="#ds-main">
        跳到主要内容
      </a>
      <div className="ds-app" data-embed={config.embed ? 'true' : undefined}>
        {config.embed ? null : <SideNav id="ds-sidenav" />}
        {config.embed ? null : (
          <TopBar
            navOpen={navOpen}
            onToggleNav={() => setNavOpen((v) => !v)}
            triggerRef={navTriggerRef}
          />
        )}
        {config.embed ? <EmbedSubnav /> : null}
        <main className="ds-main" id="ds-main" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
      {config.embed ? null : (
        <Drawer open={navOpen} title="导航" onClose={closeNav}>
          <SideNav onNavigate={closeNav} />
        </Drawer>
      )}
    </div>
  );
}
