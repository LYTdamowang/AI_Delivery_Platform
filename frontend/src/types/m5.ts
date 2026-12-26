export interface ExportBundleInfo {
  export_id: string;
  bundle_type: 'client' | 'audit';
  filename: string;
  file_count: number;
  size_bytes: number;
  files: string[];
}

export interface ExportResponse {
  project_id: number;
  bundle_type: string;
  bundles: ExportBundleInfo[];
}

export interface MetricsSummary {
  total_projects: number;
  completed_projects: number;
  total_tasks: number;
  completed_tasks: number;
  human_interventions: number;
  first_pass_rate: number;
  rework_count: number;
  template_reuse_rate: number;
  templates_available: number;
  avg_cycle_minutes: number;
  total_input_tokens: number;
  total_output_tokens: number;
  total_tokens: number;
  tokens_by_role: Record<string, { input: number; output: number; total: number }>;
}

export interface LocalGitTag {
  name: string;
  sha: string;
  created_at: string;
  subject: string;
}

export interface LocalGitCommit {
  sha: string;
  short_sha: string;
  author: string;
  committed_at: string;
  subject: string;
}

export interface LocalGitOverview {
  project_id: number;
  repo_abs_path: string;
  repo_rel_path: string;
  branch: string;
  head_sha: string;
  total_commits: number;
  is_clean: boolean;
  remote_git_url: string | null;
  tags: LocalGitTag[];
  commits: LocalGitCommit[];
}

export interface LocalCommitDiffPayload {
  project_id: number;
  sha: string;
  subject: string;
  files: Array<{
    path: string;
    change_type: string;
    scope_status: string;
    rows: Array<{
      type: 'hunk' | 'add' | 'del' | 'ctx';
      old_line: number | null;
      new_line: number | null;
      old_text: string;
      new_text: string;
    }>;
  }>;
}
