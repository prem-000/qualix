'use client';

import React, { useMemo, useState } from 'react';
import type { ArtifactDetailResponse, TaskDetailResponse } from '@qag/api-contracts';
import type { Priority, Task, TaskStatus } from '@qag/shared-types';
import { EmptyState, LoadingState, SeverityBadge, TaskStatusBadge } from './StateBanners';

export interface TaskDetailViewProps {
  tasks: Task[];
  selectedTaskId: string | null;
  taskDetail: TaskDetailResponse | null;
  loadingDetail: boolean;
  onSelectTask: (taskId: string) => void;
  onInspectArtifact: (artifactId: string) => Promise<ArtifactDetailResponse>;
}

export function TaskDetailView({
  tasks,
  selectedTaskId,
  taskDetail,
  loadingDetail,
  onSelectTask,
  onInspectArtifact,
}: TaskDetailViewProps) {
  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [priorityFilter, setPriorityFilter] = useState<string>('ALL');
  const [artifact, setArtifact] = useState<ArtifactDetailResponse | null>(null);
  const [artifactErr, setArtifactErr] = useState<string | null>(null);

  const filtered = useMemo(() => {
    return tasks.filter((t) => {
      if (statusFilter !== 'ALL' && t.status !== (statusFilter as TaskStatus)) {
        return false;
      }
      if (priorityFilter !== 'ALL' && t.priority !== (priorityFilter as Priority)) {
        return false;
      }
      return true;
    });
  }, [tasks, statusFilter, priorityFilter]);

  const handleLoadArtifact = async (refOrId: string) => {
    const cleanId = refOrId.startsWith('artifact:') ? refOrId.slice('artifact:'.length) : refOrId;
    setArtifactErr(null);
    try {
      const res = await onInspectArtifact(cleanId);
      setArtifact(res);
    } catch (err) {
      setArtifactErr(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <section aria-labelledby="tasks-list-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
        <h2 id="tasks-list-heading" className="text-sm font-semibold text-slate-100">
          Master Plan Tasks ({filtered.length})
        </h2>

        <div className="mt-3 grid grid-cols-2 gap-2">
          <div>
            <label htmlFor="task-status-filter" className="block text-xs text-slate-300">
              Status
            </label>
            <select
              id="task-status-filter"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
            >
              <option value="ALL">All</option>
              {(['Planned', 'Ready', 'Assigned', 'InProgress', 'Verification', 'Verified', 'Rework', 'Blocked'] as const).map(
                (st) => (
                  <option key={st} value={st}>
                    {st}
                  </option>
                ),
              )}
            </select>
          </div>
          <div>
            <label htmlFor="task-priority-filter" className="block text-xs text-slate-300">
              Priority
            </label>
            <select
              id="task-priority-filter"
              value={priorityFilter}
              onChange={(e) => setPriorityFilter(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
            >
              <option value="ALL">All</option>
              {(['critical', 'high', 'medium', 'low'] as const).map((pr) => (
                <option key={pr} value={pr}>
                  {pr}
                </option>
              ))}
            </select>
          </div>
        </div>

        <ul className="mt-3 space-y-2">
          {filtered.length === 0 ? (
            <li>
              <EmptyState title="No tasks match filters" description="Try clearing status or priority filters." />
            </li>
          ) : (
            filtered.map((task) => {
              const active = task.id === selectedTaskId;
              return (
                <li key={task.id}>
                  <button
                    type="button"
                    onClick={() => onSelectTask(task.id)}
                    className={`w-full rounded-md border p-2.5 text-left transition ${
                      active
                        ? 'border-indigo-500 bg-indigo-950/60'
                        : 'border-slate-800 bg-slate-950 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs text-slate-300">{task.id}</span>
                      <TaskStatusBadge status={task.status} />
                    </div>
                    <p className="mt-1 text-sm font-medium text-slate-100">{task.name}</p>
                    <p className="mt-0.5 text-xs text-slate-400">
                      owner: {task.owner} · v{task.version} · rework: {task.rework_count}
                    </p>
                  </button>
                </li>
              );
            })
          )}
        </ul>
      </section>

      <section aria-labelledby="task-detail-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4 lg:col-span-2">
        <h2 id="task-detail-heading" className="text-sm font-semibold text-slate-100">
          Task Detail & Verification Evidence
        </h2>

        {loadingDetail ? (
          <div className="mt-3">
            <LoadingState label="Loading task detail..." />
          </div>
        ) : !taskDetail ? (
          <div className="mt-3">
            <EmptyState title="Select a task" description="Choose a task from the plan list to inspect attempts, evidence, and findings." />
          </div>
        ) : (
          <div className="mt-3 space-y-4 text-sm">
            <div className="rounded-md border border-slate-800 bg-slate-950 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-base font-semibold text-slate-50">
                  {taskDetail.task.id}: {taskDetail.task.name}
                </h3>
                <TaskStatusBadge status={taskDetail.task.status} />
              </div>
              {taskDetail.task.description && (
                <p className="mt-2 text-xs text-slate-300">{taskDetail.task.description}</p>
              )}
              <div className="mt-3 grid gap-2 text-xs text-slate-300 sm:grid-cols-2">
                <div>
                  <strong className="text-slate-100">Scope:</strong>{' '}
                  <span className="font-mono">{taskDetail.task.scope.join(', ')}</span>
                </div>
                <div>
                  <strong className="text-slate-100">Dependencies:</strong>{' '}
                  {taskDetail.dependencies.length > 0 ? taskDetail.dependencies.join(', ') : 'None'}
                </div>
              </div>
              <div className="mt-3">
                <p className="text-xs font-semibold text-slate-100">Acceptance Criteria</p>
                <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-slate-300">
                  {taskDetail.task.acceptance_criteria.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
              </div>
            </div>

            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-300">
                Attempts ({taskDetail.attempts.length})
              </h3>
              {taskDetail.attempts.length === 0 ? (
                <p className="mt-1 text-xs text-slate-400">No execution attempts yet.</p>
              ) : (
                <div className="mt-2 space-y-2">
                  {taskDetail.attempts.map((a) => (
                    <div key={a.id} className="rounded-md border border-slate-800 bg-slate-950 p-2.5 text-xs">
                      <span className="font-mono text-indigo-300">Attempt #{a.attempt}</span> ·{' '}
                      <span>{a.agent}</span> ·{' '}
                      <span className="font-semibold text-slate-100">{a.outcome}</span> ·{' '}
                      <span className="text-slate-400">tools: {a.tool_calls_used ?? 0}</span>
                      {a.failure_reason && (
                        <p className="mt-1 text-rose-300">Failure: {a.failure_reason}</p>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-300">
                Evidence ({taskDetail.evidence.length})
              </h3>
              {taskDetail.evidence.length === 0 ? (
                <p className="mt-1 text-xs text-slate-400">No evidence artifacts recorded.</p>
              ) : (
                <div className="mt-2 space-y-2">
                  {taskDetail.evidence.map((ev) => (
                    <div key={ev.id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-800 bg-slate-950 p-2.5 text-xs">
                      <div>
                        <span className="font-mono text-emerald-300">{ev.artifact_ref}</span> ·{' '}
                        <span>{ev.type}</span> · result={ev.result} ·{' '}
                        <span>{ev.verified_by_auditor ? 'Auditor Confirmed' : 'Unaudited'}</span>
                      </div>
                      <button
                        type="button"
                        onClick={() => void handleLoadArtifact(ev.artifact_ref)}
                        className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-xs text-slate-200 hover:bg-slate-800"
                      >
                        Inspect Artifact
                      </button>
                    </div>
                  ))}
                </div>
              )}
              {artifactErr && <p className="mt-2 text-xs text-rose-300">{artifactErr}</p>}
              {artifact && (
                <pre className="mt-2 max-h-48 overflow-auto rounded-md border border-slate-700 bg-slate-950 p-2.5 font-mono text-xs text-slate-200">
                  {artifact.content}
                </pre>
              )}
            </div>

            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-300">
                Findings ({taskDetail.findings.length})
              </h3>
              {taskDetail.findings.length === 0 ? (
                <p className="mt-1 text-xs text-slate-400">No findings attached to this task.</p>
              ) : (
                <div className="mt-2 space-y-2">
                  {taskDetail.findings.map((f) => (
                    <div key={f.id} className="rounded-md border border-slate-800 bg-slate-950 p-2.5 text-xs">
                      <div className="flex items-center gap-2">
                        <SeverityBadge severity={f.severity} />
                        <span className="font-mono text-slate-300">{f.category}</span>
                        <span className="text-slate-400">({f.certainty})</span>
                      </div>
                      <p className="mt-1 text-slate-100">{f.message}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
