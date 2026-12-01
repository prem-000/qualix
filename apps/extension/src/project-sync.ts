import { randomUUID } from 'node:crypto';
import { QagApiError, QagAuthenticationError } from '@qag/api-contracts/client';
import type { QagApiClient } from '@qag/api-contracts/client';
import type { ProjectSummaryResponse, SyncChangesResponse } from '@qag/api-contracts';
import type { ProjectEvent } from '@qag/event-schemas';
import type { EntityId } from '@qag/shared-types';
import type { CollectionGate } from './collection-gate.js';
import type { ConsentSettingsManager } from './consent-settings.js';
import type {
  ExtensionStateStore,
  GitMetadata,
  QueuedBatch,
  RawWorkspaceChange,
  SyncStatus,
} from './types.js';

const QUEUE_STORAGE_KEY = 'qag.offlineQueue';
const LAST_EVENT_ID_KEY = 'qag.lastEventId';
const NETWORK_ERROR_PATTERN =
  /ECONNREFUSED|ECONNRESET|ENETUNREACH|ENOTFOUND|EAI_AGAIN|ETIMEDOUT|fetch failed|network error|socket hang up/i;

export function classifyConnectionFailure(error: unknown): SyncStatus {
  if (error instanceof QagAuthenticationError) {
    return 'Authentication Required';
  }
  if (error instanceof QagApiError) {
    return 'Backend Error';
  }
  if (
    error instanceof TypeError ||
    (error instanceof Error && NETWORK_ERROR_PATTERN.test(error.message))
  ) {
    return 'Offline';
  }
  return 'Backend Error';
}

export interface ProjectSyncOptions {
  projectId: EntityId;
  client: Pick<
    QagApiClient,
    'getProjectSummary' | 'syncWorkspaceChanges' | 'openEventStream'
  >;
  gate: CollectionGate;
  consentManager: ConsentSettingsManager;
  store: ExtensionStateStore;
  onStatusChange?: (status: SyncStatus, detail?: string) => void;
  onEvent?: (event: ProjectEvent) => void;
  baseBackoffMs?: number;
  maxBackoffMs?: number;
}

export class ProjectSyncEngine {
  private status: SyncStatus = 'Disconnected';
  private seenEventIds = new Set<string>();
  private lastEventId: string | null;
  private sseAbort: AbortController | null = null;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private streamRetryTimer: ReturnType<typeof setTimeout> | null = null;
  private streamRetryResolve: (() => void) | null = null;
  private streamActive = false;
  private streamGeneration = 0;
  private readonly baseBackoffMs: number;
  private readonly maxBackoffMs: number;

  constructor(private readonly opts: ProjectSyncOptions) {
    this.baseBackoffMs = opts.baseBackoffMs ?? 1000;
    this.maxBackoffMs = opts.maxBackoffMs ?? 30_000;
    this.lastEventId = opts.store.get<string | null>(this.lastEventKey(), null);
  }

  private queueKey(): string {
    return `${QUEUE_STORAGE_KEY}.${this.opts.projectId}`;
  }

  private lastEventKey(): string {
    return `${LAST_EVENT_ID_KEY}.${this.opts.projectId}`;
  }

  getStatus(): SyncStatus {
    return this.status;
  }

  getLastEventId(): string | null {
    return this.lastEventId;
  }

  getQueuedBatches(): QueuedBatch[] {
    return this.opts.store.get<QueuedBatch[]>(this.queueKey(), []);
  }

  private async saveQueue(queue: QueuedBatch[]): Promise<void> {
    await this.opts.store.update(this.queueKey(), queue);
  }

  private setStatus(status: SyncStatus, detail?: string): void {
    this.status = status;
    this.opts.onStatusChange?.(status, detail);
  }

  async connect(): Promise<ProjectSummaryResponse | null> {
    this.setStatus('Syncing', 'Connecting to project...');
    try {
      const summary = await this.opts.client.getProjectSummary(this.opts.projectId);
      const pending = this.getQueuedBatches();
      if (pending.length > 0) {
        await this.flushQueue();
      } else {
        this.setStatus('Synced', `Project ${summary.project.name}`);
      }
      return summary;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      const failureStatus = classifyConnectionFailure(err);
      this.setStatus(
        failureStatus === 'Offline' && this.getQueuedBatches().length > 0
          ? 'Stale'
          : failureStatus,
        msg,
      );
      return null;
    }
  }

  async enqueueAndSync(
    rawChanges: RawWorkspaceChange[],
    gitMeta?: GitMetadata,
  ): Promise<SyncChangesResponse | null> {
    const consent = this.opts.consentManager.getConsent(this.opts.projectId);
    const enriched = rawChanges.map((c) => {
      const gitStat = gitMeta?.diffStatByFile[c.path];
      return {
        ...c,
        diffSummary: c.diffSummary ?? gitStat,
      };
    });

    const gateResult = this.opts.gate.evaluate(enriched, consent);
    if (gateResult.accepted.length === 0) {
      return null;
    }

    const batchId = `batch_${randomUUID().replace(/-/g, '').slice(0, 16)}`;
    const idempotencyKey = `idem_${randomUUID().replace(/-/g, '')}`;
    const batch: QueuedBatch = {
      batchId,
      idempotencyKey,
      projectId: this.opts.projectId,
      attempts: 0,
      enqueuedAt: new Date().toISOString(),
      request: {
        batch_id: batchId,
        source: 'workspace_monitor',
        branch: gitMeta?.branch,
        commit_sha: gitMeta?.commitSha,
        changes: gateResult.accepted,
      },
    };

    const queue = [...this.getQueuedBatches(), batch];
    await this.saveQueue(queue);
    return this.flushQueue();
  }

