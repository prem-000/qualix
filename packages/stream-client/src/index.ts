import type { QagApiClient } from '@qag/api-contracts/client';
import type { ProjectEvent } from '@qag/event-schemas';
import type { EntityId } from '@qag/shared-types';

export type StreamConnectionStatus =
  | 'connected'
  | 'catching_up'
  | 'disconnected'
  | 'stale';

export interface StreamClientOptions {
  projectId: EntityId;
  client: Pick<QagApiClient, 'openEventStream'>;
  initialLastEventId?: string | null;
  onEvent: (event: ProjectEvent) => void;
  onStatusChange?: (status: StreamConnectionStatus, detail?: string) => void;
  onGapDetected?: (expectedSequence: number, receivedSequence: number) => void;
  baseReconnectMs?: number;
  maxReconnectMs?: number;
  staleAfterMs?: number;
}

export class QagStreamClient {
  private status: StreamConnectionStatus = 'disconnected';
  private seenIds = new Set<string>();
  private lastSequence = 0;
  private lastEventId: string | null;
  private outOfOrderBuffer = new Map<number, ProjectEvent>();
  private abortController: AbortController | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private staleTimer: ReturnType<typeof setTimeout> | null = null;
  private reconnectAttempts = 0;
  private stopped = true;

  private readonly baseReconnectMs: number;
  private readonly maxReconnectMs: number;
  private readonly staleAfterMs: number;

  constructor(private readonly opts: StreamClientOptions) {
    this.lastEventId = opts.initialLastEventId ?? null;
    if (this.lastEventId && /^\d+$/.test(this.lastEventId)) {
      this.lastSequence = Number(this.lastEventId);
    }
    this.baseReconnectMs = opts.baseReconnectMs ?? 1000;
    this.maxReconnectMs = opts.maxReconnectMs ?? 30_000;
    this.staleAfterMs = opts.staleAfterMs ?? 45_000;
  }

  getStatus(): StreamConnectionStatus {
    return this.status;
  }

  getLastEventId(): string | null {
    return this.lastEventId;
  }

  getLastSequence(): number {
    return this.lastSequence;
  }

  getBufferedCount(): number {
    return this.outOfOrderBuffer.size;
  }

  private setStatus(status: StreamConnectionStatus, detail?: string): void {
    this.status = status;
    this.opts.onStatusChange?.(status, detail);
  }

  private resetStaleTimer(): void {
    if (this.staleTimer !== null) {
      clearTimeout(this.staleTimer);
      this.staleTimer = null;
    }
    if (!this.stopped && this.staleAfterMs > 0) {
      this.staleTimer = setTimeout(() => {
        if (!this.stopped) {
          this.setStatus('stale', 'No events or keep-alive received within threshold');
        }
      }, this.staleAfterMs);
    }
  }

  computeReconnectDelayMs(attempt: number): number {
    const exp = this.baseReconnectMs * Math.pow(2, Math.max(0, attempt - 1));
    return Math.min(this.maxReconnectMs, exp);
  }

  start(): void {
    if (!this.stopped) {
      return;
    }
    this.stopped = false;
    void this.connectLoop();
  }

