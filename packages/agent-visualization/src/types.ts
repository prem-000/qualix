import type { EventType } from '@qag/event-schemas';

export type GraphNodeKind = 'engine' | 'task' | 'agent' | 'tool' | 'verifier';

export type GraphEdgeKind =
  | 'dependency'
  | 'assignment'
  | 'tool_call'
  | 'handoff'
  | 'verification';

export type NodeVisualStatus =
  | 'idle'
  | 'assigned'
  | 'running'
  | 'completed'
  | 'failed'
  | 'retrying'
  | 'blocked'
  | 'waiting_approval'
  | 'verified';

export interface GraphNodeModel {
  id: string;
  kind: GraphNodeKind;
  label: string;
  status: NodeVisualStatus;
  pulse: boolean;
  retryCount: number;
  findingIds: string[];
  activeTaskId?: string;
  attempt?: number;
  planVersion?: number;
  pendingApprovalId?: string;
  lastError?: string;
}

export interface GraphEdgeModel {
  id: string;
  source: string;
  target: string;
  kind: GraphEdgeKind;
  label?: string;
  animated: boolean;
  active: boolean;
}

export interface GraphState {
  nodes: Record<string, GraphNodeModel>;
  edges: Record<string, GraphEdgeModel>;
  processedEventIds: string[];
  lastSequence: number;
  activeAnimations: string[];
}

export interface TimelineEntry {
  eventId: string;
  sequence: number;
  type: EventType;
  occurredAt: string;
  taskId: string | null;
  attempt: number | null;
  actorName: string;
  summary: string;
  severity: 'info' | 'success' | 'warning' | 'error';
}

export interface MotionConfig {
  reducedMotion: boolean;
  transitionMs: number;
}

export interface FlowPosition {
  x: number;
  y: number;
}

export interface FlowNode {
  id: string;
  type: GraphNodeKind;
  position: FlowPosition;
  data: GraphNodeModel & { reducedMotion: boolean; transitionMs: number };
}

export interface FlowEdge {
  id: string;
  source: string;
  target: string;
  type: GraphEdgeKind;
  label?: string;
  animated: boolean;
  data: { active: boolean; reducedMotion: boolean };
}

export interface ReactFlowGraphView {
  nodes: FlowNode[];
  edges: FlowEdge[];
}
