import { describe, expect, it, vi } from 'vitest';
vi.mock('vscode', () => ({}));
import type { AgentSessionSummary } from '@qag/api-contracts/client';
import type { MasterPlanResponse, ProjectSummaryResponse } from '@qag/api-contracts';
import type { ProjectEvent } from '@qag/event-schemas';
import {
  ActivityHelpWebviewController,
  ActivityTreeDataProvider,
  QUICK_HELP_ITEMS,
  deriveActivitySnapshot,
} from '../activity-help.js';

const baseSummary: ProjectSummaryResponse = {
  schema_version: 1,
  project: {
    id: 'proj_1',
    name: 'QUALIX',
    owner: 'user_1',
    current_phase: 'implementation',
    plan_version: 2,
    plan_status: 'active',
    settings: {
      allow_auto_apply_patches: false,
      allow_network_tools: false,
      model_provider: 'gemini',
      model_consent_granted: true,
      sensitive_ignore_patterns: [],
    },
    created_at: '2026-11-30T10:00:00Z',
    updated_at: '2026-11-30T12:00:00Z',
  },
  task_counts: {
    Planned: 0,
    Ready: 0,
    Assigned: 0,
    InProgress: 1,
    Verification: 0,
    Verified: 1,
    Rework: 0,
    Blocked: 0,
  },
  last_sequence: 12,
  data_stale: false,
};

const basePlan: MasterPlanResponse = {
  schema_version: 1,
  project_id: 'proj_1',
  plan_version: 2,
  plan_status: 'active',
  tasks: [
    {
      id: 'TASK-1',
      project_id: 'proj_1',
      name: 'Verified setup',
      status: 'Verified',
      priority: 'high',
      owner: 'implementation',
      scope: ['README.md'],
      acceptance_criteria: ['Done'],
      depends_on: [],
      requirement_refs: [],
      evidence_refs: ['ev_1'],
      version: 2,
    },
    {
      id: 'TASK-2',
      project_id: 'proj_1',
      name: 'Run security scan',
      status: 'InProgress',
      priority: 'high',
      owner: 'security',
      scope: ['apps/api/**'],
      acceptance_criteria: ['Zero high findings'],
      depends_on: ['TASK-1'],
      requirement_refs: [],
      evidence_refs: [],
      version: 3,
    },
  ],
  dependencies: [],
  next_eligible_task_ids: [],
};

const baseSession: AgentSessionSummary = {
  id: 'agt_1',
  project_id: 'proj_1',
  user_id: 'user_1',
  agent_name: 'antigravity',
  environment: 'antigravity',
  client_kind: 'mcp',
  status: 'active',
  current_task_id: 'TASK-2',
  leased_scope: ['apps/api/**'],
  started_at: '2026-11-30T11:55:00Z',
  last_heartbeat_at: '2026-11-30T12:00:00Z',
  ended_at: null,
};

const baseEvents: ProjectEvent[] = [
  {
    id: 'evt_1',
    project_id: 'proj_1',
    sequence: 12,
    type: 'tool.finished',
    occurred_at: '2026-11-30T12:00:00Z',
    task_id: 'TASK-2',
    attempt: 1,
    actor: { kind: 'agent', name: 'security', id: 'agt_sec' },
    payload: { tool: 'scan.semgrep', status: 'success' },
  },
];

