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

export interface CodexApiProfile {
  id: string;
  name: string;
  base_url: string;
  model: string;
  wire_api: string;
  has_api_key: boolean;
  api_key_masked: string;
  updated_at?: string | null;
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
  oauth_authenticated?: boolean;
  auth_mode?: 'chatgpt_oauth' | 'third_party_api' | string;
  connection_mode?: 'chatgpt_oauth' | 'custom_api' | string;
  effective_provider?: string;
  effective_model?: string;
  version: string;
  resolved_path: string;
  message: string;
}

export interface CodexSettings {
  executor: 'app_server' | 'exec' | string;
  cli_path: string;
  approval_policy: 'on-request' | 'untrusted' | 'never' | string;
  max_concurrency: number;
  connection_mode: 'chatgpt_oauth' | 'custom_api' | string;
  api_source: 'platform_profile' | 'codex_config' | string;
  active_profile_id: string;
  model_provider: string;
  model: string;
  status: CodexCliStatus;
  discovery?: CodexDiscovery;
  profiles?: CodexApiProfile[];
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
  item_type: 'clarification' | 'approval' | 'scope_conflict' | 'circuit_breaker' | 'final_acceptance' | string;
  status: string;
  title: string;
  payload: Record<string, unknown>;
  resolution: Record<string, unknown> | null;
  created_at: string | null;
}

export type ProjectComputedStatus =
  | 'running'
  | 'waiting_human'
  | 'failed'
  | 'paused'
  | 'completed'
  | 'idle';

export interface ProjectSummary {
  id: number;
  name: string;
  slug: string;
  lifecycle_status: string;
  computed_status?: ProjectComputedStatus;
  current_phase: string;
  autonomy_mode: string;
  showcase_profile: string;
  priority: number;
  repo_rel_path: string;
  task_count?: number;
  completed_task_count?: number;
  open_inbox_count?: number;
  artifact_count?: number;
  active_task_title?: string;
  active_agent_role?: string;
  total_tokens?: number;
  last_verification_status?: string;
  latest_activity_summary?: string;
  latest_activity_at?: string | null;
  error_summary?: string;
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
