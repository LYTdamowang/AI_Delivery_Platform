import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from './client';
import type {
  CodexQuotaSummary,
  CodexSettings,
  CodexTestResult,
  DocumentToc,
  InboxItem,
  ProjectSummary,
  RunLogEntry,
} from '../types/m1';

export const m1Keys = {
  codexSettings: ['codex', 'settings'] as const,
  codexQuota: ['codex', 'quota'] as const,
  inbox: ['inbox', 'open'] as const,
  projects: ['projects', 'overview'] as const,
  projectToc: (id: number) => ['projects', id, 'toc'] as const,
  runLogs: (runId: number) => ['runs', runId, 'logs'] as const,
};

export function useCodexSettings() {
  return useQuery({
    queryKey: m1Keys.codexSettings,
    queryFn: () => apiRequest<CodexSettings>('/settings/codex'),
  });
}

export function useUpdateCodexSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: Partial<Pick<CodexSettings, 'executor' | 'cli_path' | 'approval_policy' | 'max_concurrency' | 'model_provider' | 'model'>>) =>
      apiRequest<CodexSettings>('/settings/codex', {
        method: 'PUT',
        body: JSON.stringify(payload),
      }),
    onSuccess: (next) => {
      qc.setQueryData(m1Keys.codexSettings, next);
    },
  });
}

export function useTestCodex() {
  return useMutation({
    mutationFn: (runPing: boolean) =>
      apiRequest<CodexTestResult>(`/settings/codex/test?run_ping=${runPing}`, { method: 'POST' }),
  });
}

export function useCodexQuota() {
  return useQuery({
    queryKey: m1Keys.codexQuota,
    queryFn: () => apiRequest<CodexQuotaSummary>('/settings/codex/quota'),
    retry: false,
  });
}

export function useInboxItems() {
  return useQuery({
    queryKey: m1Keys.inbox,
    queryFn: () => apiRequest<InboxItem[]>('/inbox?status=open'),
  });
}

export function useResolveInboxItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, decision, note }: { id: number; decision: string; note?: string }) =>
      apiRequest(`/inbox/${id}/resolve`, {
        method: 'POST',
        body: JSON.stringify({ decision, note: note ?? '' }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: m1Keys.inbox });
      void qc.invalidateQueries({ queryKey: m1Keys.projects });
    },
  });
}

export function useProjectsOverview() {
  return useQuery({
    queryKey: m1Keys.projects,
    queryFn: () => apiRequest<{ total: number; items: ProjectSummary[] }>('/projects/overview'),
  });
}

export function useCreateProject() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: { name: string; autonomy_mode: string; showcase_profile: string; requirement_text?: string }) =>
      apiRequest<ProjectSummary>('/projects', {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: m1Keys.projects });
    },
  });
}

export function useProjectTocs(projectId: number) {
  return useQuery({
    queryKey: m1Keys.projectToc(projectId),
    queryFn: () => apiRequest<{ project_id: number; documents: DocumentToc[] }>(`/projects/${projectId}/requirements/toc`),
    enabled: projectId > 0,
  });
}

export async function uploadRequirementFile(projectId: number, file: File) {
  const form = new FormData();
  form.append('file', file);
  const res = await fetch(`/api/v1/projects/${projectId}/requirements/upload`, {
    method: 'POST',
    body: form,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return res.json();
}

export function useTriggerProbeRun(projectId: number) {
  return useMutation({
    mutationFn: (payload: { prompt: string; phase: string; agent_role: string; executor_kind?: string }) =>
      apiRequest<{
        run_id: number;
        task_id: number;
        status: string;
        thread_id: string | null;
        output: string;
        error_message: string;
        context_manifest: Record<string, unknown>;
      }>(`/projects/${projectId}/probe-run`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
  });
}

export function useRunLogs(runId: number | null) {
  return useQuery({
    queryKey: m1Keys.runLogs(runId ?? 0),
    queryFn: () => apiRequest<{ run_id: number; total: number; entries: RunLogEntry[] }>(`/runs/${runId}/logs`),
    enabled: Boolean(runId),
  });
}
