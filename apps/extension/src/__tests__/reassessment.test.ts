import { describe, expect, it, vi } from 'vitest';
vi.mock('vscode', () => ({}));
import type { ReassessmentItem } from '@qag/api-contracts/client';
import { ReassessmentWebviewController } from '../reassessment.js';

const sampleReassessment: ReassessmentItem = {
  id: 'reas_1',
  project_id: 'proj_1',
  base_plan_version: 1,
  applied_plan_version: null,
  status: 'pending_approval',
  responsible_agent: 'phase-assessment-engine',
  confidence: 0.75,
  uncertainties: ['No immutable verification evidence recorded yet.'],
  summary: 'Assessed 2 task(s): 1 inconsistency, 1 proposed change.',
  observed_state: {
    phase_maturity: { understanding: 'Not Started', execution: 'Partially Completed' },
    workspace_file_count: 42,
  },
  inconsistencies: [
    { severity: 'medium', message: 'UI files exist without recorded Requirements.' },
  ],
  proposed_changes: [
    {
      change_id: 'chg_001',
      action: 'add_corrective_task',
      reason: 'Backfill requirements traceability.',
      status: 'pending',
    },
  ],
  original_plan: { tasks: [{ id: 'TASK-1', name: 'Build UI', status: 'InProgress' }] },
  proposed_plan: {
    tasks: [
      { id: 'TASK-1', name: 'Build UI', status: 'InProgress' },
      { id: 'TASK-REQ-BACKFILL', name: 'Document UI requirements', status: 'Planned' },
    ],
  },
  decision_comment: null,
  created_at: '2026-12-01T00:00:00Z',
  decided_at: null,
};

describe('M4 ReassessmentWebviewController', () => {
  it('renders empty state and full dark editorial reassessment HTML with selective approval controls', () => {
    const ctrl = new ReassessmentWebviewController(
      () => null,
      () => null,
      vi.fn(),
    );
    expect(ctrl.renderHtml(null, [])).toContain('No reassessment loaded');

    const html = ctrl.renderHtml(sampleReassessment, [sampleReassessment]);
    expect(html).toContain('Project Phase Reassessment');
    expect(html).toContain('Partially Completed');
    expect(html).toContain('add_corrective_task');
    expect(html).toContain('Approve All');
    expect(html).toContain('Approve Selected');
    expect(html).toContain('Reject');
    expect(html).toContain('TASK-REQ-BACKFILL');
  });
});
