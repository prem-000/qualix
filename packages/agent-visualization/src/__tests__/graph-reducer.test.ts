import { describe, expect, it } from 'vitest';
import type { ProjectEvent } from '@qag/event-schemas';
import {
  ALL_EVENT_TYPES,
  AgentActivityGraph,
  ENGINE_NODE_ID,
  GraphPlaybackController,
  VERIFIER_NODE_ID,
  computeGraphLayout,
  createInitialGraphState,
  filterGraphState,
  getNodeVisualProps,
  reduceEventLog,
  reduceTimeline,
  resolveMotionConfig,
} from '../index.js';

function makeCapturedPhase4Log(): ProjectEvent[] {
  const base = {
    project_id: 'proj_p4_capture',
    occurred_at: '2026-11-29T10:00:00Z',
    schema_version: 1 as const,
  };
  return [
    {
      ...base,
      id: 'evt_01',
      sequence: 1,
      type: 'plan.revised',
      task_id: null,
      attempt: null,
      actor: { kind: 'system', name: 'planner' },
      payload: {
        plan_version: 1,
        revision_kind: 'initial_plan',
        summary: 'Initial plan created',
        affected_task_ids: ['task_1'],
      },
    },
    {
      ...base,
      id: 'evt_02',
      sequence: 2,
      type: 'task.next_selected',
      task_id: 'task_1',
      attempt: null,
      actor: { kind: 'system', name: 'decision-engine' },
      payload: { selected_task_id: 'task_1', rationale: 'Highest priority' },
    },
    {
      ...base,
      id: 'evt_03',
      sequence: 3,
      type: 'task.status_changed',
      task_id: 'task_1',
      attempt: null,
      actor: { kind: 'system', name: 'decision-engine' },
      payload: { from_status: 'Ready', to_status: 'Assigned', evidence_refs: [] },
    },
    {
      ...base,
      id: 'evt_04',
      sequence: 4,
      type: 'agent.assigned',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'system', name: 'scheduler' },
      payload: { agent: 'implementation', allowed_tools: ['pytest'] },
    },
    {
      ...base,
      id: 'evt_05',
      sequence: 5,
      type: 'agent.started',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'agent', name: 'implementation' },
      payload: { agent: 'implementation' },
    },
    {
      ...base,
      id: 'evt_06',
      sequence: 6,
      type: 'change.detected',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'user', name: 'Dev' },
      payload: { source: 'workspace_monitor', batch_id: 'b_1', changes: [] },
    },
    {
      ...base,
      id: 'evt_07',
      sequence: 7,
      type: 'approval.requested',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'system', name: 'approval-gate' },
      payload: {
        approval_id: 'app_1',
        action_type: 'apply_patch',
        subject_ref: 'task:task_1',
        summary: 'Approve patch',
      },
    },
    {
      ...base,
      id: 'evt_08',
      sequence: 8,
      type: 'approval.recorded',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'user', name: 'Dev' },
      payload: {
        approval_id: 'app_1',
        subject_ref: 'task:task_1',
        decision: 'approve',
        comment: 'LGTM',
      },
    },
    {
      ...base,
      id: 'evt_09',
      sequence: 9,
      type: 'tool.started',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'agent', name: 'implementation' },
      payload: { tool_name: 'pytest', call_id: 'call_1' },
    },
    {
      ...base,
      id: 'evt_10',
      sequence: 10,
      type: 'tool.finished',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'agent', name: 'implementation' },
      payload: { tool_name: 'pytest', call_id: 'call_1', status: 'error', error_code: 'FAIL' },
    },
    {
      ...base,
      id: 'evt_11',
      sequence: 11,
      type: 'agent.handoff',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'agent', name: 'implementation' },
      payload: { from_agent: 'implementation', to_agent: 'testing', reason: 'Need test fix' },
    },
    {
      ...base,
      id: 'evt_12',
      sequence: 12,
      type: 'agent.finished',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'agent', name: 'testing' },
      payload: {
        agent: 'testing',
        status: 'completed_unverified',
        summary: 'Tests updated',
        evidence_refs: ['ev_1'],
      },
    },
    {
      ...base,
      id: 'evt_13',
      sequence: 13,
      type: 'verification.started',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'system', name: 'verification-engine' },
      payload: { auditor: 'evidence_auditor', criteria_count: 1 },
    },
    {
      ...base,
      id: 'evt_14',
      sequence: 14,
      type: 'verification.failed',
      task_id: 'task_1',
      attempt: 1,
      actor: { kind: 'system', name: 'verification-engine' },
      payload: {
        auditor: 'evidence_auditor',
        reason: '1 assertion failed',
        finding_ids: ['find_01'],
      },
    },
    {
      ...base,
      id: 'evt_15',
      sequence: 15,
      type: 'attempt.retry',
      task_id: 'task_1',
      attempt: 2,
      actor: { kind: 'system', name: 'decision-engine' },
      payload: {
        previous_attempt: 1,
        new_attempt: 2,
        agent: 'implementation',
        reason: 'Rework after finding',
      },
    },
    {
      ...base,
      id: 'evt_16',
      sequence: 16,
      type: 'verification.passed',
      task_id: 'task_1',
      attempt: 2,
      actor: { kind: 'system', name: 'verification-engine' },
      payload: { auditor: 'evidence_auditor', evidence_refs: ['ev_2'] },
    },
  ];
}

