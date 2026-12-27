import { FormEvent, useEffect, useState } from 'react';
import {
  Activity, CheckCircle2, ExternalLink, KeyRound, LogOut,
  RefreshCw, ShieldAlert, Terminal, User,
} from 'lucide-react';
import {
  useCodexQuota, useCodexSettings, useOAuthLogout,
  useStartOAuthLogin, useTestCodex, useUpdateCodexSettings,
} from '../../api/m1';
import CodexApiProfilesPanel from './CodexApiProfilesPanel';

interface WindowSpec {
  usedPercent?: number;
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
      <div className="flex justify-between gap-2 flex-wrap">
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

export default function CodexConnectionCard() {
  const { data: settings } = useCodexSettings();
  const { data: quota, refetch: refetchQuota, isFetching: quotaLoading } = useCodexQuota();
  const updateMut = useUpdateCodexSettings();
  const testMut = useTestCodex();
  const loginMut = useStartOAuthLogin();
  const logoutMut = useOAuthLogout();

  const [policy, setPolicy] = useState('on-request');
  const [concurrency, setConcurrency] = useState(2);
  const [executor, setExecutor] = useState('app_server');
  const [saveMsg, setSaveMsg] = useState('');
  const [authUrl, setAuthUrl] = useState('');
  const [viewMode, setViewMode] = useState<'chatgpt_oauth' | 'custom_api'>('chatgpt_oauth');
  const [modeSynced, setModeSynced] = useState(false);

  const effectiveMode: 'chatgpt_oauth' | 'custom_api' =
    settings?.status.connection_mode === 'custom_api' ? 'custom_api' : 'chatgpt_oauth';

  useEffect(() => {
    if (settings) {
      setPolicy(settings.approval_policy);
      setConcurrency(settings.max_concurrency);
      setExecutor(settings.executor === 'exec' ? 'exec' : 'app_server');
      if (!modeSynced) {
        setViewMode(settings.status.connection_mode === 'custom_api' ? 'custom_api' : 'chatgpt_oauth');
        setModeSynced(true);
      }
    }
  }, [settings, modeSynced]);

  const rawRate = (quota?.live_rate_limits.data ?? null) as {
    rateLimits?: { planType?: string; primary?: WindowSpec | null; secondary?: WindowSpec | null };
  } | null;

  // 点击模式卡片仅切换本地预览视图，绝不误改后端实际生效模式
  const previewMode = (nextMode: 'chatgpt_oauth' | 'custom_api') => {
    setAuthUrl('');
    testMut.reset();
    setViewMode(nextMode);
  };

  const activateOAuthMode = () => {
    setAuthUrl('');
    testMut.reset();
    updateMut.mutate({ connection_mode: 'chatgpt_oauth', active_profile_id: '', model_provider: '' });
  };

  const onOAuthLogin = async () => {
    const res = await loginMut.mutateAsync();
    if (res.auth_url) {
      setAuthUrl(res.auth_url);
      window.open(res.auth_url, '_blank', 'noopener,noreferrer');
    }
  };

  const onSavePolicy = async (e: FormEvent) => {
    e.preventDefault();
    setSaveMsg('');
    await updateMut.mutateAsync({ executor, approval_policy: policy, max_concurrency: concurrency });
    setSaveMsg('已保存执行与并发策略');
  };

  return (
    <div className="space-y-5">
      <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg bg-slate-900 text-white flex items-center justify-center shrink-0">
              <Terminal className="w-5 h-5" />
            </div>
            <div>
              <h2 className="font-semibold text-base">Codex 连接方式（二选一，互不干扰）</h2>
              <p className="text-xs text-slate-500 mt-0.5">
                {settings?.status.installed
                  ? `${settings.status.version} · 当前生效：${effectiveMode === 'custom_api' ? `自定义 API（${settings.status.effective_provider || '未选配置'}）` : 'ChatGPT 官方账号 OAuth'}`
                  : '未检测到 Codex CLI，请先安装 @openai/codex'}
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
            <span>刷新状态</span>
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <button
            type="button"
            onClick={() => previewMode('chatgpt_oauth')}
            className={`p-4 rounded-xl border text-left space-y-1 transition-colors ${viewMode === 'chatgpt_oauth' ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-slate-400'}`}
          >
            <div className="flex items-center justify-between gap-2 font-semibold text-sm">
              <span className="inline-flex items-center gap-2"><User className="w-4 h-4" />模式一：ChatGPT 官方账号登录</span>
              {effectiveMode === 'chatgpt_oauth' && <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-600 text-white font-medium">当前已启用</span>}
            </div>
            <p className={`text-xs ${viewMode === 'chatgpt_oauth' ? 'text-slate-300' : 'text-slate-500'}`}>
              使用 ChatGPT Plus/Pro/Team 订阅额度，启动时强制隔离第三方配置。
            </p>
          </button>

          <button
            type="button"
            onClick={() => previewMode('custom_api')}
            className={`p-4 rounded-xl border text-left space-y-1 transition-colors ${viewMode === 'custom_api' ? 'border-slate-900 bg-slate-900 text-white' : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-slate-400'}`}
          >
            <div className="flex items-center justify-between gap-2 font-semibold text-sm">
              <span className="inline-flex items-center gap-2"><KeyRound className="w-4 h-4" />模式二：自定义 / 第三方 API Key</span>
              {effectiveMode === 'custom_api' && <span className="text-[10px] px-2 py-0.5 rounded-full bg-emerald-600 text-white font-medium">当前已启用</span>}
            </div>
            <p className={`text-xs ${viewMode === 'custom_api' ? 'text-slate-300' : 'text-slate-500'}`}>
              免官方账号登录，直接使用 OpenRouter / 公司网关 / 兼容 Responses API 服务。
            </p>
          </button>
        </div>

        {viewMode === 'chatgpt_oauth' ? (
          <div className="space-y-4 pt-2 border-t border-slate-100">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs flex-wrap">
                {effectiveMode !== 'chatgpt_oauth' && (
                  <button
                    type="button"
                    onClick={activateOAuthMode}
                    disabled={updateMut.isPending}
                    className="px-3 py-1 rounded-full bg-emerald-600 text-white font-medium hover:bg-emerald-700"
                  >
                    启用 ChatGPT 官方账号模式
                  </button>
                )}
                {settings?.status.oauth_authenticated ? (
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 font-medium">
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>官方账号已登录</span>
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-amber-50 border border-amber-200 text-amber-800 font-medium">
                    <ShieldAlert className="w-3.5 h-3.5" />
                    <span>官方账号未登录</span>
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 flex-wrap">
                <button
                  type="button"
                  onClick={() => void onOAuthLogin()}
                  disabled={loginMut.isPending}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  <span>{loginMut.isPending ? '获取登录链接…' : '浏览器登录 ChatGPT'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => logoutMut.mutate()}
                  disabled={logoutMut.isPending}
                  className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50"
                >
                  <LogOut className="w-3.5 h-3.5" />
                  <span>退出账号</span>
                </button>
                <button
                  type="button"
                  onClick={() => testMut.mutate(true)}
                  disabled={testMut.isPending}
                  className="px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50"
                >
                  {testMut.isPending ? '测试中…' : '握手 Ping 测试'}
                </button>
              </div>
            </div>

            {authUrl && (
              <div className="text-xs p-3 rounded-lg bg-blue-50 border border-blue-200 text-blue-800 space-y-1">
                <div>浏览器若未自动弹出，请手动打开以下授权链接完成登录，完成后点击「刷新状态」：</div>
                <a href={authUrl} target="_blank" rel="noreferrer" className="font-mono break-all text-blue-700 underline">
                  {authUrl}
                </a>
              </div>
            )}

            <div className="p-3.5 rounded-lg border border-slate-200 bg-slate-50/70 space-y-2.5">
              <div className="flex items-center gap-2 text-xs font-medium text-slate-700">
                <Activity className="w-3.5 h-3.5" />
                <span>官方订阅实时额度</span>
                {rawRate?.rateLimits?.planType && (
                  <span className="px-2 py-0.5 rounded-full bg-slate-200 text-slate-700">
                    {rawRate.rateLimits.planType}
                  </span>
                )}
              </div>
              {quota?.live_rate_limits.available ? (
                <div className="space-y-2">
                  {rawRate?.rateLimits?.primary && <QuotaBar label="主窗口" win={rawRate.rateLimits.primary} />}
                  {rawRate?.rateLimits?.secondary && <QuotaBar label="次级窗口" win={rawRate.rateLimits.secondary} />}
                </div>
              ) : (
                <p className="text-xs text-slate-500">{quota?.live_rate_limits.message || '登录后可查看实时额度'}</p>
              )}
            </div>
          </div>
        ) : (
          <div className="space-y-4 pt-2 border-t border-slate-100">
            {settings && <CodexApiProfilesPanel settings={settings} />}
            <div className="flex items-center justify-between gap-2 flex-wrap pt-2 border-t border-slate-100 text-xs">
              <span className="text-slate-500">
                今日 Token：{quota?.today.total_tokens.toLocaleString('zh-CN') ?? 0} · 近 7 天：{quota?.last_7d.total_tokens.toLocaleString('zh-CN') ?? 0}
              </span>
              <button
                type="button"
                onClick={() => testMut.mutate(true)}
                disabled={testMut.isPending}
                className="px-3.5 py-1.5 font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800"
              >
                {testMut.isPending ? '测试中…' : '测试 API 握手连通性'}
              </button>
            </div>
          </div>
        )}

        {testMut.data && (
          <div className={`flex items-center gap-2 text-xs rounded-lg px-3 py-2 border ${testMut.data.ok ? 'bg-emerald-50 border-emerald-200 text-emerald-700' : 'bg-rose-50 border-rose-200 text-rose-700'}`}>
            {testMut.data.ok ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <ShieldAlert className="w-4 h-4 shrink-0" />}
            <span className="break-all">
              {testMut.data.ok ? `连接正常${testMut.data.reply ? ` · 回复：${testMut.data.reply}` : ''}` : `连接失败：${testMut.data.error || testMut.data.status.message}`}
            </span>
          </div>
        )}
      </section>

      <section className="bg-white border border-slate-200 rounded-xl p-6 space-y-3">
        <h2 className="font-semibold text-base">Agent 执行与审批策略</h2>
        <form onSubmit={(e) => void onSavePolicy(e)} className="grid grid-cols-1 sm:grid-cols-4 gap-3 items-end">
          <label className="text-xs space-y-1"><span className="text-slate-600 font-medium">执行引擎</span><select value={executor} onChange={(e) => setExecutor(e.target.value)} className="w-full px-2.5 py-2 border border-slate-300 rounded-lg bg-white"><option value="app_server">codex app-server（实时交互，推荐）</option><option value="exec">codex exec（无状态备选）</option></select></label>
          <label className="text-xs space-y-1"><span className="text-slate-600 font-medium">命令审批策略</span><select value={policy} onChange={(e) => setPolicy(e.target.value)} className="w-full px-2.5 py-2 border border-slate-300 rounded-lg bg-white"><option value="on-request">智能分级审批（推荐）</option><option value="untrusted">严格审批</option><option value="never">仅沙箱隔离</option></select></label>
          <label className="text-xs space-y-1"><span className="text-slate-600 font-medium">全局并发上限</span><input type="number" min={1} max={10} value={concurrency} onChange={(e) => setConcurrency(Number(e.target.value))} className="w-full px-2.5 py-2 border border-slate-300 rounded-lg" /></label>
          <button type="submit" disabled={updateMut.isPending} className="px-4 py-2 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 whitespace-nowrap">保存策略</button>
        </form>
        {saveMsg && <p className="text-xs text-emerald-700">{saveMsg}</p>}
      </section>
    </div>
  );
}
