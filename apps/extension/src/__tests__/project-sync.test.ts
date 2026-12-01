import { describe, expect, it, vi } from 'vitest';
import { QagApiError, QagAuthenticationError } from '@qag/api-contracts/client';
import type { ProjectSummaryResponse, SyncChangesRequest, SyncChangesResponse } from '@qag/api-contracts';
import type { ProjectEvent } from '@qag/event-schemas';
import { CollectionGate } from '../collection-gate.js';
import { ConsentSettingsManager } from '../consent-settings.js';
import { classifyConnectionFailure, ProjectSyncEngine } from '../project-sync.js';
import { WorkspaceMonitor } from '../workspace-monitor.js';
import type { ExtensionStateStore, RawWorkspaceChange, SyncStatus } from '../types.js';

class MemoryStore implements ExtensionStateStore {
  private data = new Map<string, unknown>();

  get<T>(key: string, defaultValue: T): T {
    if (!this.data.has(key)) {
      return defaultValue;
    }
    return this.data.get(key) as T;
  }

  async update(key: string, value: unknown): Promise<void> {
    this.data.set(key, value);
  }
}

function makeSummary(): ProjectSummaryResponse {
  return {
    project: {
      id: 'proj_sync_test',
      name: 'Sync Test',
      owner: 'user_1',
      settings: {
        upload_diff_mode: 'summary_only',
        allow_cloud_models: true,
        auto_assign_tasks: true,
      },
      current_phase: 'decision_engine',
      plan_version: 1,
      plan_status: 'active',
    },
    task_counts: {
      Planned: 0,
      Ready: 0,
      Assigned: 0,
      InProgress: 0,
      Verification: 0,
      Verified: 0,
      Rework: 0,
      Blocked: 0,
    },
    open_findings_count: 0,
    pending_approvals_count: 0,
    last_sequence: 0,
    last_sync_at: null,
  };
}

describe('WorkspaceMonitor', () => {
  it('debounces create, modify, delete, rename into a single batch', async () => {
    const monitor = new WorkspaceMonitor(20);
    const batches: RawWorkspaceChange[][] = [];
    monitor.onBatch((b) => {
      batches.push(b);
    });

    monitor.recordChange('src/a.ts', 'added');
    monitor.recordChange('src/a.ts', 'modified');
    monitor.recordChange('src/b.ts', 'deleted');
    monitor.recordChange('src/c_new.ts', 'renamed', { previousPath: 'src/c_old.ts' });

    const flushed = await monitor.flush();
    expect(flushed).toHaveLength(3);
    expect(batches).toHaveLength(1);
    expect(flushed.find((c) => c.path === 'src/a.ts')?.changeType).toBe('modified');
    expect(flushed.find((c) => c.path === 'src/c_new.ts')?.previousPath).toBe('src/c_old.ts');
    monitor.dispose();
  });
});

