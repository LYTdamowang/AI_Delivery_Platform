import { Link, useParams } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import M1ContextAndRunSandbox from '../components/terminal/M1ContextAndRunSandbox';

export default function ProjectWorkbenchPage() {
  const { projectId } = useParams();
  const idNum = Number(projectId ?? 0);

  return (
    <div className="space-y-6">
      <header className="space-y-2">
        <Link
          to="/"
          className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-slate-900"
        >
          <ArrowLeft className="w-3.5 h-3.5" />
          <span>返回全局收件箱与看板</span>
        </Link>
        <h1 className="text-2xl font-bold tracking-tight">项目工作台 #{idNum}</h1>
        <p className="text-sm text-slate-500">
          当前已接入 M1 无损需求摄入/TOC 与沙箱探针执行；DAG 图、双栏 Git Diff 与离线展厅将在 M2～M5 接入。
        </p>
      </header>

      {idNum > 0 ? (
        <M1ContextAndRunSandbox projectId={idNum} />
      ) : (
        <div className="text-sm text-rose-700 bg-rose-50 border border-rose-200 rounded-lg p-4">
          无效的项目 ID。
        </div>
      )}
    </div>
  );
}
