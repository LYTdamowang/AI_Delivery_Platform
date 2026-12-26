import { useMutation, useQuery } from '@tanstack/react-query';
import { apiRequest } from './client';
import type { ExportResponse, LocalCommitDiffPayload, LocalGitOverview, MetricsSummary } from '../types/m5';

export const m5Keys = {
  localGit: (projectId: number) => ['project', projectId, 'local-git'] as const,
  commitDiff: (projectId: number, sha: string) => ['project', projectId, 'commit-diff', sha] as const,
};

export function useGlobalMetrics() {
  return useQuery({
    queryKey: ['metrics', 'summary'],
    queryFn: () => apiRequest<MetricsSummary>('/metrics/summary'),
  });
}

export function useExportBundles(projectId: number) {
  return useMutation({
    mutationFn: (bundle_type: 'client' | 'audit' | 'both') =>
      apiRequest<ExportResponse>(`/projects/${projectId}/exports`, {
        method: 'POST',
        body: JSON.stringify({ bundle_type }),
      }),
  });
}

export function useBindRemoteGit(projectId: number) {
  return useMutation({
    mutationFn: (remote_url: string) =>
      apiRequest(`/projects/${projectId}/remote-git`, {
        method: 'PUT',
        body: JSON.stringify({ remote_url }),
      }),
  });
}

export function usePushRemoteGit(projectId: number) {
  return useMutation({
    mutationFn: (payload: { branch: string; force: boolean }) =>
      apiRequest(`/projects/${projectId}/remote-git/push`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
  });
}

export function useLocalGitOverview(projectId: number) {
  return useQuery({
    queryKey: m5Keys.localGit(projectId),
    queryFn: () => apiRequest<LocalGitOverview>(`/projects/${projectId}/local-git`),
    enabled: projectId > 0,
  });
}

export function useLocalCommitDiff(projectId: number, sha: string | null) {
  return useQuery({
    queryKey: m5Keys.commitDiff(projectId, sha ?? ''),
    queryFn: () => apiRequest<LocalCommitDiffPayload>(`/projects/${projectId}/local-git/commits/${sha}/diff`),
    enabled: Boolean(projectId > 0 && sha),
  });
}
