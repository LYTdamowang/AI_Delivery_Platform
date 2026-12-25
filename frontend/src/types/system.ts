export interface DiskUsage {
  total_bytes: number;
  used_bytes: number;
  free_bytes: number;
}

export interface StorageStatus {
  data_root: string;
  source: 'env' | 'bootstrap' | 'default' | string;
  bootstrap_file: string;
  platform_repo_root: string;
  locked_by_running_tasks: boolean;
  disk: DiskUsage;
  directories: Record<string, boolean>;
}

export interface ToolProbe {
  tool: string;
  available: boolean;
  version: string;
  resolved_path: string;
  guidance: string;
}

export interface EnvironmentReport {
  os_name: string;
  os_release: string;
  platform_tag: string;
  tools: ToolProbe[];
}

export interface HealthStatus {
  status: string;
  service: string;
  version: string;
  port: number;
  data_root: string;
  active_processes: number;
}

export interface PlatformEvent {
  id: number;
  project_id: number | null;
  task_id: number | null;
  agent_run_id: number | null;
  event_type: string;
  severity: 'debug' | 'info' | 'warning' | 'error' | 'critical' | string;
  actor: string;
  summary: string;
  why_reason: string;
  next_action: string;
  details: Record<string, unknown>;
  created_at: string;
}
