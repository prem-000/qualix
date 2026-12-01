import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import type { QagApiClient } from '@qag/api-contracts/client';
import type {
  ApprovalListResponse,
  ChatResponse,
  FindingsListResponse,
  MasterPlanResponse,
  ProjectSummaryResponse,
  TaskDetailResponse,
} from '@qag/api-contracts';
import type { Project, ProjectSettings, Task } from '@qag/shared-types';
import { QagWorkspaceApp } from '@/components/QagWorkspaceApp';

function buildTask(overrides: Partial<Task> = {}): Task {
  return {
    id: 'TASK-001',
    project_id: 'proj-alpha',
    name: 'Implement Auth Middleware',
    description: 'Validate JWT bearer tokens and role checks.',
    phase: 'website',
    status: 'Verified',
    priority: 'critical',
    owner: 'implementation',
    scope: ['apps/api/auth/**'],
    acceptance_criteria: ['All auth unit tests pass'],
    depends_on: [],
    evidence_refs: ['ev-001'],
    version: 3,
    ...overrides,
  };
}

function buildMockClient(options?: {
  failSummary?: boolean;
  emptyPlan?: boolean;
}) {
  const project: Project = {
    id: 'proj-alpha',
    name: 'Qualix Demo',
    owner: 'dev1@example.com',
    settings: {
      require_patch_approval: true,
      require_command_approval: true,
      allow_network_in_sandbox: false,
      model_provider: 'gemini',
      model_consent_granted: true,
      upload_diff_mode: 'diff_summary',
    },
    current_phase: 'website',
    plan_version: 2,
    plan_status: 'pending_approval',
  };

  const task1 = buildTask();
  const task2 = buildTask({
    id: 'TASK-002',
    name: 'Build Dashboard UI',
    status: 'Ready',
    priority: 'high',
    depends_on: ['TASK-001'],
    evidence_refs: [],
    version: 1,
  });

  const summary: ProjectSummaryResponse = {
    project,
    task_counts: {
      Planned: 0,
      Ready: 1,
      Assigned: 0,
      InProgress: 0,
      Verification: 0,
      Verified: 1,
      Rework: 0,
      Blocked: 0,
    },
    open_findings_count: 1,
    pending_approvals_count: 1,
    last_sequence: 12,
  };

  const plan: MasterPlanResponse = {
    project_id: 'proj-alpha',
    plan_version: 2,
    plan_status: 'pending_approval',
    current_phase: 'website',
    tasks: options?.emptyPlan ? [] : [task1, task2],
    dependencies: options?.emptyPlan
      ? []
      : [{ task_id: 'TASK-002', depends_on_task_id: 'TASK-001' }],
    next_eligible_task_ids: options?.emptyPlan ? [] : ['TASK-002'],
    updated_at: '2026-11-29T10:00:00Z',
  };

  const approvals: ApprovalListResponse = {
    project_id: 'proj-alpha',
    pending: [
      {
        approval_id: 'appr-pending-1',
        action_type: 'plan_approval',
        subject_ref: 'plan:v2',
        task_id: null,
        summary: 'Approve generated Master Plan v2',
        requested_at: '2026-11-29T10:00:00Z',
      },
    ],
    recorded: [],
  };

  const taskDetail: TaskDetailResponse = {
    task: task1,
    dependencies: [],
    dependents: ['TASK-002'],
    attempts: [
      {
        id: 'att-1',
        task_id: 'TASK-001',
        attempt: 1,
        agent: 'implementation',
        started_at: '2026-11-29T09:00:00Z',
        ended_at: '2026-11-29T09:05:00Z',
        outcome: 'verified',
        tool_calls_used: 4,
        evidence_refs: ['ev-001'],
      },
    ],
    evidence: [
      {
        id: 'ev-001',
        project_id: 'proj-alpha',
        task_id: 'TASK-001',
        attempt_id: 'att-1',
        type: 'test_run',
        artifact_ref: 'artifact:art-001',
        result: 'pass',
        tool: 'pytest',
        summary: '14 auth tests passed',
        verified_by_auditor: true,
      },
    ],
    findings: [],
    linked_changes: [],
    approvals: [],
  };

  const findingsResp: FindingsListResponse = {
    project_id: 'proj-alpha',
    findings: [
      {
        id: 'F-001',
        project_id: 'proj-alpha',
        task_id: 'TASK-002',
        category: 'accessibility',
        severity: 'high',
        status: 'open',
        title: 'Missing landmark label',
        message: 'Ensure panel region carries an accessible heading.',
        evidence_id: 'ev-001',
        file_refs: [{ path: 'apps/web/src/app/page.tsx', line: 12 }],
        proposed_fix: {
          description: 'Add aria-labelledby on section',
          diff_ref: 'artifact:art-patch-1',
          requires_approval: true,
        },
        certainty: 'verified_fact',
        verified_by_auditor: true,
      },
    ],
    total: 1,
    next_cursor: null,
  };

  const chatResp: ChatResponse = {
    answer_id: 'ans-1',
    project_id: 'proj-alpha',
    answer: 'TASK-001 is Verified and backed by evidence ev-001.',
    segments: [
      {
        text: 'TASK-001 passed 14 tests and is Verified.',
        certainty: 'verified_fact',
        record_refs: ['task:TASK-001', 'evidence:ev-001'],
      },
      {
        text: 'TASK-002 is next eligible in Ready status.',
        certainty: 'inference',
        record_refs: ['task:TASK-002'],
      },
    ],
    citations: [
      {
        record_ref: 'task:TASK-001',
        record_type: 'task',
        summary: 'Implement Auth Middleware (Verified)',
      },
    ],
    grounded_at: '2026-11-29T10:05:00Z',
    context_sequence: 12,
    idempotent_replay: false,
    data_stale: false,
    private_ide_chat_accessed: false,
  };

  const settingsState: ProjectSettings = { ...project.settings };

  const recordApprovalMock = vi.fn(async () => ({
    approval: {
      id: 'appr-1',
      project_id: 'proj-alpha',
      subject_ref: 'plan:v2',
      action_type: 'plan_approval' as const,
      decision: 'approve' as const,
      actor: { kind: 'user' as const, name: 'dev1@example.com' },
      created_at: '2026-11-29T10:02:00Z',
    },
    idempotent_replay: false,
    resulting_task_status: null,
  }));

  const listFindingsMock = vi.fn(async () => findingsResp);
  const queryChatMock = vi.fn(async () => chatResp);
  const updateSettingsMock = vi.fn(async (_pid: string, upd: Partial<ProjectSettings>) => ({
    ...settingsState,
    ...upd,
  }));

  const client: Partial<QagApiClient> = {
    authLogin: vi.fn(async () => ({
      access_token: 'tok-abc',
      refresh_token: 'ref-abc',
      token_type: 'Bearer' as const,
      expires_in: 3600,
    })),
    revokeToken: vi.fn(async () => ({ revoked: true })),
    listProjects: vi.fn(async () => ({ projects: [project], total: 1 })),
    getProjectSummary: vi.fn(async () => {
      if (options?.failSummary) {
        throw new Error('Backend temporarily unavailable');
      }
      return summary;
    }),
    getProjectPlan: vi.fn(async () => plan),
    createOrSubmitPlan: vi.fn(async () => plan),
    listProjectApprovals: vi.fn(async () => approvals),
    listWorkspaceChanges: vi.fn(async () => ({
      project_id: 'proj-alpha',
      changes: [],
      total: 0,
    })),
    getProjectSettings: vi.fn(async () => settingsState),
    updateProjectSettings: updateSettingsMock,
    listProjectEvents: vi.fn(async () => ({
      project_id: 'proj-alpha',
      events: [],
      next_sequence: 12,
    })),
    getTaskDetail: vi.fn(async () => taskDetail),
    getArtifactDetail: vi.fn(async (_pid: string, artId: string) => ({
      artifact_id: artId,
      project_id: 'proj-alpha',
      content_type: 'text/plain',
      checksum_sha256: 'deadbeef',
      content: 'All 14 auth tests passed.',
    })),
    listProjectFindings: listFindingsMock,
    recordApproval: recordApprovalMock,
    queryProjectChat: queryChatMock,
  };

  return {
    client: client as QagApiClient,
    mocks: {
      recordApprovalMock,
      listFindingsMock,
      queryChatMock,
      updateSettingsMock,
    },
  };
}

