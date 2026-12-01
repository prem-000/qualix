'use client';

import React from 'react';
import { ReactFlow, Background, Controls, type Edge, type Node } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import type { ReactFlowGraphView } from '@qag/agent-visualization';
import { EmptyState } from './StateBanners';

export function ActivityGraphView({ graphView }: { graphView: ReactFlowGraphView }) {
  return (
    <section aria-labelledby="graph-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 id="graph-heading" className="text-sm font-semibold text-slate-100">
          Live Agent Activity Graph ({graphView.nodes.length} nodes · {graphView.edges.length} edges)
        </h2>
        <span className="text-xs text-slate-400">Pure function of recorded backend events</span>
      </div>

      {graphView.edges.length === 0 ? (
        <EmptyState
          title="No recorded agent activity yet"
          description="Nodes and edges animate strictly when real backend events arrive."
        />
      ) : (
        <div className="h-[460px] w-full rounded-md border border-slate-800 bg-slate-950">
          <ReactFlow
            nodes={graphView.nodes as unknown as Node[]}
            edges={graphView.edges as unknown as Edge[]}
            fitView
            nodesDraggable={false}
          >
            <Background />
            <Controls />
          </ReactFlow>
        </div>
      )}
    </section>
  );
}

