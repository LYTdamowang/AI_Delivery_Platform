import { FormEvent, useState } from 'react';
import { CheckCircle2, Pause, Play, RefreshCw, Send } from 'lucide-react';
import { useCreateRevision, usePausePipeline, useRecoverPipeline, useStartPipeline } from '../../api/m2';

const PHASE_LIST = [
  { key: 'requirements', label: '需求分析' },
  { key: 'architecture', label: '架构拆分' },
  { key: 'prototype', label: '交互原型' },
  { key: 'implementation', label: '编码实现' },
  { key: 'verification', label: '质检审计' },
  { key: 'delivery', label: '交付终验' },
];

interface Props {
  projectId: number;
  currentPhase: string;
  autonomyMode: string;
}

export default function PhaseProgressBar({ projectId, currentPhase, autonomyMode }: Props) {
  const startMut = useStartPipeline(projectId);
  const pauseMut = usePausePipeline(projectId);
  const recoverMut = useRecoverPipeline(projectId);
  const revMut = useCreateRevision(projectId);
  const [execKind, setExecKind] = useState<'app_server' | 'mock'>('mock');
  const [feedback, setFeedback] = useState('');

  const curIdx = Math.max(0, PHASE_LIST.findIndex((p) => p.key === currentPhase));

  const onRevSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!feedback.trim()) return;
    await revMut.mutateAsync({ feedback: feedback.trim(), auto_run: false, executor_kind: execKind });
    setFeedback('');
  };

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2 flex-wrap">
          <h2 className="font-semibold text-sm">单脑 6 阶段流水线</h2>
          <span className="text-[11px] px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200 whitespace-nowrap">
            巡航：{autonomyMode}
          </span>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          <select
            value={execKind}
            onChange={(e) => setExecKind(e.target.value as 'app_server' | 'mock')}
            className="px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
          >
            <option value="mock">Mock 演练（零消耗）</option>
            <option value="app_server">codex app-server（真机）</option>
          </select>
          <button
            type="button"
            disabled={startMut.isPending}
            onClick={() => startMut.mutate({ executor_kind: execKind, run_until_idle: true })}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 whitespace-nowrap shrink-0"
          >
            <Play className="w-3.5 h-3.5" />
            <span>{startMut.isPending ? '推进中…' : '自动推进'}</span>
          </button>
          <button
            type="button"
            onClick={() => pauseMut.mutate()}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50 whitespace-nowrap shrink-0"
          >
            <Pause className="w-3.5 h-3.5" />
            <span>暂停</span>
          </button>
          <button
            type="button"
            onClick={() => recoverMut.mutate()}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50 whitespace-nowrap shrink-0"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            <span>恢复</span>
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2">
        {PHASE_LIST.map((p, idx) => {
          const done = idx < curIdx;
          const active = idx === curIdx;
          const cls = active
            ? 'bg-slate-900 text-white border-slate-900'
            : done
              ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
              : 'bg-slate-50 text-slate-500 border-slate-200';
          return (
            <div key={p.key} className={`px-3 py-2 rounded-lg border text-xs font-medium flex items-center gap-1.5 ${cls}`}>
              {done && <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />}
              <span className="truncate">{idx + 1}. {p.label}</span>
            </div>
          );
        })}
      </div>

      <form onSubmit={onRevSubmit} className="flex gap-2">
        <input
          value={feedback}
          onChange={(e) => setFeedback(e.target.value)}
          placeholder="终验一句话增量返修（如：将登录页改为深色主题并更新截图），自动派生 Revision Task…"
          className="flex-1 min-w-0 px-3 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
        />
        <button
          type="submit"
          disabled={revMut.isPending || !feedback.trim()}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-blue-600 text-white hover:bg-slate-800 disabled:bg-slate-300 whitespace-nowrap shrink-0"
        >
          <Send className="w-3.5 h-3.5" />
          <span>派生返修</span>
        </button>
      </form>
    </section>
  );
}
