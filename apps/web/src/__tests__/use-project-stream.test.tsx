import { renderHook, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { ProjectEvent } from '@qag/event-schemas';
import { useProjectStream } from '@/lib/use-project-stream';

const event = (sequence: number): ProjectEvent => ({
  id: `evt_${sequence}`, project_id: 'proj_gap', sequence, type: 'task.next_selected',
  occurred_at: '2026-12-01T00:00:00Z', task_id: 'task_1', attempt: null,
  actor: { kind: 'system', name: 'test' },
  payload: { selected_task_id: 'task_1', rationale: 'test' }, schema_version: 1,
});

describe('useProjectStream gap recovery', () => {
  it('replays the authoritative history through the stream order buffer before refreshing state', async () => {
    const encoded = new TextEncoder().encode(`id: 2\ndata: ${JSON.stringify(event(2))}\n\n`);
    const client = {
      openEventStream: vi.fn(async () => new Response(new ReadableStream({ start(c) { c.enqueue(encoded); } }))),
      listProjectEvents: vi.fn(async () => ({ project_id: 'proj_gap', events: [event(1)], next_sequence: 2 })),
    };
    const onEventReceived = vi.fn();
    const onAuthoritativeRecovery = vi.fn();
    const { result, unmount } = renderHook(() => useProjectStream({
      projectId: 'proj_gap', client: client as never, enabled: true,
      onEventReceived, onAuthoritativeRecovery,
    }));

    await waitFor(() => expect(result.current.events.map((item) => item.sequence)).toEqual([1, 2]));
    expect(client.listProjectEvents).toHaveBeenCalledWith('proj_gap', 0);
    expect(onAuthoritativeRecovery).toHaveBeenCalledOnce();
    expect(onEventReceived.mock.calls.map(([item]) => item.sequence)).toEqual([1, 2]);
    unmount();
  });

  it('retries failed gap recovery through polling and reloads authoritative project state', async () => {
    const encoded = new TextEncoder().encode(`id: 2\ndata: ${JSON.stringify(event(2))}\n\n`);
    let recoveryCalls = 0;
    const client = {
      openEventStream: vi.fn(async () => new Response(new ReadableStream({
        start(controller) {
          controller.enqueue(encoded);
          controller.close();
        },
      }))),
      listProjectEvents: vi.fn(async () => {
        recoveryCalls += 1;
        if (recoveryCalls === 1) throw new Error('temporary history failure');
        return { project_id: 'proj_gap', events: [event(1)], next_sequence: 2 };
      }),
    };
    const onAuthoritativeRecovery = vi.fn();
    const { result, unmount } = renderHook(() => useProjectStream({
      projectId: 'proj_gap',
      client: client as never,
      enabled: true,
      pollIntervalMs: 5,
      onAuthoritativeRecovery,
    }));

    await waitFor(() => expect(result.current.events.map((item) => item.sequence)).toEqual([1, 2]));
    expect(recoveryCalls).toBeGreaterThanOrEqual(2);
    expect(onAuthoritativeRecovery).toHaveBeenCalledOnce();
    unmount();
  });
});