describe('M3 Agent Activity & Extension Quick Help', () => {
  it('renders disconnected, loading, offline, error, and empty states without fabricating activity', () => {
    for (const state of ['disconnected', 'loading', 'offline', 'error'] as const) {
      const snap = deriveActivitySnapshot({
        connectionState: state,
        summary: null,
        plan: null,
        sessions: [],
        events: [],
        errorMessage: state === 'error' ? '500 Internal Error' : null,
      });
      expect(snap.connectionState).toBe(state);
      expect(snap.agents).toEqual([]);
      expect(snap.history).toEqual([]);
      expect(snap.current.status).toBe('Idle');
    }

    const emptyReady = deriveActivitySnapshot({
      connectionState: 'ready',
      summary: baseSummary,
      plan: { ...basePlan, tasks: [] },
      sessions: [],
      events: [],
    });
    expect(emptyReady.current.status).toBe('Idle');
    expect(emptyReady.agents).toEqual([]);
    expect(emptyReady.history).toEqual([]);
  });

  it('derives real Running, Waiting for Approval, Planning, and Completed statuses from backend data', () => {
    const running = deriveActivitySnapshot({
      connectionState: 'ready',
      summary: baseSummary,
      plan: basePlan,
      sessions: [baseSession],
      events: baseEvents,
    });
    expect(running.current.status).toBe('Running');
    expect(running.current.taskId).toBe('TASK-2');
    expect(running.current.assignedAgent).toBe('antigravity');
    expect(running.agents.length).toBe(2);
    expect(running.history[0]?.label).toBe('Tool executed');

    const approval = deriveActivitySnapshot({
      connectionState: 'ready',
      summary: baseSummary,
      plan: basePlan,
      sessions: [baseSession],
      events: baseEvents,
      pendingApprovalsCount: 1,
    });
    expect(approval.current.status).toBe('Waiting for Approval');

    const planning = deriveActivitySnapshot({
      connectionState: 'ready',
      summary: baseSummary,
      plan: { ...basePlan, plan_status: 'pending_approval' },
      sessions: [],
      events: [],
    });
    expect(planning.current.status).toBe('Planning');

    const completed = deriveActivitySnapshot({
      connectionState: 'ready',
      summary: baseSummary,
      plan: { ...basePlan, tasks: [basePlan.tasks[0]] },
      sessions: [],
      events: [],
    });
    expect(completed.current.status).toBe('Completed');
  });

  it('keeps completed_unverified distinct from independently verified completion', () => {
    const event: ProjectEvent = {
      id: 'evt_unverified',
      project_id: 'proj_1',
      sequence: 13,
      type: 'agent.finished',
      occurred_at: '2026-11-30T12:01:00Z',
      task_id: 'TASK-1',
      attempt: 1,
      actor: { kind: 'agent', name: 'implementation', id: 'agt_2' },
      payload: {
        agent: 'implementation',
        status: 'completed_unverified',
        summary: 'Execution finished; awaiting independent verification.',
        evidence_refs: [],
      },
      schema_version: 1,
    };
    const snapshot = deriveActivitySnapshot({
      connectionState: 'ready',
      summary: baseSummary,
      plan: { ...basePlan, tasks: [basePlan.tasks[0]] },
      sessions: [],
      events: [event],
    });

    expect(snapshot.current.status).toBe('Completed (Unverified)');
    expect(snapshot.current.status).not.toBe('Completed');
    expect(snapshot.agents[0]?.status).toBe('Completed (Unverified)');
    expect(snapshot.history[0]?.label).toBe('Agent execution completed (unverified)');
  });

  it('populates ActivityTreeDataProvider groups and Quick Help commands', () => {
    const tree = new ActivityTreeDataProvider();
    const snap = deriveActivitySnapshot({
      connectionState: 'ready',
      summary: baseSummary,
      plan: basePlan,
      sessions: [baseSession],
      events: baseEvents,
    });
    tree.updateSnapshot(snap);

    const roots = tree.getChildren();
    expect(roots).toHaveLength(4);

    const helpNodes = tree.getChildren(roots[3]);
    expect(helpNodes).toHaveLength(QUICK_HELP_ITEMS.length);
    const firstHelpItem = tree.getTreeItem(helpNodes[0]);
    expect(firstHelpItem.command?.command).toBe('qag.connect');
  });

  it('renders dark editorial HTML with XSS escaping and all sections', () => {
    const controller = new ActivityHelpWebviewController(vi.fn(), vi.fn());
    const snap = deriveActivitySnapshot({
      connectionState: 'ready',
      summary: {
        ...baseSummary,
        project: { ...baseSummary.project, name: '<script>alert(1)</script>' },
      },
      plan: basePlan,
      sessions: [baseSession],
      events: baseEvents,
    });
    const html = controller.renderHtml(snap);
    expect(html).toContain('QUALIX Activity &amp; Help');
    expect(html).not.toContain('<script>alert(1)</script>');
    expect(html).toContain('antigravity');
    expect(html).toContain('Tool executed');
    expect(html).toContain('Connect Workspace');
    expect(html).toContain('Open Dashboard');
  });
});
