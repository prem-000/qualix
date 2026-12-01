import { describe, expect, it, vi } from 'vitest';
import type { ProjectEvent } from '@qag/event-schemas';
import { QagStreamClient, type StreamConnectionStatus } from '../index.js';

function makeEvent(id: string, sequence: number): ProjectEvent {
  return {
    id,
    project_id: 'proj_stream_test',
    sequence,
    type: 'task.next_selected',
    occurred_at: '2026-11-29T00:00:00Z',
    task_id: 'task_1',
    attempt: null,
    actor: { kind: 'system', name: 'decision-engine' },
    payload: { selected_task_id: 'task_1', rationale: 'Ready' },
    schema_version: 1,
  };
}

describe('QagStreamClient (P6-04, P6-15, P6-17)', () => {
  it('deduplicates duplicate events and buffers out-of-order events until gap closes', () => {
    const delivered: number[] = [];
    const gaps: Array<[number, number]> = [];
    const statuses: StreamConnectionStatus[] = [];

    const client = new QagStreamClient({
      projectId: 'proj_stream_test',
      client: { openEventStream: vi.fn() },
      onEvent: (evt) => delivered.push(evt.sequence),
      onGapDetected: (exp, rec) => gaps.push([exp, rec]),
      onStatusChange: (s) => statuses.push(s),
    });

    // Receive seq 1
    expect(client.ingestEvent(makeEvent('evt_1', 1), '1')).toBe(true);
    // Duplicate evt_1 ignored
    expect(client.ingestEvent(makeEvent('evt_1', 1), '1')).toBe(false);
    // Out-of-order seq 3 arrives before seq 2 -> buffered
    expect(client.ingestEvent(makeEvent('evt_3', 3), '3')).toBe(false);
    expect(gaps).toEqual([[2, 3]]);
    expect(client.getBufferedCount()).toBe(1);

    // Now seq 2 arrives -> delivers 2 AND drains buffered 3
    expect(client.ingestEvent(makeEvent('evt_2', 2), '2')).toBe(true);
    expect(delivered).toEqual([1, 2, 3]);
    expect(client.getBufferedCount()).toBe(0);
    expect(client.getLastEventId()).toBe('3');
  });

  it('reconnects and replays missed events from Last-Event-ID after disconnect', async () => {
    const delivered: number[] = [];
    const statuses: StreamConnectionStatus[] = [];
    const requestedMarkers: Array<string | number | null | undefined> = [];

    const encoder = new TextEncoder();
    const makeStream = (events: ProjectEvent[]) =>
      new ReadableStream<Uint8Array>({
        start(controller) {
          for (const evt of events) {
            controller.enqueue(
              encoder.encode(`id: ${evt.sequence}\nevent: ${evt.type}\ndata: ${JSON.stringify(evt)}\n\n`),
            );
          }
          controller.close();
        },
      });

    let attempt = 0;
    const apiClient = {
      openEventStream: vi.fn(
        async (_pid: string, opts?: { lastEventId?: string | number | null }) => {
          attempt += 1;
          requestedMarkers.push(opts?.lastEventId);
          if (attempt === 1) {
            return new Response(makeStream([makeEvent('evt_1', 1)]), { status: 200 });
          }
          return new Response(
            makeStream([makeEvent('evt_2', 2), makeEvent('evt_3', 3)]),
            { status: 200 },
          );
        },
      ),
    };

    const stream = new QagStreamClient({
      projectId: 'proj_stream_test',
      client: apiClient,
      onEvent: (evt) => delivered.push(evt.sequence),
      onStatusChange: (s) => statuses.push(s),
    });

    await stream.connectOnce();
    expect(delivered).toEqual([1]);
    expect(stream.getLastEventId()).toBe('1');

    // Simulate long disconnect & resume
    await stream.connectOnce();
    expect(requestedMarkers).toEqual([null, '1']);
    expect(delivered).toEqual([1, 2, 3]);
    expect(statuses).toContain('catching_up');
    expect(statuses[statuses.length - 1]).toBe('connected');
    stream.stop();
    expect(stream.getStatus()).toBe('disconnected');
  });
});
