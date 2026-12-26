import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, FileText, ShieldCheck, XCircle } from 'lucide-react';
import { apiRequest } from '../../api/client';
import MarkdownMermaidViewer from './MarkdownMermaidViewer';

interface ArtifactItem {
  id: number;
  phase: string;
  artifact_kind: string;
  title: string;
  rel_path: string;
  current_version: number;
  is_client_deliverable: boolean;
}

interface VerificationItem {
  id: number;
  status: string;
  stage_scope: string;
  evidence_sha256: string | null;
  qa_verdict: { passed?: boolean; defects?: Array<{ reason: string }> };
  finished_at: string | null;
}

interface VersionEntry {
  id: number;
  version_no: number;
  content_sha256: string;
  size_bytes: number;
  git_tag: string | null;
}

export default function ArtifactExplorerPanel({ projectId }: { projectId: number }) {
  const qc = useQueryClient();
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [previewText, setPreviewText] = useState<string>('');

  const { data: artData } = useQuery({
    queryKey: ['project', projectId, 'artifacts'],
    queryFn: () => apiRequest<{ items: ArtifactItem[]; by_phase: Record<string, ArtifactItem[]> }>(`/projects/${projectId}/artifacts`),
    enabled: projectId > 0,
  });

  const { data: verData } = useQuery({
    queryKey: ['project', projectId, 'verifications'],
    queryFn: () => apiRequest<{ items: VerificationItem[] }>(`/projects/${projectId}/verifications`),
    enabled: projectId > 0,
  });

  const { data: verHistory } = useQuery({
    queryKey: ['artifact', selectedId, 'versions'],
    queryFn: () => apiRequest<{ versions: VersionEntry[] }>(`/artifacts/${selectedId}/versions`),
    enabled: Boolean(selectedId),
  });

  const runVerifyMut = useMutation({
    mutationFn: () => apiRequest(`/projects/${projectId}/verify`, { method: 'POST' }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['project', projectId, 'verifications'] });
      void qc.invalidateQueries({ queryKey: ['project', projectId, 'artifacts'] });
    },
  });

  const openArtifact = async (art: ArtifactItem) => {
    setSelectedId(art.id);
    if (art.rel_path.match(/\.(png|jpg|jpeg|webp)$/i)) {
      setPreviewText('');
      return;
    }
    const res = await fetch(`/api/v1/artifacts/${art.id}/content`);
    setPreviewText(res.ok ? await res.text() : `读取失败：HTTP ${res.status}`);
  };

  const items = artData?.items ?? [];
  const selected = items.find((a) => a.id === selectedId) ?? null;
  const verifications = verData?.items ?? [];

  return (
    <div className="space-y-4">
      <section className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-emerald-600" />
            <h3 className="font-semibold text-sm">双层无人质检证据（VerificationRunner + 只读 QA）</h3>
          </div>
          <button
            type="button"
            disabled={runVerifyMut.isPending}
            onClick={() => runVerifyMut.mutate()}
            className="px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 whitespace-nowrap shrink-0"
          >
            {runVerifyMut.isPending ? '实跑验证中…' : '立即实跑质检'}
          </button>
        </div>
        {verifications.length === 0 ? (
          <div className="text-xs text-slate-500">暂无验证记录，点击右上角即可脱离 AI 实跑构建与测试。</div>
        ) : (
          <div className="space-y-2">
            {verifications.slice(0, 5).map((v) => (
              <div key={v.id} className="p-3 rounded-lg border border-slate-200 flex flex-wrap items-center gap-2 text-xs">
                {v.status === 'passed' ? (
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                ) : (
                  <XCircle className="w-4 h-4 text-rose-600 shrink-0" />
                )}
                <span className="font-mono font-semibold">#{v.id} · {v.status}</span>
                {v.evidence_sha256 && (
                  <span className="font-mono text-[11px] text-slate-500">
                    SHA256: {v.evidence_sha256.slice(0, 12)}
                  </span>
                )}
                <span className="text-slate-600 ml-auto">
                  QA 缺陷：{v.qa_verdict?.defects?.length ?? 0}
                </span>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
          <h3 className="font-semibold text-sm flex items-center gap-2">
            <FileText className="w-4 h-4 text-slate-700" />
            <span>分阶段产物树与血缘（共 {items.length} 份）</span>
          </h3>
          {items.length === 0 ? (
            <div className="text-xs text-slate-500">暂无已登记产物。</div>
          ) : (
            <ul className="divide-y divide-slate-100">
              {items.map((art) => (
                <li key={art.id} className="py-2 flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => void openArtifact(art)}
                    className="text-left min-w-0 flex-1 hover:text-slate-900"
                  >
                    <div className="text-xs font-medium truncate">{art.title}</div>
                    <div className="text-[11px] font-mono text-slate-500 truncate">{art.rel_path}</div>
                  </button>
                  <span className="text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-mono whitespace-nowrap shrink-0">
                    v{art.current_version}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="space-y-3">
          {selected && verHistory && (
            <div className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
              <div className="text-xs font-semibold">版本血缘链：{selected.rel_path}</div>
              <div className="flex flex-wrap gap-2">
                {verHistory.versions.map((vv) => (
                  <span
                    key={vv.id}
                    className="text-[11px] font-mono px-2 py-1 rounded border border-slate-200 bg-slate-50"
                  >
                    v{vv.version_no} · {vv.content_sha256.slice(0, 8)}
                    {vv.git_tag ? ` · ${vv.git_tag}` : ''}
                  </span>
                ))}
              </div>
            </div>
          )}
          {selected && selected.rel_path.match(/\.(png|jpg|jpeg|webp)$/i) ? (
            <div className="bg-white border border-slate-200 rounded-xl p-4">
              <img
                src={`/api/v1/artifacts/${selected.id}/content`}
                alt={selected.title}
                style={{ maxWidth: '100%', borderRadius: 8, border: '1px solid #e2e8f0' }}
              />
            </div>
          ) : selected ? (
            <MarkdownMermaidViewer title={selected.title} content={previewText} />
          ) : (
            <div className="bg-white border border-slate-200 rounded-xl p-6 text-xs text-slate-500 text-center">
              点击左侧任意产物查看正文、图表、截图及 v1 → v2 血缘。
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
