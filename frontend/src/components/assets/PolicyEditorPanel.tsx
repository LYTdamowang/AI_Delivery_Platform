import { FormEvent, useState } from 'react';
import { Layers, Plus, Trash2, Upload } from 'lucide-react';
import {
  useCreatePolicy,
  useDeletePolicy,
  useImportPolicyFile,
  usePolicies,
  useUpdatePolicy,
} from '../../api/m4';
import type { PolicyLayer } from '../../types/m4';

const LAYERS: PolicyLayer[] = ['global', 'project_type', 'stack', 'phase', 'delivery'];

export default function PolicyEditorPanel() {
  const [layerFilter, setLayerFilter] = useState<string>('');
  const { data } = usePolicies(layerFilter || undefined);
  const createMut = useCreatePolicy();
  const updateMut = useUpdatePolicy();
  const deleteMut = useDeletePolicy();
  const importMut = useImportPolicyFile();

  const [title, setTitle] = useState('');
  const [layer, setLayer] = useState<PolicyLayer>('global');
  const [content, setContent] = useState('');
  const [msg, setMsg] = useState('');

  const policies = data?.items ?? [];

  const onCreate = async (e: FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !content.trim()) return;
    await createMut.mutateAsync({
      layer,
      title: title.trim(),
      content_md: content.trim(),
      match_tags: [],
      priority: 60,
    });
    setTitle('');
    setContent('');
    setMsg('规则已创建并自动计算 SHA-256 指纹');
  };

  const onUpload = async (file: File | null) => {
    if (!file) return;
    const fd = new FormData();
    fd.append('layer', layer);
    fd.append('file', file);
    const res = await importMut.mutateAsync(fd);
    setMsg(`已导入 ${res.slice_count} 条规则切片（>3,000 字自动按标题无损拆分，P-09）`);
  };

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold text-base flex items-center gap-2">
          <Layers className="w-4 h-4 text-slate-700" />
          <span>五层 AI 约束规则管理中心（共 {policies.length} 条）</span>
        </h2>
        <div className="flex gap-1 flex-wrap">
          <button
            type="button"
            onClick={() => setLayerFilter('')}
            className={`px-2.5 py-1 text-xs rounded-md border ${
              !layerFilter ? 'bg-slate-900 text-white border-slate-900' : 'bg-white text-slate-600 border-slate-200'
            }`}
          >
            全部
          </button>
          {LAYERS.map((ly) => (
            <button
              key={ly}
              type="button"
              onClick={() => setLayerFilter(ly)}
              className={`px-2.5 py-1 text-xs rounded-md border whitespace-nowrap ${
                layerFilter === ly ? 'bg-slate-900 text-white border-slate-900' : 'bg-white text-slate-600 border-slate-200'
              }`}
            >
              {ly}
            </button>
          ))}
        </div>
      </div>

      <form onSubmit={onCreate} className="space-y-2 border border-slate-200 rounded-lg p-3 bg-slate-50">
        <div className="flex flex-wrap gap-2">
          <select
            value={layer}
            onChange={(e) => setLayer(e.target.value as PolicyLayer)}
            className="px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
          >
            {LAYERS.map((ly) => (
              <option key={ly} value={ly}>{ly}</option>
            ))}
          </select>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="新规则标题"
            className="flex-1 min-w-0 px-3 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
          />
          <label className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg bg-white cursor-pointer whitespace-nowrap">
            <Upload className="w-3.5 h-3.5" />
            <span>上传 .md/.docx/.pdf 切片</span>
            <input type="file" accept=".md,.txt,.docx,.pdf" style={{ display: 'none' }} onChange={(e) => void onUpload(e.target.files?.[0] ?? null)} />
          </label>
          <button
            type="submit"
            disabled={createMut.isPending}
            className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white whitespace-nowrap"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>添加规则</span>
          </button>
        </div>
        <textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          rows={2}
          placeholder="规则正文（支持 Markdown，绝不执行粗暴切尾截断）"
          className="w-full px-3 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
        />
      </form>

      {msg && <div className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg p-2.5">{msg}</div>}

      <ul className="divide-y divide-slate-100">
        {policies.map((p) => (
          <li key={p.id} className="py-3 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200">
                {p.layer}
              </span>
              <span className="font-medium text-sm">{p.title}</span>
              <span className="text-[10px] font-mono text-slate-400">SHA256: {p.content_sha256.slice(0, 12)}</span>
              <div className="ml-auto flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => updateMut.mutate({ id: p.id, is_enabled: !p.is_enabled })}
                  className={`px-2 py-0.5 text-[11px] rounded border whitespace-nowrap ${
                    p.is_enabled ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-slate-100 text-slate-500 border-slate-200'
                  }`}
                >
                  {p.is_enabled ? '已启用' : '已停用'}
                </button>
                <button
                  type="button"
                  onClick={() => deleteMut.mutate(p.id)}
                  className="p-1 text-slate-400 hover:text-slate-900"
                  title="删除规则"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            </div>
            <div className="text-xs text-slate-600 whitespace-pre-wrap">{p.content_md.slice(0, 260)}{p.content_md.length > 260 ? '…' : ''}</div>
          </li>
        ))}
      </ul>
    </section>
  );
}
