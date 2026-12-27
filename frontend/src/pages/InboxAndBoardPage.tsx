import { useState } from 'react';
import { Link } from 'react-router-dom';
import { CheckCircle2, FolderKanban, Plus, Search, ShieldAlert } from 'lucide-react';
import { useCodexSettings, useProjectsOverview } from '../api/m1';
import ActionInboxPanel from '../components/inbox/ActionInboxPanel';
import CreateProjectModal from '../components/projects/CreateProjectModal';
import ProjectCard from '../components/projects/ProjectCard';

type FilterKey = 'all' | 'running' | 'waiting_human' | 'completed' | 'failed';

export default function InboxAndBoardPage() {
  const { data: overview, isLoading } = useProjectsOverview();
  const { data: codex } = useCodexSettings();
  const [filter, setFilter] = useState<FilterKey>('all');
  const [search, setSearch] = useState('');
  const [modalOpen, setModalOpen] = useState(false);

  const projects = overview?.items ?? [];
  const counts = {
    all: projects.length,
    running: projects.filter((p) => p.computed_status === 'running').length,
    waiting_human: projects.filter((p) => p.computed_status === 'waiting_human').length,
    completed: projects.filter((p) => p.computed_status === 'completed').length,
    failed: projects.filter((p) => p.computed_status === 'failed' || p.computed_status === 'paused').length,
  };

  const filtered = projects.filter((p) => {
    const matchFilter =
      filter === 'all'
        ? true
        : filter === 'failed'
          ? p.computed_status === 'failed' || p.computed_status === 'paused'
          : p.computed_status === filter;
    const q = search.trim().toLowerCase();
    const matchSearch = !q || p.name.toLowerCase().includes(q) || String(p.id).includes(q);
    return matchFilter && matchSearch;
  });

  const connReady = Boolean(codex?.status.installed && codex?.status.authenticated);
  const connLabel = codex?.status.connection_mode === 'custom_api'
    ? `自定义 API · ${codex.status.effective_provider || '已配置'}`
    : connReady
      ? 'ChatGPT 账号已就绪'
      : 'Codex 待配置';

  const tabs: Array<{ key: FilterKey; label: string; count: number }> = [
    { key: 'all', label: '全部', count: counts.all },
    { key: 'running', label: '执行中', count: counts.running },
    { key: 'waiting_human', label: '待我拍板', count: counts.waiting_human },
    { key: 'completed', label: '已交付', count: counts.completed },
    { key: 'failed', label: '中断/暂停', count: counts.failed },
  ];

  return (
    <div className="space-y-5">
      <header className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">受管项目</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            一目了然掌握每个项目的进度、实时状态与待办；点进项目即可像使用 Codex App 一样实时对话与控制。
          </p>
        </div>
        <div className="flex items-center gap-2.5 flex-wrap">
          <Link
            to="/settings"
            className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border text-xs font-medium whitespace-nowrap ${
              connReady
                ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
                : 'bg-amber-50 border-amber-200 text-amber-800'
            }`}
          >
            {connReady ? <CheckCircle2 className="w-3.5 h-3.5" /> : <ShieldAlert className="w-3.5 h-3.5" />}
            <span>{connLabel}</span>
          </Link>
          <button
            type="button"
            onClick={() => setModalOpen(true)}
            className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 whitespace-nowrap shrink-0"
          >
            <Plus className="w-4 h-4" />
            <span>新建项目</span>
          </button>
        </div>
      </header>

      <ActionInboxPanel />

      <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 flex-wrap">
          {tabs.map((t) => (
            <button
              key={t.key}
              type="button"
              onClick={() => setFilter(t.key)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium border whitespace-nowrap transition-colors ${
                filter === t.key
                  ? 'bg-slate-900 text-white border-slate-900'
                  : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
              }`}
            >
              {t.label} ({t.count})
            </button>
          ))}
        </div>

        <div className="relative" style={{ minWidth: 220 }}>
          <Search
            className="w-3.5 h-3.5 text-slate-400"
            style={{ position: 'absolute', left: 10, top: '50%', transform: 'translateY(-50%)' }}
          />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="搜索项目名称或编号…"
            className="w-full py-1.5 pr-3 text-xs border border-slate-300 rounded-lg bg-white"
            style={{ paddingLeft: 30 }}
          />
        </div>
      </div>

      {isLoading ? (
        <div className="bg-white border border-slate-200 rounded-xl p-10 text-center text-sm text-slate-500">
          正在加载受管项目…
        </div>
      ) : filtered.length === 0 ? (
        <div className="bg-white border border-slate-200 rounded-xl p-10 text-center space-y-3">
          <div className="w-10 h-10 rounded-full bg-slate-100 text-slate-500 mx-auto flex items-center justify-center">
            <FolderKanban className="w-5 h-5" />
          </div>
          <div className="text-sm font-medium text-slate-900">
            {projects.length === 0 ? '还没有受管项目' : '没有符合筛选条件的项目'}
          </div>
          <p className="text-xs text-slate-500">
            {projects.length === 0 ? '点击右上角「新建项目」，输入需求即可启动 Codex 自动交付。' : '尝试切换筛选条件或清空搜索关键词。'}
          </p>
          {projects.length === 0 && (
            <button
              type="button"
              onClick={() => setModalOpen(true)}
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>新建第一个项目</span>
            </button>
          )}
        </div>
      ) : (
        <div className="projects-grid">
          {filtered.map((p) => (
            <ProjectCard key={p.id} project={p} />
          ))}
        </div>
      )}

      <CreateProjectModal open={modalOpen} onClose={() => setModalOpen(false)} />
    </div>
  );
}
