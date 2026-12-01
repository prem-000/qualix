'use client';

import React, { useState } from 'react';
import type {
  AgentSessionListResponse,
  AutonomousExecutionResponse,
  RoutingDecisionResponse,
  RoutingObservabilityResponse,
} from '@qag/api-contracts/client';
import type { MasterPlanResponse } from '@qag/api-contracts';
import { EmptyState, ErrorState } from './StateBanners';

export interface OperationsViewProps {
  plan: MasterPlanResponse;
  sessionsResp: AgentSessionListResponse | null;
  routingObs: RoutingObservabilityResponse | null;
  onRouteTask: (taskId: string) => Promise<RoutingDecisionResponse>;
  onExecuteTask: (taskId: string) => Promise<AutonomousExecutionResponse>;
  onSelectTask: (taskId: string) => void;
}

const SESSION_BADGE: Record<string, string> = {
  active: 'bg-emerald-950 text-emerald-300 border-emerald-800',
  idle: 'bg-amber-950 text-amber-300 border-amber-800',
  closed: 'bg-slate-800 text-slate-300 border-slate-700',
  expired: 'bg-rose-950 text-rose-300 border-rose-800',
};

const EXEC_BADGE: Record<string, string> = {
  verified: 'bg-emerald-950 text-emerald-300 border-emerald-800',
  completed_unverified: 'bg-amber-950 text-amber-300 border-amber-800',
  verification_in_progress: 'bg-indigo-950 text-indigo-300 border-indigo-800',
  approval_required: 'bg-amber-950 text-amber-200 border-amber-700',
  running: 'bg-sky-950 text-sky-300 border-sky-800',
  failed: 'bg-rose-950 text-rose-300 border-rose-800',
  rolled_back: 'bg-rose-950 text-rose-300 border-rose-800',
};

function formatExecutionStatus(status: string): string {
  const map: Record<string, string> = {
    verified: 'Verified',
    completed_unverified: 'Completed (Unverified)',
    verification_in_progress: 'Verification in Progress',
    approval_required: 'Approval Required',
    running: 'Running',
    failed: 'Failed',
    rolled_back: 'Rolled Back',
  };
  return map[status] ?? status;
}

