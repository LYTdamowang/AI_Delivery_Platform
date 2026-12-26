export interface CodexProviderInfo {
  id: string;
  name: string;
  base_url: string;
  wire_api: string;
  env_key: string;
  env_key_present: boolean;
  is_builtin: boolean;
}

export interface CodexProfileInfo {
  name: string;
  model: string;
  model_provider: string;
}

export interface CodexDiscovery {
  config_path: string;
  exists: boolean;
  default_model: string;
  default_provider: string;
  providers: CodexProviderInfo[];
  profiles: CodexProfileInfo[];
  sample_toml: string;
  parse_error?: string;
}

export interface CodexCliStatus {
  installed: boolean;
  authenticated: boolean;
  auth_mode?: 'chatgpt_oauth' | 'third_party_api' | string;
  effective_provider?: string;
  effective_model?: string;
  version: string;
  resolved_path: string;
  message: string;
}

export interface CodexSettings {
  executor: 'app_server' | 'exec' | 'mock' | string;
  cli_path: string;
  approval_policy: 'on-request' | 'untrusted' | 'never' | string;
  max_concurrency: number;
  model_provider: string;
  model: string;
  status: CodexCliStatus;
  discovery?: CodexDiscovery;
}

export interface CodexTestResult {
  ok: boolean;
  status: CodexCliStatus;
  reply: string;
  error: string;
  rate_limits: unknown;
}

export interface QuotaBucket {
  runs: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}

export interface CodexQuotaSummary {
  active_runs: number;
  max_concurrency: number;
  live_rate_limits: { available: boolean; mode?: string; provider?: string; model?: string; message: string; data: unknown };
  today: QuotaBucket;
  last_7d: QuotaBucket;
  total: QuotaBucket;
  quota_hits: { id: number; project_name: string; summary: string; created_at: string | null }[];
}

export interface InboxItem {
  id: number;
  project_id: number;
  task_id: number | null;
  agent_run_id: number | null;
  item_type: 'clarification' | 'approval' | 'circuit_breaker' | 'final_acceptance' | string;
  status: string;
  title: string;
  payload: Record<string, unknown>;
  resolution: Record<string, unknown> | null;
  created_at: string | null;
}

export interface ProjectSummary {
  id: number;
  name: string;
  slug: string;
  lifecycle_status: string;
  current_phase: string;
  autonomy_mode: string;
  showcase_profile: string;
  priority: number;
  repo_rel_path: string;
  task_count?: number;
  open_inbox_count?: number;
  artifact_count?: number;
  created_at: string | null;
}

export interface TocSection {
  section_id: string;
  level: number;
  title: string;
  start_line: number;
  end_line: number;
  char_count: number;
}

export interface DocumentToc {
  doc_id: string;
  title: string;
  source_rel_path: string;
  total_lines: number;
  total_chars: number;
  sections: TocSection[];
}

export interface RunLogEntry {
  ts?: string;
  level?: string;
  kind?: string;
  message?: string;
  details?: Record<string, unknown>;
}
