'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import type { QagApiClient } from '@qag/api-contracts/client';
import type { ProjectEvent } from '@qag/event-schemas';
import type { EntityId } from '@qag/shared-types';
import { QagStreamClient, type StreamConnectionStatus } from '@qag/stream-client';
import {
  computeGraphLayout,
  reduceEventLog,
  reduceTimeline,
  resolveMotionConfig,
  type ReactFlowGraphView,
  type TimelineEntry,
} from '@qag/agent-visualization';

export interface ProjectStreamResult {
  status: StreamConnectionStatus;
  statusDetail: string;
  events: ProjectEvent[];
  lastEventId: string | null;
  timeline: TimelineEntry[];
  graphView: ReactFlowGraphView;
  pollingFallbackActive: boolean;
  refreshNow: () => Promise<void>;
}

export function useProjectStream(opts: {
  projectId: EntityId | null;
  client: QagApiClient;
  enabled: boolean;
  pollIntervalMs?: number;
  onEventReceived?: (event: ProjectEvent) => void;
  onAuthoritativeRecovery?: () => void;
}): ProjectStreamResult {
  const { projectId, client, enabled, pollIntervalMs = 5000, onEventReceived, onAuthoritativeRecovery } = opts;

  const [status, setStatus] = useState<StreamConnectionStatus>('disconnected');
  const [statusDetail, setStatusDetail] = useState<string>('Not connected');
  const [events, setEvents] = useState<ProjectEvent[]>([]);
  const [lastEventId, setLastEventId] = useState<string | null>(null);
  const [pollingFallbackActive, setPollingFallbackActive] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(false);

  const seenIdsRef = useRef<Set<string>>(new Set());
  const lastSeqRef = useRef<number>(0);
  const recoveryRequiredRef = useRef(false);
  const recoveryRefreshPendingRef = useRef(false);
  const onEventRef = useRef(onEventReceived);
  onEventRef.current = onEventReceived;
  const onRecoveryRef = useRef(onAuthoritativeRecovery);
  onRecoveryRef.current = onAuthoritativeRecovery;

  useEffect(() => {
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      const mql = window.matchMedia('(prefers-reduced-motion: reduce)');
      setReducedMotion(mql.matches);
      const listener = (e: MediaQueryListEvent) => setReducedMotion(e.matches);
      mql.addEventListener('change', listener);
      return () => mql.removeEventListener('change', listener);
    }
    return undefined;
  }, []);

  const mergeEvents = (incoming: ProjectEvent[]) => {
    if (incoming.length === 0) {
      return;
    }
    setEvents((prev) => {
      const added: ProjectEvent[] = [];
      for (const evt of incoming) {
        if (seenIdsRef.current.has(evt.id)) {
          continue;
        }
        seenIdsRef.current.add(evt.id);
        added.push(evt);
        if (evt.sequence > lastSeqRef.current) {
          lastSeqRef.current = evt.sequence;
        }
      }
      if (added.length === 0) {
        return prev;
      }
      const next = [...prev, ...added].sort((a, b) => a.sequence - b.sequence);
      setLastEventId(String(lastSeqRef.current));
      return next;
    });
  };

  const refreshNow = async () => {
    if (!projectId || !enabled) {
      return;
    }
    try {
      const res = await client.listProjectEvents(projectId, lastSeqRef.current);
      mergeEvents(res.events);
    } catch {
      setStatus('stale');
      setStatusDetail('Unable to fetch project event history');
    }
  };

  useEffect(() => {
    seenIdsRef.current = new Set();
    lastSeqRef.current = 0;
    recoveryRequiredRef.current = false;
    recoveryRefreshPendingRef.current = false;
    setEvents([]);
    setLastEventId(null);

    if (!projectId || !enabled) {
      setStatus('disconnected');
      setStatusDetail('Sign in and select a project');
      setPollingFallbackActive(false);
      return undefined;
    }

    let recoveryRequestInFlight = false;
    const stream = new QagStreamClient({
      projectId,
      client,
      onStatusChange: (nextStatus, detail) => {
        setStatus(nextStatus);
        setStatusDetail(detail ?? nextStatus);
        setPollingFallbackActive(
          recoveryRequiredRef.current ||
          nextStatus === 'disconnected' ||
          nextStatus === 'stale',
        );
      },
      onEvent: (evt) => {
        mergeEvents([evt]);
        onEventRef.current?.(evt);
      },
      onGapDetected: (expectedSequence) => {
        recoveryRequiredRef.current = true;
        recoveryRefreshPendingRef.current = true;
        setPollingFallbackActive(true);
        if (recoveryRequestInFlight) {
          return;
        }
        recoveryRequestInFlight = true;
        // Replay through the stream client so its ordering buffer and cursor recover too.
        void client
          .listProjectEvents(projectId, expectedSequence - 1)
          .then((res) => {
            for (const event of res.events) {
              stream.ingestEvent(event);
            }
            recoveryRequiredRef.current = stream.getBufferedCount() > 0;
            setPollingFallbackActive(
              recoveryRequiredRef.current ||
              stream.getStatus() === 'disconnected' ||
              stream.getStatus() === 'stale',
            );
            if (recoveryRefreshPendingRef.current) {
              recoveryRefreshPendingRef.current = false;
              onRecoveryRef.current?.();
            }
          })
          .catch(() => {
            setStatus('stale');
            setStatusDetail('Unable to recover missing project events');
            setPollingFallbackActive(true);
          })
          .finally(() => {
            recoveryRequestInFlight = false;
          });
      },
    });

    stream.start();

    // P5-05: Polling fallback when SSE drops or is stale
    const pollTimer = setInterval(() => {
      const st = stream.getStatus();
      if (
        !recoveryRequestInFlight &&
        (recoveryRequiredRef.current || st === 'disconnected' || st === 'stale')
      ) {
        const recoveringGap = recoveryRequiredRef.current;
        recoveryRequestInFlight = true;
        void client
          .listProjectEvents(projectId, stream.getLastSequence())
          .then((res) => {
            for (const event of res.events) {
              stream.ingestEvent(event);
            }
            recoveryRequiredRef.current = stream.getBufferedCount() > 0;
            setPollingFallbackActive(
              recoveryRequiredRef.current ||
              stream.getStatus() === 'disconnected' ||
              stream.getStatus() === 'stale',
            );
            if (recoveringGap && recoveryRefreshPendingRef.current) {
              recoveryRefreshPendingRef.current = false;
              onRecoveryRef.current?.();
            }
          })
          .catch(() => {
            setStatus('stale');
            setPollingFallbackActive(true);
          })
          .finally(() => {
            recoveryRequestInFlight = false;
          });
      }
    }, pollIntervalMs);

    return () => {
      clearInterval(pollTimer);
      stream.stop();
    };
  }, [projectId, enabled, client, pollIntervalMs]);

  const timeline = useMemo(() => reduceTimeline(events), [events]);

  const graphView = useMemo(() => {
    const graphState = reduceEventLog(events);
    return computeGraphLayout(graphState, resolveMotionConfig(reducedMotion));
  }, [events, reducedMotion]);

  return {
    status,
    statusDetail,
    events,
    lastEventId,
    timeline,
    graphView,
    pollingFallbackActive,
    refreshNow,
  };
}

