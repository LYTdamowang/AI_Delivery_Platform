import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { m1Keys } from '../api/m1';
import { m2Keys } from '../api/m2';
import { m5Keys } from '../api/m5';
import { systemKeys } from '../api/system';
import type { PlatformEvent } from '../types/system';

export type StreamState = 'connecting' | 'connected' | 'disconnected';

export function useEventStream(projectId?: number) {
  const qc = useQueryClient();
  const [state, setState] = useState<StreamState>('connecting');
  const [events, setEvents] = useState<PlatformEvent[]>([]);
  const lastIdRef = useRef(0);

  useEffect(() => {
    setState('connecting');
    const query =
      projectId != null
        ? `?project_id=${projectId}&after_id=${lastIdRef.current}`
        : `?after_id=${lastIdRef.current}`;
    const es = new EventSource(`/api/v1/stream/events${query}`);

    es.onopen = () => setState('connected');
    es.onerror = () => setState('disconnected');

    es.onmessage = (msg) => {
      try {
        const ev = JSON.parse(msg.data) as PlatformEvent;
        if (ev.id > lastIdRef.current) lastIdRef.current = ev.id;
        setState('connected');
        setEvents((prev) =>
          prev.some((x) => x.id === ev.id) ? prev : [ev, ...prev].slice(0, 60),
        );
        if (ev.event_type.startsWith('storage.')) {
          void qc.invalidateQueries({ queryKey: systemKeys.storage });
          void qc.invalidateQueries({ queryKey: systemKeys.health });
        } else if (ev.event_type.startsWith('system.')) {
          void qc.invalidateQueries({ queryKey: systemKeys.health });
        } else if (ev.event_type.startsWith('inbox.') || ev.event_type.startsWith('approval.')) {
          void qc.invalidateQueries({ queryKey: m1Keys.inbox });
        } else if (ev.event_type.startsWith('project.') || ev.event_type.startsWith('requirement.')) {
          void qc.invalidateQueries({ queryKey: m1Keys.projects });
          if (ev.project_id) {
            void qc.invalidateQueries({ queryKey: m1Keys.projectToc(ev.project_id) });
            void qc.invalidateQueries({ queryKey: ['project', ev.project_id, 'detail'] });
          }
        } else if (
          ev.event_type.startsWith('task.') ||
          ev.event_type.startsWith('pipeline.') ||
          ev.event_type.startsWith('scope.') ||
          ev.event_type.startsWith('merge.') ||
          ev.event_type.startsWith('revision.')
        ) {
          void qc.invalidateQueries({ queryKey: m1Keys.projects });
          void qc.invalidateQueries({ queryKey: m1Keys.inbox });
          if (ev.project_id) {
            void qc.invalidateQueries({ queryKey: m2Keys.tasks(ev.project_id) });
            void qc.invalidateQueries({ queryKey: ['project', ev.project_id, 'detail'] });
            if (ev.event_type === 'task.merged') {
              void qc.invalidateQueries({ queryKey: m5Keys.localGit(ev.project_id) });
            }
          }
          if (ev.task_id) {
            void qc.invalidateQueries({ queryKey: m2Keys.diff(ev.task_id) });
          }
        } else if (
          ev.event_type.startsWith('verification.') ||
          ev.event_type.startsWith('qa.') ||
          ev.event_type.startsWith('stage.') ||
          ev.event_type.startsWith('artifact.') ||
          ev.event_type.startsWith('circuit_breaker.') ||
          ev.event_type === 'git.pushed'
        ) {
          void qc.invalidateQueries({ queryKey: m1Keys.inbox });
          if (ev.project_id) {
            void qc.invalidateQueries({ queryKey: ['project', ev.project_id, 'artifacts'] });
            void qc.invalidateQueries({ queryKey: ['project', ev.project_id, 'verifications'] });
            if (ev.event_type === 'stage.sealed' || ev.event_type === 'git.pushed') {
              void qc.invalidateQueries({ queryKey: m5Keys.localGit(ev.project_id) });
            }
          }
        }
      } catch {
        /* 忽略心跳或非 JSON 帧 */
      }
    };

    return () => {
      es.close();
    };
  }, [projectId, qc]);

  return { state, events };
}
