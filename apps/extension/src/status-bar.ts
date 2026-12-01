import type { SyncStatus } from './types.js';

export interface StatusBarTarget {
  text: string;
  tooltip?: string | { value: string };
  command?: string | { command: string; title: string };
  show(): void;
  hide(): void;
}

const STATUS_LABELS: Record<SyncStatus, string> = {
  Disconnected: '$(plug) QAG: Disconnected',
  Syncing: '$(sync~spin) QAG: Syncing',
  Synced: '$(check) QAG: Synced',
  Offline: '$(cloud-offline) QAG: Offline',
  Stale: '$(warning) QAG: Stale',
  'Backend Error': '$(error) QAG: Backend Error',
  'Authentication Required': '$(key) QAG: Sign-in Required',
};

export class SyncStatusBar {
  private current: SyncStatus = 'Disconnected';

  constructor(private readonly item: StatusBarTarget) {
    this.item.command = 'qag.openDashboard';
    this.setStatus('Disconnected');
    this.item.show();
  }

  get status(): SyncStatus {
    return this.current;
  }

  setStatus(status: SyncStatus, detail?: string): void {
    this.current = status;
    this.item.text = STATUS_LABELS[status];
    this.item.tooltip = detail
      ? `Quality Assurance Guardian — ${status}: ${detail}`
      : `Quality Assurance Guardian — ${status}`;
  }

  dispose(): void {
    this.item.hide();
  }
}
