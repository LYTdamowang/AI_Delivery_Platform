import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

interface Props {
  content: string;
  title?: string;
}

export default function MarkdownMermaidViewer({ content, title }: Props) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
      {title && <h3 className="font-semibold text-sm border-b border-slate-100 pb-2">{title}</h3>}
      <div className="markdown-body text-sm text-slate-800">
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
      </div>
    </div>
  );
}
