import type { EventType, ProjectEvent } from '@qag/event-schemas';
import type {
  FlowEdge,
  FlowNode,
  GraphEdgeKind,
  GraphEdgeModel,
  GraphNodeKind,
  GraphNodeModel,
  GraphState,
  MotionConfig,
  NodeVisualStatus,
  ReactFlowGraphView,
  TimelineEntry,
} from './types.js';

export const ENGINE_NODE_ID = 'engine:central';
export const VERIFIER_NODE_ID = 'verifier:auditor';

export function createInitialGraphState(): GraphState {
  return {
    nodes: {
      [ENGINE_NODE_ID]: {
        id: ENGINE_NODE_ID,
        kind: 'engine',
        label: 'Central Decision Engine',
        status: 'idle',
        pulse: false,
        retryCount: 0,
        findingIds: [],
      },
      [VERIFIER_NODE_ID]: {
        id: VERIFIER_NODE_ID,
        kind: 'verifier',
        label: 'Evidence Auditor & Verifier',
        status: 'idle',
        pulse: false,
        retryCount: 0,
        findingIds: [],
      },
    },
    edges: {},
    processedEventIds: [],
    lastSequence: 0,
    activeAnimations: [],
  };
}

function cloneState(state: GraphState): GraphState {
  const nodes: Record<string, GraphNodeModel> = {};
  for (const [k, v] of Object.entries(state.nodes)) {
    nodes[k] = { ...v, findingIds: [...v.findingIds] };
  }
  const edges: Record<string, GraphEdgeModel> = {};
  for (const [k, v] of Object.entries(state.edges)) {
    edges[k] = { ...v };
  }
  return {
    nodes,
    edges,
    processedEventIds: [...state.processedEventIds],
    lastSequence: state.lastSequence,
    activeAnimations: [...state.activeAnimations],
  };
}

function ensureNode(
  nodes: Record<string, GraphNodeModel>,
  id: string,
  kind: GraphNodeKind,
  label: string,
): GraphNodeModel {
  if (!nodes[id]) {
    nodes[id] = {
      id,
      kind,
      label,
      status: 'idle',
      pulse: false,
      retryCount: 0,
      findingIds: [],
    };
  }
  return nodes[id];
}

function upsertEdge(
  edges: Record<string, GraphEdgeModel>,
  id: string,
  source: string,
  target: string,
  kind: GraphEdgeKind,
  opts?: { label?: string; animated?: boolean; active?: boolean },
): void {
  edges[id] = {
    id,
    source,
    target,
    kind,
    label: opts?.label ?? edges[id]?.label,
    animated: opts?.animated ?? false,
    active: opts?.active ?? false,
  };
}

function mapTaskStatus(status: string): NodeVisualStatus {
  switch (status) {
    case 'InProgress':
    case 'Verification':
      return 'running';
    case 'Assigned':
      return 'assigned';
    case 'Verified':
      return 'verified';
    case 'Rework':
      return 'retrying';
    case 'Blocked':
      return 'blocked';
    default:
      return 'idle';
  }
}

function recomputeActiveAnimations(
  nodes: Record<string, GraphNodeModel>,
  edges: Record<string, GraphEdgeModel>,
): string[] {
  const active: string[] = [];
  for (const n of Object.values(nodes)) {
    if (n.pulse) {
      active.push(`node:${n.id}`);
    }
  }
  for (const e of Object.values(edges)) {
    if (e.animated) {
      active.push(`edge:${e.id}`);
    }
  }
  return active.sort();
}

/**
 * Pure transition: apply a single ProjectEvent to GraphState.
 * Deduplicates by `event.id` and ignores out-of-date sequences <= `state.lastSequence`.
 */
