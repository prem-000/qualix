import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import type {
  AgentSessionListResponse,
  AutonomousExecutionResponse,
  QagApiClient,
  ReassessmentItem,
  ReassessmentListResponse,
  RoutingDecisionResponse,
  RoutingObservabilityResponse,
} from '@qag/api-contracts/client';
import type {
  ApprovalListResponse,
  FindingsListResponse,
  MasterPlanResponse,
  ProjectSummaryResponse,
} from '@qag/api-contracts';
import type { Project, ProjectSettings } from '@qag/shared-types';
import { OperationsView } from '@/components/OperationsView';
import { QagWorkspaceApp } from '@/components/QagWorkspaceApp';
import { ReassessmentView } from '@/components/ReassessmentView';

const samplePlan: MasterPlanResponse = {
  project_id: 'proj-m8',
  plan_version: 2,
  plan_status: 'active',
  current_phase: 'website',
  next_eligible_task_ids: ['TASK-101'],
  dependencies: [],
  updated_at: '2026-12-01T00:00:00Z',
  tasks: [
    {
      id: 'TASK-101',
      project_id: 'proj-m8',
      name: 'Implement Billing Webhook',
      description: 'Verify HMAC signature and persist invoice state.',
      phase: 'website',
      status: 'Ready',
      priority: 'high',
      owner: 'implementation',
      scope: ['apps/api/billing.py'],
      acceptance_criteria: ['Webhook test passes'],
      depends_on: [],
      evidence_refs: [],
      version: 1,
    },
  ],
};

const sampleSessions: AgentSessionListResponse = {
  project_id: 'proj-m8',
  total: 1,
  sessions: [
    {
      id: 'sess-1',
      project_id: 'proj-m8',
      user_id: 'user-1',
      agent_name: 'antigravity-coder',
      environment: 'antigravity',
      client_kind: 'mcp',
      status: 'active',
      current_task_id: 'TASK-101',
      leased_scope: ['apps/api/billing.py'],
      started_at: '2026-12-01T00:00:00Z',
      last_heartbeat_at: '2026-12-01T00:05:00Z',
    },
  ],
};

const sampleRoutingObs: RoutingObservabilityResponse = {
  project_id: 'proj-m8',
  models: [
    {
      provider: 'gemini',
      model_id: 'gemini-2.5-pro',
      host_compatibility: 'backend',
      available: true,
      requires_consent: true,
      consent_granted: true,
      historical_success_rate: 0.92,
      sample_count: 12,
    },
    {
      provider: 'vscode_lm',
      model_id: 'copilot-gpt-4o',
      host_compatibility: 'vscode_extension_host',
      available: false,
      unavailable_reason: 'No active VS Code Language Model bridge connected',
      requires_consent: true,
      consent_granted: false,
      sample_count: 0,
    },
  ],
  agents: [
    {
      agent_id: 'internal-implementation',
      kind: 'internal',
      environment: 'backend',
      available: true,
      supported_tools: ['filesystem', 'pytest', 'git'],
      read_only: false,
    },
  ],
  recent_routing_decisions: [
    {
      id: 'dec-1',
      task_id: 'TASK-101',
      rationale: 'Selected internal-implementation with gemini-2.5-pro for write scope.',
      created_at: '2026-12-01T00:04:00Z',
    },
  ],
};

const sampleReassessment: ReassessmentItem = {
  id: 'reass-1',
  project_id: 'proj-m8',
  base_plan_version: 2,
  status: 'pending',
  responsible_agent: 'central-orchestrator',
  confidence: 0.87,
  uncertainties: ['Staging env not probed'],
  summary: 'Billing module exists partially; webhook signature test missing.',
  observed_state: {
    phases: [
      { phase_id: 'phase-1', title: 'Core API', maturity: 'Completed' },
      { phase_id: 'phase-2', title: 'Billing', maturity: 'Partially Completed' },
    ],
  },
  inconsistencies: [
    { description: 'Plan marks Billing as Not Started, but routes exist in apps/api/billing.py.' },
  ],
  proposed_changes: [
    {
      id: 'chg-1',
      summary: 'Mark Billing route scaffolding as Completed',
      rationale: 'Observed apps/api/billing.py with 2 endpoints.',
    },
    {
      id: 'chg-2',
      summary: 'Add HMAC verification unit test task',
      rationale: 'No webhook signature tests found.',
    },
  ],
  original_plan: { version: 2 },
  proposed_plan: { version: 3 },
  created_at: '2026-12-01T00:03:00Z',
};

