import { ChangeEvent, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  GitBranch,
  Upload,
} from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { useProjectEvents } from '../../api/conversation';
import { m1Keys, uploadRequirementFile, useProjectTocs } from '../../api/m1';
import type { DagEdge, TaskNode } from '../../types/m2';
import TaskDagFlow from './TaskDagFlow';

interface Props {
  projectId: number;
  nodes: TaskNode[];
  edges: DagEdge[];
  selectedTaskId: number | null;
  onSelectTask: (taskId: number) => void;
}

const STATUS_DOT: Record<string, string> = {
  completed: 'bg-emerald-600',
  running: 'bg-blue-600',
  awaiting_review: 'bg-amber-500',
  failed: 'bg-rose-600',
  paused: 'bg-slate-400',
  ready: 'bg-indigo-600',
};

export default function ProjectStageSidebar({
  projectId,
  nodes,
  edges,
  selectedTaskId,
  onSelectTask,
}: Props) {
  const qc = useQueryClient();
  const { data: tocData } = useProjectTocs(projectId);
  const { data: events = [] } = useProjectEvents(projectId, 25);
  const [showDag, setShowDag] = useState(false);
  const [showLogs, setShowLogs] = useState(false);
  const [msg, setMsg] = useState('');

  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setMsg('');
    try {
      const res = await uploadRequirementFile(projectId, file);
      setMsg(`已摄入 ${file.name}（${res.total_chars} 字）`);
      void qc.invalidateQueries({ queryKey: m1Keys.projectToc(projectId) });
    } catch (err) {
      setMsg(err instanceof Error ? err.message : '上传失败');
    } finally {
      e.target.value = '';
    }
  };

  return (
    <aside className="space-y-4">
      <section className="bg-white border border-slate-200 rounded-xl p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-semibold text-sm flex items-center gap-1.5">
            <GitBranch className="w-4 h-4 text-slate-700" />
            <span>任务进度 ({nodes.filter((n) => n.status === 'completed').length}/{nodes.length})</span>
          </h3>
          {nodes.length > 0 && (
            <button
              type="button"
              onClick={() => setShowDag((v) => !v)}
              className="text-[11px] text-blue-600 hover:text-slate-900"
            >
              {showDag ? '隐藏拓扑图' : '拓扑图'}
            </button>
          )}
        </div>

        {nodes.length === 0 ? (
          <p className="text-xs text-slate-500">尚未生成任务，点击上方「启动自动交付」或直接对话输入需求即可自动拆分。</p>
        ) : showDag ? (
          <TaskDagFlow nodes={nodes} edges={edges} selectedTaskId={selectedTaskId} onSelect={onSelectTask} />
        ) : (
          <ul className="space-y-1.5">
            {nodes.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  onClick={() => onSelectTask(t.id)}
                  className={`w-full text-left px-2.5 py-2 rounded-lg border text-xs transition-colors flex items-start gap-2 ${
                    selectedTaskId === t.id
                      ? 'bg-slate-900 text-white border-slate-900'
                      : 'bg-slate-50 border-slate-200 hover:bg-slate-100 text-slate-800'
                  }`}
                >
                  {t.status === 'completed' ? (
                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                  ) : t.status === 'failed' ? (
                    <AlertCircle className="w-3.5 h-3.5 text-rose-500 shrink-0 mt-0.5" />
                  ) : t.status === 'running' ? (
                    <span className="codex-pulse shrink-0 mt-1" />
                  ) : (
                    <span className={`w-2 h-2 rounded-full shrink-0 mt-1.5 ${STATUS_DOT[t.status] ?? 'bg-slate-300'}`} />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="font-medium truncate">{t.title}</div>
                    <div className={`text-[10px] mt-0.5 font-mono ${selectedTaskId === t.id ? 'text-slate-300' : 'text-slate-500'}`}>
                      {t.task_key} · {t.phase} · {t.status}
                    </div>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="bg-white border border-slate-200 rounded-xl p-4 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <h3 className="font-semibold text-sm flex items-center gap-1.5">
            <BookOpen className="w-4 h-4 text-slate-700" />
            <span>需求文档</span>
          </h3>
          <label className="inline-flex items-center gap-1 px-2 py-1 text-[11px] font-medium rounded-md border border-slate-300 bg-white hover:bg-slate-50 cursor-pointer">
            <Upload className="w-3 h-3" />
            <span>上传</span>
            <input type="file" className="hidden" onChange={(e) => void onFile(e)} />
          </label>
        </div>
        {msg && <div className="text-[11px] text-emerald-700">{msg}</div>}
        {(tocData?.documents ?? []).length === 0 ? (
          <p className="text-xs text-slate-500">暂无附件，支持 md/txt/docx/pdf/xlsx。</p>
        ) : (
          <ul className="space-y-1.5 text-xs">
            {tocData?.documents.map((doc) => (
              <li key={doc.doc_id} className="p-2 rounded-md bg-slate-50 border border-slate-100">
                <div className="font-medium truncate">{doc.title}</div>
                <div className="text-[10px] text-slate-500 font-mono">{doc.total_chars} 字 · {doc.sections.length} 章</div>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
        <button
          type="button"
          onClick={() => setShowLogs((v) => !v)}
          className="w-full flex items-center justify-between text-xs font-semibold text-slate-700"
        >
          <span className="inline-flex items-center gap-1.5">
            <Clock className="w-3.5 h-3.5" />
            <span>平台操作记录（{events.length}）</span>
          </span>
          {showLogs ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        </button>
        {showLogs && (
          <ul className="divide-y divide-slate-100 max-h-56 overflow-y-auto text-[11px]">
            {events.map((ev) => (
              <li key={ev.id} className="py-1.5 space-y-0.5">
                <div className="text-slate-800">{ev.summary}</div>
                <div className="text-slate-400 font-mono">
                  {ev.created_at ? new Date(ev.created_at).toLocaleTimeString('zh-CN') : ''} · {ev.actor}
                </div>
              </li>
            ))}
            {events.length === 0 && <li className="py-2 text-slate-400">暂无记录</li>}
          </ul>
        )}
      </section>
    </aside>
  );
}
