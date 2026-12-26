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
