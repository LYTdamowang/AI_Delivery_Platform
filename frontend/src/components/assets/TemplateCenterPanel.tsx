import { FormEvent, useState } from 'react';
import { Package, Upload } from 'lucide-react';
import {
  useImportTemplateGit,
  useImportTemplateLocal,
  useImportTemplateZip,
  useTemplates,
} from '../../api/m4';

type ImportMode = 'zip' | 'local' | 'git';

export default function TemplateCenterPanel() {
  const { data } = useTemplates();
  const zipMut = useImportTemplateZip();
  const localMut = useImportTemplateLocal();
  const gitMut = useImportTemplateGit();

  const [mode, setMode] = useState<ImportMode>('zip');
  const [name, setName] = useState('');
  const [source, setSource] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [profile, setProfile] = useState('web_app');
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');

  const templates = data?.items ?? [];

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setMsg('');
    setErr('');
    try {
      if (mode === 'zip') {
        if (!file) throw new Error('请选择 .zip 模板包');
        const fd = new FormData();
        fd.append('name', name.trim() || file.name.replace(/\.zip$/i, ''));
        fd.append('showcase_profile', profile);
        fd.append('file', file);
        await zipMut.mutateAsync(fd);
      } else if (mode === 'local') {
        await localMut.mutateAsync({
          name: name.trim(),
          local_dir: source.trim(),
          project_kind: 'web_fullstack',
          showcase_profile: profile,
          tags: [],
        });
      } else {
        await gitMut.mutateAsync({
          name: name.trim(),
          git_url: source.trim(),
          project_kind: 'web_fullstack',
          showcase_profile: profile,
          tags: [],
        });
      }
      setMsg('模板已安全导入并清洗（自动剥离 .git / .env / node_modules）');
      setName('');
      setSource('');
      setFile(null);
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : '导入失败');
    }
  };

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold text-base flex items-center gap-2">
          <Package className="w-4 h-4 text-slate-700" />
          <span>项目模板资产中心（共 {templates.length} 套）</span>
        </h2>
        <div className="flex gap-1 bg-slate-100 p-1 rounded-lg text-xs">
          {(['zip', 'local', 'git'] as ImportMode[]).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => setMode(m)}
              className={`px-2.5 py-1 rounded-md whitespace-nowrap ${
                mode === m ? 'bg-white font-medium shadow-sm' : 'text-slate-600'
              }`}
            >
              {m === 'zip' ? '.zip 上传' : m === 'local' ? '本机目录' : 'Git URL'}
            </button>
          ))}
        </div>
      </div>

      <form onSubmit={onSubmit} className="grid grid-cols-1 md:grid-cols-4 gap-2">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="模板名称"
          className="px-3 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
        />
        {mode === 'zip' ? (
          <input
            type="file"
            accept=".zip"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="px-2 py-1 text-xs border border-slate-300 rounded-lg bg-white"
          />
        ) : (
          <input
            value={source}
            onChange={(e) => setSource(e.target.value)}
            placeholder={mode === 'local' ? '本机目录绝对路径' : 'Git 仓库 URL'}
            className="px-3 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
          />
        )}
        <select
          value={profile}
          onChange={(e) => setProfile(e.target.value)}
          className="px-2.5 py-1.5 text-xs border border-slate-300 rounded-lg bg-white"
        >
          <option value="web_app">web_app</option>
          <option value="backend_api">backend_api</option>
          <option value="cli_or_agent">cli_or_agent</option>
          <option value="mobile_app">mobile_app</option>
        </select>
        <button
          type="submit"
          className="inline-flex items-center justify-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 whitespace-nowrap"
        >
          <Upload className="w-3.5 h-3.5" />
          <span>安全导入模板</span>
        </button>
      </form>

      {msg && <div className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg p-2.5">{msg}</div>}
      {err && <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg p-2.5">{err}</div>}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {templates.map((t) => (
          <div key={t.id} className="p-4 rounded-lg border border-slate-200 space-y-1.5">
            <div className="font-medium text-sm truncate">{t.name}</div>
            <div className="text-[11px] text-slate-500 font-mono">
              {t.source_kind} · {t.showcase_profile} · 复用 {t.usage_count} 次
            </div>
            <div className="flex flex-wrap gap-1 pt-1">
              {t.tags.slice(0, 4).map((tag) => (
                <span key={tag} className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                  {tag}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