export function applyEvent(state: GraphState, event: ProjectEvent): GraphState {
  if (state.processedEventIds.includes(event.id) || event.sequence <= state.lastSequence) {
    return state;
  }

  const next = cloneState(state);
  next.processedEventIds.push(event.id);
  next.lastSequence = event.sequence;

  const { nodes, edges } = next;

  switch (event.type) {
    case 'agent.assigned': {
      const agentId = `agent:${event.payload.agent}`;
      const taskId = `task:${event.task_id}`;
      const agentNode = ensureNode(nodes, agentId, 'agent', event.payload.agent);
      agentNode.status = 'assigned';
      agentNode.pulse = false;
      agentNode.activeTaskId = event.task_id;
      agentNode.attempt = event.attempt;

      const taskNode = ensureNode(nodes, taskId, 'task', event.task_id);
      taskNode.status = 'assigned';
      taskNode.attempt = event.attempt;

      upsertEdge(edges, `assign:${ENGINE_NODE_ID}->${agentId}`, ENGINE_NODE_ID, agentId, 'assignment', {
        label: event.task_id,
        animated: false,
        active: true,
      });
      upsertEdge(edges, `dep:${agentId}->${taskId}`, agentId, taskId, 'dependency', {
        animated: false,
        active: true,
      });
      break;
    }

    case 'agent.started': {
      const agentId = `agent:${event.payload.agent}`;
      const agentNode = ensureNode(nodes, agentId, 'agent', event.payload.agent);
      agentNode.status = 'running';
      agentNode.pulse = true;
      agentNode.activeTaskId = event.task_id;
      agentNode.attempt = event.attempt;

      const taskNode = ensureNode(nodes, `task:${event.task_id}`, 'task', event.task_id);
      taskNode.status = 'running';
      taskNode.attempt = event.attempt;
      break;
    }

    case 'tool.started': {
      const agentName = event.actor.name;
      const agentId = `agent:${agentName}`;
      const toolId = `tool:${event.payload.tool_name}`;
      ensureNode(nodes, agentId, 'agent', agentName);
      const toolNode = ensureNode(nodes, toolId, 'tool', event.payload.tool_name);
      toolNode.status = 'running';
      toolNode.pulse = true;
      toolNode.activeTaskId = event.task_id;

      upsertEdge(edges, `tool:${agentId}->${toolId}`, agentId, toolId, 'tool_call', {
        label: event.payload.tool_name,
        animated: true,
        active: true,
      });
      break;
    }

    case 'tool.finished': {
      const agentName = event.actor.name;
      const agentId = `agent:${agentName}`;
      const toolId = `tool:${event.payload.tool_name}`;
      const toolNode = ensureNode(nodes, toolId, 'tool', event.payload.tool_name);
      toolNode.status = event.payload.status === 'success' ? 'completed' : 'failed';
      toolNode.pulse = false;
      if (event.payload.error_code) {
        toolNode.lastError = event.payload.error_code;
      }

      const edgeId = `tool:${agentId}->${toolId}`;
      if (edges[edgeId]) {
        edges[edgeId] = { ...edges[edgeId], animated: false, active: false };
      }
      break;
    }

    case 'agent.handoff': {
      const fromId = `agent:${event.payload.from_agent}`;
      const toId = `agent:${event.payload.to_agent}`;
      const fromNode = ensureNode(nodes, fromId, 'agent', event.payload.from_agent);
      fromNode.status = 'idle';
      fromNode.pulse = false;

      const toNode = ensureNode(nodes, toId, 'agent', event.payload.to_agent);
      toNode.status = 'assigned';
      toNode.activeTaskId = event.task_id;
      toNode.attempt = event.attempt;

      upsertEdge(edges, `handoff:${fromId}->${toId}`, fromId, toId, 'handoff', {
        label: event.payload.reason,
        animated: true,
        active: true,
      });
      break;
    }

    case 'agent.finished': {
      const agentId = `agent:${event.payload.agent}`;
      const agentNode = ensureNode(nodes, agentId, 'agent', event.payload.agent);
      agentNode.pulse = false;
      agentNode.status = event.payload.status === 'completed_unverified' ? 'completed' : 'failed';
      if (event.payload.finding_ids && event.payload.finding_ids.length > 0) {
        agentNode.findingIds = Array.from(
          new Set([...agentNode.findingIds, ...event.payload.finding_ids]),
        );
      }
      for (const [eid, edge] of Object.entries(edges)) {
        if ((edge.source === agentId || edge.target === agentId) && edge.animated) {
          edges[eid] = { ...edge, animated: false, active: false };
        }
      }
      break;
    }

    case 'verification.started': {
      const verifier = nodes[VERIFIER_NODE_ID];
      verifier.status = 'running';
      verifier.pulse = true;
      verifier.activeTaskId = event.task_id;
      verifier.attempt = event.attempt;

      const taskId = `task:${event.task_id}`;
      const taskNode = ensureNode(nodes, taskId, 'task', event.task_id);
      taskNode.status = 'running';

      upsertEdge(edges, `verify:${taskId}->${VERIFIER_NODE_ID}`, taskId, VERIFIER_NODE_ID, 'verification', {
        label: 'verify',
        animated: true,
        active: true,
      });
      break;
    }

    case 'verification.passed': {
      const verifier = nodes[VERIFIER_NODE_ID];
      verifier.status = 'completed';
      verifier.pulse = false;

      const taskId = `task:${event.task_id}`;
      const taskNode = ensureNode(nodes, taskId, 'task', event.task_id);
      taskNode.status = 'verified';

      const edgeId = `verify:${taskId}->${VERIFIER_NODE_ID}`;
      if (edges[edgeId]) {
        edges[edgeId] = { ...edges[edgeId], animated: false, active: false };
      }
      break;
    }

    case 'verification.failed': {
      const verifier = nodes[VERIFIER_NODE_ID];
      verifier.status = 'failed';
      verifier.pulse = false;
      verifier.lastError = event.payload.reason;
      verifier.findingIds = Array.from(
        new Set([...verifier.findingIds, ...event.payload.finding_ids]),
      );

      const taskId = `task:${event.task_id}`;
      const taskNode = ensureNode(nodes, taskId, 'task', event.task_id);
      taskNode.status = 'failed';
      taskNode.lastError = event.payload.reason;
      taskNode.findingIds = Array.from(
        new Set([...taskNode.findingIds, ...event.payload.finding_ids]),
      );

      const edgeId = `verify:${taskId}->${VERIFIER_NODE_ID}`;
      if (edges[edgeId]) {
        edges[edgeId] = { ...edges[edgeId], animated: false, active: false };
      }
      break;
    }

    case 'attempt.retry': {
      const taskId = `task:${event.task_id}`;
      const taskNode = ensureNode(nodes, taskId, 'task', event.task_id);
      taskNode.retryCount += 1;
      taskNode.status = 'retrying';
      taskNode.attempt = event.payload.new_attempt;

      const agentId = `agent:${event.payload.agent}`;
      const agentNode = ensureNode(nodes, agentId, 'agent', event.payload.agent);
      agentNode.retryCount += 1;
      agentNode.status = 'retrying';
      agentNode.pulse = false;
      agentNode.attempt = event.payload.new_attempt;
      break;
    }

    case 'task.status_changed': {
      const taskId = `task:${event.task_id}`;
      const taskNode = ensureNode(nodes, taskId, 'task', event.task_id);
      taskNode.status = mapTaskStatus(event.payload.to_status);
      if (event.payload.to_status === 'Verified') {
        taskNode.pulse = false;
      }
      break;
    }

    case 'task.next_selected': {
      const taskId = `task:${event.payload.selected_task_id}`;
      const taskNode = ensureNode(nodes, taskId, 'task', event.payload.selected_task_id);
      taskNode.status = 'assigned';
      upsertEdge(edges, `select:${ENGINE_NODE_ID}->${taskId}`, ENGINE_NODE_ID, taskId, 'dependency', {
        label: 'next',
        animated: false,
        active: true,
      });
      break;
    }

    case 'change.detected': {
      if (event.task_id) {
        ensureNode(nodes, `task:${event.task_id}`, 'task', event.task_id);
      }
      break;
    }

    case 'approval.requested': {
      const targetId = event.task_id ? `task:${event.task_id}` : ENGINE_NODE_ID;
      const targetNode =
        targetId === ENGINE_NODE_ID
          ? nodes[ENGINE_NODE_ID]
          : ensureNode(nodes, targetId, 'task', event.task_id!);
      targetNode.status = 'waiting_approval';
      targetNode.pendingApprovalId = event.payload.approval_id;
      targetNode.pulse = false;
      break;
    }

    case 'approval.recorded': {
      const targetId = event.task_id ? `task:${event.task_id}` : ENGINE_NODE_ID;
      const targetNode =
        targetId === ENGINE_NODE_ID
          ? nodes[ENGINE_NODE_ID]
          : ensureNode(nodes, targetId, 'task', event.task_id!);
      targetNode.pendingApprovalId = undefined;
      if (targetNode.status === 'waiting_approval') {
        targetNode.status = event.payload.decision === 'approve' ? 'completed' : 'blocked';
      }
      break;
    }

    case 'plan.revised': {
      const engine = nodes[ENGINE_NODE_ID];
      engine.planVersion = event.payload.plan_version;
      for (const tid of event.payload.affected_task_ids) {
        ensureNode(nodes, `task:${tid}`, 'task', tid);
      }
      break;
    }
  }

  next.activeAnimations = recomputeActiveAnimations(nodes, edges);
  return next;
}

