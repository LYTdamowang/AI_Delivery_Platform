import { useState } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import type { CodexDiscovery } from '../../types/m1';

interface Props {
  discovery?: CodexDiscovery;
  modelProvider: string;
  model: string;
  onChangeProvider: (val: string) => void;
  onChangeModel: (val: string) => void;
}

export default function CodexProviderSelector({
  discovery,
  modelProvider,
  model,
  onChangeProvider,
  onChangeModel,
}: Props) {
  const [showGuide, setShowGuide] = useState(false);
  const providers = discovery?.providers ?? [];
  const knownIds = new Set(providers.map((p) => p.id));
  const selectedPreset = !modelProvider ? '' : knownIds.has(modelProvider) ? modelProvider : '__custom__';

  return (
    <div className="p-3.5 rounded-lg border border-slate-200 bg-slate-50 space-y-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <span className="font-semibold text-slate-800">API 渠道与模型（只读发现本机 Codex 配置，平台零密钥落盘）</span>
          {discovery && (
            <div className="text-[11px] text-slate-500 mt-0.5 font-mono break-all">
              {discovery.exists ? '已读取：' : '未发现：'}
              {discovery.config_path}
              {discovery.default_provider ? ` · 默认渠道 ${discovery.default_provider}` : ''}
              {discovery.default_model ? ` · 默认模型 ${discovery.default_model}` : ''}
            </div>
          )}
        </div>
        <button
          type="button"
          onClick={() => setShowGuide((v) => !v)}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 bg-white hover:bg-slate-100 whitespace-nowrap shrink-0"
        >
          {showGuide ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
          <span>第三方 API 配置示例</span>
        </button>
      </div>

      {providers.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {providers.map((p) => (
            <span
              key={p.id}
              title={p.base_url || 'OpenAI 官方默认'}
              className={`px-2 py-0.5 rounded-full border text-[11px] font-mono whitespace-nowrap ${
                p.is_builtin
                  ? 'bg-white border-slate-300 text-slate-700'
                  : p.env_key_present
                    ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
                    : 'bg-amber-50 border-amber-200 text-amber-800'
              }`}
            >
              {p.id} · {p.wire_api}
              {!p.is_builtin && p.env_key ? (p.env_key_present ? ' · 密钥就绪' : ` · 待设 ${p.env_key}`) : ''}
            </span>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 items-end">
        <label className="space-y-1">
          <span className="text-slate-600 font-medium">选择 API 渠道（model_provider）</span>
          <select
            value={selectedPreset}
            onChange={(e) => {
              const v = e.target.value;
              if (v === '__custom__') return;
              onChangeProvider(v);
            }}
            className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white"
          >
            <option value="">跟随 Codex config.toml 默认</option>
            {providers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.id}（{p.name}）
              </option>
            ))}
            {selectedPreset === '__custom__' && (
              <option value="__custom__">自定义：{modelProvider}</option>
            )}
          </select>
        </label>

        <label className="space-y-1">
          <span className="text-slate-600 font-medium">自定义 Provider ID（可选）</span>
          <input
            value={modelProvider}
            onChange={(e) => onChangeProvider(e.target.value)}
            placeholder="如 deepseek / openrouter（留空跟随默认）"
            className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white font-mono"
          />
        </label>

        <label className="space-y-1">
          <span className="text-slate-600 font-medium">模型名称（model，可选）</span>
          <input
            value={model}
            onChange={(e) => onChangeModel(e.target.value)}
            placeholder={discovery?.default_model ? `默认 ${discovery.default_model}` : '留空跟随默认'}
            className="w-full px-2.5 py-1.5 border border-slate-300 rounded-lg bg-white font-mono"
          />
        </label>
      </div>

      {discovery?.parse_error && (
        <div className="text-[11px] text-rose-700 bg-rose-50 border border-rose-200 rounded-md px-2.5 py-1.5">
          config.toml 解析失败：{discovery.parse_error}
        </div>
      )}

      {showGuide && discovery?.sample_toml && (
        <div className="space-y-1">
          <div className="text-[11px] text-slate-600">
            请在终端编辑 <code className="font-mono">{discovery.config_path}</code> 添加供应商，并在系统环境变量中设置对应 API Key（平台不保存、不改写该文件）：
          </div>
          <pre className="p-3 rounded-lg bg-slate-900 text-slate-100 overflow-x-auto text-[11px]" style={{ color: '#e2e8f0' }}>
            {discovery.sample_toml}
          </pre>
        </div>
      )}
    </div>
  );
}
