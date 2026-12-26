import { NavLink, Outlet } from 'react-router-dom';
import { FolderKanban, Inbox, Layers, Settings, Wifi, WifiOff } from 'lucide-react';
import { useHealth } from '../../api/system';
import type { StreamState } from '../../hooks/useEventStream';

interface AppLayoutProps {
  streamState: StreamState;
}

const navItems = [
  { to: '/', label: '全局收件箱与看板', icon: Inbox, end: true },
  { to: '/assets', label: '知识与资产中心', icon: Layers, end: false },
  { to: '/settings', label: '系统与存储设置', icon: Settings, end: false },
];

export default function AppLayout({ streamState }: AppLayoutProps) {
  const { data: health } = useHealth();

  const streamBadgeClass =
    streamState === 'connected'
      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
      : streamState === 'connecting'
        ? 'bg-amber-50 text-amber-700 border-amber-200'
        : 'bg-rose-50 text-rose-700 border-rose-200';

  const streamLabel =
    streamState === 'connected'
      ? 'SSE 实时直连'
      : streamState === 'connecting'
        ? 'SSE 连接中'
        : 'SSE 已断开';

  return (
    <div className="min-h-screen flex bg-slate-50 text-slate-900">
      <aside className="w-64 shrink-0 border-r border-slate-200 bg-white flex flex-col">
        <div className="px-5 py-5 border-b border-slate-100">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 shrink-0 rounded-lg bg-slate-900 text-white flex items-center justify-center">
              <FolderKanban className="w-5 h-5" />
            </div>
            <div className="min-w-0">
              <div className="font-semibold text-sm leading-tight truncate">AI Delivery Platform</div>
              <div className="text-xs text-slate-500 mt-0.5 truncate">V2.0 · {health?.version ?? '自主交付引擎'}</div>
            </div>
          </div>
        </div>

        <nav className="flex-1 p-3 space-y-1">
          {navItems.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                `flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-slate-900 text-white'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`
              }
            >
              <Icon className="w-4 h-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="p-4 border-t border-slate-100 space-y-2 text-xs text-slate-500">
          <div className="flex items-center justify-between">
            <span>后端端口</span>
            <span className="font-mono text-slate-700">{health?.port ?? 18900}</span>
          </div>
          <div className="flex items-center justify-between">
            <span>前端端口</span>
            <span className="font-mono text-slate-700">18901</span>
          </div>
          <div className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-[11px] font-medium ${streamBadgeClass}`}>
            {streamState === 'connected' ? (
              <Wifi className="w-3 h-3" />
            ) : (
              <WifiOff className="w-3 h-3" />
            )}
            <span>{streamLabel}</span>
          </div>
        </div>
      </aside>

      <main className="flex-1 min-w-0 p-6 lg:p-8 max-w-6xl">
        <Outlet />
      </main>
    </div>
  );
}
