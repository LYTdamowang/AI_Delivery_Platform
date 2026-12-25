import { AlertCircle, CheckCircle2, ShieldAlert, XCircle } from 'lucide-react';
import { useInboxItems, useResolveInboxItem } from '../../api/m1';

export default function ActionInboxPanel() {
  const { data: items = [], isLoading } = useInboxItems();
  const resolveMut = useResolveInboxItem();

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 text-amber-600" />
          <h2 className="font-semibold text-base">需我处理（全局 Action Inbox）</h2>
        </div>
        <span className="text-xs font-medium px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 border border-amber-200">
          待处理 {items.length}
        </span>
      </div>

      {isLoading ? (
        <p className="text-xs text-slate-500">正在加载待办…</p>
      ) : items.length === 0 ? (
        <div className="flex items-center gap-2 text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 rounded-lg px-3 py-2.5">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>当前无阻塞盲区、高危审批或异常熔断，全部流水线运行顺畅。</span>
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((item) => (
            <div key={item.id} className="p-4 rounded-lg border border-amber-200 bg-amber-50/40 space-y-2">
              <div className="flex items-start justify-between gap-3">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 text-sm font-medium text-slate-900">
                    <AlertCircle className="w-4 h-4 text-amber-600 shrink-0" />
                    <span>{item.title}</span>
                  </div>
                  <div className="text-xs text-slate-500 font-mono">
                    #{item.id} · 项目 #{item.project_id} · 类型 {item.item_type}
                  </div>
                </div>
                <div className="flex gap-2 shrink-0">
                  {item.item_type === 'approval' ? (
                    <>
                      <button
                        type="button"
                        onClick={() => resolveMut.mutate({ id: item.id, decision: 'accept' })}
                        disabled={resolveMut.isPending}
                        className="px-3 py-1.5 text-xs font-medium rounded-lg bg-emerald-600 text-white hover:bg-emerald-700"
                      >
                        批准本次
                      </button>
                      <button
                        type="button"
                        onClick={() => resolveMut.mutate({ id: item.id, decision: 'decline' })}
                        disabled={resolveMut.isPending}
                        className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-lg bg-rose-600 text-white hover:bg-rose-700"
                      >
                        <XCircle className="w-3.5 h-3.5" />
                        拒绝操作
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      onClick={() => resolveMut.mutate({ id: item.id, decision: 'answered', note: '已确认继续' })}
                      disabled={resolveMut.isPending}
                      className="px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800"
                    >
                      确认并继续
                    </button>
                  )}
                </div>
              </div>
              <pre className="text-[11px] font-mono bg-white border border-slate-200 rounded p-2.5 overflow-x-auto max-h-40">
                {JSON.stringify(item.payload, null, 2)}
              </pre>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
