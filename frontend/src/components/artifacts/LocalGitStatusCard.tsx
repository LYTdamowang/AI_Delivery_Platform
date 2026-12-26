import { useState } from 'react';
import { GitBranch } from 'lucide-react';
import { useLocalCommitDiff, useLocalGitOverview } from '../../api/m5';

export default function LocalGitStatusCard({ projectId }: { projectId: number }) {
  const { data, isLoading } = useLocalGitOverview(projectId);
  const [selectedSha, setSelectedSha] = useState<string | null>(null);
  const [fileIdx, setFileIdx] = useState(0);
  const { data: diffData, isLoading: diffLoading } = useLocalCommitDiff(projectId, selectedSha);

  const files = diffData?.files ?? [];
  const activeFile = files[Math.min(fileIdx, Math.max(0, files.length - 1))];

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="font-semibold text-base flex items-center gap-2">
            <GitBranch className="w-4 h-4 text-slate-700" />
            <span>本地 Git 仓库状态与封板标签（只读）</span>
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            不同步远端时也可在此核验本地主分支提交历史、阶段封板 Tag 与任意提交双栏 Diff（变更请走增量返修）。
          </p>
        </div>
        {data && (
          <div className="flex items-center gap-2 flex-wrap text-[11px] font-mono">
            <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 whitespace-nowrap">
              分支：{data.branch}
            </span>
            <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 whitespace-nowrap">
              提交：{data.total_commits}
            </span>
            <span
              className={`px-2 py-0.5 rounded border whitespace-nowrap ${
                data.is_clean
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : 'bg-amber-50 text-amber-800 border-amber-300'
              }`}
            >
              {data.is_clean ? '工作区洁净' : '有未提交变更'}
            </span>
          </div>
        )}
      </div>

      {isLoading && <div className="text-xs text-slate-500">读取本地仓库状态中…</div>}

      {data && (
        <div className="space-y-3">
          <div className="text-xs bg-slate-50 border border-slate-200 rounded-lg px-3 py-2 font-mono break-all text-slate-700">
            本地路径：{data.repo_abs_path}
          </div>

          <div className="space-y-1.5">
            <div className="text-xs font-medium text-slate-600">封板标签（Tags · {data.tags.length}）</div>
            {data.tags.length === 0 ? (
              <div className="text-xs text-slate-400">暂无阶段封板标签</div>
            ) : (
              <div className="flex flex-wrap gap-1.5">
                {data.tags.map((t) => (
                  <span
                    key={t.name}
                    title={`${t.subject} (${t.created_at})`}
                    className="text-[11px] font-mono px-2 py-0.5 rounded border border-indigo-200 bg-indigo-50 text-indigo-700 whitespace-nowrap"
                  >
                    {t.name} · {t.sha}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="space-y-1.5">
            <div className="text-xs font-medium text-slate-600">最近提交时间线（点击查看双栏 Diff）</div>
            <ul className="divide-y divide-slate-100 border border-slate-200 rounded-lg">
              {data.commits.map((c) => {
                const active = selectedSha === c.sha;
                return (
                  <li key={c.sha}>
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedSha(active ? null : c.sha);
                        setFileIdx(0);
                      }}
                      className={`w-full px-3 py-2 text-left text-xs flex items-center gap-2 hover:bg-slate-50 ${
                        active ? 'bg-slate-100' : ''
                      }`}
                    >
                      <span className="font-mono text-indigo-700 whitespace-nowrap shrink-0">{c.short_sha}</span>
                      <span className="truncate flex-1 font-medium text-slate-800">{c.subject}</span>
                      <span className="text-[11px] text-slate-400 whitespace-nowrap shrink-0">
                        {new Date(c.committed_at).toLocaleString('zh-CN')}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </div>

          {selectedSha && (
            <div className="space-y-2 border-t border-slate-100 pt-3">
              {diffLoading && <div className="text-xs text-slate-500">加载提交 Diff…</div>}
              {!diffLoading && files.length > 0 && activeFile && (
                <>
                  <div className="flex flex-wrap gap-1.5">
                    {files.map((f, i) => (
                      <button
                        key={f.path}
                        type="button"
                        onClick={() => setFileIdx(i)}
                        className={`text-[11px] font-mono px-2 py-0.5 rounded border ${
                          i === fileIdx
                            ? 'bg-slate-900 text-white border-slate-900'
                            : 'bg-white text-slate-700 border-slate-200'
                        }`}
                      >
                        {f.path}
                      </button>
                    ))}
                  </div>
                  <div className="overflow-x-auto border border-slate-200 rounded-lg text-[11px] font-mono">
                    <table className="w-full" style={{ borderCollapse: 'collapse' }}>
                      <tbody>
                        {activeFile.rows.slice(0, 120).map((r, i) => {
                          const lBg = r.type === 'del' ? '#ffe4e6' : r.type === 'hunk' ? '#eef2ff' : '#ffffff';
                          const rBg = r.type === 'add' ? '#d1fae5' : r.type === 'hunk' ? '#eef2ff' : '#ffffff';
                          return (
                            <tr key={i} className="border-t border-slate-100 align-top">
                              <td className="py-0.5 px-1.5 text-right text-slate-400 border-r border-slate-200" style={{ background: lBg, width: 36 }}>{r.old_line ?? ''}</td>
                              <td className="py-0.5 px-1.5 whitespace-pre-wrap break-all border-r border-slate-200" style={{ background: lBg, width: '46%' }}>{r.old_text}</td>
                              <td className="py-0.5 px-1.5 text-right text-slate-400 border-r border-slate-200" style={{ background: rBg, width: 36 }}>{r.new_line ?? ''}</td>
                              <td className="py-0.5 px-1.5 whitespace-pre-wrap break-all" style={{ background: rBg, width: '46%' }}>{r.new_text}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
