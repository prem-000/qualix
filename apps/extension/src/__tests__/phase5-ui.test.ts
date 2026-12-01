import path from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import type * as vscode from 'vscode';

const webviewPanels: Array<{
  viewType: string;
  title: string;
  html: string;
  reveal: ReturnType<typeof vi.fn>;
  dispose: ReturnType<typeof vi.fn>;
  triggerMessage: (msg: unknown) => Promise<void>;
}> = [];

vi.mock('vscode', () => {
  class Diagnostic {
    source?: string;
    code?: string | number;
    constructor(
      public range: unknown,
      public message: string,
      public severity: number,
    ) {}
  }

  class Range {
    start: { line: number; character: number };
    end: { line: number; character: number };
    constructor(sl: number, sc: number, el: number, ec: number) {
      this.start = { line: sl, character: sc };
      this.end = { line: el, character: ec };
    }
  }

  class CodeAction {
    command?: unknown;
    edit?: unknown;
    constructor(
      public title: string,
      public kind?: unknown,
    ) {}
  }

  class TreeItem {
    description?: string;
    tooltip?: string;
    contextValue?: string;
    command?: unknown;
    constructor(
      public label: string,
      public collapsibleState?: number,
    ) {}
  }

  class EventEmitter<T> {
    private listeners: Array<(e: T) => void> = [];
    event = (listener: (e: T) => void) => {
      this.listeners.push(listener);
      return { dispose: () => {} };
    };
    fire(data?: T): void {
      for (const l of this.listeners) {
        l(data as T);
      }
    }
    dispose(): void {
      this.listeners = [];
    }
  }

  return {
    Diagnostic,
    Range,
    CodeAction,
    TreeItem,
    EventEmitter,
    ViewColumn: { One: 1 },
    DiagnosticSeverity: { Error: 0, Warning: 1, Information: 2, Hint: 3 },
    CodeActionKind: { QuickFix: 'quickfix' },
    TreeItemCollapsibleState: { None: 0, Collapsed: 1, Expanded: 2 },
    Uri: {
      file: (fsPath: string) => ({ fsPath, path: fsPath, toString: () => `file://${fsPath}` }),
      parse: (val: string) => ({ fsPath: val, path: val, toString: () => val }),
    },
    window: {
      createWebviewPanel: vi.fn((viewType: string, title: string) => {
        let onMsg: ((m: unknown) => Promise<void> | void) | null = null;
        let currentHtml = '';
        const panelObj = {
          viewType,
          title,
          get html() {
            return currentHtml;
          },
          webview: {
            get html() {
              return currentHtml;
            },
            set html(v: string) {
              currentHtml = v;
            },
            onDidReceiveMessage: (cb: (m: unknown) => Promise<void> | void) => {
              onMsg = cb;
              return { dispose: () => {} };
            },
          },
          reveal: vi.fn(),
          dispose: vi.fn(),
          onDidDispose: vi.fn(() => ({ dispose: () => {} })),
          triggerMessage: async (msg: unknown) => {
            if (onMsg) {
              await onMsg(msg);
            }
          },
        };
        webviewPanels.push(panelObj);
        return panelObj;
      }),
      showInformationMessage: vi.fn(async () => undefined),
      showWarningMessage: vi.fn(async () => undefined),
    },
  };
});

import type { MasterPlanResponse } from '@qag/api-contracts';
import { QagApiError } from '@qag/api-contracts/client';
import type { ProjectEvent } from '@qag/event-schemas';
import type { Finding } from '@qag/shared-types';
import {
  FindingsDiagnosticsManager,
  ProposedFixCodeActionProvider,
} from '../diagnostics.js';
import { PatchReviewWebview } from '../patch-review.js';
import { PlanWebviewController, TaskTreeDataProvider } from '../plan-treeview.js';

function samplePlan(): MasterPlanResponse {
  return {
    project_id: 'proj_ext_1',
    plan_version: 3,
    plan_status: 'active',
    current_phase: 'website',
    tasks: [
      {
        id: 'TASK-001',
        project_id: 'proj_ext_1',
        name: 'Core Auth',
        status: 'Verified',
        priority: 'critical',
        owner: 'implementation',
        scope: ['apps/api/auth/**'],
        acceptance_criteria: ['JWT passes'],
        evidence_refs: ['ev-1'],
        version: 2,
      },
      {
        id: 'TASK-002',
        project_id: 'proj_ext_1',
        name: 'UI Panel <script>alert(1)</script>',
        status: 'Ready',
        priority: 'high',
        owner: 'implementation',
        scope: ['apps/web/**'],
        acceptance_criteria: ['Render clean'],
        depends_on: ['TASK-001'],
        version: 1,
      },
    ],
    dependencies: [{ task_id: 'TASK-002', depends_on_task_id: 'TASK-001' }],
    next_eligible_task_ids: ['TASK-002'],
    updated_at: '2026-11-29T10:00:00Z',
  };
}

