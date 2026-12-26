import TemplateCenterPanel from '../components/assets/TemplateCenterPanel';
import PolicyEditorPanel from '../components/assets/PolicyEditorPanel';

export default function AssetsCenterPage() {
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">知识与资产中心</h1>
        <p className="text-sm text-slate-500 mt-1">
          提供内置标准模板与五层 AI 约束规则，支持网页直接上传导入、安全清洗与 SHA-256 指纹审计。
        </p>
      </header>
      <TemplateCenterPanel />
      <PolicyEditorPanel />
    </div>
  );
}
