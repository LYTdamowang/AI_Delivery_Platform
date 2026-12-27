import { ChangeEvent, FormEvent, useEffect, useRef, useState } from 'react';
import {
  AlertCircle, Bot, ChevronDown, ChevronRight,
  Paperclip, Send, ShieldAlert, Terminal, User,
} from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { useProjectConversation, useSendProjectChat, type ConversationItem } from '../../api/conversation';
import { m1Keys, uploadRequirementFile, useResolveInboxItem } from '../../api/m1';
import type { LiveStreamItem } from '../../hooks/useEventStream';

interface Props {
  projectId: number;
  liveDeltas: LiveStreamItem[];
}

function CommandBlock({ item }: { item: ConversationItem }) {
  const [open, setOpen] = useState(item.status === 'running' || (item.exit_code != null && item.exit_code !== 0));
  const ok = item.exit_code === 0;
  return (
    <div className="codex-cmd-card">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-2 text-left text-slate-100"
      >
        {open ? <ChevronDown className="w-3.5 h-3.5 shrink-0 text-slate-400" /> : <ChevronRight className="w-3.5 h-3.5 shrink-0 text-slate-400" />}
        <Terminal className="w-3.5 h-3.5 shrink-0 text-emerald-400" />
        <span className="truncate flex-1">{item.command || item.text}</span>
        {item.exit_code != null ? (
          <span className={`text-[10px] px-1.5 py-0.5 rounded ${ok ? 'bg-emerald-900 text-emerald-300' : 'bg-rose-900 text-rose-300'}`}>
            exit {item.exit_code}
          </span>
        ) : (
          <span className="text-[10px] text-blue-300">执行中</span>
        )}
      </button>
      {open && item.output && <pre className="codex-cmd-out">{item.output}</pre>}
    </div>
  );
}

