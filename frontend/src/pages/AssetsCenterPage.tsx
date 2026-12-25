import { Layers } from 'lucide-react';

export default function AssetsCenterPage() {
  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-2xl font-bold tracking-tight">知识与资产中心</h1>
        <p className="text-sm text-slate-500 mt-1">
          项目模板安全导入（.zip / 本地目录 / Git URL / 优秀项目反哺）与五层 AI 约束规则管理将在 M4 阶段上线。
        </p>
      </header>
      <div className="bg-white border border-dashed border-slate-300 rounded-xl p-10 text-center text-slate-500 space-y-2">
        <Layers className="w-8 h-8 mx-auto text-slate-400" />
        <div className="text-sm font-medium text-slate-700">资产存储目录已就绪</div>
        <div className="text-xs">
          DATA_ROOT/assets/templates 与 DATA_ROOT/assets/policies 已完成物理隔离初始化。
        </div>
      </div>
    </div>
  );
}
