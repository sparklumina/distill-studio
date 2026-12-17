import { Link, useLocation } from 'react-router-dom';
import type { Ref } from 'react';
import { activeNav } from '../../app/nav';
import { useApp } from '../../app/context';
import { IconButton } from '../ui/Button';
import { Icon } from '../ui/icons';
import { StatusBar } from './StatusBar';

export interface TopBarProps {
  onToggleNav: () => void;
  navOpen: boolean;
  triggerRef?: Ref<HTMLButtonElement>;
}

export function TopBar({ onToggleNav, navOpen, triggerRef }: TopBarProps) {
  const location = useLocation();
  const { meta } = useApp();
  const current = activeNav(location.pathname);
  const project = meta?.project?.name;
  return (
    <header className="ds-topbar">
      <IconButton
        className="ds-hamburger"
        label={navOpen ? '关闭导航' : '打开导航'}
        icon="menu"
        aria-expanded={navOpen}
        aria-controls="ds-sidenav"
        onClick={onToggleNav}
        ref={triggerRef}
      />
      <div className="ds-crumb">
        {project ? <span translate="no">{project}</span> : <span>Distill Studio</span>}
        <span aria-hidden="true">/</span>
        <b>{current?.label ?? '概览'}</b>
      </div>
      <div className="ds-spacer" />
      <Link
        className="ds-icon-btn ds-topbar-link"
        to="/ops?tab=doctor"
        aria-label="帮助与环境自检"
        title="帮助与环境自检"
      >
        <Icon name="info" size={16} />
      </Link>
      <Link
        className="ds-icon-btn ds-topbar-link"
        to="/wizard"
        aria-label="配置向导"
        title="配置向导"
      >
        <Icon name="wizard" size={16} />
      </Link>
      <StatusBar />
    </header>
  );
}
