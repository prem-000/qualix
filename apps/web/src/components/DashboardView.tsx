'use client';

import React, { useState } from 'react';
import type {
  ApprovalListResponse,
  MasterPlanResponse,
  ProjectSummaryResponse,
} from '@qag/api-contracts';
import type { ApprovalDecision, ChangeRecord, TaskStatus } from '@qag/shared-types';
import { EmptyState, TaskStatusBadge } from './StateBanners';

export interface DashboardViewProps {
  summary: ProjectSummaryResponse;
  plan: MasterPlanResponse;
  approvals: ApprovalListResponse;
  changes: ChangeRecord[];
  onGeneratePlan: () => Promise<void>;
  onRecordApproval: (opts: {
    subjectRef: string;
    actionType:
      | 'apply_patch'
      | 'run_command'
      | 'install_dependencies'
      | 'network_access'
      | 'plan_approval'
      | 'plan_rework'
      | 'model_consent_granted'
      | 'other';
    decision: ApprovalDecision;
    comment?: string;
    expectedTaskVersion?: number | null;
  }) => Promise<void>;
  onSelectTask: (taskId: string) => void;
}

const STATUS_KEYS: TaskStatus[] = [
  'Planned',
  'Ready',
  'Assigned',
  'InProgress',
  'Verification',
  'Verified',
  'Rework',
  'Blocked',
];

