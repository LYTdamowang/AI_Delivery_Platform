import { Link } from 'react-router-dom';
import { AlertCircle, ArrowRight, ShieldAlert, XCircle } from 'lucide-react';
import { useInboxItems, useResolveInboxItem } from '../../api/m1';
import type { InboxItem } from '../../types/m1';

function summarizePayload(item: InboxItem): string {
  const p = item.payload ?? {};
  if (typeof p.reason === 'string' && p.reason) return p.reason;
  const qs = Array.isArray(p.questions) ? p.questions : [];
  if (qs.length > 0 && typeof (qs[0] as { question?: string }).question === 'string') {
    return (qs[0] as { question: string }).question;
  }
  const bq = Array.isArray(p.blocking_questions) ? p.blocking_questions : [];
  if (bq.length > 0) {
    const first = bq[0] as { question?: string; title?: string };
    return first.question || first.title || `共 ${bq.length} 项待确认问题`;
  }
  const conflicts = Array.isArray(p.conflict_files) ? p.conflict_files : [];
  if (conflicts.length > 0) return `冲突文件：${conflicts.slice(0, 3).join(', ')}`;
  if (typeof p.error_message === 'string' && p.error_message) return p.error_message.slice(0, 140);
  return '进入项目对话查看详情并给出指示。';
}

const TYPE_LABEL: Record<string, string> = {
  approval: '命令审批',
  clarification: 'Agent 提问',
  scope_conflict: '范围冲突',
  circuit_breaker: '异常熔断',
  final_acceptance: '终验确认',
};

export default function ActionInboxPanel() {
  const { data: items = [] } = useInboxItems();
  const resolveMut = useResolveInboxItem();

  if (items.length === 0) return null;

  return (
    <section className="bg-amber-50/50 border border-amber-200 rounded-xl p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-amber-800">
          <ShieldAlert className="w-4 h-4 shrink-0" />
          <h2 className="font-semibold text-sm">待我拍板（{items.length}）</h2>
        </div>
        <span className="text-xs text-amber-700">处理后流水线将自动继续</span>
      </div>

      <div className="space-y-2">
        {items.slice(0, 5).map((item) => (
          <div
            key={item.id}
            className="bg-white border border-amber-200 rounded-lg p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
          >
            <div className="min-w-0 space-y-1">
              <div className="flex items-center gap-2 flex-wrap">
                <AlertCircle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                <span className="text-sm font-medium text-slate-900 truncate">{item.title}</span>
                <span className="text-[10px] px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200 whitespace-nowrap">
                  {TYPE_LABEL[item.item_type] ?? item.item_type}
                </span>
                <span className="text-[11px] font-mono text-slate-400">项目 #{item.project_id}</span>
              </div>
              <p className="text-xs text-slate-600 truncate">{summarizePayload(item)}</p>
            </div>

            <div className="flex items-center gap-2 shrink-0 flex-wrap">
              {item.item_type === 'approval' && (
                <>
                  <button
                    type="button"
                    onClick={() => resolveMut.mutate({ id: item.id, decision: 'accept' })}
                    disabled={resolveMut.isPending}
                    className="px-3 py-1.5 text-xs font-medium rounded-lg bg-emerald-600 text-white hover:bg-emerald-700 whitespace-nowrap"
                  >
                    批准继续
                  </button>
                  <button
                    type="button"
                    onClick={() => resolveMut.mutate({ id: item.id, decision: 'decline' })}
                    disabled={resolveMut.isPending}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs font-medium rounded-lg border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100 whitespace-nowrap"
                  >
                    <XCircle className="w-3.5 h-3.5" />
                    拒绝
                  </button>
                </>
              )}
              {item.item_type === 'final_acceptance' && (
                <button
                  type="button"
                  onClick={() => resolveMut.mutate({ id: item.id, decision: 'approve' })}
                  disabled={resolveMut.isPending}
                  className="px-3 py-1.5 text-xs font-medium rounded-lg bg-emerald-600 text-white hover:bg-emerald-700 whitespace-nowrap"
                >
                  终验通过
                </button>
              )}
              <Link
                to={`/projects/${item.project_id}`}
                className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 whitespace-nowrap"
              >
                <span>进入对话</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </Link>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
