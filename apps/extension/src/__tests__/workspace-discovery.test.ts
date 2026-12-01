import { describe, expect, it } from 'vitest';
import { detectProjectTypes, stableWorkspaceProjectId, workspaceDisplayName } from '../workspace-discovery.js';

describe('workspace discovery', () => {
  it('identifies Next.js, React, and Node.js without executing project scripts', () => {
    expect(
      detectProjectTypes({
        packageJson: JSON.stringify({
          dependencies: { next: '16', react: '19' },
          scripts: { postinstall: 'echo should-not-run' },
        }),
      }),
    ).toEqual(['Node.js', 'Next.js', 'React']);
  });

  it('identifies Python, FastAPI, and Java manifests', () => {
    expect(
      detectProjectTypes({
        pyprojectToml: '[project]\ndependencies = ["fastapi>=0.1"]',
        pomXml: '<project/>',
      }),
    ).toEqual(['Python', 'FastAPI', 'Java']);
  });

  it('uses a stable workspace-scoped project id and a folder display name', () => {
    expect(stableWorkspaceProjectId('C:\\work\\sample')).toBe(
      stableWorkspaceProjectId('c:\\WORK\\sample'),
    );
    expect(workspaceDisplayName('C:\\work\\sample')).toBe('sample');
    expect(detectProjectTypes({})).toEqual(['Other']);
  });
});
