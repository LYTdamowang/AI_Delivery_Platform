import { useParams } from 'react-router-dom';

export default function ProjectWorkbenchPage() {
  const { projectId } = useParams();
  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">项目工作台 #{projectId}</h1>
        <p className="text-sm text-slate-500 mt-1">
          交互式 DAG 拓扑图、双栏语法高亮 Git Diff 评审与在线离线展厅预览将在 M2～M5 阶段依次接入。
        </p>
      </header>
    </div>
  );
}
