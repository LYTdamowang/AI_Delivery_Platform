import { Link } from 'react-router-dom';
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  FileText,
  MessageSquare,
  Pause,
  ShieldAlert,
  Zap,
} from 'lucide-react';
import type { ProjectComputedStatus, ProjectSummary } from '../../types/m1';

const PHASES = [
  { key: 'requirements', label: '需求' },
  { key: 'architecture', label: '架构' },
  { key: 'prototype', label: '原型' },
  { key: 'implementation', label: '编码' },
  { key: 'verification', label: '验证' },
  { key: 'delivery', label: '交付' },
];

const STATUS_META: Record<ProjectComputedStatus, { label: string; cls: string; cta: string }> = {
  running: {
    label: '执行中',
    cls: 'bg-blue-50 text-blue-700 border-blue-200',
    cta: '进入实时对话',
  },
  waiting_human: {
    label: '待我拍板',
    cls: 'bg-amber-50 text-amber-800 border-amber-300',
    cta: '去处理待办',
  },
  failed: {
    label: '已中断',
    cls: 'bg-rose-50 text-rose-700 border-rose-200',
    cta: '查看报错并重试',
  },
  paused: {
    label: '已暂停',
    cls: 'bg-slate-100 text-slate-700 border-slate-300',
    cta: '继续执行',
  },
  completed: {
    label: '已交付',
    cls: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    cta: '查看成果与展厅',
  },
  idle: {
    label: '待启动',
    cls: 'bg-slate-50 text-slate-600 border-slate-200',
    cta: '进入并启动',
  },
};

const PROFILE_LABEL: Record<string, string> = {
  web_app: 'Web 应用',
  mobile_app: '移动应用',
  backend_api: '后端服务',
  cli_or_agent: 'CLI / Agent',
};

function fmtTokens(n: number): string {
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`;
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
}

export default function ProjectCard({ project }: { project: ProjectSummary }) {
  const status = project.computed_status ?? 'idle';
  const meta = STATUS_META[status] ?? STATUS_META.idle;
  const phaseIdx = Math.max(0, PHASES.findIndex((p) => p.key === project.current_phase));
  const phaseLabel = PHASES[phaseIdx]?.label ?? project.current_phase;
  const totalTasks = project.task_count ?? 0;
  const doneTasks = project.completed_task_count ?? 0;
  const tokens = project.total_tokens ?? 0;
  const qaStatus = project.last_verification_status ?? '';

  const subtitle =
    status === 'failed' && project.error_summary
      ? project.error_summary
      : status === 'running' && project.active_task_title
        ? `${project.active_agent_role ? `[${project.active_agent_role}] ` : ''}${project.active_task_title}`
        : status === 'waiting_human'
          ? project.active_task_title || `有 ${project.open_inbox_count ?? 1} 项待确认事项`
          : project.latest_activity_summary || '尚未开始执行，进入项目后可上传需求或直接对话启动';

  return (
    <Link
      to={`/projects/${project.id}`}
      className="bg-white border border-slate-200 hover:border-slate-400 rounded-xl p-5 flex flex-col justify-between gap-4 transition-colors shadow-sm"
    >
      <div className="space-y-3">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="font-semibold text-base text-slate-900 truncate">{project.name}</h3>
            <div className="text-xs text-slate-500 mt-0.5 flex items-center gap-2 flex-wrap">
              <span className="font-mono">#{project.id}</span>
              <span>·</span>
              <span>{PROFILE_LABEL[project.showcase_profile] ?? project.showcase_profile}</span>
              <span>·</span>
              <span>阶段：{phaseLabel}</span>
            </div>
          </div>
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full border text-[11px] font-medium whitespace-nowrap shrink-0 ${meta.cls}`}
          >
            {status === 'running' && <span className="codex-pulse" />}
            {status === 'waiting_human' && <ShieldAlert className="w-3 h-3" />}
            {status === 'failed' && <AlertCircle className="w-3 h-3" />}
            {status === 'paused' && <Pause className="w-3 h-3" />}
            {status === 'completed' && <CheckCircle2 className="w-3 h-3" />}
            <span>{meta.label}</span>
          </span>
        </div>

        <div className="space-y-1.5">
          <div className="phase-dots" title={`当前阶段：${phaseLabel}`}>
            {PHASES.map((ph, idx) => {
              const cls =
                status === 'completed' || idx < phaseIdx
                  ? 'is-done'
                  : idx === phaseIdx
                    ? status === 'failed'
                      ? 'is-error'
                      : status === 'idle'
                        ? ''
                        : 'is-active'
                    : '';
              return <span key={ph.key} className={`phase-dot ${cls}`} />;
            })}
          </div>
          <div className="flex items-center justify-between text-[11px] text-slate-500">
            <span>{totalTasks > 0 ? `任务 ${doneTasks} / ${totalTasks}` : '待生成任务'}</span>
            {project.open_inbox_count ? (
              <span className="text-amber-700 font-medium">待办 {project.open_inbox_count}</span>
            ) : qaStatus ? (
              <span className={qaStatus === 'passed' ? 'text-emerald-700' : 'text-amber-700'}>
                质检：{qaStatus === 'passed' ? '通过' : qaStatus === 'degraded' ? '降级' : '未通过'}
              </span>
            ) : null}
          </div>
        </div>

        <div
          className={`text-xs rounded-lg px-3 py-2 border truncate ${
            status === 'failed'
              ? 'bg-rose-50 border-rose-200 text-rose-700'
              : status === 'waiting_human'
                ? 'bg-amber-50/50 border-amber-200 text-amber-800'
                : status === 'running'
                  ? 'bg-blue-50 border-blue-200 text-blue-700'
                  : 'bg-slate-50 border-slate-100 text-slate-600'
          }`}
          title={subtitle}
        >
          {subtitle}
        </div>
      </div>

      <div className="pt-3 border-t border-slate-100 flex items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-3 text-slate-500">
          <span className="inline-flex items-center gap-1" title="产物数量">
            <FileText className="w-3.5 h-3.5" />
            {project.artifact_count ?? 0}
          </span>
          <span className="inline-flex items-center gap-1" title="本项目累计 Token">
            <Zap className="w-3.5 h-3.5" />
            {fmtTokens(tokens)}
          </span>
          {status === 'running' && (
            <span className="inline-flex items-center gap-1 text-blue-600">
              <MessageSquare className="w-3.5 h-3.5" />
              实时流
            </span>
          )}
        </div>
        <span className="inline-flex items-center gap-1 font-medium text-slate-900 whitespace-nowrap">
          <span>{meta.cta}</span>
          <ArrowRight className="w-3.5 h-3.5" />
        </span>
      </div>
    </Link>
  );
}
