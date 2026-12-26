import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, FileText, GitBranch, Terminal } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { apiRequest } from '../api/client';
import { useProjectDag } from '../api/m2';
import PhaseProgressBar from '../components/workflow/PhaseProgressBar';
import TaskDagFlow from '../components/workflow/TaskDagFlow';
import TaskDiffViewer from '../components/review/TaskDiffViewer';
import ArtifactExplorerPanel from '../components/artifacts/ArtifactExplorerPanel';
import DeliveryExportPanel from '../components/artifacts/DeliveryExportPanel';
import M1ContextAndRunSandbox from '../components/terminal/M1ContextAndRunSandbox';
import type { ProjectSummary } from '../types/m1';

type TabKey = 'pipeline' | 'diff' | 'artifacts' | 'delivery' | 'sandbox';

export default function ProjectWorkbenchPage() {
  const { projectId } = useParams();
  const idNum = Number(projectId ?? 0);
  const [tab, setTab] = useState<TabKey>('pipeline');
  const [selectedTaskId, setSelectedTaskId] = useState<number | null>(null);

  const { data: project } = useQuery({
    queryKey: ['project', idNum, 'detail'],
    queryFn: () => apiRequest<ProjectSummary>(`/projects/${idNum}`),
    enabled: idNum > 0,
  });
  const { data: dag } = useProjectDag(idNum);
  const nodes = dag?.nodes ?? [];
  const edges = dag?.edges ?? [];

  useEffect(() => {
    if (nodes.length > 0 && (selectedTaskId === null || !nodes.some((n) => n.id === selectedTaskId))) {
      setSelectedTaskId(nodes[nodes.length - 1].id);
    }
  }, [nodes, selectedTaskId]);

  const selectedTask = nodes.find((n) => n.id === selectedTaskId) ?? null;

  if (idNum <= 0) {
    return (
      <div className="text-sm text-rose-700 bg-rose-50 border border-rose-200 rounded-lg p-4">
        无效的项目 ID。
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <header className="space-y-2">
        <Link
          to="/"
          className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-900"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          <span>返回全局收件箱与看板</span>
        </Link>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight">
              {project?.name ?? `项目工作台 #${idNum}`}
            </h1>
            <p className="text-xs text-slate-500 mt-0.5 font-mono">
              #{idNum} · 阶段：{project?.current_phase ?? 'requirements'} · 形态：{project?.showcase_profile ?? 'web_app'}
            </p>
          </div>
          <div className="flex gap-1.5 bg-slate-100 p-1 rounded-lg">
            <button
              type="button"
              onClick={() => setTab('pipeline')}
              className={`inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-md whitespace-nowrap ${
                tab === 'pipeline' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'
              }`}
            >
              <GitBranch className="w-3.5 h-3.5" />
              <span>DAG 流水线</span>
            </button>
            <button
              type="button"
              onClick={() => setTab('diff')}
              className={`inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-md whitespace-nowrap ${
                tab === 'diff' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'
              }`}
            >
              <FileText className="w-3.5 h-3.5" />
              <span>双栏 Diff 评审</span>
            </button>
            <button
              type="button"
              onClick={() => setTab('artifacts')}
              className={`inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-md whitespace-nowrap ${
                tab === 'artifacts' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'
              }`}
            >
              <FileText className="w-3.5 h-3.5" />
              <span>产物与质检证据</span>
            </button>
            <button
              type="button"
              onClick={() => setTab('delivery')}
              className={`inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-md whitespace-nowrap ${
                tab === 'delivery' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'
              }`}
            >
              <FileText className="w-3.5 h-3.5" />
              <span>交付与展厅</span>
            </button>
            <button
              type="button"
              onClick={() => setTab('sandbox')}
              className={`inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-md whitespace-nowrap ${
                tab === 'sandbox' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'
              }`}
            >
              <Terminal className="w-3.5 h-3.5" />
              <span>需求与探针沙箱</span>
            </button>
          </div>
        </div>
      </header>

      <PhaseProgressBar
        projectId={idNum}
        currentPhase={project?.current_phase ?? 'requirements'}
        autonomyMode={project?.autonomy_mode ?? 'auto_pilot'}
      />

      {tab === 'pipeline' && (
        <div className="space-y-4">
          <TaskDagFlow
            nodes={nodes}
            edges={edges}
            selectedTaskId={selectedTaskId}
            onSelect={(tid) => {
              setSelectedTaskId(tid);
              setTab('diff');
            }}
          />
          {selectedTask && <TaskDiffViewer projectId={idNum} task={selectedTask} />}
        </div>
      )}

      {tab === 'diff' && (
        selectedTask ? (
          <TaskDiffViewer projectId={idNum} task={selectedTask} />
        ) : (
          <div className="bg-white border border-slate-200 rounded-xl p-6 text-sm text-slate-500 text-center">
            请先启动流水线或在 DAG 图中选择一个任务节点。
          </div>
        )
      )}

      {tab === 'artifacts' && <ArtifactExplorerPanel projectId={idNum} />}

      {tab === 'delivery' && <DeliveryExportPanel projectId={idNum} />}

      {tab === 'sandbox' && <M1ContextAndRunSandbox projectId={idNum} />}
    </div>
  );
}
