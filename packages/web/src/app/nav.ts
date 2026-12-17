/** Navigation vocabulary; labels are product terms, never business terms. */

import type { IconName } from '../components/ui/icons';

export interface NavItem {
  path: string;
  label: string;
  icon: IconName;
  group: string;
  /** Also match nested paths such as `/reports/123`. */
  matchPrefix?: boolean;
}

export const NAV_ITEMS: NavItem[] = [
  { path: '/', label: '概览', icon: 'overview', group: '开始' },
  { path: '/wizard', label: '向导', icon: 'wizard', group: '开始' },
  { path: '/data', label: '数据', icon: 'data', group: '工作台' },
  { path: '/train', label: '训练', icon: 'train', group: '工作台' },
  { path: '/eval', label: '评测', icon: 'eval', group: '工作台' },
  { path: '/reports', label: '报告', icon: 'report', group: '工作台' },
  { path: '/models', label: '模型', icon: 'models', group: '服务' },
  { path: '/playground', label: '试跑', icon: 'playground', group: '服务' },
  { path: '/ops', label: '运维', icon: 'ops', group: '服务' },
];

export function navGroups(
  items: NavItem[] = NAV_ITEMS,
): Array<{ group: string; items: NavItem[] }> {
  const groups: Array<{ group: string; items: NavItem[] }> = [];
  for (const item of items) {
    const existing = groups.find((entry) => entry.group === item.group);
    if (existing) existing.items.push(item);
    else groups.push({ group: item.group, items: [item] });
  }
  return groups;
}

export function isActivePath(item: NavItem, pathname: string): boolean {
  if (item.path === '/') return pathname === '/';
  return pathname === item.path || pathname.startsWith(`${item.path}/`);
}

export function activeNav(pathname: string): NavItem | null {
  return NAV_ITEMS.find((item) => isActivePath(item, pathname)) ?? null;
}
