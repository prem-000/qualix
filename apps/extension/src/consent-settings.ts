import type { EntityId } from '@qag/shared-types';
import type { ExtensionStateStore, ProjectConsentConfig, UploadDiffMode } from './types.js';

const CONSENT_STORAGE_KEY = 'qag.projectConsent';

export function defaultConsentConfig(projectId: EntityId): ProjectConsentConfig {
  return {
    projectId,
    uploadDiffMode: 'summary_only',
    allowSync: true,
    explicitScopes: [],
    extraIgnorePatterns: [],
  };
}

export class ConsentSettingsManager {
  constructor(private readonly store: ExtensionStateStore) {}

  getConsent(projectId: EntityId): ProjectConsentConfig {
    const all = this.store.get<Record<string, Partial<ProjectConsentConfig>>>(
      CONSENT_STORAGE_KEY,
      {},
    );
    const saved = all[projectId];
    const base = defaultConsentConfig(projectId);
    if (!saved) {
      return base;
    }
    return {
      projectId,
      uploadDiffMode: saved.uploadDiffMode ?? base.uploadDiffMode,
      allowSync: saved.allowSync ?? base.allowSync,
      explicitScopes: Array.isArray(saved.explicitScopes)
        ? saved.explicitScopes
        : base.explicitScopes,
      extraIgnorePatterns: Array.isArray(saved.extraIgnorePatterns)
        ? saved.extraIgnorePatterns
        : base.extraIgnorePatterns,
    };
  }

  async setConsent(
    projectId: EntityId,
    patch: Partial<Omit<ProjectConsentConfig, 'projectId'>>,
  ): Promise<ProjectConsentConfig> {
    const all = this.store.get<Record<string, Partial<ProjectConsentConfig>>>(
      CONSENT_STORAGE_KEY,
      {},
    );
    const merged: ProjectConsentConfig = {
      ...this.getConsent(projectId),
      ...patch,
      projectId,
    };
    await this.store.update(CONSENT_STORAGE_KEY, {
      ...all,
      [projectId]: merged,
    });
    return merged;
  }

  async setUploadDiffMode(
    projectId: EntityId,
    mode: UploadDiffMode,
  ): Promise<ProjectConsentConfig> {
    return this.setConsent(projectId, { uploadDiffMode: mode });
  }
}
