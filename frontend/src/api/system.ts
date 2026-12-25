import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from './client';
import type {
  EnvironmentReport,
  HealthStatus,
  PlatformEvent,
  StorageStatus,
} from '../types/system';

export const systemKeys = {
  health: ['system', 'health'] as const,
  storage: ['system', 'storage'] as const,
  environment: ['system', 'environment'] as const,
  events: ['events', 'global'] as const,
};

export function useHealth() {
  return useQuery({
    queryKey: systemKeys.health,
    queryFn: () => apiRequest<HealthStatus>('/health'),
    refetchInterval: 30_000,
  });
}

export function useStorageStatus() {
  return useQuery({
    queryKey: systemKeys.storage,
    queryFn: () => apiRequest<StorageStatus>('/system/storage'),
  });
}

export function useSwitchStorage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: { data_root: string; migrate_existing: boolean }) =>
      apiRequest<StorageStatus>('/system/storage', {
        method: 'PUT',
        body: JSON.stringify(payload),
      }),
    onSuccess: (next) => {
      qc.setQueryData(systemKeys.storage, next);
      void qc.invalidateQueries({ queryKey: systemKeys.health });
      void qc.invalidateQueries({ queryKey: systemKeys.events });
    },
  });
}

export function useEnvironmentReport() {
  return useQuery({
    queryKey: systemKeys.environment,
    queryFn: () => apiRequest<EnvironmentReport>('/system/environment'),
  });
}

export function useRecentEvents(limit = 30) {
  return useQuery({
    queryKey: [...systemKeys.events, limit],
    queryFn: () => apiRequest<PlatformEvent[]>(`/events?limit=${limit}`),
  });
}