function ReasoningBlock({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs text-slate-600">
      <button type="button" onClick={() => setOpen((v) => !v)} className="flex items-center gap-1.5 font-medium text-slate-700">
        {open ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
        <span>思考过程</span>
      </button>
      {open && <div className="mt-1.5 whitespace-pre-wrap text-slate-500">{text}</div>}
    </div>
  );
}

export default function ProjectCodexConsole({ projectId, liveDeltas }: Props) {
  const qc = useQueryClient();
  const { data: conv } = useProjectConversation(projectId);
  const sendMut = useSendProjectChat(projectId);
  const resolveMut = useResolveInboxItem();
  const [input, setInput] = useState('');
  const [uploadNotice, setUploadNotice] = useState('');
  const [sendHint, setSendHint] = useState('');
  const endRef = useRef<HTMLDivElement | null>(null);

  const items = conv?.items ?? [];
  const openInbox = conv?.open_inbox ?? [];
  const isRunning = Boolean(conv?.is_running);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [items.length, liveDeltas.length, openInbox.length]);

  const onSend = async (e: FormEvent) => {
    e.preventDefault();
    const txt = input.trim();
    if (!txt) return;
    setInput('');
    setSendHint('');
    try {
      const res = await sendMut.mutateAsync(txt);
      const map: Record<string, string> = {
        answered_clarification: '已回复 Agent 提问并继续执行',
        steered_live: '已实时插话发送给当前 Codex 回合',
        ingested_and_started: '已作为需求摄入并启动 Codex 自动交付',
        revision_started: '已派生增量返修任务并启动执行',
        resumed_with_instruction: '已附带你的指示恢复执行',
      };
      setSendHint(map[res.mode] ?? '指令已发送');
    } catch (ex) {
      setSendHint(ex instanceof Error ? `发送失败：${ex.message}` : '发送失败');
    }
  };

  const onUpload = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadNotice('');
    try {
      const res = await uploadRequirementFile(projectId, file);
      setUploadNotice(`已上传需求文档：${file.name}（${res.total_chars} 字）`);
      void qc.invalidateQueries({ queryKey: m1Keys.projectToc(projectId) });
    } catch (ex) {
      setUploadNotice(ex instanceof Error ? `上传失败：${ex.message}` : '上传失败');
    } finally {
      e.target.value = '';
    }
  };

  const placeholder = openInbox.some((i) => i.item_type === 'clarification')
    ? '直接回复上方 Agent 提问，按回车继续…'
    : isRunning
      ? '随时插话纠偏当前 Codex 回合（turn/steer）…'
      : items.length === 0
        ? '直接输入项目需求并发送，Codex 将自动启动分析与开发…'
        : '继续向 Codex 发送新指示、排查要求或增量返修需求…';

  return (
    <div className="codex-console-shell">
      <div className="px-4 py-2.5 border-b border-slate-200 bg-white flex items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2 min-w-0">
          <Bot className="w-4 h-4 text-slate-800 shrink-0" />
          <span className="font-semibold text-slate-900 truncate">
            {conv?.active_task ? `正在执行：${conv.active_task.title}` : 'Codex 实时对话与执行终端'}
          </span>
        </div>
        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full border text-[11px] whitespace-nowrap ${isRunning ? 'bg-blue-50 text-blue-700 border-blue-200' : 'bg-slate-50 text-slate-600 border-slate-200'}`}>
          {isRunning && <span className="codex-pulse" />}
          <span>{isRunning ? '实时输出中' : '等待指令'}</span>
        </span>
      </div>

      <div className="codex-console-feed">
        {items.length === 0 && liveDeltas.length === 0 && openInbox.length === 0 && (
          <div className="text-center text-xs text-slate-500 py-12 space-y-2">
            <Bot className="w-8 h-8 mx-auto text-slate-300" />
            <div className="font-medium text-slate-700">尚未启动 Codex 会话</div>
            <p>在下方输入框描述你的需求（或点击曲别针上传需求文档），平台将拉起 Codex 并在本窗口实时展示思考、命令、文件改动与结果。</p>
          </div>
        )}

        {items.map((it) => {
          if (it.type === 'task_banner') {
            return <div key={it.id} className="text-center text-[11px] text-slate-500 py-1"><span className="px-2.5 py-0.5 rounded-full bg-slate-200/70 font-medium">{it.title}</span></div>;
          }
          if (it.type === 'user_message') {
            return <div key={it.id} className="flex justify-end"><div className="bg-slate-900 text-white rounded-xl px-3.5 py-2.5 text-xs max-w-md whitespace-pre-wrap flex items-start gap-2"><User className="w-3.5 h-3.5 mt-0.5 shrink-0 text-slate-300" /><span>{it.text}</span></div></div>;
          }
          if (it.type === 'agent_message') {
            return <div key={it.id} className="bg-white border border-slate-200 rounded-xl px-4 py-3 text-sm text-slate-900 whitespace-pre-wrap shadow-sm"><div className="text-[11px] font-medium text-slate-500 mb-1 flex items-center gap-1.5"><Bot className="w-3.5 h-3.5" /><span>Codex · {it.role}</span></div>{it.text}</div>;
          }
          if (it.type === 'reasoning') return <ReasoningBlock key={it.id} text={it.text ?? ''} />;
          if (it.type === 'command') return <CommandBlock key={it.id} item={it} />;
          if (it.type === 'file_change') {
            return <div key={it.id} className="text-xs px-3 py-1.5 rounded-lg bg-indigo-50 border border-indigo-200 text-indigo-700 font-mono">{it.text}</div>;
          }
          if (it.type === 'mcp_call') {
            return <div key={it.id} className="text-[11px] px-3 py-1 rounded-md bg-slate-100 border border-slate-200 text-slate-600 font-mono">{it.text}</div>;
          }
          if (it.type === 'error') {
            return (
              <div key={it.id} className="text-xs px-3 py-2 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 flex items-start gap-2 whitespace-pre-wrap">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{it.text}</span>
              </div>
            );
          }
          return null;
        })}

        {liveDeltas.map((d) =>
          d.kind === 'command_output' ? (
            <pre key={d.key} className="codex-cmd-card codex-cmd-out">{d.text}</pre>
          ) : d.kind === 'reasoning' ? (
            <div key={d.key} className="rounded-lg border border-blue-200 bg-blue-50/70 px-3 py-2 text-xs text-blue-800 whitespace-pre-wrap">
              <strong>思考中：</strong>{d.text}
            </div>
          ) : (
            <div key={d.key} className="bg-white border border-blue-200 rounded-xl px-4 py-3 text-sm text-slate-900 whitespace-pre-wrap shadow-sm">
              <div className="text-[11px] font-medium text-blue-600 mb-1 flex items-center gap-1.5">
                <span className="codex-pulse" />
                <span>Codex 实时回复中…</span>
              </div>
              {d.text}
            </div>
          ),
        )}

        {openInbox.map((box) => (
          <div key={box.id} className="bg-amber-50 border border-amber-300 rounded-xl p-3.5 space-y-2 text-xs">
            <div className="flex items-center gap-1.5 font-semibold text-amber-800">
              <ShieldAlert className="w-4 h-4 shrink-0" />
              <span>{box.title}</span>
            </div>
            {box.item_type === 'approval' && (
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => resolveMut.mutate({ id: box.id, decision: 'accept' })}
                  className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-medium hover:bg-emerald-700"
                >
                  批准执行并继续
                </button>
                <button
                  type="button"
                  onClick={() => resolveMut.mutate({ id: box.id, decision: 'decline' })}
                  className="px-3 py-1.5 rounded-lg bg-rose-600 text-white font-medium hover:bg-rose-700"
                >
                  拒绝
                </button>
              </div>
            )}
            {box.item_type === 'final_acceptance' && (
              <button
                type="button"
                onClick={() => resolveMut.mutate({ id: box.id, decision: 'approve' })}
                className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-medium hover:bg-emerald-700"
              >
                终验通过并归档
              </button>
            )}
            {box.item_type === 'clarification' && (
              <div className="text-amber-800">请直接在下方输入框输入你的答复并发送，Codex 将自动继续。</div>
            )}
          </div>
        ))}
        <div ref={endRef} />
      </div>

      <form onSubmit={(e) => void onSend(e)} className="codex-composer space-y-2">
        {(uploadNotice || sendHint) && (
          <div className="text-[11px] text-slate-600 px-1">{uploadNotice || sendHint}</div>
        )}
        <div className="flex items-end gap-2">
          <label
            className="p-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 cursor-pointer shrink-0"
            title="上传需求文档（md/txt/docx/pdf/xlsx）"
          >
            <Paperclip className="w-4 h-4 text-slate-600" />
            <input type="file" className="hidden" onChange={(e) => void onUpload(e)} />
          </label>
          <textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                void onSend(e);
              }
            }}
            rows={2}
            placeholder={placeholder}
            className="flex-1 min-w-0 px-3 py-2 text-xs border border-slate-300 rounded-lg bg-white"
          />
          <button
            type="submit"
            disabled={sendMut.isPending || !input.trim()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-medium rounded-lg bg-slate-900 text-white hover:bg-slate-800 disabled:bg-slate-300 whitespace-nowrap shrink-0"
          >
            <Send className="w-3.5 h-3.5" />
            <span>发送</span>
          </button>
        </div>
      </form>
    </div>
  );
}
