import { FormEvent, useState } from 'react';
import { Link } from 'react-router-dom';
import { Activity, ArrowRight, Plus, ShieldCheck } from 'lucide-react';
import { useCreateProject, useProjectsOverview } from '../api/m1';
import { useHealth, useRecentEvents, useStorageStatus } from '../api/system';
import ActionInboxPanel from '../components/inbox/ActionInboxPanel';
import EfficiencyMetricsPanel from '../components/metrics/EfficiencyMetricsPanel';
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
  const { data: overview } = useProjectsOverview();
  const { data: history = [] } = useRecentEvents(30);
  const createMut = useCreateProject();
  const [name, setName] = useState('');

  const events = mergeEvents(liveEvents, history);
  const projects = overview?.items ?? [];

  const onCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    await createMut.mutateAsync({
      name: name.trim(),
      autonomy_mode: 'auto_pilot',
      showcase_profile: 'web_app',
    });
    setName('');
  };

  return (
    <div className="space-y-6">
      <header className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">全局收件箱与多项目看板</h1>
          <p className="text-sm text-slate-500 mt-1">
            Agent 流水线自主交付为主，仅在阻塞盲区、高危审批、熔断与终验时汇聚待办至此处。
          </p>
        </div>
        <form onSubmit={onCreate} className="flex gap-2">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="新建项目名称"
            className="px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white"
          />
          <button
            type="submit"
            disabled={createMut.isPending || !name.trim()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-sm font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 disabled:bg-slate-300 whitespace-nowrap shrink-0"
          >
            <Plus className="w-4 h-4" />
            <span>新建项目</span>
          </button>
        </form>
      </header>

      <ActionInboxPanel />

      <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl p-5">
          <div className="text-xs text-slate-500">当前里程碑基线</div>
          <div className="mt-1.5 flex items-center gap-2 font-semibold text-base">
            <ShieldCheck className="w-5 h-5 text-emerald-600" />
            <span>V2.0 全栈自主交付就绪</span>
          </div>
          <div className="text-xs text-slate-500 mt-2">
            M0～M5 全闭环 · 双层质检 · 离线展厅 · 双轨导出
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
          <div className="text-xs text-slate-500">受管项目总数</div>
          <div className="mt-1.5 font-semibold text-2xl text-slate-900">{overview?.total ?? 0}</div>
          <div className="text-xs text-slate-500 mt-2">默认巡航模式：auto_pilot（全自动）</div>
        </div>
      </section>

      <EfficiencyMetricsPanel />

      {projects.length > 0 && (
        <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-3">
          <h2 className="font-semibold text-base">受管项目</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {projects.map((p) => (
              <Link
                key={p.id}
                to={`/projects/${p.id}`}
                className="p-4 rounded-lg border border-slate-200 hover:border-slate-400 transition-colors flex items-center justify-between gap-3"
              >
                <div className="min-w-0">
                  <div className="font-medium text-sm truncate">{p.name}</div>
                  <div className="text-xs text-slate-500 mt-0.5 font-mono">
                    #{p.id} · {p.current_phase} · {p.autonomy_mode}
                  </div>
                </div>
                <ArrowRight className="w-4 h-4 text-slate-400 shrink-0" />
              </Link>
            ))}
          </div>
        </section>
      )}

      <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Activity className="w-4 h-4 text-slate-700" />
            <h2 className="font-semibold text-base">四要素透明事件流（SSE 零轮询直推）</h2>
          </div>
          <span className="text-xs text-slate-500">共展示 {events.length} 条</span>
        </div>
        {events.length === 0 ? (
          <div className="text-sm text-slate-500 py-6 text-center">暂无事件记录</div>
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
