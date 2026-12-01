'use client';

import React, { useState } from 'react';
import type { ReassessmentItem, ReassessmentListResponse } from '@qag/api-contracts/client';
import { EmptyState, ErrorState } from './StateBanners';

export interface ReassessmentViewProps {
  reassessmentsResp: ReassessmentListResponse | null;
  onTriggerReassessment: () => Promise<ReassessmentItem>;
  onDecideReassessment: (
    reassessmentId: string,
    decision: 'approve' | 'reject' | 'partial',
    approvedChangeIds?: string[],
    comment?: string,
  ) => Promise<ReassessmentItem>;
}

const STATUS_BADGE: Record<string, string> = {
  pending: 'border-amber-700 bg-amber-950 text-amber-300',
  approved: 'border-emerald-800 bg-emerald-950 text-emerald-300',
  partially_approved: 'border-indigo-800 bg-indigo-950 text-indigo-300',
  rejected: 'border-rose-800 bg-rose-950 text-rose-300',
  no_changes_needed: 'border-slate-700 bg-slate-800 text-slate-300',
};

export function ReassessmentView({
  reassessmentsResp,
  onTriggerReassessment,
  onDecideReassessment,
}: ReassessmentViewProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedChanges, setSelectedChanges] = useState<Record<string, boolean>>({});
  const [comment, setComment] = useState('');

  const items = reassessmentsResp?.reassessments ?? [];
  const latest = items[0] ?? null;

  const toggleChange = (changeId: string) => {
    setSelectedChanges((prev) => ({
      ...prev,
      [changeId]: !prev[changeId],
    }));
  };

  const handleTrigger = async () => {
    setBusy(true);
    setError(null);
    try {
      await onTriggerReassessment();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleDecision = async (
    reassessmentId: string,
    decision: 'approve' | 'reject' | 'partial',
  ) => {
    setBusy(true);
    setError(null);
    try {
      const approvedIds = Object.entries(selectedChanges)
        .filter(([, checked]) => checked)
        .map(([id]) => id);
      await onDecideReassessment(
        reassessmentId,
        decision,
        decision === 'partial' ? approvedIds : undefined,
        comment.trim() || undefined,
      );
      setComment('');
      setSelectedChanges({});
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const renderPhaseMaturity = (item: ReassessmentItem) => {
    const rawPhases = item.observed_state?.phases;
    if (!Array.isArray(rawPhases) || rawPhases.length === 0) {
      return null;
    }
    return (
      <div className="mt-4">
        <h3 className="text-xs font-semibold text-slate-300">Phase Maturity Assessment</h3>
        <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {rawPhases.map((p: Record<string, unknown>, idx: number) => (
            <div
              key={String(p.phase_id ?? idx)}
              className="rounded border border-slate-800 bg-slate-950 p-2.5 text-xs"
            >
              <div className="font-medium text-slate-100">
                {String(p.title ?? p.phase_id ?? `Phase ${idx + 1}`)}
              </div>
              <div className="mt-1 text-slate-400">
                Status: <span className="text-indigo-300">{String(p.maturity ?? p.status ?? 'Unknown')}</span>
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-6">
      <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-100">
              Intelligent Phase Reassessment &amp; Plan Governance
            </h2>
            <p className="mt-0.5 text-xs text-slate-400">
              Compare the authoritative master plan against actual repository evidence and selectively approve plan updates.
            </p>
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleTrigger()}
            className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {busy ? 'Running...' : 'Run Reassessment'}
          </button>
        </div>

        {error && (
          <div className="mt-3">
            <ErrorState message={error} onRetry={() => setError(null)} />
          </div>
        )}

        {!latest ? (
          <div className="mt-4">
            <EmptyState
              title="No reassessments recorded yet"
              description="Run a phase reassessment to inspect repository maturity, inconsistencies, and proposed plan updates."
            />
          </div>
        ) : (
          <div className="mt-4 space-y-4">
            <div className="rounded-md border border-slate-800 bg-slate-950 p-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-slate-100">
                    Latest Reassessment (Base Plan v{latest.base_plan_version})
                  </span>
                  <span
                    className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                      STATUS_BADGE[latest.status] ?? 'border-slate-700 bg-slate-800 text-slate-300'
                    }`}
                  >
                    {latest.status}
                  </span>
                </div>
                <span className="text-slate-400">
                  Agent: {latest.responsible_agent} | Confidence: {Math.round(latest.confidence * 100)}%
                </span>
              </div>
              <p className="mt-2 text-slate-300">{latest.summary}</p>
              {latest.uncertainties.length > 0 && (
                <div className="mt-2 text-amber-300">
                  Uncertainties: {latest.uncertainties.join('; ')}
                </div>
              )}
              {renderPhaseMaturity(latest)}
            </div>

            {latest.inconsistencies.length > 0 && (
              <div>
                <h3 className="text-xs font-semibold text-slate-300">
                  Detected Inconsistencies ({latest.inconsistencies.length})
                </h3>
                <ul className="mt-2 space-y-1.5 text-xs">
                  {latest.inconsistencies.map((inc, idx) => (
                    <li
                      key={idx}
                      className="rounded border border-amber-900/60 bg-amber-950/30 p-2 text-amber-200"
                    >
                      {String(inc.description ?? inc.summary ?? JSON.stringify(inc))}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {latest.proposed_changes.length > 0 && (
              <div>
                <h3 className="text-xs font-semibold text-slate-300">
                  Proposed Plan Changes ({latest.proposed_changes.length})
                </h3>
                <ul className="mt-2 space-y-2 text-xs">
                  {latest.proposed_changes.map((chg, idx) => {
                    const chgId = String(chg.id ?? chg.change_id ?? `change-${idx}`);
                    const label = String(chg.summary ?? chg.description ?? chg.action ?? chgId);
                    return (
                      <li
                        key={chgId}
                        className="flex items-start gap-2 rounded border border-slate-800 bg-slate-950 p-2.5"
                      >
                        {latest.status === 'pending' && (
                          <input
                            type="checkbox"
                            aria-label={`Select proposed change ${label}`}
                            checked={Boolean(selectedChanges[chgId])}
                            onChange={() => toggleChange(chgId)}
                            className="mt-0.5"
                          />
                        )}
                        <div>
                          <div className="font-medium text-slate-100">{label}</div>
                          {chg.rationale != null && (
                            <div className="mt-0.5 text-slate-400">{String(chg.rationale)}</div>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}

            {latest.status === 'pending' && (
              <div className="rounded-md border border-slate-800 bg-slate-950 p-3">
                <label htmlFor="reassessment-comment" className="block text-xs font-medium text-slate-300">
                  Decision Rationale (optional)
                </label>
                <input
                  id="reassessment-comment"
                  type="text"
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                  placeholder="Add approval or rejection rationale..."
                  className="mt-1.5 w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
                />
                <div className="mt-3 flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleDecision(latest.id, 'approve')}
                    className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                  >
                    Approve All Changes
                  </button>
                  <button
                    type="button"
                    disabled={busy || !Object.values(selectedChanges).some(Boolean)}
                    onClick={() => void handleDecision(latest.id, 'partial')}
                    className="rounded border border-indigo-700 bg-indigo-950 px-3 py-1.5 text-xs font-medium text-indigo-200 hover:bg-indigo-900 disabled:opacity-50"
                  >
                    Approve Selected
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleDecision(latest.id, 'reject')}
                    className="rounded border border-rose-800 bg-rose-950 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-900 disabled:opacity-50"
                  >
                    Reject
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </section>

      {items.length > 1 && (
        <section className="rounded-lg border border-slate-800 bg-slate-900 p-4">
          <h2 className="text-sm font-semibold text-slate-100">Reassessment History</h2>
          <ul className="mt-3 space-y-2 text-xs">
            {items.slice(1).map((item) => (
              <li
                key={item.id}
                className="flex items-center justify-between rounded border border-slate-800 bg-slate-950 p-2.5"
              >
                <div>
                  <div className="font-medium text-slate-100">
                    v{item.base_plan_version}
                    {item.applied_plan_version != null ? ` → v${item.applied_plan_version}` : ''}:{' '}
                    {item.summary}
                  </div>
                  {item.decision_comment && (
                    <div className="text-slate-400">Comment: {item.decision_comment}</div>
                  )}
                </div>
                <span
                  className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                    STATUS_BADGE[item.status] ?? 'border-slate-700 bg-slate-800 text-slate-300'
                  }`}
                >
                  {item.status}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