describe('Extension Phase 5 UI & Review Views (P5-16, P5-17, P5-18)', () => {
  it('renders a non-empty persisted plan with tasks and dependencies', () => {
    const rawPlan = JSON.parse(JSON.stringify({
      schema_version: 1,
      project_id: 'proj_b9622ab265044d20',
      plan_version: 1,
      plan_status: 'pending_approval',
      current_phase: 'decision_engine',
      tasks: Array.from({ length: 9 }, (_, index) => ({
        id: `TASK-${String(index + 1).padStart(3, '0')}`,
        project_id: 'proj_b9622ab265044d20',
        name: `Persistent task ${index + 1}`,
        status: 'Planned',
        priority: index === 8 ? 'critical' : 'medium',
        owner: index === 8 ? 'testing' : 'implementation',
        scope: ['**/*'],
        acceptance_criteria: ['The task has verifiable automated evidence.'],
        depends_on: index === 0 ? [] : [`TASK-${String(index).padStart(3, '0')}`],
        evidence_refs: [],
        version: 1,
        created_at: '2026-11-29T22:42:00Z',
        updated_at: '2026-11-29T22:42:00Z',
      })),
      dependencies: Array.from({ length: 8 }, (_, index) => ({
        task_id: `TASK-${String(index + 2).padStart(3, '0')}`,
        depends_on_task_id: `TASK-${String(index + 1).padStart(3, '0')}`,
      })),
      next_eligible_task_ids: [],
      recent_decisions: [],
      revisions: [],
      updated_at: '2026-11-29T22:42:00Z',
    })) as MasterPlanResponse;
    const plan = rawPlan;

    webviewPanels.length = 0;
    const planWebview = new PlanWebviewController();
    planWebview.show('proj_b9622ab265044d20', plan);

    expect(webviewPanels).toHaveLength(1);
    expect(webviewPanels[0].html).toContain('Tasks (9)');
    expect(webviewPanels[0].html).toContain('TASK-009');
    expect(webviewPanels[0].html).toContain('<li>');
    expect(webviewPanels[0].html).not.toContain('<tbody><tr><td colspan="7">No tasks</td></tr></tbody>');
  });

  it('renders task tree & plan webview, escapes untrusted text, and refreshes on SSE event (P5-16)', async () => {
    const provider = new TaskTreeDataProvider();
    const plan = samplePlan();
    const refreshSpy = vi.fn(async () => {
      provider.updatePlan({ ...plan, plan_version: 4 });
    });
    provider.setRefreshHandler(refreshSpy);
    provider.updatePlan(plan);

    const roots = provider.getChildren();
    expect(roots.length).toBe(3);
    expect(provider.getTreeItem(roots[0]).label).toContain('Plan v3');

    const eligibleGroup = roots.find((r) => r.kind === 'group' && r.groupId === 'eligible');
    const eligibleChildren = provider.getChildren(eligibleGroup);
    expect(eligibleChildren).toHaveLength(1);
    expect(provider.getTreeItem(eligibleChildren[0]).label).toContain('TASK-002');

    // Trigger live update via SSE ProjectEvent
    const sseEvent: ProjectEvent = {
      id: 'evt-1',
      sequence: 5,
      project_id: 'proj_ext_1',
      type: 'task.status_changed',
      actor: { kind: 'system', name: 'decision_engine' },
      task_id: 'TASK-002',
      payload: { from_status: 'Ready', to_status: 'Assigned' },
      occurred_at: '2026-11-29T10:01:00Z',
    };
    await provider.applyEvent(sseEvent);
    expect(refreshSpy).toHaveBeenCalledTimes(1);
    expect(provider.getPlan()?.plan_version).toBe(4);

    // Plan webview renders dependencies & escapes injected HTML in task name
    webviewPanels.length = 0;
    const planWebview = new PlanWebviewController();
    planWebview.show('proj_ext_1', plan);
    expect(webviewPanels).toHaveLength(1);
    expect(webviewPanels[0].html).toContain('TASK-002');
    expect(webviewPanels[0].html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;');
    expect(webviewPanels[0].html).not.toContain('<script>alert(1)</script>');
  });

  it('maps findings to VS Code diagnostics and offers approval-gated code actions without direct edits (P5-17)', () => {
    const setSpy = vi.fn();
    const clearSpy = vi.fn();
    const collection = {
      name: 'qag-findings',
      set: setSpy,
      delete: vi.fn(),
      clear: clearSpy,
      forEach: vi.fn(),
      get: vi.fn(),
      has: vi.fn(),
      dispose: vi.fn(),
    } as unknown as vscode.DiagnosticCollection;

    const root = path.resolve('/tmp/qualix-repo');
    const manager = new FindingsDiagnosticsManager(root, collection);

    const openFinding: Finding = {
      id: 'F-100',
      project_id: 'proj_ext_1',
      task_id: 'TASK-002',
      category: 'security',
      severity: 'high',
      status: 'open',
      message: 'Avoid unescaped HTML sink',
      rule_id: 'SEC-01',
      evidence_id: 'ev-99',
      file_refs: [{ path: 'apps/web/src/page.tsx', line: 15, column: 3 }],
      proposed_fix: {
        description: 'Sanitize innerHTML output',
        diff_ref: 'artifact:art-fix-100',
        requires_approval: true,
      },
      certainty: 'verified_fact',
      verified_by_auditor: true,
    };

    const resolvedFinding: Finding = {
      ...openFinding,
      id: 'F-101',
      status: 'resolved',
      message: 'Already fixed',
    };

    manager.updateFindings([openFinding, resolvedFinding]);
    expect(setSpy).toHaveBeenCalledTimes(1);
    const [uriArg, diagsArg] = setSpy.mock.calls[0] as [vscode.Uri, vscode.Diagnostic[]];
    expect(path.normalize(uriArg.fsPath)).toContain(path.normalize('apps/web/src/page.tsx'));
    expect(diagsArg).toHaveLength(1);
    expect(diagsArg[0].range.start.line).toBe(14); // 1-based line 15 -> 0-based line 14
    expect(diagsArg[0].severity).toBe(0); // high -> Error

    const provider = new ProposedFixCodeActionProvider(manager);
    const doc = { uri: uriArg } as unknown as vscode.TextDocument;
    const cursorRange = {
      start: { line: 14, character: 0 },
      end: { line: 14, character: 10 },
    } as unknown as vscode.Range;

    const actions = provider.provideCodeActions(doc, cursorRange, {
      diagnostics: diagsArg,
      triggerKind: 1,
      only: undefined,
    } as unknown as vscode.CodeActionContext);

    expect(actions).toHaveLength(1);
    expect(actions[0].title).toContain('Approval Required');
    expect(actions[0].edit).toBeUndefined(); // Never auto-edits workspace
    expect(actions[0].command?.command).toBe('qag.reviewPatch');
  });

  it('opens PatchReviewWebview with diff+evidence and submits idempotent Approve/Reject/Rework decisions (P5-18)', async () => {
    webviewPanels.length = 0;
    const recordApproval = vi.fn(async (_pid, body, _key) => ({
      approval: {
        id: 'appr-99',
        project_id: 'proj_ext_1',
        subject_ref: body.subject_ref,
        action_type: body.action_type,
        decision: body.decision,
        actor: { kind: 'user' as const, name: 'dev' },
        created_at: '2026-11-29T10:10:00Z',
      },
      idempotent_replay: false,
      resulting_task_status: null,
    }));
    const getArtifactDetail = vi.fn(async () => ({
      artifact_id: 'art-fix-100',
      project_id: 'proj_ext_1',
      content_type: 'text/x-diff',
      checksum_sha256: 'abc',
      content: '--- a/page.tsx\n+++ b/page.tsx\n-unsafe\n+safe',
    }));

    const webview = new PatchReviewWebview({ recordApproval, getArtifactDetail });
    await webview.open({
      projectId: 'proj_ext_1',
      subjectRef: 'finding:F-100',
      taskId: 'TASK-002',
      taskVersion: 1,
      agentName: 'security',
      summary: 'Sanitize innerHTML output',
      diffRef: 'artifact:art-fix-100',
      evidenceRefs: ['evidence:ev-99'],
    });

    expect(getArtifactDetail).toHaveBeenCalledWith('proj_ext_1', 'art-fix-100');
    const panel = webviewPanels.at(-1)!;
    expect(panel.html).toContain('TASK-002');
    expect(panel.html).toContain('security');
    expect(panel.html).toContain('evidence:ev-99');
    expect(panel.html).toContain('--- a/page.tsx');

    await panel.triggerMessage({ command: 'rework', comment: 'Need test assertion too' });
    expect(recordApproval).toHaveBeenCalledWith(
      'proj_ext_1',
      expect.objectContaining({
        subject_ref: 'finding:F-100',
        decision: 'rework',
        comment: 'Need test assertion too',
        expected_task_version: 1,
      }),
      expect.stringMatching(/^ext-appr-/),
    );
    expect(panel.html).toContain('Recorded decision &quot;rework&quot;');

    // Verify 409 conflict notice is rendered cleanly
    recordApproval.mockRejectedValueOnce(
      new QagApiError(409, { code: 'conflict', message: 'stale version', request_id: 'r1', timestamp: '2026-11-29T10:11:00Z' }, 'conflict'),
    );
    await panel.triggerMessage({ command: 'approve' });
    expect(panel.html).toContain('Version conflict (409)');
  });
});
