import CodexConnectionCard from '../components/settings/CodexConnectionCard';
import StorageSettingsCard from '../components/settings/StorageSettingsCard';

export default function SettingsPage() {
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">Codex 与系统设置</h1>
        <p className="text-sm text-slate-500 mt-1">
          清晰区分 ChatGPT 官方账号登录与第三方/自定义 API Key 两种连接方式，并管理物理隔离存储目录。
        </p>
      </header>
      <CodexConnectionCard />
      <StorageSettingsCard />
    </div>
  );
}