  async flushQueue(): Promise<SyncChangesResponse | null> {
    let queue = [...this.getQueuedBatches()];
    if (queue.length === 0) {
      this.setStatus('Synced');
      return null;
    }

    this.setStatus('Syncing', `Flushing ${queue.length} batch(es)...`);
    let lastResponse: SyncChangesResponse | null = null;

    while (queue.length > 0) {
      const head = queue[0];
      try {
        const resp = await this.opts.client.syncWorkspaceChanges(
          head.projectId,
          head.request,
          head.idempotencyKey,
        );
        lastResponse = resp;
        // Evict only on ack
        queue = queue.slice(1);
        await this.saveQueue(queue);
      } catch (err) {
        const updatedHead: QueuedBatch = {
          ...head,
          attempts: head.attempts + 1,
        };
        queue[0] = updatedHead;
        await this.saveQueue(queue);
        const msg = err instanceof Error ? err.message : String(err);
        this.setStatus(classifyConnectionFailure(err), `Retry scheduled (${msg})`);
        return lastResponse;
      }
    }

    this.setStatus('Synced');
    return lastResponse;
  }

  computeBackoffMs(attempts: number): number {
    const exp = this.baseBackoffMs * Math.pow(2, Math.max(0, attempts - 1));
    return Math.min(this.maxBackoffMs, exp);
  }

  scheduleRetry(attempts: number): void {
    if (this.retryTimer !== null) {
      clearTimeout(this.retryTimer);
    }
    const delay = this.computeBackoffMs(attempts);
    this.retryTimer = setTimeout(() => {
      void this.flushQueue();
    }, delay);
  }

  async handleIncomingEvent(
    event: ProjectEvent,
    sseId?: string,
  ): Promise<boolean> {
    if (this.seenEventIds.has(event.id)) {
      return false;
    }
    this.seenEventIds.add(event.id);
    const marker = sseId ?? String(event.sequence);
    const currentNum = this.lastEventId && /^\d+$/.test(this.lastEventId)
      ? Number(this.lastEventId)
      : 0;
    const markerNum = /^\d+$/.test(marker) ? Number(marker) : 0;
    if (markerNum >= currentNum) {
      this.lastEventId = marker;
      await this.opts.store.update(this.lastEventKey(), marker);
    }
    this.opts.onEvent?.(event);
    return true;
  }

  async startEventStream(): Promise<void> {
    this.stopEventStream();
    this.streamActive = true;
    const generation = this.streamGeneration;
    void this.runEventStream(generation);
  }

  private async runEventStream(generation: number): Promise<void> {
    let attempts = 0;
    while (this.streamActive && generation === this.streamGeneration) {
      const completed = await this.consumeEventStream(generation);
      if (!this.streamActive || generation !== this.streamGeneration) {
        return;
      }
      attempts += 1;
      const delay = this.computeBackoffMs(attempts);
      this.setStatus('Stale', completed ? 'SSE stream ended; reconnecting' : `SSE reconnecting in ${delay}ms`);
      await new Promise<void>((resolve) => {
        this.streamRetryResolve = resolve;
        this.streamRetryTimer = setTimeout(() => {
          this.streamRetryTimer = null;
          this.streamRetryResolve = null;
          resolve();
        }, delay);
      });
    }
  }

  private async consumeEventStream(generation: number): Promise<boolean> {
    this.sseAbort = new AbortController();
    try {
      const response = await this.opts.client.openEventStream(this.opts.projectId, {
        lastEventId: this.lastEventId,
        signal: this.sseAbort.signal,
      });
      if (!response.ok || !response.body) {
        this.setStatus(
          response.status === 401 ? 'Authentication Required' : 'Backend Error',
          `SSE HTTP ${response.status}`,
        );
        if (response.status === 401) this.streamActive = false;
        return false;
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (this.streamActive && generation === this.streamGeneration) {
        const { done, value } = await reader.read();
        if (done) {
          break;
        }
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split('\n\n');
        buffer = frames.pop() ?? '';
        for (const frame of frames) {
          await this.parseAndProcessFrame(frame);
        }
      }
      return true;
    } catch (err) {
      if (err instanceof Error && err.name === 'AbortError') {
        return false;
      }
      const msg = err instanceof Error ? err.message : String(err);
      this.setStatus(classifyConnectionFailure(err), `SSE disconnected: ${msg}`);
      return false;
    } finally {
      if (generation === this.streamGeneration) {
        this.sseAbort = null;
      }
    }
  }

  async parseAndProcessFrame(frame: string): Promise<boolean> {
    let sseId: string | undefined;
    const dataLines: string[] = [];
    for (const line of frame.split(/\r?\n/)) {
      if (line.startsWith(':')) {
        continue;
      }
      if (line.startsWith('id:')) {
        sseId = line.slice(3).trim();
      } else if (line.startsWith('data:')) {
        dataLines.push(line.slice(5).trim());
      }
    }
    if (dataLines.length === 0) {
      return false;
    }
    const parsed = JSON.parse(dataLines.join('\n')) as ProjectEvent;
    return this.handleIncomingEvent(parsed, sseId);
  }

  stopEventStream(): void {
    this.streamActive = false;
    this.streamGeneration += 1;
    if (this.streamRetryTimer !== null) {
      clearTimeout(this.streamRetryTimer);
      this.streamRetryTimer = null;
    }
    const resolveStreamRetry = this.streamRetryResolve;
    this.streamRetryResolve = null;
    resolveStreamRetry?.();
    if (this.sseAbort) {
      this.sseAbort.abort();
      this.sseAbort = null;
    }
  }

  dispose(): void {
    this.stopEventStream();
    if (this.retryTimer !== null) {
      clearTimeout(this.retryTimer);
      this.retryTimer = null;
    }
    this.setStatus('Disconnected');
  }
}