/**
 * Pure graph reducer: Graph = f(ordered Event Log).
 * Sorts by `sequence` and deduplicates by `id`.
 */
export function reduceEventLog(events: readonly ProjectEvent[]): GraphState {
  const sorted = [...events].sort((a, b) => a.sequence - b.sequence);
  let state = createInitialGraphState();
  for (const evt of sorted) {
    state = applyEvent(state, evt);
  }
  return state;
}

/**
 * Timeline handler covering all 16 canonical event types.
 */
export function formatTimelineEntry(event: ProjectEvent): TimelineEntry {
  let summary = '';
  let severity: TimelineEntry['severity'] = 'info';

  switch (event.type) {
    case 'agent.assigned':
      summary = `Assigned ${event.payload.agent} to ${event.task_id} (attempt ${event.attempt})`;
      break;
    case 'agent.started':
      summary = `${event.payload.agent} started execution on ${event.task_id}`;
      break;
    case 'tool.started':
      summary = `Tool ${event.payload.tool_name} started`;
      break;
    case 'tool.finished':
      summary = `Tool ${event.payload.tool_name} finished (${event.payload.status})`;
      severity = event.payload.status === 'success' ? 'success' : 'error';
      break;
    case 'agent.handoff':
      summary = `Handoff ${event.payload.from_agent} → ${event.payload.to_agent}: ${event.payload.reason}`;
      break;
    case 'agent.finished':
      summary = `${event.payload.agent} finished (${event.payload.status})`;
      severity = event.payload.status === 'completed_unverified' ? 'success' : 'warning';
      break;
    case 'verification.started':
      summary = `Verification started for ${event.task_id} (${event.payload.criteria_count} criteria)`;
      break;
    case 'verification.passed':
      summary = `Verification passed for ${event.task_id}`;
      severity = 'success';
      break;
    case 'verification.failed':
      summary = `Verification failed for ${event.task_id}: ${event.payload.reason}`;
      severity = 'error';
      break;
    case 'attempt.retry':
      summary = `Retrying ${event.task_id} (attempt ${event.payload.previous_attempt} → ${event.payload.new_attempt})`;
      severity = 'warning';
      break;
    case 'task.status_changed':
      summary = `Task ${event.task_id}: ${event.payload.from_status ?? 'none'} → ${event.payload.to_status}`;
      severity = event.payload.to_status === 'Verified' ? 'success' : 'info';
      break;
    case 'task.next_selected':
      summary = `Selected next task ${event.payload.selected_task_id}: ${event.payload.rationale}`;
      break;
    case 'change.detected':
      summary = `Detected ${event.payload.changes.length} workspace change(s) via ${event.payload.source}`;
      break;
    case 'approval.requested':
      summary = `Approval requested (${event.payload.action_type}): ${event.payload.summary}`;
      severity = 'warning';
      break;
    case 'approval.recorded':
      summary = `Approval ${event.payload.decision} for ${event.payload.subject_ref}`;
      severity = event.payload.decision === 'approve' ? 'success' : 'warning';
      break;
    case 'plan.revised':
      summary = `Plan v${event.payload.plan_version} (${event.payload.revision_kind}): ${event.payload.summary}`;
      break;
  }

  return {
    eventId: event.id,
    sequence: event.sequence,
    type: event.type,
    occurredAt: event.occurred_at,
    taskId: event.task_id,
    attempt: event.attempt,
    actorName: event.actor.name,
    summary,
    severity,
  };
}