export function OperationsView({
  plan,
  sessionsResp,
  routingObs,
  onRouteTask,
  onExecuteTask,
  onSelectTask,
}: OperationsViewProps) {
  const [selectedTaskId, setSelectedTaskId] = useState<string>(plan.tasks[0]?.id ?? '');
  const [routingDecision, setRoutingDecision] = useState<RoutingDecisionResponse | null>(null);
  const [executionResult, setExecutionResult] = useState<AutonomousExecutionResponse | null>(null);
  const [busyAction, setBusyAction] = useState<'route' | 'execute' | null>(null);
  const [confirmExecute, setConfirmExecute] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const sessions = sessionsResp?.sessions ?? [];
  const models = routingObs?.models ?? [];
  const agents = routingObs?.agents ?? [];
  const recentDecisions = routingObs?.recent_routing_decisions ?? [];

  const handleRoute = async () => {
    if (!selectedTaskId) {
      return;
    }
    setBusyAction('route');
    setActionError(null);
    try {
      const decision = await onRouteTask(selectedTaskId);
      setRoutingDecision(decision);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(null);
    }
  };

  const handleExecute = async () => {
    if (!selectedTaskId) {
      return;
    }
    setBusyAction('execute');
    setActionError(null);
    setConfirmExecute(false);
    try {
      const result = await onExecuteTask(selectedTaskId);
      setExecutionResult(result);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* Task Orchestration & Autonomous Execution Controls */}
      <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              Orchestration &amp; Autonomous Execution
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Inspect capability routing decisions and trigger sandboxed autonomous execution with independent verification.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="ops-task-select" className="sr-only">
              Target task
            </label>
            <select
              id="ops-task-select"
              value={selectedTaskId}
              onChange={(e) => {
                setSelectedTaskId(e.target.value);
                setConfirmExecute(false);
              }}
              className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
            >
              {plan.tasks.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.status})
                </option>
              ))}
            </select>

            <button
              type="button"
              disabled={!selectedTaskId || busyAction !== null}
              onClick={() => void handleRoute()}
              className="rounded-md border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
            >
              {busyAction === 'route' ? 'Routing...' : 'Preview Routing'}
            </button>

            {!confirmExecute ? (
              <button
                type="button"
                disabled={!selectedTaskId || busyAction !== null}
                onClick={() => setConfirmExecute(true)}
                className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {busyAction === 'execute' ? 'Executing...' : 'Execute Task'}
              </button>
            ) : (
              <div className="flex items-center gap-1.5 rounded-md border border-amber-700 bg-amber-950/60 px-2 py-1">
                <span className="text-xs text-amber-200">Confirm execution?</span>
                <button
                  type="button"
                  onClick={() => void handleExecute()}
                  className="rounded bg-amber-600 px-2 py-0.5 text-xs font-medium text-white hover:bg-amber-500"
                >
                  Confirm
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmExecute(false)}
                  className="rounded border border-slate-700 px-2 py-0.5 text-xs text-slate-300 hover:bg-slate-800"
                >
                  Cancel
                </button>
              </div>
            )}
          </div>
        </div>

        {actionError && (
          <div className="mt-3">
            <ErrorState message={actionError} onRetry={() => setActionError(null)} />
          </div>
        )}

        {routingDecision && (
          <div className="mt-4 rounded-md border border-slate-800 bg-slate-950 p-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-indigo-300">
                Routing Decision: {routingDecision.primary.agent_id} ({routingDecision.primary.agent_kind})
              </span>
              <span className="text-slate-400">
                Score: {routingDecision.primary.score.toFixed(2)} | Approval Required:{' '}
                {routingDecision.requires_human_approval ? 'Yes' : 'No'}
              </span>
            </div>
            <p className="mt-1 text-slate-300">{routingDecision.rationale}</p>
            <div className="mt-2 flex flex-wrap gap-3 text-slate-400">
              <span>
                Model: {routingDecision.primary.provider ?? 'none'}/
                {routingDecision.primary.model_id ?? 'none'}
              </span>
              <span>Tools: {routingDecision.primary.tools.join(', ') || 'none'}</span>
              {routingDecision.fallback && (
                <span>
                  Fallback: {routingDecision.fallback.agent_id} ({routingDecision.fallback.model_id ?? 'none'})
                </span>
              )}
            </div>
            {routingDecision.rejected.length > 0 && (
              <div className="mt-2 border-t border-slate-800 pt-2">
                <span className="font-medium text-slate-400">Rejected Alternatives:</span>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-400">
                  {routingDecision.rejected.map((r, i) => (
                    <li key={`${r.candidate}-${i}`}>
                      {r.candidate}: {r.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {executionResult && (
          <div className="mt-4 rounded-md border border-slate-800 bg-slate-950 p-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-slate-100">Autonomous Execution Result</span>
                <span
                  className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                    EXEC_BADGE[executionResult.status] ?? 'border-slate-700 bg-slate-800 text-slate-200'
                  }`}
                >
                  {formatExecutionStatus(executionResult.status)}
                </span>
              </div>
              <button
                type="button"
                onClick={() => onSelectTask(executionResult.task_id)}
                className="text-indigo-400 hover:underline"
              >
                Inspect Task Details
              </button>
            </div>
            <p className="mt-1 text-slate-300">{executionResult.reason}</p>
            <div className="mt-2 flex flex-wrap gap-4 text-slate-400">
              <span>Task Status: {executionResult.task_status}</span>
              <span>Attempts Used: {executionResult.attempts_used}</span>
              <span>Rolled Back Files: {executionResult.rolled_back_files.length}</span>
              {executionResult.approval_id && (
                <span className="text-amber-300">Approval ID: {executionResult.approval_id}</span>
              )}
            </div>
          </div>
        )}
      </section>

      {/* Active & Historical Agent Sessions */}
      <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-100">Agent Activity &amp; Sessions</h2>
          <span className="text-xs text-slate-400">{sessions.length} recorded</span>
        </div>

        {sessions.length === 0 ? (
          <div className="mt-3">
            <EmptyState
              title="No agent sessions recorded"
              description="Register an Antigravity, IDE, or internal agent session to observe live heartbeats and leased scopes."
            />
          </div>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="py-2 pr-3 font-medium">Agent</th>
                  <th className="py-2 pr-3 font-medium">Environment</th>
                  <th className="py-2 pr-3 font-medium">Status</th>
                  <th className="py-2 pr-3 font-medium">Current Task</th>
                  <th className="py-2 pr-3 font-medium">Leased Scope</th>
                  <th className="py-2 font-medium">Last Heartbeat</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {sessions.map((s) => (
                  <tr key={s.id}>
                    <td className="py-2 pr-3 font-medium text-slate-100">{s.agent_name}</td>
                    <td className="py-2 pr-3 text-slate-300">
                      {s.environment} ({s.client_kind})
                    </td>
                    <td className="py-2 pr-3">
                      <span
                        className={`rounded border px-1.5 py-0.5 text-[11px] font-medium ${
                          SESSION_BADGE[s.status] ?? 'border-slate-700 bg-slate-800 text-slate-300'
                        }`}
                      >
                        {s.status}
                      </span>
                    </td>
                    <td className="py-2 pr-3 text-slate-300">
                      {s.current_task_id ? (
                        <button
                          type="button"
                          onClick={() => onSelectTask(s.current_task_id!)}
                          className="text-indigo-400 hover:underline"
                        >
                          {s.current_task_id}
                        </button>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td className="py-2 pr-3 text-slate-400">
                      {s.leased_scope.length > 0 ? s.leased_scope.join(', ') : 'none'}
                    </td>
                    <td className="py-2 text-slate-400">
                      {new Date(s.last_heartbeat_at).toLocaleString()}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Capability Registry: Models & Agents */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
          <h2 className="text-sm font-semibold text-slate-100">Model &amp; Provider Availability</h2>
          {models.length === 0 ? (
            <p className="mt-2 text-xs text-slate-400">
              No capability metadata loaded yet.
            </p>
          ) : (
            <ul className="mt-3 space-y-2 text-xs">
              {models.map((m) => (
                <li
                  key={`${m.provider}-${m.model_id}`}
                  className="flex items-center justify-between rounded border border-slate-800 bg-slate-950 p-2.5"
                >
                  <div>
                    <div className="font-medium text-slate-100">
                      {m.provider} / {m.model_id}
                    </div>
                    <div className="text-slate-400">
                      Host: {m.host_compatibility}
                      {m.historical_success_rate != null
                        ? ` | Success: ${Math.round(m.historical_success_rate * 100)}% (${m.sample_count})`
                        : ''}
                    </div>
                    {!m.available && m.unavailable_reason && (
                      <div className="text-rose-400">{m.unavailable_reason}</div>
                    )}
                  </div>
                  <span
                    className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                      m.available
                        ? 'border-emerald-800 bg-emerald-950 text-emerald-300'
                        : 'border-rose-800 bg-rose-950 text-rose-300'
                    }`}
                  >
                    {m.available ? 'Available' : 'Unavailable'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
          <h2 className="text-sm font-semibold text-slate-100">Registered Specialist Agents &amp; Recent Routing</h2>
          {agents.length === 0 ? (
            <p className="mt-2 text-xs text-slate-400">No specialist agents registered.</p>
          ) : (
            <ul className="mt-3 space-y-2 text-xs">
              {agents.map((a) => (
                <li
                  key={a.agent_id}
                  className="flex items-center justify-between rounded border border-slate-800 bg-slate-950 p-2.5"
                >
                  <div>
                    <div className="font-medium text-slate-100">
                      {a.agent_id} ({a.kind})
                    </div>
                    <div className="text-slate-400">
                      Tools: {a.supported_tools.join(', ') || 'none'} | {a.read_only ? 'Read-only' : 'Read/Write'}
                    </div>
                  </div>
                  <span
                    className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                      a.available
                        ? 'border-emerald-800 bg-emerald-950 text-emerald-300'
                        : 'border-slate-700 bg-slate-800 text-slate-400'
                    }`}
                  >
                    {a.available ? 'Ready' : 'Offline'}
                  </span>
                </li>
              ))}
            </ul>
          )}

          {recentDecisions.length > 0 && (
            <div className="mt-4 border-t border-slate-800 pt-3">
              <h3 className="text-xs font-semibold text-slate-300">Recent Routing Decisions</h3>
              <ul className="mt-2 space-y-1.5 text-xs">
                {recentDecisions.slice(0, 5).map((d) => (
                  <li key={d.id} className="rounded border border-slate-800/80 bg-slate-950 p-2 text-slate-300">
                    <div className="flex justify-between text-[11px] text-slate-400">
                      <span>Task: {d.task_id ?? 'project'}</span>
                      <span>{new Date(d.created_at).toLocaleString()}</span>
                    </div>
                    <p className="mt-0.5">{d.rationale}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
