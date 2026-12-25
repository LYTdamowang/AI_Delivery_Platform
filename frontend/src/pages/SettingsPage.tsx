import EnvironmentDoctorCard from '../components/settings/EnvironmentDoctorCard';
import StorageSettingsCard from '../components/settings/StorageSettingsCard';

export default function SettingsPage() {
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">系统与存储设置</h1>
        <p className="text-sm text-slate-500 mt-1">
          管理物理隔离数据根目录（DATA_ROOT）与宿主机跨平台工具链能力诊断。
        </p>
      </header>
      <StorageSettingsCard />
      <EnvironmentDoctorCard />
    </div>
  );
}
