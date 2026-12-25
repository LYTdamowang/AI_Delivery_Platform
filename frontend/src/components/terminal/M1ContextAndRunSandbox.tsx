import { ChangeEvent, useState } from 'react';
import { BookOpen, Play, Upload } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import {
  m1Keys,
  uploadRequirementFile,
  useProjectTocs,
  useRunLogs,
  useTriggerProbeRun,
} from '../../api/m1';

export default function M1ContextAndRunSandbox({ projectId }: { projectId: number }) {
  const qc = useQueryClient();
  const { data: tocData } = useProjectTocs(projectId);
  const probeMut = useTriggerProbeRun(projectId);
  const [uploadMsg, setUploadMsg] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);
  const [prompt, setPrompt] = useState('请总结需求文档的核心功能清单与验收标准。');
  const [executorKind, setExecutorKind] = useState<'mock' | 'app_server'>('mock');
  const [activeRunId, setActiveRunId] = useState<number | null>(null);
  const { data: logData } = useRunLogs(activeRunId);

  const onFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadMsg(null);
    try {
      const res = await uploadRequirementFile(projectId, file);
      setUploadMsg({
        kind: 'ok',
        text: `摄入成功：${file.name}（${res.total_chars} 字 / ${res.section_count} 章）`,
      });
      void qc.invalidateQueries({ queryKey: m1Keys.projectToc(projectId) });
    } catch (err) {
      setUploadMsg({ kind: 'err', text: err instanceof Error ? err.message : String(err) });
    } finally {
      e.target.value = '';
    }
  };

  const onRun = async () => {
    const res = await probeMut.mutateAsync({
      prompt,
      phase: 'requirements',
      agent_role: 'requirement',
      executor_kind: executorKind,
    });
    setActiveRunId(res.run_id);
  };

  return (
    <div className="space-y-5">
      <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <BookOpen className="w-4 h-4 text-slate-700" />
            <h2 className="font-semibold text-base">多格式无损需求摄入与 TOC 章节树</h2>
          </div>
          <label className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 cursor-pointer">
            <Upload className="w-3.5 h-3.5" />
            <span>上传需求（md/txt/docx/pdf/xlsx）</span>
            <input type="file" className="hidden" onChange={(e) => void onFile(e)} />
          </label>
        </div>

        {uploadMsg && (
          <div
            className={`text-xs rounded-lg px-3 py-2 border ${
              uploadMsg.kind === 'ok'
                ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
                : 'bg-rose-50 border-rose-200 text-rose-700'
            }`}
          >
            {uploadMsg.text}
          </div>
        )}

        {(tocData?.documents ?? []).length === 0 ? (
          <p className="text-xs text-slate-500">暂无已摄入文档，请上传需求文件以生成无损 Markdown 副产物与 TOC。</p>
        ) : (
          <div className="space-y-3">
            {tocData?.documents.map((doc) => (
              <div key={doc.doc_id} className="border border-slate-200 rounded-lg p-3.5 bg-slate-50/60 space-y-2">
                <div className="flex justify-between text-xs">
                  <strong className="text-slate-900">{doc.title}</strong>
                  <span className="font-mono text-slate-500">
                    {doc.total_chars} 字 · {doc.sections.length} 章
                  </span>
                </div>
                <ul className="space-y-1 text-xs text-slate-600 max-h-48 overflow-y-auto">
                  {doc.sections.map((s) => (
                    <li key={s.section_id} style={{ paddingLeft: `${(s.level - 1) * 12}px` }}>
                      <span className="font-mono text-slate-400 mr-1.5">{s.section_id}</span>
                      <span>{s.title}</span>
                      <span className="text-slate-400 ml-1.5">（行 {s.start_line}–{s.end_line}，{s.char_count} 字）</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-3">
        <div className="flex items-center justify-between gap-4">
          <h2 className="font-semibold text-base">沙箱单回合探针执行与外置黑匣子日志</h2>
          <select
            value={executorKind}
            onChange={(e) => setExecutorKind(e.target.value as 'mock' | 'app_server')}
            className="text-xs px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white"
          >
            <option value="mock">Mock 执行器（即时验证）</option>
            <option value="app_server">codex app-server（真机联调）</option>
          </select>
        </div>
        <textarea
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          rows={2}
          className="w-full px-3 py-2 text-xs border border-slate-300 rounded-lg"
        />
        <button
          type="button"
          onClick={() => void onRun()}
          disabled={probeMut.isPending}
          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 disabled:bg-slate-300"
        >
          <Play className="w-3.5 h-3.5" />
          <span>{probeMut.isPending ? '执行中…' : '执行沙箱探针回合'}</span>
        </button>

        {probeMut.data && (
          <div className="text-xs p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-1">
            <div className="font-mono text-slate-600">
              Run #{probeMut.data.run_id} · 状态：{probeMut.data.status} · 线程：{probeMut.data.thread_id ?? '—'}
            </div>
            <div className="text-slate-900 whitespace-pre-wrap">
              {probeMut.data.output || probeMut.data.error_message}
            </div>
          </div>
        )}

        {logData && logData.entries.length > 0 && (
          <pre className="text-[11px] font-mono bg-slate-900 text-slate-100 rounded-lg p-3 max-h-56 overflow-auto">
            {logData.entries.map((ln, idx) => `${idx + 1}. [${ln.kind}] ${ln.message}`).join('\n')}
          </pre>
        )}
      </section>
    </div>
  );
}
