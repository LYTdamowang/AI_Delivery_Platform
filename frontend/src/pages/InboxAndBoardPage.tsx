import { Activity, ShieldCheck } from 'lucide-react';
import { useHealth, useRecentEvents, useStorageStatus } from '../api/system';
import type { PlatformEvent } from '../types/system';

interface InboxAndBoardPageProps {
  liveEvents: PlatformEvent[];
}

function mergeEvents(live: PlatformEvent[], history: PlatformEvent[]): PlatformEvent[] {
  const map = new Map<number, PlatformEvent>();
  for (const ev of [...live, ...history]) map.set(ev.id, ev);
  return Array.from(map.values()).sort((a, b) => b.id - a.id).slice(0, 30);
}

export default function InboxAndBoardPage({ liveEvents }: InboxAndBoardPageProps) {
  const { data: health } = useHealth();
  const { data: storage } = useStorageStatus();
  const { data: history = [] } = useRecentEvents(30);
  const events = mergeEvents(liveEvents, history);

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">全局收件箱与多项目看板</h1>
        <p className="text-sm text-slate-500 mt-1">
          Agent 流水线自主交付为主，仅在阻塞盲区、高危审批、熔断与终验时汇聚待办至此处。
        </p>
      </header>

      <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs text-slate-500">当前里程碑基线</div>
          <div className="mt-1.5 flex items-center gap-2 font-semibold text-lg">
            <ShieldCheck className="w-5 h-5 text-emerald-600" />
            <span>M0 物理隔离与防坑内核</span>
          </div>
          <div className="text-xs text-slate-500 mt-2">
            11 表 Alembic 架构 · Job Object / Process Group · Worktree 硬校验
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs text-slate-500">运行数据根目录（物理隔离）</div>
          <div className="mt-1.5 font-mono text-xs text-slate-900 break-all">
            {storage?.data_root ?? '加载中…'}
          </div>
          <div className="text-xs text-slate-500 mt-2">
            活跃受管子进程：{health?.active_processes ?? 0}
          </div>
        </div>

        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs text-slate-500">全局待办收件箱（Action Inbox）</div>
          <div className="mt-1.5 font-semibold text-2xl text-slate-900">0</div>
          <div className="text-xs text-slate-500 mt-2">
            项目流水线与收件箱交互将在 M2 阶段接入。
          </div>
        </div>
      </section>

      <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Activity className="w-4 h-4 text-slate-700" />
            <h2 className="font-semibold text-base">四要素透明事件流（SSE 零轮询直推）</h2>
          </div>
          <span className="text-xs text-slate-500">共展示 {events.length} 条</span>
        </div>

        {events.length === 0 ? (
          <div className="text-sm text-slate-500 py-8 text-center">
            暂无事件记录。可前往「系统与存储设置」验证事件实时推送。
          </div>
        ) : (
          <ul className="divide-y divide-slate-100">
            {events.map((ev) => (
              <li key={ev.id} className="py-3 text-sm space-y-1">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-mono text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                    #{ev.id} · {ev.event_type}
                  </span>
                  <span className="text-xs font-medium text-slate-600">执行者：{ev.actor}</span>
                  <span className="text-xs text-slate-400 ml-auto">
                    {new Date(ev.created_at).toLocaleString('zh-CN')}
                  </span>
                </div>
                <div className="font-medium text-slate-900">{ev.summary}</div>
                {(ev.why_reason || ev.next_action) && (
                  <div className="text-xs text-slate-500 flex flex-wrap gap-x-4 gap-y-1">
                    {ev.why_reason && <span>原因：{ev.why_reason}</span>}
                    {ev.next_action && <span>下一步：{ev.next_action}</span>}
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
