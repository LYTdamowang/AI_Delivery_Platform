import { FormEvent, useState } from 'react';
import { Check, GitMerge, Send, X } from 'lucide-react';
import { useReviewTask, useSteerTask, useTaskDiff } from '../../api/m2';
import type { TaskNode } from '../../types/m2';

interface Props {
  projectId: number;
  task: TaskNode;
}

const SCOPE_BADGE: Record<string, { label: string; cls: string }> = {
  declared_scope: { label: '声明范围内', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  healed_scope: { label: '自动愈合扩权', cls: 'bg-blue-50 text-blue-700 border-blue-200' },
  out_of_scope: { label: '越界待确认', cls: 'bg-amber-50 text-amber-800 border-amber-300' },
};

export default function TaskDiffViewer({ projectId, task }: Props) {
  const { data: diff, isLoading, error } = useTaskDiff(task.id);
  const reviewMut = useReviewTask(projectId, task.id);
  const steerMut = useSteerTask(task.id);
  const [note, setNote] = useState('');
  const [steerText, setSteerText] = useState('');
  const [activeFileIdx, setActiveFileIdx] = useState(0);

  const files = diff?.files ?? [];
  const activeFile = files[Math.min(activeFileIdx, Math.max(0, files.length - 1))];

  const onSteer = async (e: FormEvent) => {
    e.preventDefault();
    if (!steerText.trim()) return;
    await steerMut.mutateAsync(steerText.trim());
    setSteerText('');
  };

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-5 space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <GitMerge className="w-4 h-4 text-slate-700" />
            <h3 className="font-semibold text-sm">双栏 Git Diff 评审 · {task.task_key}</h3>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-100 text-slate-600">
              {task.status}
            </span>
          </div>
          <p className="text-xs text-slate-500 mt-1">
            {task.title}
            {task.parent_revision_of ? ` · 派生自 ${task.parent_revision_of}` : ''}
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            disabled={reviewMut.isPending || task.status === 'completed'}
            onClick={() => reviewMut.mutate({ action: 'approve', note })}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium rounded-lg bg-emerald-600 text-white hover:bg-emerald-700 disabled:bg-slate-300 whitespace-nowrap shrink-0"
          >
            <Check className="w-3.5 h-3.5" />
            <span>通过并合并</span>
          </button>
          {(diff?.out_of_scope_files.length ?? 0) > 0 && (
            <>
              <button
                type="button"
                disabled={reviewMut.isPending}
                onClick={() => reviewMut.mutate({ action: 'approve_expand_scope', note })}
                className="px-2.5 py-1.5 text-xs font-medium rounded-lg bg-blue-600 text-white hover:bg-slate-800 whitespace-nowrap shrink-0"
              >
                批准扩权合并
              </button>
              <button
                type="button"
                disabled={reviewMut.isPending}
                onClick={() => reviewMut.mutate({ action: 'discard_extra', note })}
                className="px-2.5 py-1.5 text-xs font-medium rounded-lg border border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100 whitespace-nowrap shrink-0"
              >
                丢弃越界文件
              </button>
            </>
          )}
          <button
            type="button"
            disabled={reviewMut.isPending || task.status === 'completed'}
            onClick={() => reviewMut.mutate({ action: 'reject', note: note || '请补充实质改动与边界校验' })}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium rounded-lg bg-rose-600 text-white hover:bg-rose-700 disabled:bg-slate-300 whitespace-nowrap shrink-0"
          >
            <X className="w-3.5 h-3.5" />
            <span>打回原地重做</span>
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="审阅意见 / 打回理由（将保留 Worktree 并携带 threadId 续跑，P-14）"
          className="px-3 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
        />
        <form onSubmit={onSteer} className="flex gap-2">
          <input
            value={steerText}
            onChange={(e) => setSteerText(e.target.value)}
            placeholder="实时插话纠偏（Steer）指令…"
            className="flex-1 min-w-0 px-3 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
          />
          <button
            type="submit"
            disabled={steerMut.isPending || !steerText.trim()}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50 whitespace-nowrap shrink-0"
          >
            <Send className="w-3.5 h-3.5" />
            <span>插话</span>
          </button>
        </form>
      </div>

      {isLoading && <div className="text-xs text-slate-500">正在提取双栏 Diff…</div>}
      {error && <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg p-3">{error.message}</div>}

      {!isLoading && files.length === 0 && (
        <div className="text-xs text-slate-500 bg-slate-50 border border-slate-200 rounded-lg p-4 text-center">
          当前任务尚无文件变更记录（未启动或无改动）。
        </div>
      )}

      {files.length > 0 && activeFile && (
        <div className="space-y-3">
          <div className="flex gap-2 flex-wrap">
            {files.map((f, idx) => {
              const badge = SCOPE_BADGE[f.scope_status] ?? SCOPE_BADGE.declared_scope;
              return (
                <button
                  key={f.path}
                  type="button"
                  onClick={() => setActiveFileIdx(idx)}
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-xs rounded-lg border ${
                    idx === activeFileIdx
                      ? 'bg-slate-900 text-white border-slate-900'
                      : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  <span className="font-mono">{f.path}</span>
                  <span className={`text-[10px] px-1.5 py-0.5 rounded border whitespace-nowrap ${badge.cls}`}>
                    {badge.label}
                  </span>
                </button>
              );
            })}
          </div>

          <div className="overflow-x-auto border border-slate-200 rounded-lg text-[11px] font-mono">
            <table className="w-full" style={{ borderCollapse: 'collapse' }}>
              <thead className="bg-slate-100 text-slate-600 border-b border-slate-200">
                <tr>
                  <th className="py-1 px-2 text-right border-r border-slate-200" style={{ width: 42 }}>旧</th>
                  <th className="py-1 px-2 text-left border-r border-slate-200" style={{ width: '46%' }}>基准版本</th>
                  <th className="py-1 px-2 text-right border-r border-slate-200" style={{ width: 42 }}>新</th>
                  <th className="py-1 px-2 text-left" style={{ width: '46%' }}>当前修改</th>
                </tr>
              </thead>
              <tbody>
                {activeFile.rows.map((r, i) => {
                  const leftBg = r.type === 'del' ? '#ffe4e6' : r.type === 'hunk' ? '#eef2ff' : '#ffffff';
                  const rightBg = r.type === 'add' ? '#d1fae5' : r.type === 'hunk' ? '#eef2ff' : '#ffffff';
                  return (
                    <tr key={i} className="border-t border-slate-100 align-top">
                      <td className="py-0.5 px-2 text-right text-slate-400 border-r border-slate-200" style={{ background: leftBg }}>
                        {r.old_line ?? ''}
                      </td>
                      <td className="py-0.5 px-2 whitespace-pre-wrap break-all border-r border-slate-200" style={{ background: leftBg }}>
                        {r.old_text}
                      </td>
                      <td className="py-0.5 px-2 text-right text-slate-400 border-r border-slate-200" style={{ background: rightBg }}>
                        {r.new_line ?? ''}
                      </td>
                      <td className="py-0.5 px-2 whitespace-pre-wrap break-all" style={{ background: rightBg }}>
                        {r.new_text}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}
