import { describe, expect, it } from 'vitest';
import { CollectionGate } from '../collection-gate.js';
import type { ProjectConsentConfig, RawWorkspaceChange } from '../types.js';

function makeConsent(overrides?: Partial<ProjectConsentConfig>): ProjectConsentConfig {
  return {
    projectId: 'proj_test_01',
    uploadDiffMode: 'summary_only',
    allowSync: true,
    explicitScopes: [],
    extraIgnorePatterns: [],
    ...overrides,
  };
}

describe('CollectionGate (Permission Gate 1)', () => {
  it('drops ignored paths and sensitive files (.env, keys, gitignore)', () => {
    const gate = new CollectionGate(['dist/**', '*.log']);
    const changes: RawWorkspaceChange[] = [
      { path: '.env', changeType: 'modified', detectedAt: '2026-11-29T00:00:00Z' },
      { path: 'config/.env.production', changeType: 'added', detectedAt: '2026-11-29T00:00:00Z' },
      { path: 'certs/server.key', changeType: 'added', detectedAt: '2026-11-29T00:00:00Z' },
      { path: 'dist/bundle.js', changeType: 'modified', detectedAt: '2026-11-29T00:00:00Z' },
      { path: 'debug.log', changeType: 'modified', detectedAt: '2026-11-29T00:00:00Z' },
      { path: 'src/index.ts', changeType: 'modified', detectedAt: '2026-11-29T00:00:00Z' },
    ];

    const res = gate.evaluate(changes, makeConsent());
    expect(res.accepted.map((c) => c.path)).toEqual(['src/index.ts']);
    expect(res.droppedIgnored).toEqual([
      '.env',
      'config/.env.production',
      'certs/server.key',
      'dist/bundle.js',
      'debug.log',
    ]);
  });

  it('redacts secrets in diffs so secrets never leave the workspace', () => {
    const gate = new CollectionGate();
    const changes: RawWorkspaceChange[] = [
      {
        path: 'src/config.ts',
        changeType: 'modified',
        diffContent: '+ const key = "AKIAIOSFODNN7EXAMPLE";\n+ const gh = "ghp_1234567890abcdefghij1234";',
        detectedAt: '2026-11-29T00:00:00Z',
      },
    ];

    const resFull = gate.evaluate(changes, makeConsent({ uploadDiffMode: 'full' }));
    expect(resFull.accepted).toHaveLength(1);
    expect(resFull.accepted[0].diff_summary).not.toContain('AKIAIOSFODNN7EXAMPLE');
    expect(resFull.accepted[0].diff_summary).not.toContain('ghp_1234567890abcdefghij1234');
    expect(resFull.accepted[0].diff_summary).toContain('[REDACTED_SECRET]');
    expect(resFull.redactedCount).toBe(1);
  });

  it('respects upload_diff_mode: summary_only and none', () => {
    const gate = new CollectionGate();
    const changes: RawWorkspaceChange[] = [
      {
        path: 'src/app.ts',
        changeType: 'modified',
        diffContent: '+ line1\n+ line2\n- oldLine\n',
        detectedAt: '2026-11-29T00:00:00Z',
      },
    ];

    const summaryRes = gate.evaluate(changes, makeConsent({ uploadDiffMode: 'summary_only' }));
    expect(summaryRes.accepted[0].diff_summary).toBe('summary_only: +2 -1 lines');

    const noneRes = gate.evaluate(changes, makeConsent({ uploadDiffMode: 'none' }));
    expect(noneRes.accepted[0].diff_summary).toBeUndefined();
  });

  it('enforces explicit workspace scope and allowSync consent', () => {
    const gate = new CollectionGate();
    const changes: RawWorkspaceChange[] = [
      { path: 'apps/api/main.py', changeType: 'modified', detectedAt: '2026-11-29T00:00:00Z' },
      { path: 'apps/web/index.tsx', changeType: 'modified', detectedAt: '2026-11-29T00:00:00Z' },
    ];

    const scoped = gate.evaluate(changes, makeConsent({ explicitScopes: ['apps/api/**'] }));
    expect(scoped.accepted.map((c) => c.path)).toEqual(['apps/api/main.py']);
    expect(scoped.droppedOutOfScope).toEqual(['apps/web/index.tsx']);

    const disabled = gate.evaluate(changes, makeConsent({ allowSync: false }));
    expect(disabled.accepted).toHaveLength(0);
    expect(disabled.droppedOutOfScope).toEqual(['apps/api/main.py', 'apps/web/index.tsx']);
  });
});
