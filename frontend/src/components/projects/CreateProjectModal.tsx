import { ChangeEvent, FormEvent, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Upload, X } from 'lucide-react';
import { uploadRequirementFile, useCreateProject } from '../../api/m1';
import { apiRequest } from '../../api/client';

interface Props {
  open: boolean;
  onClose: () => void;
}

export default function CreateProjectModal({ open, onClose }: Props) {
  const navigate = useNavigate();
  const createMut = useCreateProject();
  const [name, setName] = useState('');
  const [profile, setProfile] = useState('web_app');
  const [reqText, setReqText] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [autoStart, setAutoStart] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [err, setErr] = useState('');

  if (!open) return null;

  const onFile = (e: ChangeEvent<HTMLInputElement>) => {
    const picked = e.target.files?.[0] ?? null;
    setFile(picked);
  };

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setSubmitting(true);
    setErr('');
    try {
      const created = await createMut.mutateAsync({
        name: name.trim(),
        autonomy_mode: 'auto_pilot',
        showcase_profile: profile,
        requirement_text: reqText.trim(),
      });
      if (file) {
        await uploadRequirementFile(created.id, file);
      }
      if (autoStart) {
        await apiRequest(`/projects/${created.id}/pipeline/start?run_until_idle=false`, {
          method: 'POST',
          body: JSON.stringify({}),
        });
      }
      setName('');
      setReqText('');
      setFile(null);
      onClose();
      navigate(`/projects/${created.id}`);
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : '创建失败');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card space-y-5" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-lg font-semibold text-slate-900">新建受管项目</h2>
            <p className="text-xs text-slate-500 mt-0.5">创建隔离 Git 仓库，可附带需求直接启动 Codex 自主交付。</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-900 hover:bg-slate-100"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={(e) => void onSubmit(e)} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <label className="text-xs space-y-1">
              <span className="font-medium text-slate-700">项目名称 *</span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如：客户订单管理系统"
                required
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white"
              />
            </label>
            <label className="text-xs space-y-1">
              <span className="font-medium text-slate-700">交付形态</span>
              <select
                value={profile}
                onChange={(e) => setProfile(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white"
              >
                <option value="web_app">Web 应用（含交互原型）</option>
                <option value="mobile_app">移动应用（含界面原型）</option>
                <option value="backend_api">后端 API 服务</option>
                <option value="cli_or_agent">CLI 工具 / Agent</option>
              </select>
            </label>
          </div>

          <label className="text-xs space-y-1 block">
            <span className="font-medium text-slate-700">需求描述（可选，也可进入项目后直接对话输入）</span>
            <textarea
              value={reqText}
              onChange={(e) => setReqText(e.target.value)}
              rows={4}
              placeholder="简要描述要实现的核心功能、技术偏好或验收标准…"
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white"
            />
          </label>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50 cursor-pointer">
              <Upload className="w-3.5 h-3.5" />
              <span>{file ? `已选：${file.name}` : '附带需求文件（md/docx/pdf/xlsx）'}</span>
              <input type="file" className="hidden" onChange={onFile} />
            </label>
            {file && (
              <button type="button" onClick={() => setFile(null)} className="text-xs text-slate-500 hover:text-rose-600">
                移除附件
              </button>
            )}
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={autoStart}
              onChange={(e) => setAutoStart(e.target.checked)}
            />
            <span>创建后立即启动 Codex 自动交付流水线（后台运行，实时查看输出）</span>
          </label>

          {err && (
            <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-2">
              {err}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-xs font-medium rounded-lg border border-slate-300 bg-white hover:bg-slate-50"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={submitting || !name.trim()}
              className="px-4 py-2 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 disabled:bg-slate-300"
            >
              {submitting ? '正在创建…' : autoStart ? '创建并启动' : '创建项目'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
