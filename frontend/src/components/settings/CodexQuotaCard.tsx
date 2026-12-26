import { FormEvent, useEffect, useState } from 'react';
import { Activity, CheckCircle2, RefreshCw, ShieldAlert, Terminal } from 'lucide-react';
import {
  useCodexQuota,
  useCodexSettings,
  useTestCodex,
  useUpdateCodexSettings,
} from '../../api/m1';
import CodexProviderSelector from './CodexProviderSelector';

interface WindowSpec {
  usedPercent?: number;
  windowDurationMins?: number | null;
  resetsAt?: number | string | null;
}

function formatReset(val?: number | string | null): string {
  if (val == null || val === '') return '—';
  const ms = typeof val === 'number' ? (val < 1e12 ? val * 1000 : val) : Date.parse(val);
  return Number.isNaN(ms) ? String(val) : new Date(ms).toLocaleString('zh-CN');
}

function QuotaBar({ label, win }: { label: string; win: WindowSpec }) {
  const used = Math.max(0, Math.min(100, Number(win.usedPercent ?? 0)));
  const remain = Math.max(0, Math.round((100 - used) * 10) / 10);
  const color = used >= 90 ? 'bg-rose-500' : used >= 70 ? 'bg-amber-500' : 'bg-emerald-500';
  return (
    <div className="space-y-1 text-xs">
      <div className="flex justify-between">
        <span className="font-medium text-slate-700">{label}</span>
        <span className="text-slate-600">
          剩余 <strong>{remain}%</strong> · 已用 {used}% · 重置 {formatReset(win.resetsAt)}
        </span>
      </div>
      <div className="h-2 rounded-full bg-slate-100 overflow-hidden">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${used}%` }} />
      </div>
    </div>
  );
}

export default function CodexQuotaCard() {
  const { data: settings, isLoading } = useCodexSettings();
  const { data: quota, refetch: refetchQuota, isFetching: quotaLoading } = useCodexQuota();
  const updateMut = useUpdateCodexSettings();
  const testMut = useTestCodex();

  const [executor, setExecutor] = useState('app_server');
  const [policy, setPolicy] = useState('on-request');
  const [concurrency, setConcurrency] = useState(2);
  const [modelProvider, setModelProvider] = useState('');
  const [model, setModel] = useState('');
  const [saveMsg, setSaveMsg] = useState('');

  useEffect(() => {
    if (settings) {
      setExecutor(settings.executor);
      setPolicy(settings.approval_policy);
      setConcurrency(settings.max_concurrency);
      setModelProvider(settings.model_provider ?? '');
      setModel(settings.model ?? '');
    }
  }, [settings]);

  const onSave = async (e: FormEvent) => {
    e.preventDefault();
    setSaveMsg('');
    await updateMut.mutateAsync({
      executor,
      approval_policy: policy,
      max_concurrency: concurrency,
      model_provider: modelProvider.trim(),
      model: model.trim(),
    });
    setSaveMsg('已保存 Codex 运行时与 API 渠道设置');
  };

  const rawRate = (quota?.live_rate_limits.data ?? null) as {
    rateLimits?: { planType?: string; primary?: WindowSpec | null; secondary?: WindowSpec | null };
  } | null;

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-5">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-lg bg-slate-100 text-slate-700 flex items-center justify-center">
            <Terminal className="w-5 h-5" />
          </div>
          <div>
            <h2 className="font-semibold text-base">Codex App Server 与官方实时额度看板</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              {settings?.status.installed
                ? `${settings.status.version} · ${settings.status.auth_mode === 'third_party_api' ? `第三方 API（${settings.status.effective_provider}）` : settings.status.authenticated ? '已登录' : '未登录'}`
                : isLoading ? '探测中…' : '未检测到 Codex CLI'}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void refetchQuota()}
          disabled={quotaLoading}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${quotaLoading ? 'animate-spin' : ''}`} />
          <span>刷新额度</span>
        </button>
      </div>

      {quota && (
        <div className="space-y-3">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
              <div className="text-slate-500">活跃并发</div>
              <div className="text-lg font-semibold mt-0.5">{quota.active_runs} / {quota.max_concurrency}</div>
            </div>
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
              <div className="text-slate-500">今日 Token</div>
              <div className="text-lg font-semibold mt-0.5">{quota.today.total_tokens}</div>
            </div>
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
              <div className="text-slate-500">近 7 天 Token</div>
              <div className="text-lg font-semibold mt-0.5">{quota.last_7d.total_tokens}</div>
            </div>
            <div className="p-3 rounded-lg bg-slate-50 border border-slate-100">
              <div className="text-slate-500">限流触发</div>
              <div className="text-lg font-semibold mt-0.5">{quota.quota_hits.length}</div>
            </div>
          </div>

          <div className="p-3.5 rounded-lg border border-slate-200 bg-slate-50/70 space-y-2.5">
            <div className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <Activity className="w-3.5 h-3.5" />
              <span>官方实时额度（account/rateLimits/read）</span>
              {rawRate?.rateLimits?.planType && (
                <span className="px-2 py-0.5 rounded-full bg-slate-200 text-slate-700">
                  套餐：{rawRate.rateLimits.planType}
                </span>
              )}
            </div>
            {quota.live_rate_limits.available ? (
              <div className="space-y-2">
                {rawRate?.rateLimits?.primary && <QuotaBar label="主窗口" win={rawRate.rateLimits.primary} />}
                {rawRate?.rateLimits?.secondary && <QuotaBar label="次级窗口" win={rawRate.rateLimits.secondary} />}
              </div>
            ) : (
              <p className="text-xs text-slate-500">{quota.live_rate_limits.message || '暂不可用'}</p>
            )}
          </div>
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => testMut.mutate(false)}
          disabled={testMut.isPending}
          className="px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50"
        >
          测试登录状态
        </button>
        <button
          type="button"
          onClick={() => testMut.mutate(true)}
          disabled={testMut.isPending}
          className="px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800"
        >
          {testMut.isPending ? '测试中…' : 'App Server 握手 Ping'}
        </button>
      </div>

      {testMut.data && (
        <div
          className={`flex items-center gap-2 text-xs rounded-lg px-3 py-2 border ${
            testMut.data.ok
              ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
              : 'bg-rose-50 border-rose-200 text-rose-700'
          }`}
        >
          {testMut.data.ok ? <CheckCircle2 className="w-4 h-4" /> : <ShieldAlert className="w-4 h-4" />}
          <span>
            {testMut.data.ok
              ? `握手成功${testMut.data.reply ? ` · 回复：${testMut.data.reply}` : ''}`
              : `失败：${testMut.data.error || testMut.data.status.message}`}
          </span>
        </div>
      )}

      <form onSubmit={onSave} className="pt-4 border-t border-slate-100 space-y-3">
        <CodexProviderSelector
          discovery={settings?.discovery}
          modelProvider={modelProvider}
          model={model}
          onChangeProvider={setModelProvider}
          onChangeModel={setModel}
        />
        <div className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
          <label className="text-xs space-y-1">
            <span className="text-slate-600 font-medium">默认执行器</span>
            <select value={executor} onChange={(e) => setExecutor(e.target.value)} className="w-full px-2.5 py-2 border border-slate-300 rounded-lg bg-white">
              <option value="app_server">codex app-server（推荐）</option>
              <option value="exec">codex exec（无状态备选）</option>
              <option value="mock">Mock 离线演练</option>
            </select>
          </label>
          <label className="text-xs space-y-1">
            <span className="text-slate-600 font-medium">审批策略</span>
            <select value={policy} onChange={(e) => setPolicy(e.target.value)} className="w-full px-2.5 py-2 border border-slate-300 rounded-lg bg-white">
              <option value="on-request">智能分级审批（推荐）</option>
              <option value="untrusted">严格审批</option>
              <option value="never">仅沙箱隔离</option>
            </select>
          </label>
          <label className="text-xs space-y-1">
            <span className="text-slate-600 font-medium">全局并发上限</span>
            <input type="number" min={1} max={10} value={concurrency} onChange={(e) => setConcurrency(Number(e.target.value))} className="w-full px-2.5 py-2 border border-slate-300 rounded-lg" />
          </label>
          <button type="submit" disabled={updateMut.isPending} className="px-4 py-2 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 whitespace-nowrap">
            保存配置
          </button>
        </div>
      </form>
      {saveMsg && <p className="text-xs text-emerald-700">{saveMsg}</p>}
    </section>
  );
}