describe('ProjectSyncEngine (offline branches & SSE deduplication)', () => {
  it('distinguishes invalid credentials from a backend outage', async () => {
    const store = new MemoryStore();
    const engine = new ProjectSyncEngine({
      projectId: 'proj_sync_test',
      client: {
        getProjectSummary: vi.fn(async () => {
          throw new QagAuthenticationError();
        }),
        syncWorkspaceChanges: vi.fn(),
        openEventStream: vi.fn(),
      },
      gate: new CollectionGate(),
      consentManager: new ConsentSettingsManager(store),
      store,
    });

    await engine.connect();

    expect(engine.getStatus()).toBe('Authentication Required');
  });

  it('distinguishes backend HTTP errors from network outages', async () => {
    const store = new MemoryStore();
    const engine = new ProjectSyncEngine({
      projectId: 'proj_sync_test',
      client: {
        getProjectSummary: vi.fn(async () => {
          throw new QagApiError(503, null, 'Service unavailable');
        }),
        syncWorkspaceChanges: vi.fn(),
        openEventStream: vi.fn(),
      },
      gate: new CollectionGate(),
      consentManager: new ConsentSettingsManager(store),
      store,
    });

    await engine.connect();

    expect(engine.getStatus()).toBe('Backend Error');
    expect(classifyConnectionFailure(new TypeError('fetch failed'))).toBe('Offline');
    expect(classifyConnectionFailure(new QagAuthenticationError())).toBe(
      'Authentication Required',
    );
    expect(classifyConnectionFailure(new QagApiError(500, null, 'Internal error'))).toBe(
      'Backend Error',
    );
  });

  it('handles offline branch 1: batch committed on server before response drop -> replay evicts queue', async () => {
    const store = new MemoryStore();
    const consentManager = new ConsentSettingsManager(store);
    const gate = new CollectionGate();
    const statuses: SyncStatus[] = [];

    const seenKeys: string[] = [];
    let callCount = 0;

    const client = {
      getProjectSummary: vi.fn(async () => makeSummary()),
      syncWorkspaceChanges: vi.fn(
        async (
          _projectId: string,
          req: SyncChangesRequest,
          idempotencyKey: string,
        ): Promise<SyncChangesResponse> => {
          callCount += 1;
          seenKeys.push(`${req.batch_id}:${idempotencyKey}`);
          if (callCount === 1) {
            throw new Error('ECONNRESET after server commit');
          }
          return {
            batch_id: req.batch_id,
            idempotent_replay: true,
            accepted_count: req.changes.length,
            records: [],
            conflicts: [],
          };
        },
      ),
      openEventStream: vi.fn(),
    };

    const engine = new ProjectSyncEngine({
      projectId: 'proj_sync_test',
      client,
      gate,
      consentManager,
      store,
      onStatusChange: (s) => statuses.push(s),
    });

    await engine.connect();
    await engine.enqueueAndSync([
      { path: 'src/a.ts', changeType: 'modified', detectedAt: '2026-11-29T00:00:00Z' },
    ]);

    expect(engine.getStatus()).toBe('Offline');
    expect(engine.getQueuedBatches()).toHaveLength(1);
    expect(engine.getQueuedBatches()[0].attempts).toBe(1);

    // Reconnect / retry with SAME batch_id and Idempotency-Key
    const replayResp = await engine.flushQueue();
    expect(replayResp?.idempotent_replay).toBe(true);
    expect(engine.getQueuedBatches()).toHaveLength(0);
    expect(engine.getStatus()).toBe('Synced');
    expect(seenKeys[0]).toBe(seenKeys[1]);
  });

  it('handles offline branch 2: batch not yet processed before drop -> retry commits once', async () => {
    const store = new MemoryStore();
    const consentManager = new ConsentSettingsManager(store);
    const gate = new CollectionGate();

    const seenKeys: string[] = [];
    let offline = true;

    const client = {
      getProjectSummary: vi.fn(async () => makeSummary()),
      syncWorkspaceChanges: vi.fn(
        async (
          _projectId: string,
          req: SyncChangesRequest,
          idempotencyKey: string,
        ): Promise<SyncChangesResponse> => {
          seenKeys.push(`${req.batch_id}:${idempotencyKey}`);
          if (offline) {
            throw new Error('ENETUNREACH');
          }
          return {
            batch_id: req.batch_id,
            idempotent_replay: false,
            accepted_count: req.changes.length,
            records: [],
            conflicts: [],
          };
        },
      ),
      openEventStream: vi.fn(),
    };

    const engine = new ProjectSyncEngine({
      projectId: 'proj_sync_test',
      client,
      gate,
      consentManager,
      store,
    });

    await engine.enqueueAndSync([
      { path: 'src/b.ts', changeType: 'added', detectedAt: '2026-11-29T00:00:00Z' },
    ]);
    expect(engine.getQueuedBatches()).toHaveLength(1);
    expect(engine.getStatus()).toBe('Offline');

    offline = false;
    const ackResp = await engine.flushQueue();
    expect(ackResp?.idempotent_replay).toBe(false);
    expect(engine.getQueuedBatches()).toHaveLength(0);
    expect(engine.getStatus()).toBe('Synced');
    expect(seenKeys[0]).toBe(seenKeys[1]);
  });

  it('deduplicates duplicate and reordered SSE events by id and advances lastEventId monotonically', async () => {
    const store = new MemoryStore();
    const consentManager = new ConsentSettingsManager(store);
    const gate = new CollectionGate();
    const delivered: ProjectEvent[] = [];

    const client = {
      getProjectSummary: vi.fn(async () => makeSummary()),
      syncWorkspaceChanges: vi.fn(),
      openEventStream: vi.fn(),
    };

    const engine = new ProjectSyncEngine({
      projectId: 'proj_sync_test',
      client,
      gate,
      consentManager,
      store,
      onEvent: (evt) => delivered.push(evt),
    });

    const mkEvt = (id: string, sequence: number): ProjectEvent => ({
      id,
      project_id: 'proj_sync_test',
      sequence,
      type: 'change.detected',
      occurred_at: '2026-11-29T00:00:00Z',
      task_id: null,
      attempt: null,
      actor: { kind: 'user', name: 'Dev' },
      payload: { source: 'workspace_monitor', batch_id: 'b1', changes: [] },
      schema_version: 1,
    });

    // Event 2 arrives first, then duplicate Event 2, then out-of-order Event 1
    expect(await engine.handleIncomingEvent(mkEvt('evt_2', 2), '2')).toBe(true);
    expect(await engine.handleIncomingEvent(mkEvt('evt_2', 2), '2')).toBe(false);
    expect(await engine.handleIncomingEvent(mkEvt('evt_1', 1), '1')).toBe(true);

    expect(delivered.map((e) => e.id)).toEqual(['evt_2', 'evt_1']);
    // lastEventId must stay at '2' (never regress to '1')
    expect(engine.getLastEventId()).toBe('2');
  });

  it('reconnects the SSE stream with replay cursor and stops all stream work on disposal', async () => {
    const store = new MemoryStore();
    const delivered: string[] = [];
    const encoder = new TextEncoder();
    const makeEvent = (id: string, sequence: number): ProjectEvent => ({
      id, project_id: 'proj_sync_test', sequence, type: 'change.detected',
      occurred_at: '2026-12-01T00:00:00Z', task_id: null, attempt: null,
      actor: { kind: 'user', name: 'Dev' },
      payload: { source: 'workspace_monitor', changes: [] }, schema_version: 1,
    });
    const cursors: Array<string | number | null | undefined> = [];
    let calls = 0;
    const client = {
      getProjectSummary: vi.fn(async () => makeSummary()), syncWorkspaceChanges: vi.fn(),
      openEventStream: vi.fn(async (_id: string, opts?: { lastEventId?: string | number | null }) => {
        cursors.push(opts?.lastEventId); calls += 1;
        const item = makeEvent(`evt_${calls}`, calls);
        return new Response(new ReadableStream<Uint8Array>({ start(controller) {
          controller.enqueue(encoder.encode(`id: ${calls}\ndata: ${JSON.stringify(item)}\n\n`));
          controller.close();
        } }));
      }),
    };
    const engine = new ProjectSyncEngine({
      projectId: 'proj_sync_test', client, gate: new CollectionGate(),
      consentManager: new ConsentSettingsManager(store), store, baseBackoffMs: 1, maxBackoffMs: 2,
      onEvent: (item) => delivered.push(item.id),
    });

    await engine.startEventStream();
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(cursors.slice(0, 2)).toEqual([null, '1']);
    expect(delivered.slice(0, 2)).toEqual(['evt_1', 'evt_2']);
    engine.dispose();
    const callsAtDispose = calls;
    await new Promise((resolve) => setTimeout(resolve, 10));
    expect(calls).toBe(callsAtDispose);
  });

  it('backs off after stream failures and cancels the pending retry on disposal', async () => {
    vi.useFakeTimers();
    const store = new MemoryStore();
    const client = {
      getProjectSummary: vi.fn(async () => makeSummary()),
      syncWorkspaceChanges: vi.fn(),
      openEventStream: vi.fn(async () => new Response(null, { status: 503 })),
    };
    const engine = new ProjectSyncEngine({
      projectId: 'proj_sync_test',
      client,
      gate: new CollectionGate(),
      consentManager: new ConsentSettingsManager(store),
      store,
      baseBackoffMs: 100,
      maxBackoffMs: 200,
    });

    try {
      await engine.startEventStream();
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
      expect(client.openEventStream).toHaveBeenCalledTimes(1);
      expect(vi.getTimerCount()).toBe(1);

      await vi.advanceTimersByTimeAsync(99);
      expect(client.openEventStream).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(1);
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
      expect(client.openEventStream).toHaveBeenCalledTimes(2);
      expect(vi.getTimerCount()).toBe(1);

      await vi.advanceTimersByTimeAsync(199);
      expect(client.openEventStream).toHaveBeenCalledTimes(2);
      engine.dispose();
      expect(vi.getTimerCount()).toBe(0);
      await vi.advanceTimersByTimeAsync(1000);
      expect(client.openEventStream).toHaveBeenCalledTimes(2);
    } finally {
      engine.dispose();
      vi.useRealTimers();
    }
  });
});
