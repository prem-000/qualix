import { describe, expect, it, vi } from 'vitest';
vi.mock('vscode', () => ({}));
import type * as vscode from 'vscode';
import {
  VsCodeAiCapabilityDiscoverer,
  VsCodeLanguageModelAdapter,
  sanitizeTaskSnippets,
} from '../ai-capabilities.js';

function makeMockModel(
  responseChunks: string[],
  overrides?: Partial<vscode.LanguageModelChat>,
): vscode.LanguageModelChat {
  return {
    id: 'copilot-gpt-4o',
    name: 'GPT-4o',
    vendor: 'copilot',
    family: 'gpt-4o',
    version: '2026-01',
    maxInputTokens: 64000,
    countTokens: async (text) => String(text).length,
    sendRequest: async () => ({
      text: (async function* () {
        for (const chunk of responseChunks) {
          yield chunk;
        }
      })(),
      stream: (async function* () {
        for (const chunk of responseChunks) {
          yield { value: chunk };
        }
      })(),
    }),
    ...overrides,
  };
}

describe('M5 VS Code AI Capability Discovery & LM Adapter', () => {
  it('reports unsupported cleanly when vscode.lm is absent (e.g., Antigravity host)', async () => {
    const discoverer = new VsCodeAiCapabilityDiscoverer(
      {} as Pick<typeof vscode.lm, 'selectChatModels'>,
      false,
    );
    const report = await discoverer.discover();
    expect(report.hostKind).toBe('unsupported');
    expect(report.lmApiAvailable).toBe(false);
    expect(report.available).toBe(false);
    expect(report.models).toEqual([]);
  });

  it('discovers available models and handles empty model list without fabricating', async () => {
    const mockModel = makeMockModel([]);
    const discoverer = new VsCodeAiCapabilityDiscoverer(
      { selectChatModels: async () => [mockModel] },
      true,
    );
    const report = await discoverer.discover();
    expect(report.hostKind).toBe('vscode_lm');
    expect(report.available).toBe(true);
    expect(report.models[0]).toMatchObject({
      id: 'copilot-gpt-4o',
      vendor: 'copilot',
      family: 'gpt-4o',
      requiresUserConsent: true,
    });

    const emptyDiscoverer = new VsCodeAiCapabilityDiscoverer(
      { selectChatModels: async () => [] },
      false,
    );
    const emptyReport = await emptyDiscoverer.discover();
    expect(emptyReport.available).toBe(false);
    expect(emptyReport.models).toEqual([]);
  });

  it('sanitizes sensitive snippets and redacts secrets before sending model context', () => {
    const { safeSnippets, rejectedPaths } = sanitizeTaskSnippets([
      { path: '.env.local', content: 'SECRET=123' },
      { path: 'src/app.ts', content: 'const k = "sk-1234567890abcdefghij1234";' },
    ]);
    expect(rejectedPaths).toEqual(['.env.local']);
    expect(safeSnippets).toHaveLength(1);
    expect(safeSnippets[0]?.content).toContain('[REDACTED_SECRET]');
    expect(safeSnippets[0]?.content).not.toContain('sk-1234567890');
  });

  it('invokes mocked VS Code model and parses structured JSON response', async () => {
    const model = makeMockModel([
      '```json\n{"summary":"Added unit tests","proposed_changes":[{"path":"src/a.ts","rationale":"Fix bug"}],"verification_notes":["Run vitest"]}\n```',
    ]);
    const adapter = new VsCodeLanguageModelAdapter(
      { selectChatModels: async () => [model] },
      { User: (content) => ({ role: 1, content }) as unknown as vscode.LanguageModelChatMessage },
    );
    const res = await adapter.invokeTaskAssistance({
      projectId: 'proj_1',
      taskId: 'TASK-1',
      taskName: 'Fix bug',
      objective: 'Fix bug in src/a.ts',
      scope: ['src/a.ts'],
      acceptanceCriteria: ['Tests pass'],
    });
    expect(res.status).toBe('completed');
    expect(res.provider).toBe('copilot');
    expect(res.model).toBe('copilot-gpt-4o');
    expect(res.output?.summary).toBe('Added unit tests');
    expect(res.output?.proposedChanges).toHaveLength(1);
  });

  it('handles permission denied, no-model-available, cancellation, and timeout', async () => {
    const permErr = Object.assign(new Error('User denied consent'), { code: 'NoPermissions' });
    const permAdapter = new VsCodeLanguageModelAdapter(
      {
        selectChatModels: async () => {
          throw permErr;
        },
      },
      { User: (c) => ({ role: 1, content: c }) as unknown as vscode.LanguageModelChatMessage },
    );
    const permRes = await permAdapter.invokeTaskAssistance({
      projectId: 'proj_1',
      taskId: 'TASK-1',
      taskName: 'T',
      objective: 'O',
      scope: ['a.ts'],
      acceptanceCriteria: ['C'],
    });
    expect(permRes.status).toBe('permission_denied');
    expect(permRes.requiresUserAction).toBe(true);

    const noModelAdapter = new VsCodeLanguageModelAdapter(
      { selectChatModels: async () => [] },
      { User: (c) => ({ role: 1, content: c }) as unknown as vscode.LanguageModelChatMessage },
    );
    const noModelRes = await noModelAdapter.invokeTaskAssistance({
      projectId: 'proj_1',
      taskId: 'TASK-1',
      taskName: 'T',
      objective: 'O',
      scope: ['a.ts'],
      acceptanceCriteria: ['C'],
    });
    expect(noModelRes.status).toBe('unavailable');

    const cancelledToken = {
      isCancellationRequested: true,
      onCancellationRequested: () => ({ dispose: () => {} }),
    } as unknown as vscode.CancellationToken;
    const cancelRes = await noModelAdapter.invokeTaskAssistance({
      projectId: 'proj_1',
      taskId: 'TASK-1',
      taskName: 'T',
      objective: 'O',
      scope: ['a.ts'],
      acceptanceCriteria: ['C'],
      externalToken: cancelledToken,
    });
    expect(cancelRes.status).toBe('cancelled');

    const slowModel = makeMockModel([], {
      sendRequest: async () => {
        await new Promise((r) => setTimeout(r, 80));
        throw new Error('Cancelled');
      },
    });
    const timeoutAdapter = new VsCodeLanguageModelAdapter(
      { selectChatModels: async () => [slowModel] },
      { User: (c) => ({ role: 1, content: c }) as unknown as vscode.LanguageModelChatMessage },
    );
    const timeoutRes = await timeoutAdapter.invokeTaskAssistance({
      projectId: 'proj_1',
      taskId: 'TASK-1',
      taskName: 'T',
      objective: 'O',
      scope: ['a.ts'],
      acceptanceCriteria: ['C'],
      timeoutMs: 15,
    });
    expect(timeoutRes.status).toBe('timed_out');
  });
});
