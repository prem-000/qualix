import React, { useMemo } from 'react';
import {
  Background,
  Controls,
  MiniMap,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import {
  GRAPH_MOTION_CSS,
  computeGraphLayout,
  filterGraphState,
  getNodeVisualProps,
  resolveMotionConfig,
  type GraphFilterOptions,
} from './reducer.js';
import type { FlowNode, GraphState } from './types.js';

export interface AgentActivityGraphProps {
  state: GraphState;
  filter?: GraphFilterOptions;
  prefersReducedMotion?: boolean;
  className?: string;
}

type QagFlowNode = Node<FlowNode['data'] & Record<string, unknown>>;

function QagGraphNode({ data }: NodeProps<QagFlowNode>): React.JSX.Element {
  const motion = resolveMotionConfig(data.reducedMotion);
  const visual = getNodeVisualProps(data, motion);

  return (
    <div
      className={`qag-graph-node ${visual.className}`}
      style={{
        padding: '8px 12px',
        borderRadius: 8,
        border: '1px solid #cbd5e1',
        background: '#ffffff',
        minWidth: 160,
        transition: `all ${visual.transitionDurationMs}ms ease`,
      }}
    >
      <div style={{ fontSize: 11, textTransform: 'uppercase', color: '#64748b' }}>
        {data.kind} · {data.status}
      </div>
      <div style={{ fontWeight: 600, fontSize: 13 }}>{data.label}</div>
      {visual.showRetryBadge && (
        <span
          data-testid="retry-badge"
          style={{
            display: 'inline-block',
            marginTop: 4,
            fontSize: 11,
            padding: '1px 6px',
            borderRadius: 999,
            background: '#fef3c7',
            color: '#92400e',
          }}
        >
          retry ×{visual.retryCount}
        </span>
      )}
      {visual.findingIds.length > 0 && (
        <div
          data-testid="finding-ids"
          style={{ marginTop: 4, fontSize: 11, color: '#b91c1c' }}
        >
          Findings: {visual.findingIds.join(', ')}
        </div>
      )}
    </div>
  );
}

const NODE_TYPES = {
  engine: QagGraphNode,
  task: QagGraphNode,
  agent: QagGraphNode,
  tool: QagGraphNode,
  verifier: QagGraphNode,
};

export function usePrefersReducedMotion(override?: boolean): boolean {
  if (override !== undefined) {
    return override;
  }
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }
  return false;
}

export function AgentActivityGraph({
  state,
  filter,
  prefersReducedMotion,
  className,
}: AgentActivityGraphProps): React.JSX.Element {
  const reducedMotion = usePrefersReducedMotion(prefersReducedMotion);

  const { nodes, edges } = useMemo(() => {
    const filtered = filter ? filterGraphState(state, filter) : state;
    const layout = computeGraphLayout(filtered, resolveMotionConfig(reducedMotion));
    return {
      nodes: layout.nodes as unknown as Node[],
      edges: layout.edges as unknown as Edge[],
    };
  }, [state, filter, reducedMotion]);

  return (
    <div className={className} style={{ width: '100%', height: '100%', minHeight: 420 }}>
      <style>{GRAPH_MOTION_CSS}</style>
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={NODE_TYPES} fitView>
        <Background />
        <Controls />
        <MiniMap />
      </ReactFlow>
    </div>
  );
}
