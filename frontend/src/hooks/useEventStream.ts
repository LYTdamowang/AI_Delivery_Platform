import { useEffect, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { m1Keys } from '../api/m1';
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