export function DashboardView({
  summary,
  plan,
  approvals,
  changes,
  onGeneratePlan,
  onRecordApproval,
  onSelectTask,
}: DashboardViewProps) {
  const [comment, setComment] = useState('');
  const [busyKey, setBusyKey] = useState<string | null>(null);

  const totalTasks = plan.tasks.length;
  const verifiedCount = summary.task_counts.Verified;
  const progressPct = totalTasks > 0 ? Math.round((verifiedCount / totalTasks) * 100) : 0;

  const handleAction = async (
    key: string,
    fn: () => Promise<void>,
  ) => {
    setBusyKey(key);
    try {
      await fn();
      setComment('');
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="space-y-6">
      <section aria-labelledby="dash-overview-heading" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <h2 id="dash-overview-heading" className="sr-only">
          Project Overview
        </h2>
        <div className="rounded-lg border border-slate-800 bg-slate-900 p-4">
          <p className="text-xs text-slate-300">Current Phase</p>
          <p className="mt-1 text-base font-semibold text-slate-50">{summary.project.current_phase}</p>
          <p className="mt-1 text-xs text-slate-400">
            Plan v{plan.plan_version} · {plan.plan_status ?? 'active'}
          </p>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-900 p-4">
          <p className="text-xs text-slate-300">Verified Progress</p>
          <p className="mt-1 text-base font-semibold text-emerald-300">
            {verifiedCount} / {totalTasks} ({progressPct}%)
          </p>
          <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-800">
            <div
              className="h-full bg-emerald-500"
              style={{ width: `${progressPct}%` }}
              aria-hidden="true"
            />
          </div>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-900 p-4">
          <p className="text-xs text-slate-300">Open Findings</p>
          <p className="mt-1 text-base font-semibold text-amber-300">
            {summary.open_findings_count}
          </p>
          <p className="mt-1 text-xs text-slate-400">Event sequence #{summary.last_sequence}</p>
        </div>

        <div className="rounded-lg border border-slate-800 bg-slate-900 p-4">
          <p className="text-xs text-slate-300">Pending Approvals</p>
          <p className="mt-1 text-base font-semibold text-indigo-300">
            {approvals.pending.length}
          </p>
          <button
            type="button"
            disabled={busyKey === 'gen-plan'}
            onClick={() => void handleAction('gen-plan', onGeneratePlan)}
            className="mt-2 rounded-md border border-indigo-500 bg-indigo-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-60"
          >
            {busyKey === 'gen-plan' ? 'Generating...' : 'Generate Plan'}
          </button>
        </div>
      </section>

      <section aria-labelledby="task-counts-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
        <h2 id="task-counts-heading" className="text-sm font-semibold text-slate-100">
          Task Status Breakdown
        </h2>
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-8">
          {STATUS_KEYS.map((st) => (
            <div key={st} className="rounded-md border border-slate-800 bg-slate-950 p-2.5 text-center">
              <TaskStatusBadge status={st} />
              <p className="mt-1.5 text-lg font-semibold text-slate-100">
                {summary.task_counts[st]}
              </p>
            </div>
          ))}
        </div>
      </section>

      <section aria-labelledby="approvals-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
        <h2 id="approvals-heading" className="text-sm font-semibold text-slate-100">
          Developer Approvals ({approvals.pending.length} pending)
        </h2>
        {approvals.pending.length === 0 ? (
          <p className="mt-2 text-xs text-slate-300">No pending plan or patch approvals.</p>
        ) : (
          <div className="mt-3 space-y-3">
            <div>
              <label htmlFor="qag-approval-comment" className="block text-xs text-slate-300">
                Review comment (optional)
              </label>
              <input
                id="qag-approval-comment"
                type="text"
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Reason or verification note"
                className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
              />
            </div>

            {approvals.pending.map((item) => {
              const targetTask = item.task_id
                ? plan.tasks.find((t) => t.id === item.task_id)
                : undefined;
              return (
                <div
                  key={item.approval_id}
                  className="rounded-md border border-amber-700/70 bg-amber-950/30 p-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="font-mono text-xs text-amber-200">
                        {item.action_type} · {item.subject_ref}
                      </span>
                      <p className="mt-1 text-sm text-slate-100">{item.summary}</p>
                      {item.diff_ref && (
                        <p className="mt-1 font-mono text-xs text-slate-300">
                          Diff: {item.diff_ref}
                        </p>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={busyKey === `${item.approval_id}-approve`}
                        onClick={() =>
                          void handleAction(`${item.approval_id}-approve`, () =>
                            onRecordApproval({
                              subjectRef: item.subject_ref,
                              actionType: item.action_type,
                              decision: 'approve',
                              comment: comment || undefined,
                              expectedTaskVersion: targetTask?.version ?? null,
                            }),
                          )
                        }
                        className="rounded-md bg-emerald-700 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-600"
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        disabled={busyKey === `${item.approval_id}-rework`}
                        onClick={() =>
                          void handleAction(`${item.approval_id}-rework`, () =>
                            onRecordApproval({
                              subjectRef: item.subject_ref,
                              actionType: item.action_type,
                              decision: 'rework',
                              comment: comment || 'Requested rework from web dashboard',
                              expectedTaskVersion: targetTask?.version ?? null,
                            }),
                          )
                        }
                        className="rounded-md bg-amber-700 px-3 py-1 text-xs font-semibold text-white hover:bg-amber-600"
                      >
                        Request Rework
                      </button>
                      <button
                        type="button"
                        disabled={busyKey === `${item.approval_id}-reject`}
                        onClick={() =>
                          void handleAction(`${item.approval_id}-reject`, () =>
                            onRecordApproval({
                              subjectRef: item.subject_ref,
                              actionType: item.action_type,
                              decision: 'reject',
                              comment: comment || 'Rejected from web dashboard',
                              expectedTaskVersion: targetTask?.version ?? null,
                            }),
                          )
                        }
                        className="rounded-md bg-rose-700 px-3 py-1 text-xs font-semibold text-white hover:bg-rose-600"
                      >
                        Reject
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section aria-labelledby="eligible-tasks-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
          <h2 id="eligible-tasks-heading" className="text-sm font-semibold text-slate-100">
            Next Eligible Tasks ({plan.next_eligible_task_ids.length})
          </h2>
          {plan.next_eligible_task_ids.length === 0 ? (
            <div className="mt-3">
              <EmptyState
                title="No eligible Ready tasks"
                description="Tasks become eligible once the plan is active and all dependencies are Verified."
              />
            </div>
          ) : (
            <ul className="mt-3 space-y-2">
              {plan.next_eligible_task_ids.map((tid) => {
                const task = plan.tasks.find((t) => t.id === tid);
                return (
                  <li key={tid} className="flex items-center justify-between rounded-md border border-slate-800 bg-slate-950 px-3 py-2">
                    <div>
                      <button
                        type="button"
                        onClick={() => onSelectTask(tid)}
                        className="text-left text-sm font-medium text-indigo-300 hover:underline"
                      >
                        {tid}: {task?.name ?? tid}
                      </button>
                      {task && (
                        <p className="text-xs text-slate-400">
                          owner: {task.owner} · priority: {task.priority}
                        </p>
                      )}
                    </div>
                    {task && <TaskStatusBadge status={task.status} />}
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <section aria-labelledby="recent-changes-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
          <h2 id="recent-changes-heading" className="text-sm font-semibold text-slate-100">
            Recent Workspace Changes & Decisions
          </h2>
          {changes.length === 0 && (plan.recent_decisions?.length ?? 0) === 0 ? (
            <div className="mt-3">
              <EmptyState
                title="No recorded changes or decisions yet"
                description="Workspace changes from the IDE extension and engine decisions appear here."
              />
            </div>
          ) : (
            <div className="mt-3 space-y-2 text-xs">
              {changes.slice(0, 5).map((chg) => (
                <div key={chg.id} className="rounded-md border border-slate-800 bg-slate-950 p-2">
                  <span className="font-mono text-sky-300">
                    [{chg.change_type}] {chg.path}
                  </span>
                  <span className="ml-2 text-slate-400">
                    task: {chg.task_id ?? 'unassigned'} ({chg.association_evidence})
                  </span>
                </div>
              ))}
              {(plan.recent_decisions ?? []).slice(0, 5).map((dec) => (
                <div key={dec.id} className="rounded-md border border-slate-800 bg-slate-950 p-2">
                  <span className="font-semibold text-indigo-300">{dec.kind}:</span>{' '}
                  <span className="text-slate-200">{dec.rationale}</span>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
