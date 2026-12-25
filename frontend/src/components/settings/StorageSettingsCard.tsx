import { FormEvent, useEffect, useState } from 'react';
import { CheckCircle2, HardDrive, Lock, ShieldAlert } from 'lucide-react';
import { useStorageStatus, useSwitchStorage } from '../../api/system';

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val.toFixed(1)} ${units[idx]}`;
}

const sourceLabel: Record<string, string> = {
  env: '环境变量覆盖 (.env)',
  bootstrap: '网页配置 (bootstrap.json)',
  default: '跨平台自动默认',
};

export default function StorageSettingsCard() {
  const { data, isLoading, error } = useStorageStatus();
  const switchMutation = useSwitchStorage();
  const [targetRoot, setTargetRoot] = useState('');
  const [migrate, setMigrate] = useState(true);
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  useEffect(() => {
    if (data?.data_root && !targetRoot) {
      setTargetRoot(data.data_root);
    }
  }, [data?.data_root, targetRoot]);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    if (!targetRoot.trim()) return;
    try {
      const next = await switchMutation.mutateAsync({
        data_root: targetRoot.trim(),
        migrate_existing: migrate,
      });
      setFeedback({ kind: 'ok', text: `已安全切换至 ${next.data_root}` });
    } catch (err) {
      setFeedback({ kind: 'err', text: err instanceof Error ? err.message : String(err) });
    }
  };

  if (isLoading) {
    return (
      <section className="bg-white border border-slate-200 rounded-xl p-6 text-sm text-slate-500">
        正在读取存储隔离状态…
      </section>
    );
  }

  if (error || !data) {
    return (
      <section className="bg-rose-50 border border-rose-200 rounded-xl p-6 text-sm text-rose-700">
        读取存储配置失败：{error instanceof Error ? error.message : '未知错误'}
      </section>
    );
  }

  const usedPct =
    data.disk.total_bytes > 0
      ? Math.min(100, Math.round((data.disk.used_bytes / data.disk.total_bytes) * 100))
      : 0;

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-5">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg bg-slate-100 text-slate-700 flex items-center justify-center">
            <HardDrive className="w-5 h-5" />
          </div>
          <div>
            <h2 className="font-semibold text-base">存储与工作区（DATA_ROOT 物理隔离）</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              平台数据库、运行日志、Worktree 与客户仓库均物理外置，严禁嵌套进平台源码仓库。
            </p>
          </div>
        </div>
        <span className="text-xs font-medium px-2.5 py-1 rounded-full bg-slate-100 text-slate-700">
          {sourceLabel[data.source] ?? data.source}
        </span>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
        <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
          <div className="text-slate-500">当前 DATA_ROOT</div>
          <div className="font-mono text-slate-900 mt-1 break-all">{data.data_root}</div>
        </div>
        <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
          <div className="text-slate-500">受保护的平台源码仓库</div>
          <div className="font-mono text-slate-900 mt-1 break-all">{data.platform_repo_root}</div>
        </div>
      </div>

      <div className="space-y-1.5">
        <div className="flex justify-between text-xs text-slate-600">
          <span>磁盘空间占用（{usedPct}%）</span>
          <span>
            可用 {formatBytes(data.disk.free_bytes)} / 总计 {formatBytes(data.disk.total_bytes)}
          </span>
        </div>
        <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
          <div
            className={`h-full rounded-full transition-all ${
              usedPct >= 90 ? 'bg-rose-500' : usedPct >= 75 ? 'bg-amber-500' : 'bg-emerald-500'
            }`}
            style={{ width: `${usedPct}%` }}
          />
        </div>
      </div>

      <div>
        <div className="text-xs font-medium text-slate-600 mb-2">隔离目录健康检查</div>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2">
          {Object.entries(data.directories).map(([dir, ok]) => (
            <div
              key={dir}
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border border-slate-200 bg-slate-50 text-[11px] font-mono text-slate-700"
            >
              <CheckCircle2 className={`w-3.5 h-3.5 shrink-0 ${ok ? 'text-emerald-600' : 'text-rose-500'}`} />
              <span className="truncate" title={dir}>{dir}</span>
            </div>
          ))}
        </div>
      </div>

      <form onSubmit={onSubmit} className="pt-4 border-t border-slate-100 space-y-3">
        <label className="block text-xs font-medium text-slate-700" htmlFor="data-root-input">
          安全切换 DATA_ROOT（写入 bootstrap.json，AI Agent 无权修改）
        </label>
        <div className="flex flex-col sm:flex-row gap-2.5">
          <input
            id="data-root-input"
            value={targetRoot}
            onChange={(e) => setTargetRoot(e.target.value)}
            disabled={data.locked_by_running_tasks || switchMutation.isPending}
            className="flex-1 px-3 py-2 text-sm font-mono border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-slate-900 disabled:bg-slate-100"
            placeholder="例如 D:\AI_Delivery_Data 或 /Users/you/.ai-delivery-platform"
          />
          <button
            type="submit"
            disabled={data.locked_by_running_tasks || switchMutation.isPending || !targetRoot.trim()}
            className="px-4 py-2 text-sm font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 disabled:bg-slate-300 disabled:cursor-not-allowed shrink-0"
          >
            {switchMutation.isPending ? '切换中…' : '保存并切换'}
          </button>
        </div>

        <label className="inline-flex items-center gap-2 text-xs text-slate-600">
          <input
            type="checkbox"
            checked={migrate}
            onChange={(e) => setMigrate(e.target.checked)}
            disabled={data.locked_by_running_tasks}
          />
          自动将现有 db / repos / assets 迁移至新目录（仅补齐缺失文件，不覆盖目标）
        </label>

        {data.locked_by_running_tasks && (
          <div className="flex items-center gap-2 text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-3 py-2">
            <Lock className="w-4 h-4 shrink-0" />
            <span>后台存在运行中任务或受管进程，已锁定路径切换以防止热切损坏。</span>
          </div>
        )}

        {feedback && (
          <div
            className={`flex items-center gap-2 text-xs rounded-lg px-3 py-2 border ${
              feedback.kind === 'ok'
                ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
                : 'bg-rose-50 border-rose-200 text-rose-700'
            }`}
          >
            {feedback.kind === 'ok' ? (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            ) : (
              <ShieldAlert className="w-4 h-4 shrink-0" />
            )}
            <span>{feedback.text}</span>
          </div>
        )}
      </form>
    </section>
  );
}