describe('M8 OperationsView & ReassessmentView', () => {
  it('renders routing, agent sessions, executes task after confirmation, and passes axe', async () => {
    const onRouteTask = vi.fn().mockResolvedValue({
      decision_id: 'dec-2',
      project_id: 'proj-m8',
      task_id: 'TASK-101',
      primary: {
        agent_id: 'internal-implementation',
        agent_kind: 'internal',
        provider: 'gemini',
        model_id: 'gemini-2.5-pro',
        tools: ['filesystem', 'pytest'],
        score: 0.94,
        reasons: ['Read/write capability match'],
      },
      fallback: {
        agent_id: 'antigravity-coder',
        provider: 'antigravity',
        model_id: 'claude-sonnet',
      },
      rejected: [{ candidate: 'vscode-lm-bridge', reason: 'Host unavailable' }],
      requires_human_approval: false,
      rationale: 'Best capability and consent match.',
    } satisfies RoutingDecisionResponse);

    const onExecuteTask = vi.fn().mockResolvedValue({
      project_id: 'proj-m8',
      task_id: 'TASK-101',
      status: 'completed_unverified',
      task_status: 'Verification',
      attempts_used: 1,
      rolled_back_files: [],
      reason: 'Implementation finished; awaiting independent verification.',
    } satisfies AutonomousExecutionResponse);

    const { container } = render(
      <div className="bg-slate-950 p-4 text-slate-100">
        <OperationsView
          plan={samplePlan}
          sessionsResp={sampleSessions}
          routingObs={sampleRoutingObs}
          onRouteTask={onRouteTask}
          onExecuteTask={onExecuteTask}
          onSelectTask={vi.fn()}
        />
      </div>,
    );

    expect(screen.getByText('antigravity-coder')).toBeInTheDocument();
    expect(screen.getByText('gemini / gemini-2.5-pro')).toBeInTheDocument();
    expect(screen.getByText('No active VS Code Language Model bridge connected')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Preview Routing' }));
    await waitFor(() => {
      expect(screen.getByText(/Best capability and consent match/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Host unavailable/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Execute Task' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    await waitFor(() => {
      expect(screen.getByText('Completed (Unverified)')).toBeInTheDocument();
    });

    const results = await axe.run(container);
    expect(results.violations).toEqual([]);
  });

  it('renders ReassessmentView, supports selective approval, and passes axe', async () => {
    const onTrigger = vi.fn().mockResolvedValue(sampleReassessment);
    const onDecide = vi.fn().mockResolvedValue({
      ...sampleReassessment,
      status: 'partially_approved',
    });

    const listResp: ReassessmentListResponse = {
      project_id: 'proj-m8',
      total: 1,
      reassessments: [sampleReassessment],
    };

    const { container } = render(
      <div className="bg-slate-950 p-4 text-slate-100">
        <ReassessmentView
          reassessmentsResp={listResp}
          onTriggerReassessment={onTrigger}
          onDecideReassessment={onDecide}
        />
      </div>,
    );

    expect(screen.getByText(/Billing module exists partially/i)).toBeInTheDocument();
    expect(screen.getByText('Partially Completed')).toBeInTheDocument();

    const checkbox = screen.getByRole('checkbox', {
      name: /Select proposed change Mark Billing route scaffolding as Completed/i,
    });
    fireEvent.click(checkbox);
    fireEvent.change(screen.getByLabelText(/Decision Rationale/i), {
      target: { value: 'Apply verified route status only' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Approve Selected' }));

    await waitFor(() => {
      expect(onDecide).toHaveBeenCalledWith(
        'reass-1',
        'partial',
        ['chg-1'],
        'Apply verified route status only',
      );
    });

    const results = await axe.run(container);
    expect(results.violations).toEqual([]);
  });

  it('integrates Agent Ops & Routing and Reassessment tabs inside QagWorkspaceApp', async () => {
    const settings: ProjectSettings = {
      require_patch_approval: true,
      require_command_approval: true,
      allow_network_in_sandbox: false,
      model_provider: 'gemini',
      model_consent_granted: true,
      upload_diff_mode: 'diff_summary',
    };
    const project: Project = {
      id: 'proj-m8',
      name: 'M8 Integration Project',
      owner: 'owner@example.com',
      settings,
      current_phase: 'website',
      plan_version: 2,
      plan_status: 'active',
    };

    const mockClient = {
      listProjects: vi.fn().mockResolvedValue({ projects: [project] }),
      getProjectSummary: vi.fn().mockResolvedValue({
        project,
        task_counts: {
          Planned: 0,
          Ready: 1,
          Assigned: 0,
          InProgress: 0,
          Verification: 0,
          Verified: 0,
          Rework: 0,
          Blocked: 0,
        },
        open_findings_count: 0,
        pending_approvals_count: 0,
        last_sequence: 1,
      } satisfies ProjectSummaryResponse),
      getProjectPlan: vi.fn().mockResolvedValue(samplePlan),
      listProjectApprovals: vi.fn().mockResolvedValue({
        project_id: 'proj-m8',
        pending: [],
        history: [],
      } as unknown as ApprovalListResponse),
      listWorkspaceChanges: vi.fn().mockResolvedValue({ changes: [] }),
      getProjectSettings: vi.fn().mockResolvedValue(settings),
      listProjectFindings: vi.fn().mockResolvedValue({
        project_id: 'proj-m8',
        findings: [],
        next_cursor: null,
        total: 0,
      } satisfies FindingsListResponse),
      getTaskDetail: vi.fn().mockResolvedValue({
        task: samplePlan.tasks[0],
        evidence: [],
        findings: [],
        approvals: [],
        changes: [],
      }),
      listAgentSessions: vi.fn().mockResolvedValue(sampleSessions),
      getRoutingObservability: vi.fn().mockResolvedValue(sampleRoutingObs),
      listReassessments: vi.fn().mockResolvedValue({
        project_id: 'proj-m8',
        total: 1,
        reassessments: [sampleReassessment],
      }),
      routeTask: vi.fn(),
      executeTask: vi.fn(),
      triggerReassessment: vi.fn(),
      decideReassessment: vi.fn(),
    } as unknown as QagApiClient;

    render(
      <QagWorkspaceApp
        client={mockClient}
        initialToken="tok-123"
        initialProjectId="proj-m8"
        enableStream={false}
      />,
    );

    await waitFor(() => {
      expect(screen.getByRole('tab', { name: 'Agent Ops & Routing' })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('tab', { name: 'Agent Ops & Routing' }));
    expect(await screen.findByText('antigravity-coder')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: 'Reassessment' }));
    expect(
      await screen.findByText(/Billing module exists partially/i),
    ).toBeInTheDocument();
  });
});