describe('QagWorkspaceApp Phase 5 UI', () => {
  it('renders unauthenticated prompt when no token is present', () => {
    const { client } = buildMockClient();
    render(<QagWorkspaceApp client={client} initialToken={null} enableStream={false} />);
    expect(screen.getByText(/Sign in to inspect QAG project state/i)).toBeInTheDocument();
  });

  it('shows error banner and retry button on load failure', async () => {
    const { client } = buildMockClient({ failSummary: true });
    render(
      <QagWorkspaceApp
        client={client}
        initialToken="tok-123"
        initialProjectId="proj-alpha"
        enableStream={false}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText(/Backend temporarily unavailable/i)).toBeInTheDocument();
    });
    expect(screen.getByRole('button', { name: /Retry/i })).toBeInTheDocument();
  });

  it('handles dashboard, plan approval, task detail, findings filters, chat grounding, and settings without exposing secrets', async () => {
    const { client, mocks } = buildMockClient();
    render(
      <QagWorkspaceApp
        client={client}
        initialToken="tok-123"
        initialProjectId="proj-alpha"
        enableStream={false}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText(/Verified Progress/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/Approve generated Master Plan v2/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Approve$/i }));
    await waitFor(() => {
      expect(mocks.recordApprovalMock).toHaveBeenCalledTimes(1);
    });

    // Switch to Tasks tab and inspect artifact
    fireEvent.click(screen.getByRole('tab', { name: /^Tasks$/i }));
    await waitFor(() => {
      expect(screen.getByText(/Acceptance Criteria/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/All auth unit tests pass/i)).toBeInTheDocument();

    // Switch to Quality Center and change severity filter
    fireEvent.click(screen.getByRole('tab', { name: /Quality Center/i }));
    await waitFor(() => {
      expect(
        screen.getByText(/Ensure panel region carries an accessible heading\./i),
      ).toBeInTheDocument();
    });
    fireEvent.change(screen.getByLabelText(/Filter by severity/i), {
      target: { value: 'high' },
    });
    await waitFor(() => {
      expect(mocks.listFindingsMock).toHaveBeenCalledWith(
        'proj-alpha',
        expect.objectContaining({ severity: 'high' }),
      );
    });

    // Switch to Chat tab and verify grounded response + private_ide_chat_accessed=false
    fireEvent.click(screen.getByRole('tab', { name: /^Chat$/i }));
    const chatInput = screen.getByLabelText(/Ask a project question/i);
    fireEvent.change(chatInput, { target: { value: 'What is completed?' } });
    fireEvent.click(screen.getByRole('button', { name: /Ask Project Intelligence/i }));

    await waitFor(() => {
      expect(screen.getByText(/TASK-001 passed 14 tests and is Verified\./i)).toBeInTheDocument();
    });
    expect(screen.getByText(/private_ide_chat_accessed: false/i)).toBeInTheDocument();
    expect(screen.getByText('Verified Fact')).toBeInTheDocument();
    expect(screen.getByText('Inference')).toBeInTheDocument();

    // Switch to Settings tab and verify no secret/API-key inputs exist
    fireEvent.click(screen.getByRole('tab', { name: /^Settings$/i }));
    expect(screen.queryByLabelText(/api key/i)).not.toBeInTheDocument();
    expect(screen.getByText(/Model API keys stay exclusively server-side/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /Save Settings/i }));
    await waitFor(() => {
      expect(mocks.updateSettingsMock).toHaveBeenCalledTimes(1);
    });
  });

  it('passes axe-core automated accessibility checks across main workspace views with zero serious/critical violations', async () => {
    const { client } = buildMockClient();
    const { container } = render(
      <QagWorkspaceApp
        client={client}
        initialToken="tok-123"
        initialProjectId="proj-alpha"
        enableStream={false}
      />,
    );

    await waitFor(() => {
      expect(screen.getByText(/Verified Progress/i)).toBeInTheDocument();
    });

    const dashResults = await axe.run(container);
    const dashBlocking = dashResults.violations.filter(
      (v) => v.impact === 'critical' || v.impact === 'serious',
    );
    expect(dashBlocking).toEqual([]);

    fireEvent.click(screen.getByRole('tab', { name: /^Chat$/i }));
    const chatResults = await axe.run(container);
    const chatBlocking = chatResults.violations.filter(
      (v) => v.impact === 'critical' || v.impact === 'serious',
    );
    expect(chatBlocking).toEqual([]);
  });
});
