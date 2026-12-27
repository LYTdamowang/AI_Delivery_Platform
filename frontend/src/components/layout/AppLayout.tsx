import { useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import {
  FolderKanban,
  Layers,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  Wifi,
  WifiOff,
  X,
} from 'lucide-react';
import { useHealth } from '../../api/system';
import type { StreamState } from '../../hooks/useEventStream';

interface AppLayoutProps {
  streamState: StreamState;
}

const navItems = [
  { to: '/', label: '受管项目', icon: FolderKanban, end: true },
  { to: '/assets', label: '模板与规范', icon: Layers, end: false },
  { to: '/settings', label: 'Codex 与设置', icon: Settings, end: false },
];

export default function AppLayout({ streamState }: AppLayoutProps) {
  const { data: health } = useHealth();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const streamBadgeClass =
    streamState === 'connected'
      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
      : streamState === 'connecting'
        ? 'bg-amber-50 text-amber-700 border-amber-200'
        : 'bg-rose-50 text-rose-700 border-rose-200';

  const streamLabel =
    streamState === 'connected'
      ? '实时连接'
      : streamState === 'connecting'
        ? '连接中'
        : '已断开';

  return (
    <div className="app-shell">
      <div className="app-mobile-bar">
        <button
          type="button"
          onClick={() => setMobileOpen(true)}
          className="p-2 rounded-lg border border-slate-200 bg-white"
          aria-label="打开导航"
        >
          <Menu className="w-4 h-4" />
        </button>
        <div className="font-semibold text-sm flex items-center gap-2">
          <FolderKanban className="w-4 h-4" />
          <span>AI Delivery Platform</span>
        </div>
        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[10px] font-medium ${streamBadgeClass}`}>
          {streamState === 'connected' ? <Wifi className="w-3 h-3" /> : <WifiOff className="w-3 h-3" />}
          {streamLabel}
        </span>
      </div>

      <div
        className={`app-backdrop ${mobileOpen ? 'is-open' : ''}`}
        onClick={() => setMobileOpen(false)}
      />

      <aside className={`app-sidebar ${collapsed ? 'is-collapsed' : ''} ${mobileOpen ? 'is-mobile-open' : ''}`}>
        <div className="px-4 py-4 border-b border-slate-100 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 shrink-0 rounded-lg bg-slate-900 text-white flex items-center justify-center">
              <FolderKanban className="w-4 h-4" />
            </div>
            {!collapsed && (
              <div className="min-w-0">
                <div className="font-semibold text-sm leading-tight truncate">AI Delivery</div>
                <div className="text-[11px] text-slate-500 truncate">V{health?.version ?? '2.1.0'}</div>
              </div>
            )}
          </div>
          <button
            type="button"
            onClick={() => setMobileOpen(false)}
            className="p-1.5 rounded-md text-slate-500 hover:bg-slate-100"
            style={{ display: mobileOpen ? 'inline-flex' : 'none' }}
          >
            <X className="w-4 h-4" />
          </button>
          {!mobileOpen && (
            <button
              type="button"
              onClick={() => setCollapsed((v) => !v)}
              className="p-1.5 rounded-md text-slate-400 hover:text-slate-700 hover:bg-slate-100 shrink-0"
              title={collapsed ? '展开侧栏' : '收起侧栏'}
            >
              {collapsed ? <PanelLeftOpen className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
            </button>
          )}
        </div>

        <nav className="flex-1 p-2.5 space-y-1">
          {navItems.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={() => setMobileOpen(false)}
              title={collapsed ? label : undefined}
              className={({ isActive }) =>
                `flex items-center ${collapsed ? 'justify-center' : ''} gap-2.5 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-slate-900 text-white'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`
              }
            >
              <Icon className="w-4 h-4 shrink-0" />
              {!collapsed && <span className="truncate">{label}</span>}
            </NavLink>
          ))}
        </nav>

        <div className="p-3 border-t border-slate-100 space-y-2 text-xs text-slate-500">
          {!collapsed && (
            <div className="flex items-center justify-between px-1">
              <span>API / Web</span>
              <span className="font-mono text-slate-700">{health?.port ?? 18900} / 18901</span>
            </div>
          )}
          <div className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-[11px] font-medium ${streamBadgeClass} ${collapsed ? 'w-full justify-center' : ''}`}>
            {streamState === 'connected' ? <Wifi className="w-3 h-3 shrink-0" /> : <WifiOff className="w-3 h-3 shrink-0" />}
            {!collapsed && <span>{streamLabel}</span>}
          </div>
        </div>
      </aside>

      <main className="app-main">
        <Outlet />
      </main>
    </div>
  );
}
