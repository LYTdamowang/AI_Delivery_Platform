import { AlertTriangle, CheckCircle2, Cpu, RefreshCw } from 'lucide-react';
import { useEnvironmentReport } from '../../api/system';
import { apiRequest } from '../../api/client';
import type { EnvironmentReport } from '../../types/system';
import { useQueryClient } from '@tanstack/react-query';
import { systemKeys } from '../../api/system';

export default function EnvironmentDoctorCard() {
  const qc = useQueryClient();
  const { data, isLoading, isFetching, error } = useEnvironmentReport();

  const apiRequestRefresh = async () => {
    const fresh = await apiRequest<EnvironmentReport>('/system/environment?refresh=true');
    qc.setQueryData(systemKeys.environment, fresh);
  };

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-4">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg bg-slate-100 text-slate-700 flex items-center justify-center">
            <Cpu className="w-5 h-5" />
          </div>
          <div>
            <h2 className="font-semibold text-base">宿主机工具链诊断（EnvironmentDoctor）</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              {data ? `${data.os_release} · ${data.platform_tag}` : '正在检测操作系统与工具链…'}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void apiRequestRefresh()}
          disabled={isFetching}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-60 whitespace-nowrap shrink-0"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? 'animate-spin' : ''}`} />
          <span>重新检测</span>
        </button>
      </div>

      {isLoading && <div className="text-sm text-slate-500">探测中…</div>}
      {error && (
        <div className="text-sm text-rose-700 bg-rose-50 border border-rose-200 rounded-lg p-3">
          环境探测失败：{error instanceof Error ? error.message : '未知错误'}
        </div>
      )}

      {data && (
        <div className="overflow-x-auto border border-slate-200 rounded-lg">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
              <tr>
                <th className="py-2.5 px-3 font-medium">工具</th>
                <th className="py-2.5 px-3 font-medium">状态</th>
                <th className="py-2.5 px-3 font-medium">版本</th>
                <th className="py-2.5 px-3 font-medium">完整路径 / 降级指引</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.tools.map((tool) => (
                <tr key={tool.tool} className="hover:bg-slate-50/70">
                  <td className="py-2.5 px-3 font-mono font-semibold text-slate-800">{tool.tool}</td>
                  <td className="py-2.5 px-3 whitespace-nowrap">
                    {tool.available ? (
                      <span className="inline-flex items-center gap-1 text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full">
                        <CheckCircle2 className="w-3 h-3" />
                        就绪
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-amber-700 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded-full">
                        <AlertTriangle className="w-3 h-3" />
                        缺失（可降级）
                      </span>
                    )}
                  </td>
                  <td className="py-2.5 px-3 text-slate-700 max-w-xs truncate" title={tool.version}>
                    {tool.version || '—'}
                  </td>
                  <td className="py-2.5 px-3 text-slate-600">
                    {tool.available ? (
                      <span className="font-mono text-[11px] break-all">{tool.resolved_path}</span>
                    ) : (
                      <span>{tool.guidance}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
