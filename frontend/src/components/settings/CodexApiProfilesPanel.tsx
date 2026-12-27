import { FormEvent, useState } from 'react';
import { CheckCircle2, KeyRound, Plus, Trash2 } from 'lucide-react';
import {
  useDeleteApiProfile,
  useSaveApiProfile,
  useUpdateCodexSettings,
} from '../../api/m1';
import type { CodexSettings } from '../../types/m1';

interface Props {
  settings: CodexSettings;
}

export default function CodexApiProfilesPanel({ settings }: Props) {
  const saveProfileMut = useSaveApiProfile();
  const deleteProfileMut = useDeleteApiProfile();
  const updateMut = useUpdateCodexSettings();

  const [name, setName] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [model, setModel] = useState('');
  const [editingId, setEditingId] = useState<string | null>(null);
  const [notice, setNotice] = useState('');
  const [err, setErr] = useState('');

  const profiles = settings.profiles ?? [];
  const discovered = (settings.discovery?.providers ?? []).filter((p) => !p.is_builtin);

  const onSave = async (e: FormEvent) => {
    e.preventDefault();
    setNotice('');
    setErr('');
    try {
      await saveProfileMut.mutateAsync({
        id: editingId ?? undefined,
        name: name.trim(),
        base_url: baseUrl.trim(),
        api_key: apiKey.trim() || undefined,
        model: model.trim(),
        activate: true,
      });
      setName('');
      setBaseUrl('');
      setApiKey('');
      setModel('');
      setEditingId(null);
      setNotice('已保存并启用该自定义 API 配置（密钥仅存隔离目录 DATA_ROOT/db，绝不外泄）。');
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : '保存失败');
    }
  };

  const startEdit = (p: NonNullable<CodexSettings['profiles']>[number]) => {
    setEditingId(p.id);
    setName(p.name);
    setBaseUrl(p.base_url);
    setApiKey('');
    setModel(p.model);
    setNotice('');
    setErr('');
  };

  const activatePlatformProfile = (profileId: string) => {
    setNotice('');
    updateMut.mutate({
      connection_mode: 'custom_api',
      api_source: 'platform_profile',
      active_profile_id: profileId,
    });
  };

  const activateCodexProvider = (providerId: string) => {
    setNotice('');
    updateMut.mutate({
      connection_mode: 'custom_api',
      api_source: 'codex_config',
      model_provider: providerId,
    });
  };

  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-xs font-semibold text-slate-800">平台托管的 API 配置（推荐，直接填写即可）</h3>
          <span className="text-[11px] text-slate-500">共 {profiles.length} 个</span>
        </div>

        {profiles.length > 0 && (
          <div className="space-y-2">
            {profiles.map((p) => {
              const isActive =
                settings.connection_mode === 'custom_api' &&
                settings.api_source === 'platform_profile' &&
                settings.active_profile_id === p.id;
              return (
                <div
                  key={p.id}
                  className={`p-3 rounded-lg border flex flex-wrap items-center justify-between gap-2 text-xs ${
                    isActive ? 'bg-emerald-50 border-emerald-200' : 'bg-slate-50 border-slate-200'
                  }`}
                >
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-semibold text-slate-900">{p.name}</span>
                      {isActive && (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 text-[10px] font-medium">
                          <CheckCircle2 className="w-3 h-3" />
                          当前生效
                        </span>
                      )}
                      <span className="font-mono text-[11px] text-slate-500">
                        {p.api_key_masked || '无密钥'}
                      </span>
                    </div>
                    <div className="font-mono text-[11px] text-slate-500 break-all">
                      {p.base_url} {p.model ? `· 模型：${p.model}` : ''} · responses
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    {!isActive && (
                      <button
                        type="button"
                        onClick={() => activatePlatformProfile(p.id)}
                        className="px-2.5 py-1 rounded-md bg-slate-900 text-white hover:bg-slate-800"
                      >
                        设为当前
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => startEdit(p)}
                      className="px-2.5 py-1 rounded-md border border-slate-300 bg-white hover:bg-slate-100"
                    >
                      编辑
                    </button>
                    <button
                      type="button"
                      onClick={() => deleteProfileMut.mutate(p.id)}
                      className="p-1 rounded-md text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                      title="删除配置"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <form onSubmit={(e) => void onSave(e)} className="p-4 rounded-lg border border-slate-200 bg-slate-50/70 space-y-3 text-xs">
        <div className="flex items-center justify-between">
          <span className="font-semibold text-slate-800 flex items-center gap-1.5">
            {editingId ? <KeyRound className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
            <span>{editingId ? '编辑 API 配置' : '新增自定义 API 配置'}</span>
          </span>
          {editingId && (
            <button
              type="button"
              onClick={() => {
                setEditingId(null);
                setName('');
                setBaseUrl('');
                setApiKey('');
                setModel('');
              }}
              className="text-slate-500 hover:text-slate-900"
            >
              取消编辑
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="space-y-1">
            <span className="text-slate-600 font-medium">配置名称 *</span>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="如：OpenRouter / 公司网关 / DeepSeek"
              required
              className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600 font-medium">Base URL *（兼容 Responses API）</span>
            <input
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://openrouter.ai/api/v1"
              required
              className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600 font-medium">
              API Key {editingId ? '（留空则保留原密钥）' : '*'}
            </span>
            <input
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder={editingId ? '••••••••（留空不修改）' : 'sk-...'}
              required={!editingId}
              className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white font-mono"
            />
          </label>
          <label className="space-y-1">
            <span className="text-slate-600 font-medium">默认模型名称（可选）</span>
            <input
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder="如：gpt-4.1 / deepseek-chat"
              className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white font-mono"
            />
          </label>
        </div>

        <div className="flex items-center justify-between gap-2 flex-wrap">
          <span className="text-[11px] text-slate-500">
            Codex CLI 0.180+ 强制使用 <code>wire_api = "responses"</code>；切换模式后立即生效，无需重启平台。
          </span>
          <button
            type="submit"
            disabled={saveProfileMut.isPending}
            className="px-3.5 py-1.5 rounded-lg bg-slate-900 text-white font-medium hover:bg-slate-800 whitespace-nowrap"
          >
            {saveProfileMut.isPending ? '保存中…' : editingId ? '更新并启用' : '保存并启用'}
          </button>
        </div>
        {notice && <div className="text-emerald-700">{notice}</div>}
        {err && <div className="text-rose-700">{err}</div>}
      </form>

      {discovered.length > 0 && (
        <div className="p-3.5 rounded-lg border border-slate-200 bg-white space-y-2 text-xs">
          <div className="font-semibold text-slate-700">或复用本机 ~/.codex/config.toml 中已配置的 Provider</div>
          <div className="flex flex-wrap gap-2">
            {discovered.map((p) => {
              const active =
                settings.connection_mode === 'custom_api' &&
                settings.api_source === 'codex_config' &&
                settings.model_provider === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => activateCodexProvider(p.id)}
                  className={`px-3 py-1.5 rounded-lg border font-mono ${
                    active ? 'bg-slate-900 text-white border-slate-900' : 'bg-slate-50 text-slate-700 border-slate-200 hover:bg-slate-100'
                  }`}
                >
                  {p.id} · {p.env_key_present ? '密钥就绪' : `待设 ${p.env_key || 'ENV'}`}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