export function reduceTimeline(events: readonly ProjectEvent[]): TimelineEntry[] {
  const seen = new Set<string>();
  const out: TimelineEntry[] = [];
  const sorted = [...events].sort((a, b) => a.sequence - b.sequence);
  for (const evt of sorted) {
    if (seen.has(evt.id)) {
      continue;
    }
    seen.add(evt.id);
    out.push(formatTimelineEntry(evt));
  }
  return out;
}

export const ALL_EVENT_TYPES: readonly EventType[] = [
  'agent.assigned',
  'agent.started',
  'tool.started',
  'tool.finished',
  'agent.handoff',
  'agent.finished',
  'verification.started',
  'verification.passed',
  'verification.failed',
  'attempt.retry',
  'task.status_changed',
  'task.next_selected',
  'change.detected',
  'approval.requested',
  'approval.recorded',
  'plan.revised',
];

export function resolveMotionConfig(prefersReducedMotion: boolean): MotionConfig {
  return {
    reducedMotion: prefersReducedMotion,
    transitionMs: prefersReducedMotion ? 0 : 220,
  };
}

/**
 * Compute deterministic layered React Flow nodes & edges from GraphState,
 * honoring `prefers-reduced-motion`.
 */
export function computeGraphLayout(
  state: GraphState,
  motion: MotionConfig = resolveMotionConfig(false),
): ReactFlowGraphView {
  const rowByKind: Record<GraphNodeKind, number> = {
    engine: 0,
    task: 140,
    agent: 280,
    tool: 420,
    verifier: 420,
  };

  const buckets: Record<GraphNodeKind, GraphNodeModel[]> = {
    engine: [],
    task: [],
    agent: [],
    tool: [],
    verifier: [],
  };

  for (const node of Object.values(state.nodes)) {
    buckets[node.kind].push(node);
  }
  for (const kind of Object.keys(buckets) as GraphNodeKind[]) {
    buckets[kind].sort((a, b) => a.id.localeCompare(b.id));
  }

  const flowNodes: FlowNode[] = [];
  for (const kind of Object.keys(buckets) as GraphNodeKind[]) {
    const list = buckets[kind];
    list.forEach((node, idx) => {
      flowNodes.push({
        id: node.id,
        type: node.kind,
        position: { x: idx * 240, y: rowByKind[kind] },
        data: {
          ...node,
          pulse: motion.reducedMotion ? false : node.pulse,
          reducedMotion: motion.reducedMotion,
          transitionMs: motion.transitionMs,
        },
      });
    });
  }

  const flowEdges: FlowEdge[] = Object.values(state.edges)
    .sort((a, b) => a.id.localeCompare(b.id))
    .map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      type: edge.kind,
      label: edge.label,
      animated: motion.reducedMotion ? false : edge.animated,
      data: {
        active: edge.active,
        reducedMotion: motion.reducedMotion,
      },
    }));

  return { nodes: flowNodes, edges: flowEdges };
}

