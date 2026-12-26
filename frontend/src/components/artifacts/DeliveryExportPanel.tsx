import { FormEvent, useState } from 'react';
import { Download, ExternalLink, GitBranch, Package } from 'lucide-react';
import { useBindRemoteGit, useExportBundles, usePushRemoteGit } from '../../api/m5';
import type { ExportBundleInfo } from '../../types/m5';
import LocalGitStatusCard from './LocalGitStatusCard';

interface Props {
  projectId: number;
  initialRemoteUrl?: string | null;
}

export default function DeliveryExportPanel({ projectId, initialRemoteUrl }: Props) {
  const exportMut = useExportBundles(projectId);
  const bindMut = useBindRemoteGit(projectId);
  const pushMut = usePushRemoteGit(projectId);

  const [bundles, setBundles] = useState<ExportBundleInfo[]>([]);
  const [remoteUrl, setRemoteUrl] = useState(initialRemoteUrl ?? '');
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const onExport = async (kind: 'client' | 'audit' | 'both') => {
    setErr('');
    setMsg('');
    try {
      const res = await exportMut.mutateAsync(kind);
      setBundles(res.bundles);
      setMsg(`已通过密钥阻断扫描并生成 ${res.bundles.length} 个交付包`);
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : '打包失败');
    }
  };

  const onBindAndPush = async (e: FormEvent) => {
    e.preventDefault();
    setErr('');
    setMsg('');
    try {
      await bindMut.mutateAsync(remoteUrl.trim());
      await pushMut.mutateAsync({ branch: 'main', force: false });
      setMsg('已完成仓库分离校验、密钥扫描并原生 git push 同步远端');
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : '远端推送失败');
    }
  };

  return (
    <div className="space-y-4">
      <LocalGitStatusCard projectId={projectId} />
      <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="font-semibold text-base flex items-center gap-2">
              <Package className="w-4 h-4 text-slate-700" />
              <span>双层离线交付展厅与双轨 Zip 导出</span>
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              零外部 CDN 依赖，双击 delivery-showcase.html 即可离线交互演示；打包前强制执行密钥阻断扫描（P-20）。
            </p>
          </div>
          <a
            href={`/api/v1/projects/${projectId}/showcase`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white whitespace-nowrap shrink-0"
          >
            <ExternalLink className="w-3.5 h-3.5" />
            <span>预览离线交付展厅</span>
          </a>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={exportMut.isPending}
            onClick={() => void onExport('client')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-emerald-200 bg-emerald-50 text-emerald-800 whitespace-nowrap"
          >
            <Download className="w-3.5 h-3.5" />
            <span>导出对客洁净包 (client)</span>
          </button>
          <button
            type="button"
            disabled={exportMut.isPending}
            onClick={() => void onExport('audit')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-indigo-200 bg-indigo-50 text-indigo-700 whitespace-nowrap"
          >
            <Download className="w-3.5 h-3.5" />
            <span>导出全证据归档包 (audit)</span>
          </button>
          <button
            type="button"
            disabled={exportMut.isPending}
            onClick={() => void onExport('both')}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50 whitespace-nowrap"
          >
            <span>一键双轨打包</span>
          </button>
        </div>

        {bundles.length > 0 && (
          <ul className="divide-y divide-slate-100 border border-slate-200 rounded-lg">
            {bundles.map((b) => (
              <li key={b.export_id} className="p-3 flex items-center justify-between gap-2 text-xs">
                <div className="min-w-0">
                  <span className="font-mono font-semibold">{b.filename}</span>
                  <span className="text-slate-500 ml-2">
                    {b.bundle_type} · {b.file_count} 个文件 · {(b.size_bytes / 1024).toFixed(1)} KB
                  </span>
                </div>
                <a
                  href={`/api/v1/exports/${encodeURIComponent(b.export_id)}/download`}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-slate-900 text-white whitespace-nowrap shrink-0"
                >
                  <Download className="w-3 h-3" />
                  <span>下载</span>
                </a>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-3">
        <h3 className="font-semibold text-sm flex items-center gap-2">
          <GitBranch className="w-4 h-4 text-slate-700" />
          <span>可选原生 Git 远端同步（禁混推平台仓库）</span>
        </h3>
        <form onSubmit={onBindAndPush} className="flex flex-wrap gap-2">
          <input
            value={remoteUrl}
            onChange={(e) => setRemoteUrl(e.target.value)}
            placeholder="客户项目独立远端 Git URL（如 https://github.com/org/client-repo.git）"
            className="flex-1 min-w-0 px-3 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
          />
          <button
            type="submit"
            disabled={!remoteUrl.trim() || bindMut.isPending || pushMut.isPending}
            className="px-3.5 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white disabled:bg-slate-300 whitespace-nowrap shrink-0"
          >
            绑定并安全推送
          </button>
        </form>
        {msg && <div className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg p-2.5">{msg}</div>}
        {err && <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg p-2.5">{err}</div>}
      </section>
    </div>
  );
}
