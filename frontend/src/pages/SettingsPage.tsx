import CodexQuotaCard from '../components/settings/CodexQuotaCard';
import EnvironmentDoctorCard from '../components/settings/EnvironmentDoctorCard';
import StorageSettingsCard from '../components/settings/StorageSettingsCard';

export default function SettingsPage() {
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">系统与存储设置</h1>
        <p className="text-sm text-slate-500 mt-1">
          管理物理隔离数据根目录（DATA_ROOT）、Codex 实时额度看板与宿主机工具链诊断。
        </p>
      </header>
      <CodexQuotaCard />
      <StorageSettingsCard />
      <EnvironmentDoctorCard />
    </div>
  );
}
