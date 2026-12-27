import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, BarChart3, GitBranch, MessageSquare, Package } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { apiRequest } from '../api/client';
import { useProjectConversation } from '../api/conversation';
import { useProjectDag } from '../api/m2';
import { useEventStream } from '../hooks/useEventStream';
import ArtifactExplorerPanel from '../components/artifacts/ArtifactExplorerPanel';
import DeliveryExportPanel from '../components/artifacts/DeliveryExportPanel';
import LocalGitStatusCard from '../components/artifacts/LocalGitStatusCard';
import EfficiencyMetricsPanel from '../components/metrics/EfficiencyMetricsPanel';
import TaskDiffViewer from '../components/review/TaskDiffViewer';
import ProjectCodexConsole from '../components/terminal/ProjectCodexConsole';
import PhaseProgressBar from '../components/workflow/PhaseProgressBar';
import ProjectStageSidebar from '../components/workflow/ProjectStageSidebar';
import type { ProjectSummary } from '../types/m1';

type TabKey = 'console' | 'changes' | 'deliverables' | 'metrics';

export default function ProjectWorkbenchPage() {
  const { projectId } = useParams();
  const idNum = Number(projectId ?? 0);
  const [tab, setTab] = useState<TabKey>('console');
  const [selectedTaskId, setSelectedTaskId] = useState<number | null>(null);

  const { liveDeltas } = useEventStream(idNum > 0 ? idNum : undefined);
  const { data: project } = useQuery({
    queryKey: ['project', idNum, 'detail'],
    queryFn: () => apiRequest<ProjectSummary>(`/projects/${idNum}`),
    enabled: idNum > 0,
  });
  const { data: dag } = useProjectDag(idNum);
  const { data: conv } = useProjectConversation(idNum);

  const nodes = dag?.nodes ?? [];
  const edges = dag?.edges ?? [];
  const lastAutoTaskIdRef = useRef<number | null>(null);

  useEffect(() => {
    if (nodes.length === 0) return;
    const focus =
      nodes.find((n) => n.status === 'running') ??
      nodes.find((n) => n.status === 'awaiting_review') ??
      nodes.find((n) => n.status === 'failed');
    if (focus && focus.id !== lastAutoTaskIdRef.current) {
      lastAutoTaskIdRef.current = focus.id;
      setSelectedTaskId(focus.id);
    } else if (selectedTaskId === null || !nodes.some((n) => n.id === selectedTaskId)) {
      setSelectedTaskId((focus ?? nodes[nodes.length - 1]).id);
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

  const tabs: Array<{ key: TabKey; label: string; icon: typeof MessageSquare }> = [
    { key: 'console', label: '实时对话与执行', icon: MessageSquare },
    { key: 'changes', label: '代码变更与 Git', icon: GitBranch },
    { key: 'deliverables', label: '交付产物与展厅', icon: Package },
    { key: 'metrics', label: '项目效能度量', icon: BarChart3 },
  ];

  return (
    <div className="space-y-4">
      <header className="space-y-2">
        <Link to="/" className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-900">
          <ArrowLeft className="w-3.5 h-3.5" />
          <span>返回受管项目</span>
        </Link>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight truncate">
              {project?.name ?? `项目 #${idNum}`}
            </h1>
            <p className="text-xs text-slate-500 mt-0.5 font-mono">
              #{idNum} · 形态：{project?.showcase_profile ?? 'web_app'} · 巡航：{project?.autonomy_mode ?? 'auto_pilot'}
            </p>
          </div>
          <div className="flex gap-1 bg-slate-100 p-1 rounded-lg overflow-x-auto">
            {tabs.map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                type="button"
                onClick={() => setTab(key)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-md whitespace-nowrap transition-colors ${
                  tab === key ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{label}</span>
              </button>
            ))}
          </div>
        </div>
      </header>

      <PhaseProgressBar
        projectId={idNum}
        currentPhase={project?.current_phase ?? 'requirements'}
        isRunning={Boolean(conv?.is_running)}
        tasks={nodes}
        openInbox={conv?.open_inbox ?? []}
      />

      {tab === 'console' && (
        <div className="workbench-split">
          <ProjectCodexConsole projectId={idNum} liveDeltas={liveDeltas} />
          <ProjectStageSidebar
            projectId={idNum}
            nodes={nodes}
            edges={edges}
            selectedTaskId={selectedTaskId}
            onSelectTask={(tid) => {
              setSelectedTaskId(tid);
              setTab('changes');
            }}
          />
        </div>
      )}

      {tab === 'changes' && (
        <div className="space-y-4">
          {nodes.length > 0 && (
            <div className="flex gap-1.5 flex-wrap">
              {nodes.map((n) => (
                <button
                  key={n.id}
                  type="button"
                  onClick={() => setSelectedTaskId(n.id)}
                  className={`px-2.5 py-1 text-xs rounded-lg border whitespace-nowrap ${
                    selectedTaskId === n.id
                      ? 'bg-slate-900 text-white border-slate-900'
                      : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  {n.task_key} · {n.status}
                </button>
              ))}
            </div>
          )}
          {selectedTask ? (
            <TaskDiffViewer projectId={idNum} task={selectedTask} />
          ) : (
            <div className="bg-white border border-slate-200 rounded-xl p-6 text-sm text-slate-500 text-center">
              暂无任务变更，请在「实时对话与执行」启动项目。
            </div>
          )}
          <LocalGitStatusCard projectId={idNum} />
        </div>
      )}

      {tab === 'deliverables' && (
        <div className="space-y-4">
          <DeliveryExportPanel projectId={idNum} />
          <ArtifactExplorerPanel projectId={idNum} />
        </div>
      )}

      {tab === 'metrics' && <EfficiencyMetricsPanel projectId={idNum} />}
    </div>
  );
}
