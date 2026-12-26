export type TaskStatus =
  | 'pending'
  | 'ready'
  | 'running'
  | 'waiting_approval'
  | 'blocked_quota'
  | 'verifying'
  | 'awaiting_review'
  | 'merging'
  | 'completed'
  | 'failed'
  | 'paused';

export interface TaskNode {
  id: number;
  task_key: string;
  phase: string;
  role: string;
  title: string;
  status: TaskStatus;
  priority: number;
  depends_on_ids: number[];
  files_scope: string[];
  healed_scope: string[];
  ac_refs: string[];
  requires_review: boolean;
  parent_revision_of: string | null;
  branch_name: string | null;
  merged_commit_sha: string | null;
  retry_count: number;
  qa_round: number;
  reject_reason: string | null;
  wake_at: string | null;
}

export interface DagEdge {
  from_id: number;
  to_id: number;
}

export interface ProjectDagPayload {
  project_id: number;
  nodes: TaskNode[];
  edges: DagEdge[];
}

export interface DiffRow {
  type: 'hunk' | 'add' | 'del' | 'ctx';
  old_line: number | null;
  new_line: number | null;
  old_text: string;
  new_text: string;
}

export interface DiffFileEntry {
  path: string;
  change_type: string;
  scope_status: 'declared_scope' | 'healed_scope' | 'out_of_scope';
  rows: DiffRow[];
}

export interface TaskDiffPayload {
  task_id: number;
  task_key: string;
  base_ref: string;
  worktree_alive: boolean;
  files_scope: string[];
  healed_scope: string[];
  out_of_scope_files: string[];
  files: DiffFileEntry[];
}
