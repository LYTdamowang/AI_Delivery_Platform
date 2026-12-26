import type { DagEdge, TaskNode, TaskStatus } from '../../types/m2';

interface Props {
  nodes: TaskNode[];
  edges: DagEdge[];
  selectedTaskId: number | null;
  onSelect: (taskId: number) => void;
}

const STATUS_STYLE: Record<TaskStatus, { fill: string; stroke: string; text: string; badge: string }> = {
  completed: { fill: '#ecfdf5', stroke: '#10b981', text: '#065f46', badge: '已完成' },
  running: { fill: '#eff6ff', stroke: '#2563eb', text: '#1d4ed8', badge: '执行中' },
  verifying: { fill: '#eef2ff', stroke: '#4f46e5', text: '#4338ca', badge: '校验中' },
  merging: { fill: '#eef2ff', stroke: '#4f46e5', text: '#4338ca', badge: '合并中' },
  awaiting_review: { fill: '#fffbeb', stroke: '#f59e0b', text: '#92400e', badge: '待评审' },
  waiting_approval: { fill: '#fffbeb', stroke: '#f59e0b', text: '#92400e', badge: '待审批' },
  blocked_quota: { fill: '#fff7ed', stroke: '#ea580c', text: '#9a3412', badge: '限流休眠' },
  failed: { fill: '#fff1f2', stroke: '#e11d48', text: '#be123c', badge: '失败' },
  paused: { fill: '#f1f5f9', stroke: '#64748b', text: '#334155', badge: '已暂停' },
  ready: { fill: '#f0f9ff', stroke: '#0284c7', text: '#075985', badge: '就绪' },
  pending: { fill: '#f8fafc', stroke: '#cbd5e1', text: '#475569', badge: '等待依赖' },
};

const NODE_W = 190;
const NODE_H = 68;
const GAP_X = 64;
const GAP_Y = 24;

function layoutDag(nodes: TaskNode[], edges: DagEdge[]) {
  const inMap = new Map<number, number[]>();
  nodes.forEach((n) => inMap.set(n.id, []));
  edges.forEach((e) => {
    const arr = inMap.get(e.to_id);
    if (arr) arr.push(e.from_id);
  });

  const depth = new Map<number, number>();
  const computeDepth = (id: number, seen = new Set<number>()): number => {
    if (depth.has(id)) return depth.get(id)!;
    if (seen.has(id)) return 0;
    seen.add(id);
    const deps = inMap.get(id) ?? [];
    const d = deps.length === 0 ? 0 : Math.max(...deps.map((x) => computeDepth(x, seen) + 1));
    depth.set(id, d);
    return d;
  };
  nodes.forEach((n) => computeDepth(n.id));

  const cols = new Map<number, TaskNode[]>();
  nodes.forEach((n) => {
    const d = depth.get(n.id) ?? 0;
    if (!cols.has(d)) cols.set(d, []);
    cols.get(d)!.push(n);
  });

  const pos = new Map<number, { x: number; y: number }>();
  let maxRows = 1;
  const colKeys = Array.from(cols.keys()).sort((a, b) => a - b);
  colKeys.forEach((cIdx) => {
    const group = cols.get(cIdx) ?? [];
    maxRows = Math.max(maxRows, group.length);
    group.forEach((n, rIdx) => {
      pos.set(n.id, {
        x: 24 + cIdx * (NODE_W + GAP_X),
        y: 24 + rIdx * (NODE_H + GAP_Y),
      });
    });
  });

  const width = Math.max(640, 48 + colKeys.length * NODE_W + Math.max(0, colKeys.length - 1) * GAP_X);
  const height = Math.max(140, 48 + maxRows * NODE_H + Math.max(0, maxRows - 1) * GAP_Y);
  return { pos, width, height };
}

export default function TaskDagFlow({ nodes, edges, selectedTaskId, onSelect }: Props) {
  if (nodes.length === 0) {
    return (
      <div className="bg-white border border-slate-200 rounded-xl p-6 text-sm text-slate-500 text-center">
        暂无 DAG 任务图，点击上方「自动推进」即可自动初始化 6 阶段任务并执行。
      </div>
    );
  }

  const { pos, width, height } = layoutDag(nodes, edges);

  return (
    <section className="bg-white border border-slate-200 rounded-xl p-4 space-y-2">
      <div className="flex items-center justify-between">
        <h3 className="font-semibold text-sm">任务拓扑 DAG（共 {nodes.length} 个任务，点击节点查看双栏 Diff）</h3>
        <span className="text-xs text-slate-500">已完成 {nodes.filter((n) => n.status === 'completed').length} / {nodes.length}</span>
      </div>
      <div className="overflow-x-auto border border-slate-100 rounded-lg bg-slate-50">
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className="block">
          <defs>
            <marker id="dag-arrow" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">
              <polygon points="0 0, 8 3, 0 6" fill="#94a3b8" />
            </marker>
          </defs>
          {edges.map((e) => {
            const p1 = pos.get(e.from_id);
            const p2 = pos.get(e.to_id);
            if (!p1 || !p2) return null;
            const x1 = p1.x + NODE_W;
            const y1 = p1.y + NODE_H / 2;
            const x2 = p2.x;
            const y2 = p2.y + NODE_H / 2;
            const cx = (x1 + x2) / 2;
            return (
              <path
                key={`${e.from_id}-${e.to_id}`}
                d={`M ${x1} ${y1} C ${cx} ${y1}, ${cx} ${y2}, ${x2} ${y2}`}
                fill="none"
                stroke="#94a3b8"
                strokeWidth={1.6}
                markerEnd="url(#dag-arrow)"
              />
            );
          })}
          {nodes.map((n) => {
            const p = pos.get(n.id);
            if (!p) return null;
            const st = STATUS_STYLE[n.status] ?? STATUS_STYLE.pending;
            const isSel = selectedTaskId === n.id;
            return (
              <g
                key={n.id}
                transform={`translate(${p.x}, ${p.y})`}
                onClick={() => onSelect(n.id)}
                style={{ cursor: 'pointer' }}
              >
                <rect
                  width={NODE_W}
                  height={NODE_H}
                  rx={10}
                  fill={st.fill}
                  stroke={isSel ? '#0f172a' : st.stroke}
                  strokeWidth={isSel ? 2.4 : 1.4}
                />
                <text x={12} y={20} fontSize={11} fontWeight={700} fill={st.text}>
                  {n.task_key} · {st.badge}
                </text>
                <text x={12} y={39} fontSize={11} fill="#0f172a">
                  {n.title.length > 14 ? `${n.title.slice(0, 14)}…` : n.title}
                </text>
                <text x={12} y={56} fontSize={10} fill="#64748b">
                  {n.phase} · {n.role}
                  {n.healed_scope.length > 0 ? ` · 愈合+${n.healed_scope.length}` : ''}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </section>
  );
}