  stop(): void {
    this.stopped = true;
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.staleTimer !== null) {
      clearTimeout(this.staleTimer);
      this.staleTimer = null;
    }
    if (this.abortController) {
      this.abortController.abort();
      this.abortController = null;
    }
    this.setStatus('disconnected');
  }

  async connectOnce(): Promise<void> {
    this.abortController = new AbortController();
    this.setStatus(
      this.lastEventId ? 'catching_up' : 'connected',
      this.lastEventId ? `Replaying after ${this.lastEventId}` : 'Live stream open',
    );

    const response = await this.opts.client.openEventStream(this.opts.projectId, {
      lastEventId: this.lastEventId,
      signal: this.abortController.signal,
    });

    if (!response.ok || !response.body) {
      throw new Error(`SSE HTTP ${response.status}`);
    }

    this.reconnectAttempts = 0;
    this.setStatus('connected');
    this.resetStaleTimer();

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (!this.abortController.signal.aborted) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      this.resetStaleTimer();
      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split('\n\n');
      buffer = frames.pop() ?? '';
      for (const frame of frames) {
        this.processSseFrame(frame);
      }
    }
  }

  private async connectLoop(): Promise<void> {
    while (!this.stopped) {
      try {
        await this.connectOnce();
        if (this.stopped) {
          return;
        }
        // Stream ended cleanly by server; schedule reconnect
        this.setStatus('stale', 'Stream ended by server');
      } catch (err) {
        if (this.stopped || (err instanceof Error && err.name === 'AbortError')) {
          return;
        }
        const msg = err instanceof Error ? err.message : String(err);
        this.setStatus('disconnected', msg);
      }

      if (this.stopped) {
        return;
      }
      this.reconnectAttempts += 1;
      const delay = this.computeReconnectDelayMs(this.reconnectAttempts);
      await new Promise<void>((resolve) => {
        this.reconnectTimer = setTimeout(() => {
          this.reconnectTimer = null;
          resolve();
        }, delay);
      });
    }
  }

  /**
   * Parse an individual SSE frame (`id:`, `event:`, `data:` or `: keep-alive`) and ingest it.
   */
  processSseFrame(frame: string): boolean {
    let sseId: string | undefined;
    const dataLines: string[] = [];
    for (const line of frame.split(/\r?\n/)) {
      if (line.startsWith(':')) {
        // Keep-alive comment resets staleness without emitting an event
        if (this.status === 'stale') {
          this.setStatus('connected');
        }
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
    const event = JSON.parse(dataLines.join('\n')) as ProjectEvent;
    return this.ingestEvent(event, sseId);
  }

  /**
   * Deduplicate by `event.id`, enforce monotonic sequence delivery, and buffer out-of-order events.
   * Returns true if one or more events were delivered in-order.
   */
  ingestEvent(event: ProjectEvent, sseId?: string): boolean {
    if (this.seenIds.has(event.id)) {
      return false;
    }
    this.seenIds.add(event.id);

    if (event.sequence <= this.lastSequence) {
      // Stale/duplicate sequence already delivered
      return false;
    }

    const expected = this.lastSequence + 1;
    if (event.sequence === expected) {
      this.deliverOrdered(event, sseId);
      // Drain any buffered consecutive events
      while (this.outOfOrderBuffer.has(this.lastSequence + 1)) {
        const nextEvt = this.outOfOrderBuffer.get(this.lastSequence + 1)!;
        this.outOfOrderBuffer.delete(this.lastSequence + 1);
        this.deliverOrdered(nextEvt);
      }
      return true;
    }

    // Out-of-order future event: buffer and notify gap
    this.outOfOrderBuffer.set(event.sequence, event);
    this.opts.onGapDetected?.(expected, event.sequence);
    if (this.status === 'connected') {
      this.setStatus('catching_up', `Missing sequence ${expected} (received ${event.sequence})`);
    }
    return false;
  }

  /**
   * Flush any buffered out-of-order events in sequence order (e.g., if a gap cannot be filled).
   */
  flushBufferedInOrder(): number {
    const seqs = Array.from(this.outOfOrderBuffer.keys()).sort((a, b) => a - b);
    let count = 0;
    for (const seq of seqs) {
      const evt = this.outOfOrderBuffer.get(seq)!;
      this.outOfOrderBuffer.delete(seq);
      this.deliverOrdered(evt);
      count += 1;
    }
    return count;
  }

  private deliverOrdered(event: ProjectEvent, sseId?: string): void {
    this.lastSequence = event.sequence;
    this.lastEventId = sseId ?? String(event.sequence);
    if (this.status === 'catching_up' && this.outOfOrderBuffer.size === 0) {
      this.setStatus('connected');
    }
    this.opts.onEvent(event);
  }
}