export const GRAPH_MOTION_CSS = `
@keyframes qag-subtle-pulse {
  0%, 100% { box-shadow: 0 0 0 0 rgba(59, 130, 246, 0.35); }
  50% { box-shadow: 0 0 0 6px rgba(59, 130, 246, 0); }
}
.qag-node-pulse {
  animation: qag-subtle-pulse 1.8s ease-in-out infinite;
}
@media (prefers-reduced-motion: reduce) {
  .qag-node-pulse {
    animation: none !important;
  }
}
`.trim();

export interface NodeVisualProps {
  className: string;
  showRetryBadge: boolean;
  retryCount: number;
  findingIds: string[];
  transitionDurationMs: number;
}

export function getNodeVisualProps(
  node: GraphNodeModel,
  motion: MotionConfig = resolveMotionConfig(false),
): NodeVisualProps {
  const pulseClass = !motion.reducedMotion && node.pulse ? 'qag-node-pulse' : '';
  return {
    className: [`qag-node-${node.kind}`, `qag-status-${node.status}`, pulseClass]
      .filter(Boolean)
      .join(' '),
    showRetryBadge: node.retryCount > 0,
    retryCount: node.retryCount,
    findingIds: node.findingIds,
    transitionDurationMs: motion.transitionMs,
  };
}

