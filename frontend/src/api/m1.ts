import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from './client';
import type {
  CodexApiProfile,
  CodexQuotaSummary,
  CodexSettings,
  CodexTestResult,
  DocumentToc,
  InboxItem,
  ProjectSummary,
} from '../types/m1';

export const m1Keys = {
  codexSettings: ['codex', 'settings'] as const,
  codexQuota: ['codex', 'quota'] as const,
  inbox: ['inbox', 'open'] as const,
  projects: ['projects', 'overview'] as const,
  projectToc: (id: number) => ['projects', id, 'toc'] as const,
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
    mutationFn: (
      payload: Partial<
        Pick<
          CodexSettings,
          | 'executor'
          | 'cli_path'
          | 'approval_policy'
          | 'max_concurrency'
          | 'connection_mode'
          | 'api_source'
          | 'active_profile_id'
          | 'model_provider'
          | 'model'
        >
      >,
    ) =>
      apiRequest<CodexSettings>('/settings/codex', {
        method: 'PUT',
        body: JSON.stringify(payload),
      }),
    onSuccess: (next) => {
      qc.setQueryData(m1Keys.codexSettings, next);
      void qc.invalidateQueries({ queryKey: m1Keys.codexQuota });
    },
  });
}

export function useSaveApiProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      id?: string;
      name: string;
      base_url: string;
      api_key?: string;
      model: string;
      activate?: boolean;
    }) =>
      apiRequest<{ profile: CodexApiProfile; settings: CodexSettings }>('/settings/codex/profiles', {
        method: 'POST',
        body: JSON.stringify({ ...payload, wire_api: 'responses' }),
      }),
    onSuccess: (res) => {
      qc.setQueryData(m1Keys.codexSettings, res.settings);
      void qc.invalidateQueries({ queryKey: m1Keys.codexQuota });
    },
  });
}

export function useDeleteApiProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (profileId: string) =>
      apiRequest<{ deleted: boolean; settings: CodexSettings }>(`/settings/codex/profiles/${encodeURIComponent(profileId)}`, {
        method: 'DELETE',
      }),
    onSuccess: (res) => {
      qc.setQueryData(m1Keys.codexSettings, res.settings);
    },
  });
}

export function useStartOAuthLogin() {
  return useMutation({
    mutationFn: () =>
      apiRequest<{ ok: boolean; auth_url: string; login_id: string; error: string }>('/settings/codex/oauth/login', {
        method: 'POST',
      }),
  });
}

export function useOAuthLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      apiRequest<{ ok: boolean; error: string; settings: CodexSettings }>('/settings/codex/oauth/logout', {
        method: 'POST',
      }),
    onSuccess: (res) => {
      qc.setQueryData(m1Keys.codexSettings, res.settings);
      void qc.invalidateQueries({ queryKey: m1Keys.codexQuota });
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
    mutationFn: ({
      id,
      decision,
      note,
      answers,
    }: {
      id: number;
      decision: string;
      note?: string;
      answers?: Record<string, unknown>;
    }) =>
      apiRequest(`/inbox/${id}/resolve`, {
        method: 'POST',
        body: JSON.stringify({ decision, note: note ?? '', answers: answers ?? {} }),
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
    mutationFn: (payload: {
      name: string;
      autonomy_mode: string;
      showcase_profile: string;
      requirement_text?: string;
    }) =>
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
    queryFn: () =>
      apiRequest<{ project_id: number; documents: DocumentToc[] }>(
        `/projects/${projectId}/requirements/toc`,
      ),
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
