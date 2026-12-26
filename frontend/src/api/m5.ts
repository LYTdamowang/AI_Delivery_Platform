import { useMutation, useQuery } from '@tanstack/react-query';
import { apiRequest } from './client';
import type { ExportResponse, MetricsSummary } from '../types/m5';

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
