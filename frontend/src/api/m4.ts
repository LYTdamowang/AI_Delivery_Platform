import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from './client';
import type { PolicyItem, PolicyLayer, TemplateItem } from '../types/m4';

export const m4Keys = {
  templates: ['assets', 'templates'] as const,
  policies: (layer?: string) => ['assets', 'policies', layer ?? 'all'] as const,
};

export function useTemplates() {
  return useQuery({
    queryKey: m4Keys.templates,
    queryFn: () => apiRequest<{ total: number; items: TemplateItem[] }>('/templates'),
  });
}

export function useImportTemplateZip() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (form: FormData) => {
      const res = await fetch('/api/v1/templates/import/zip', { method: 'POST', body: form });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? `HTTP ${res.status}`);
      return res.json() as Promise<TemplateItem>;
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: m4Keys.templates }),
  });
}

export function useImportTemplateLocal() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: { name: string; local_dir: string; project_kind: string; showcase_profile: string; tags: string[] }) =>
      apiRequest<TemplateItem>('/templates/import/local', { method: 'POST', body: JSON.stringify(payload) }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: m4Keys.templates }),
  });
}

export function useImportTemplateGit() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: { name: string; git_url: string; project_kind: string; showcase_profile: string; tags: string[] }) =>
      apiRequest<TemplateItem>('/templates/import/git', { method: 'POST', body: JSON.stringify(payload) }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: m4Keys.templates }),
  });
}

export function usePolicies(layer?: string) {
  return useQuery({
    queryKey: m4Keys.policies(layer),
    queryFn: () => apiRequest<{ total: number; items: PolicyItem[] }>(layer ? `/policies?layer=${layer}` : '/policies'),
  });
}

export function useCreatePolicy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: { layer: PolicyLayer; title: string; content_md: string; match_tags: string[]; priority: number }) =>
      apiRequest<PolicyItem>('/policies', { method: 'POST', body: JSON.stringify(payload) }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['assets', 'policies'] }),
  });
}

export function useUpdatePolicy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: number; is_enabled?: boolean; content_md?: string; title?: string }) =>
      apiRequest<PolicyItem>(`/policies/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['assets', 'policies'] }),
  });
}

export function useDeletePolicy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiRequest(`/policies/${id}`, { method: 'DELETE' }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['assets', 'policies'] }),
  });
}

export function useImportPolicyFile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (form: FormData) => {
      const res = await fetch('/api/v1/policies/import', { method: 'POST', body: form });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail ?? `HTTP ${res.status}`);
      return res.json();
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['assets', 'policies'] }),
  });
}
