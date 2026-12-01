import type { SyncChangesRequest } from '@qag/api-contracts';
import type { EntityId, FileChangeType } from '@qag/shared-types';

export type SyncStatus =
  | 'Disconnected'
  | 'Syncing'
  | 'Synced'
  | 'Offline'
  | 'Stale'
  | 'Backend Error'
  | 'Authentication Required';

export type UploadDiffMode = 'full' | 'summary_only' | 'none';

export interface ProjectConsentConfig {
  projectId: EntityId;
  uploadDiffMode: UploadDiffMode;
  allowSync: boolean;
  explicitScopes: string[];
  extraIgnorePatterns: string[];
}

export interface RawWorkspaceChange {
  path: string;
  previousPath?: string;
  changeType: FileChangeType;
  diffContent?: string;
  diffSummary?: string;
  detectedAt: string;
}

export interface GitMetadata {
  branch?: string;
  commitSha?: string;
  diffStatByFile: Record<string, string>;
}

export interface QueuedBatch {
  batchId: string;
  idempotencyKey: string;
  projectId: EntityId;
  request: SyncChangesRequest;
  attempts: number;
  enqueuedAt: string;
}

export interface ExtensionStateStore {
  get<T>(key: string, defaultValue: T): T;
  update(key: string, value: unknown): PromiseLike<void>;
}
