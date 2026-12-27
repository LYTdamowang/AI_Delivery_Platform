import { BarChart3 } from 'lucide-react';
import { useProjectMetrics } from '../../api/conversation';

export default function EfficiencyMetricsPanel({ projectId }: { projectId: number }) {
  const { data, isLoading } = useProjectMetrics(projectId);

  if (isLoading) {
    return (
      <section className="bg-white border border-slate-200 rounded-xl p-6 text-xs text-slate-500">
        正在加载本项目效能数据…
      </section>
    );
  }
  if (!data) return null;

  const cards = [
    { label: '任务完成进度', value: `${data.completed_tasks} / ${data.total_tasks}` },
    { label: '验证通过率', value: `${Math.round(data.first_pass_rate * 100)}%` },
    { label: '人工介入次数', value: String(data.human_interventions) },
    { label: '本项目 Token 消耗', value: data.total_tokens.toLocaleString('zh-CN') },
  ];

  const roleEntries = Object.entries(data.tokens_by_role);
  const maxTok = Math.max(1, ...roleEntries.map(([, v]) => v.total));

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold text-base flex items-center gap-2">
          <BarChart3 className="w-4 h-4 text-slate-700" />
          <span>项目效能度量</span>
        </h2>
        <span className="text-xs text-slate-500">
          返工 {data.rework_count} 次 · 输入 {data.total_input_tokens.toLocaleString('zh-CN')} / 输出 {data.total_output_tokens.toLocaleString('zh-CN')}
        </span>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        {cards.map((c) => (
          <div key={c.label} className="p-3.5 rounded-lg bg-slate-50 border border-slate-200">
            <div className="text-xs text-slate-500">{c.label}</div>
            <div className="text-xl font-bold text-slate-900 mt-1">{c.value}</div>
          </div>
        ))}
      </div>

      {roleEntries.length > 0 ? (
        <div className="space-y-2">
          <div className="text-xs font-medium text-slate-600">按 Agent 角色 Token 分布</div>
          {roleEntries.map(([role, stats]) => (
            <div key={role} className="flex items-center gap-3 text-xs">
              <span className="font-mono text-slate-700" style={{ width: 110 }}>{role}</span>
              <div className="flex-1 bg-slate-100 rounded-full h-2.5 overflow-hidden">
                <div
                  className="bg-slate-900 h-2.5 rounded-full"
                  style={{ width: `${Math.max(4, Math.round((stats.total / maxTok) * 100))}%` }}
                />
              </div>
              <span className="font-mono text-slate-500" style={{ width: 80, textAlign: 'right' }}>
                {stats.total.toLocaleString('zh-CN')}
              </span>
            </div>
          ))}
        </div>
      ) : (
        <div className="text-xs text-slate-500 py-4 text-center bg-slate-50 border border-slate-100 rounded-lg">
          本项目暂无 Agent 运行消耗记录。
        </div>
      )}
    </section>
  );
}
