import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from './client';
import { m1Keys } from './m1';
import type { ProjectDagPayload, TaskDiffPayload } from '../types/m2';

export const m2Keys = {
  tasks: (projectId: number) => ['project', projectId, 'tasks'] as const,
  diff: (taskId: number) => ['task', taskId, 'diff'] as const,
};

export function useProjectDag(projectId: number) {
  return useQuery({
    queryKey: m2Keys.tasks(projectId),
    queryFn: () => apiRequest<ProjectDagPayload>(`/projects/${projectId}/tasks`),
    enabled: projectId > 0,
  });
}

export function useTaskDiff(taskId: number | null) {
  return useQuery({
    queryKey: m2Keys.diff(taskId ?? 0),
    queryFn: () => apiRequest<TaskDiffPayload>(`/tasks/${taskId}/diff`),
    enabled: Boolean(taskId && taskId > 0),
  });
}

export function useStartPipeline(projectId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (opts: { executor_kind?: string; run_until_idle?: boolean }) =>
      apiRequest<Record<string, unknown>>(
        `/projects/${projectId}/pipeline/start?run_until_idle=${opts.run_until_idle ? 'true' : 'false'}`,
        {
          method: 'POST',
          body: JSON.stringify({ executor_kind: opts.executor_kind }),
        },
      ),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: m2Keys.tasks(projectId) });
      void qc.invalidateQueries({ queryKey: m1Keys.projects });
      void qc.invalidateQueries({ queryKey: m1Keys.inbox });
    },
  });
}

export function usePausePipeline(projectId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiRequest(`/projects/${projectId}/pipeline/pause`, { method: 'POST' }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: m2Keys.tasks(projectId) });
      void qc.invalidateQueries({ queryKey: m1Keys.projects });
    },
  });
}

export function useRecoverPipeline(projectId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiRequest(`/projects/${projectId}/pipeline/recover`, { method: 'POST' }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: m2Keys.tasks(projectId) });
      void qc.invalidateQueries({ queryKey: m1Keys.inbox });
    },
  });
}

export function useCreateRevision(projectId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: { feedback: string; auto_run?: boolean; executor_kind?: string }) =>
      apiRequest(`/projects/${projectId}/revisions`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: m2Keys.tasks(projectId) });
    },
  });
}

export function useReviewTask(projectId: number, taskId: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (payload: { action: string; note?: string }) =>
      apiRequest(`/tasks/${taskId}/review`, {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: m2Keys.tasks(projectId) });
      void qc.invalidateQueries({ queryKey: m2Keys.diff(taskId) });
      void qc.invalidateQueries({ queryKey: m1Keys.inbox });
    },
  });
}

export function useSteerTask(taskId: number) {
  return useMutation({
    mutationFn: (instruction: string) =>
      apiRequest(`/tasks/${taskId}/steer`, {
        method: 'POST',
        body: JSON.stringify({ instruction }),
      }),
  });
}
