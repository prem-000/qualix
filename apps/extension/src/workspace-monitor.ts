import type { FileChangeType } from '@qag/shared-types';
import type { RawWorkspaceChange } from './types.js';

export type ChangeBatchListener = (changes: RawWorkspaceChange[]) => void | Promise<void>;

export class WorkspaceMonitor {
  private pending = new Map<string, RawWorkspaceChange>();
  private timer: ReturnType<typeof setTimeout> | null = null;
  private listeners: ChangeBatchListener[] = [];

  constructor(private readonly debounceMs: number = 500) {}

  onBatch(listener: ChangeBatchListener): () => void {
    this.listeners.push(listener);
    return () => {
      this.listeners = this.listeners.filter((l) => l !== listener);
    };
  }

  recordChange(
    path: string,
    changeType: FileChangeType,
    opts?: { previousPath?: string; diffContent?: string; diffSummary?: string },
  ): void {
    const key = path.replace(/\\/g, '/');
    this.pending.set(key, {
      path: key,
      previousPath: opts?.previousPath?.replace(/\\/g, '/'),
      changeType,
      diffContent: opts?.diffContent,
      diffSummary: opts?.diffSummary,
      detectedAt: new Date().toISOString(),
    });
    this.scheduleFlush();
  }

  private scheduleFlush(): void {
    if (this.timer !== null) {
      clearTimeout(this.timer);
    }
    this.timer = setTimeout(() => {
      void this.flush();
    }, this.debounceMs);
  }

  async flush(): Promise<RawWorkspaceChange[]> {
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    if (this.pending.size === 0) {
      return [];
    }
    const batch = Array.from(this.pending.values());
    this.pending.clear();
    for (const listener of this.listeners) {
      await listener(batch);
    }
    return batch;
  }

  dispose(): void {
    if (this.timer !== null) {
      clearTimeout(this.timer);
      this.timer = null;
    }
    this.pending.clear();
    this.listeners = [];
  }
}