export interface GraphFilterOptions {
  taskId?: string;
  agentName?: string;
  statuses?: NodeVisualStatus[];
}

/**
 * P6-11: Filter GraphState by task, agent, and/or visual status while preserving connected edges.
 */
export function filterGraphState(
  state: GraphState,
  filter: GraphFilterOptions,
): GraphState {
  const hasFilter =
    Boolean(filter.taskId) ||
    Boolean(filter.agentName) ||
    Boolean(filter.statuses && filter.statuses.length > 0);
  if (!hasFilter) {
    return state;
  }

  const keptNodes: Record<string, GraphNodeModel> = {};
  for (const [id, node] of Object.entries(state.nodes)) {
    if (filter.taskId) {
      const matchesTask =
        id === `task:${filter.taskId}` || node.activeTaskId === filter.taskId;
      if (!matchesTask && node.kind !== 'engine') {
        continue;
      }
    }
    if (filter.agentName) {
      const matchesAgent = id === `agent:${filter.agentName}`;
      if (!matchesAgent && node.kind !== 'engine' && node.kind !== 'task') {
        continue;
      }
    }
    if (filter.statuses && filter.statuses.length > 0) {
      if (!filter.statuses.includes(node.status) && node.kind !== 'engine') {
        continue;
      }
    }
    keptNodes[id] = node;
  }

  const keptEdges: Record<string, GraphEdgeModel> = {};
  for (const [eid, edge] of Object.entries(state.edges)) {
    if (keptNodes[edge.source] && keptNodes[edge.target]) {
      keptEdges[eid] = edge;
    }
  }

  return {
    ...state,
    nodes: keptNodes,
    edges: keptEdges,
  };
}

/**
 * P6-12 & P6-13: Historical playback & memoized incremental GraphState controller.
 */
export class GraphPlaybackController {
  private readonly sortedEvents: ProjectEvent[];
  private readonly snapshots = new Map<number, GraphState>();

  constructor(events: readonly ProjectEvent[]) {
    const seen = new Set<string>();
    this.sortedEvents = [...events]
      .sort((a, b) => a.sequence - b.sequence)
      .filter((e) => {
        if (seen.has(e.id)) {
          return false;
        }
        seen.add(e.id);
        return true;
      });
    this.snapshots.set(0, createInitialGraphState());
  }

  getMaxSequence(): number {
    if (this.sortedEvents.length === 0) {
      return 0;
    }
    return this.sortedEvents[this.sortedEvents.length - 1].sequence;
  }

  stateAtSequence(targetSequence: number): GraphState {
    if (targetSequence <= 0) {
      return this.snapshots.get(0)!;
    }
    const cached = this.snapshots.get(targetSequence);
    if (cached) {
      return cached;
    }

    // Find nearest earlier cached snapshot for O(delta) playback on large logs (P6-13)
    let startSeq = 0;
    let state = this.snapshots.get(0)!;
    for (const [seq, snap] of this.snapshots.entries()) {
      if (seq < targetSequence && seq > startSeq) {
        startSeq = seq;
        state = snap;
      }
    }

    for (const evt of this.sortedEvents) {
      if (evt.sequence <= startSeq) {
        continue;
      }
      if (evt.sequence > targetSequence) {
        break;
      }
      state = applyEvent(state, evt);
      if (evt.sequence % 25 === 0 || evt.sequence === targetSequence) {
        this.snapshots.set(evt.sequence, state);
      }
    }
    return state;
  }
}
