import { useState } from 'react';
import { AlertCircle, CheckCircle2, Pause, Play, RefreshCw } from 'lucide-react';
import { usePausePipeline, useRecoverPipeline, useStartPipeline } from '../../api/m2';
import type { TaskNode } from '../../types/m2';

const PHASE_LIST = [
  { key: 'requirements', label: '需求' },
  { key: 'architecture', label: '架构' },
  { key: 'prototype', label: '原型' },
  { key: 'implementation', label: '编码' },
  { key: 'verification', label: '验证' },
  { key: 'delivery', label: '交付' },
];

interface Props {
  projectId: number;
  currentPhase: string;
  isRunning: boolean;
  tasks: TaskNode[];
  openInboxCount: number;
}

export default function PhaseProgressBar({
  projectId,
  currentPhase,
  isRunning,
  tasks,
  openInboxCount,
}: Props) {
  const startMut = useStartPipeline(projectId);
  const pauseMut = usePausePipeline(projectId);
  const recoverMut = useRecoverPipeline(projectId);
  const [errMsg, setErrMsg] = useState('');

  const curIdx = Math.max(0, PHASE_LIST.findIndex((p) => p.key === currentPhase));
  const runningTask = tasks.find((t) => t.status === 'running');
  const failedTask = tasks.find((t) => t.status === 'failed');
  const reviewTask = tasks.find((t) => t.status === 'awaiting_review');
  const pausedTask = tasks.find((t) => t.status === 'paused');
  const allDone = tasks.length > 0 && tasks.every((t) => t.status === 'completed');

  const onStart = async () => {
    setErrMsg('');
    try {
      await startMut.mutateAsync({ run_until_idle: false });
    } catch (ex) {
      setErrMsg(ex instanceof Error ? ex.message : '启动失败');
    }
  };

  const onRecover = async () => {
    setErrMsg('');
    try {
      const res = await fetch(`/api/v1/projects/${projectId}/pipeline/recover?auto_start=true`, {
        method: 'POST',
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      await recoverMut.mutateAsync();
    } catch (ex) {
      setErrMsg(ex instanceof Error ? ex.message : '恢复失败');
    }
  };

  let bannerCls = 'bg-slate-50 border-slate-200 text-slate-700';
  let bannerText = '准备就绪：点击「启动自动交付」，或在下方对话输入框直接描述需求启动。';
  if (isRunning || runningTask) {
    bannerCls = 'bg-blue-50 border-blue-200 text-blue-800';
    bannerText = runningTask
      ? `Codex 正在执行：${runningTask.title}（${runningTask.role}）— 你可以随时在下方插话纠偏。`
      : 'Codex 流水线正在后台运行中…';
  } else if (openInboxCount > 0 || reviewTask) {
    bannerCls = 'bg-amber-50 border-amber-200 text-amber-800';
    bannerText = reviewTask
      ? `等待你的确认：${reviewTask.title} — 可在下方对话回复或在「代码变更与 Git」评审合并。`
      : `有 ${openInboxCount} 项待确认/审批事项，处理后将自动继续执行。`;
  } else if (failedTask) {
    bannerCls = 'bg-rose-50 border-rose-200 text-rose-700';
    bannerText = `任务「${failedTask.title}」已中断 — 可查看下方报错信息，发送排查指示或点击「重试并继续」。`;
  } else if (pausedTask) {
    bannerCls = 'bg-slate-100 border-slate-300 text-slate-700';
    bannerText = '流水线已暂停，保留完整工作现场；点击「继续执行」即可无缝衔接。';
  } else if (allDone) {
    bannerCls = 'bg-emerald-50 border-emerald-200 text-emerald-800';
    bannerText = '全部阶段已交付完成！可在「交付产物与展厅」查看成果，或在对话输入框提出增量返修。';
  }

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="grid grid-cols-3 sm:grid-cols-6 gap-1.5 flex-1 min-w-0">
          {PHASE_LIST.map((p, idx) => {
            const done = allDone || idx < curIdx;
            const active = !allDone && idx === curIdx;
            const cls = active
              ? failedTask
                ? 'bg-rose-600 text-white border-rose-600'
                : 'bg-slate-900 text-white border-slate-900'
              : done
                ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                : 'bg-slate-50 text-slate-500 border-slate-200';
            return (
              <div
                key={p.key}
                className={`px-2.5 py-1.5 rounded-lg border text-xs font-medium flex items-center justify-center gap-1 ${cls}`}
              >
                {done && <CheckCircle2 className="w-3 h-3 shrink-0" />}
                <span className="truncate">{idx + 1}. {p.label}</span>
              </div>
            );
          })}
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {isRunning || runningTask ? (
            <button
              type="button"
              onClick={() => pauseMut.mutate()}
              disabled={pauseMut.isPending}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50 whitespace-nowrap"
            >
              <Pause className="w-3.5 h-3.5" />
              <span>暂停</span>
            </button>
          ) : failedTask ? (
            <button
              type="button"
              onClick={() => void onRecover()}
              disabled={recoverMut.isPending}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-medium rounded-lg bg-rose-600 text-white hover:bg-rose-700 whitespace-nowrap"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              <span>重试并继续</span>
            </button>
          ) : !allDone ? (
            <button
              type="button"
              onClick={() => void onStart()}
              disabled={startMut.isPending}
              className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 whitespace-nowrap"
            >
              <Play className="w-3.5 h-3.5" />
              <span>{pausedTask || tasks.length > 0 ? '继续执行' : '启动自动交付'}</span>
            </button>
          ) : null}
        </div>
      </div>

      <div className={`text-xs px-3 py-2 rounded-lg border flex items-center gap-2 ${bannerCls}`}>
        {isRunning || runningTask ? (
          <span className="codex-pulse shrink-0" />
        ) : failedTask ? (
          <AlertCircle className="w-3.5 h-3.5 shrink-0" />
        ) : allDone ? (
          <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
        ) : null}
        <span className="min-w-0">{bannerText}</span>
      </div>

      {errMsg && (
        <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-1.5">
          {errMsg}
        </div>
      )}
    </section>
  );
}