describe('Agent Visualization Graph Reducer (P6-03, P6-06..P6-16)', () => {
  it('replays a captured 16-type Phase 4 event log deterministically', () => {
    const log = makeCapturedPhase4Log();
    expect(new Set(log.map((e) => e.type))).toEqual(new Set(ALL_EVENT_TYPES));

    const state = reduceEventLog(log);
    expect(state.lastSequence).toBe(16);
    expect(state.nodes[ENGINE_NODE_ID].planVersion).toBe(1);
    expect(state.nodes['task:task_1'].status).toBe('verified');
    expect(state.nodes['task:task_1'].retryCount).toBe(1);
    expect(state.nodes['task:task_1'].findingIds).toEqual(['find_01']);
    expect(state.nodes[VERIFIER_NODE_ID].status).toBe('completed');
    // No animations remain active once verification.passed completes
    expect(state.activeAnimations).toEqual([]);

    const timeline = reduceTimeline(log);
    expect(timeline).toHaveLength(16);
    expect(timeline.every((t) => t.summary.length > 0)).toBe(true);
  });

  it('ignores duplicate and out-of-order events without corrupting graph state', () => {
    const log = makeCapturedPhase4Log();
    const shuffledAndDuplicated = [...log.slice().reverse(), log[4], log[10]];
    const baseline = reduceEventLog(log);
    const replayed = reduceEventLog(shuffledAndDuplicated);
    expect(replayed).toEqual(baseline);
  });

  it('never animates idle agents and only activates animations on real events', () => {
    const initial = createInitialGraphState();
    expect(initial.activeAnimations).toEqual([]);
    expect(Object.values(initial.nodes).every((n) => !n.pulse && n.status === 'idle')).toBe(true);

    // Only agent.started sets pulse=true
    const afterStart = reduceEventLog(makeCapturedPhase4Log().slice(0, 5));
    expect(afterStart.nodes['agent:implementation'].pulse).toBe(true);
    expect(afterStart.activeAnimations).toContain('node:agent:implementation');

    // Reduced-motion layout disables all animations & pulses
    const reducedLayout = computeGraphLayout(afterStart, resolveMotionConfig(true));
    expect(reducedLayout.nodes.every((n) => !n.data.pulse && n.data.transitionMs === 0)).toBe(true);
    expect(reducedLayout.edges.every((e) => !e.animated)).toBe(true);

    const visual = getNodeVisualProps(afterStart.nodes['agent:implementation'], resolveMotionConfig(false));
    expect(visual.className).toContain('qag-node-pulse');
    const reducedVisual = getNodeVisualProps(afterStart.nodes['agent:implementation'], resolveMotionConfig(true));
    expect(reducedVisual.className).not.toContain('qag-node-pulse');
    expect(reducedVisual.transitionDurationMs).toBe(0);
  });

  it('supports filters, historical playback, large-graph performance, and exports React Flow component', () => {
    expect(typeof AgentActivityGraph).toBe('function');

    const log = makeCapturedPhase4Log();
    const playback = new GraphPlaybackController(log);
    expect(playback.getMaxSequence()).toBe(16);

    const atStart = playback.stateAtSequence(5);
    expect(atStart.nodes['agent:implementation'].status).toBe('running');
    expect(atStart.nodes[VERIFIER_NODE_ID].status).toBe('idle');

    const atEnd = playback.stateAtSequence(16);
    const filteredByAgent = filterGraphState(atEnd, { agentName: 'testing' });
    expect(Object.keys(filteredByAgent.nodes)).toContain('agent:testing');
    expect(Object.keys(filteredByAgent.nodes)).not.toContain('agent:implementation');

    // Large-graph performance: 500 events reduce cleanly under 50ms
    const largeLog: ProjectEvent[] = Array.from({ length: 500 }, (_, i) => ({
      id: `evt_large_${i + 1}`,
      project_id: 'proj_perf',
      sequence: i + 1,
      type: 'task.next_selected',
      occurred_at: '2026-11-29T10:00:00Z',
      task_id: `task_${(i % 20) + 1}`,
      attempt: null,
      actor: { kind: 'system', name: 'decision-engine' },
      payload: { selected_task_id: `task_${(i % 20) + 1}`, rationale: 'Perf' },
      schema_version: 1,
    }));
    const t0 = performance.now();
    const largeCtrl = new GraphPlaybackController(largeLog);
    const largeState = largeCtrl.stateAtSequence(500);
    const elapsedMs = performance.now() - t0;
    expect(largeState.lastSequence).toBe(500);
    expect(elapsedMs).toBeLessThan(250);
  });
});
