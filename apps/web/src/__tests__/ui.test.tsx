import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import axe from 'axe-core';
import type { ChatResponse } from '@qag/api-contracts';
import type { Task } from '@qag/shared-types';
import { createInitialGraphState, computeGraphLayout, resolveMotionConfig } from '@qag/agent-visualization';
import { ChatView } from '../components/ChatView';
import { ActivityGraphView } from '../components/ActivityGraphView';
import { CertaintyBadge, EmptyState, TaskStatusBadge } from '../components/StateBanners';

const SAMPLE_TASK: Task = {
  schema_version: 1,
  id: 'TASK-001',
  project_id: 'proj-qag',
  name: 'Verify auth module',
  description: 'Run auth pytest suite',
  status: 'Verified',
  priority: 'high',
  owner: 'testing',
  scope: ['apps/api/authentication/**'],
  acceptance_criteria: ['All auth tests pass'],
  evidence_refs: ['evidence:ev-1'],
  version: 1,
  created_at: '2026-11-29T10:00:00Z',
  updated_at: '2026-11-29T10:05:00Z',
};

describe('@qag/web UI & accessibility (P5-14, P5-20)', () => {
  it('renders status, certainty, and empty-state banners', () => {
    render(
      <div>
        <TaskStatusBadge status="Verified" />
        <CertaintyBadge certainty="verified_fact" />
        <EmptyState title="Nothing yet" description="Waiting for events" />
      </div>,
    );
    expect(screen.getByText('Verified')).toBeInTheDocument();
    expect(screen.getByText('Verified Fact')).toBeInTheDocument();
    expect(screen.getByText('Nothing yet')).toBeInTheDocument();
  });

  it('shows empty state in ActivityGraphView when no backend events exist (P6-16)', () => {
    const view = computeGraphLayout(createInitialGraphState(), resolveMotionConfig(true));
    render(<ActivityGraphView graphView={view} />);
    expect(screen.getByText('No recorded agent activity yet')).toBeInTheDocument();
  });

  it('submits grounded ChatView question, displays certainty & citations, and passes axe-core', async () => {
    const mockResponse: ChatResponse = {
      schema_version: 1,
      answer_id: 'ans-001',
      project_id: 'proj-qag',
      conversation_id: null,
      answer: 'Task TASK-001 is Verified with evidence:ev-1.',
      segments: [
        {
          text: 'Task TASK-001 is Verified.',
          certainty: 'verified_fact',
          record_refs: ['task:TASK-001'],
        },
      ],
      citations: [
        {
          record_ref: 'task:TASK-001',
          record_type: 'task',
          summary: 'Task TASK-001 (Verified): Verify auth module',
        },
      ],
      grounded_at: '2026-11-29T10:06:00Z',
      context_sequence: 5,
      idempotent_replay: false,
      data_stale: false,
      private_ide_chat_accessed: false,
    };

    const onAsk = vi.fn().mockResolvedValue(mockResponse);
    const onSelectTask = vi.fn();

    const { container } = render(
      <main>
        <ChatView tasks={[SAMPLE_TASK]} onAsk={onAsk} onSelectTask={onSelectTask} />
      </main>,
    );

    const input = screen.getByLabelText('Ask a project question');
    fireEvent.change(input, { target: { value: 'What is the status of TASK-001?' } });
    fireEvent.submit(input.closest('form')!);

    await waitFor(() => {
      expect(screen.getByText('Task TASK-001 is Verified.')).toBeInTheDocument();
    });
    expect(screen.getByText('Verified Fact')).toBeInTheDocument();

    const citationBtn = screen.getByRole('button', { name: /task:TASK-001/i });
    fireEvent.click(citationBtn);
    expect(onSelectTask).toHaveBeenCalledWith('TASK-001');

    const results = await axe.run(container);
    const criticalOrSerious = results.violations.filter(
      (v) => v.impact === 'critical' || v.impact === 'serious',
    );
    expect(criticalOrSerious).toEqual([]);
  });
});
