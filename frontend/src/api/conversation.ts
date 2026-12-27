import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from './client';
import { m1Keys } from './m1';
import { m2Keys } from './m2';
import type { MetricsSummary } from '../types/m5';
import type { PlatformEvent } from '../types/system';

export interface ConversationItem {
  id: string;
  run_id: number;
  task_id: number | null;
  task_key: string;
  role: string;
  type:
    | 'task_banner'
    | 'user_message'
    | 'agent_message'
    | 'reasoning'
    | 'command'
    | 'file_change'
    | 'mcp_call'
    | 'error'
    | string;
  title?: string;
  text?: string;
  command?: string;
  output?: string;
  exit_code?: number | null;
  status?: string;
  paths?: string[];
  ts?: string | null;
}

export interface ProjectConversationPayload {
  project_id: number;
  is_running: boolean;
  active_task: {
    id: number;
    task_key: string;
    title: string;
    role: string;
    phase: string;
  } | null;
  items: ConversationItem[];
  open_inbox: Array<{
    id: number;
    task_id: number | null;
    item_type: string;
    title: string;
    payload: Record<string, unknown>;
    created_at: string | null;
  }>;
}

export const convKeys = {
  conversation: (projectId: number) => ['project', projectId, 'conversation'] as const,
  metrics: (projectId: number) => ['project', projectId, 'metrics'] as const,
  events: (projectId: number) => ['project', projectId, 'events'] as const,
};

export function useProjectConversation(projectId: number) {
  return useQuery({
    queryKey: convKeys.conversation(projectId),
    queryFn: () => apiRequest<ProjectConversationPayload>(`/projects/${projectId}/conversation`),
    enabled: projectId > 0,
  });
}

export function useSendProjectChat(projectId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (message: string) =>
      apiRequest<{ mode: string; ok?: boolean }>(`/projects/${projectId}/chat`, {
        method: 'POST',
        body: JSON.stringify({ message }),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: convKeys.conversation(projectId) });
      void qc.invalidateQueries({ queryKey: m2Keys.tasks(projectId) });
      void qc.invalidateQueries({ queryKey: m1Keys.inbox });
      void qc.invalidateQueries({ queryKey: m1Keys.projects });
    },
  });
}

export function useProjectMetrics(projectId: number) {
  return useQuery({
    queryKey: convKeys.metrics(projectId),
    queryFn: () => apiRequest<MetricsSummary & { project_id: number }>(`/projects/${projectId}/metrics`),
    enabled: projectId > 0,
  });
}

export function useProjectEvents(projectId: number, limit = 30) {
  return useQuery({
    queryKey: convKeys.events(projectId),
    queryFn: () => apiRequest<PlatformEvent[]>(`/events/recent?project_id=${projectId}&limit=${limit}`),
    enabled: projectId > 0,
  });
}
