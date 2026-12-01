'use client';

import React, { useState } from 'react';
import type { ArtifactDetailResponse, FindingsListResponse } from '@qag/api-contracts';
import type { FindingCategory, FindingStatus, Severity } from '@qag/shared-types';
import { CertaintyBadge, EmptyState, LoadingState, SeverityBadge } from './StateBanners';

export interface QualityCenterViewProps {
  findingsResp: FindingsListResponse | null;
  loading: boolean;
  severityFilter: Severity | '';
  categoryFilter: FindingCategory | '';
  statusFilter: FindingStatus | '';
  onFilterChange: (next: {
    severity: Severity | '';
    category: FindingCategory | '';
    status: FindingStatus | '';
    cursor?: string;
  }) => void;
  onInspectArtifact: (artifactId: string) => Promise<ArtifactDetailResponse>;
}

export function QualityCenterView({
  findingsResp,
  loading,
  severityFilter,
  categoryFilter,
  statusFilter,
  onFilterChange,
  onInspectArtifact,
}: QualityCenterViewProps) {
  const [artifact, setArtifact] = useState<ArtifactDetailResponse | null>(null);

  const handleArtifact = async (ref: string) => {
    const cleanId = ref.startsWith('artifact:') ? ref.slice('artifact:'.length) : ref;
    const res = await onInspectArtifact(cleanId);
    setArtifact(res);
  };

  return (
    <section aria-labelledby="quality-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="quality-heading" className="text-sm font-semibold text-slate-100">
          Quality & Verification Center ({findingsResp?.total ?? 0})
        </h2>

        <div className="flex flex-wrap gap-2">
          <label htmlFor="qf-severity" className="sr-only">
            Filter by severity
          </label>
          <select
            id="qf-severity"
            aria-label="Filter by severity"
            value={severityFilter}
            onChange={(e) =>
              onFilterChange({
                severity: e.target.value as Severity | '',
                category: categoryFilter,
                status: statusFilter,
              })
            }
            className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
          >
            <option value="">All severities</option>
            {(['critical', 'high', 'medium', 'low', 'info'] as const).map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>

          <label htmlFor="qf-category" className="sr-only">
            Filter by category
          </label>
          <select
            id="qf-category"
            aria-label="Filter by category"
            value={categoryFilter}
            onChange={(e) =>
              onFilterChange({
                severity: severityFilter,
                category: e.target.value as FindingCategory | '',
                status: statusFilter,
              })
            }
            className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
          >
            <option value="">All categories</option>
            {([
              'testing',
              'security',
              'accessibility',
              'runtime',
              'architecture',
              'visual',
              'design',
              'performance',
              'verification',
              'conflict',
              'compliance',
            ] as const).map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>

          <label htmlFor="qf-status" className="sr-only">
            Filter by status
          </label>
          <select
            id="qf-status"
            aria-label="Filter by status"
            value={statusFilter}
            onChange={(e) =>
              onFilterChange({
                severity: severityFilter,
                category: categoryFilter,
                status: e.target.value as FindingStatus | '',
              })
            }
            className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
          >
            <option value="">All statuses</option>
            {(['open', 'confirmed', 'rework_requested', 'resolved', 'dismissed', 'false_positive'] as const).map(
              (st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ),
            )}
          </select>
        </div>
      </div>

      {loading ? (
        <div className="mt-3">
          <LoadingState label="Loading findings..." />
        </div>
      ) : !findingsResp || findingsResp.findings.length === 0 ? (
        <div className="mt-3">
          <EmptyState title="No findings match current filters" description="Verified test failures and scanner findings appear here with evidence." />
        </div>
      ) : (
        <div className="mt-3 space-y-3">
          {findingsResp.findings.map((f) => (
            <article key={f.id} className="rounded-md border border-slate-800 bg-slate-950 p-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <SeverityBadge severity={f.severity} />
                  <CertaintyBadge certainty={f.certainty} />
                  <span className="font-mono text-slate-300">
                    {f.category} · {f.status}
                  </span>
                  {f.task_id && <span className="font-mono text-indigo-300">{f.task_id}</span>}
                </div>
                <button
                  type="button"
                  onClick={() => void handleArtifact(f.evidence_ref ?? f.evidence_id)}
                  className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-slate-200 hover:bg-slate-800"
                >
                  View Evidence
                </button>
              </div>
              <p className="mt-2 text-sm text-slate-100">{f.message}</p>
              {f.file_refs.length > 0 && (
                <p className="mt-1 font-mono text-slate-400">
                  Files: {f.file_refs.map((fr) => `${fr.path}${fr.line ? `:${fr.line}` : ''}`).join(', ')}
                </p>
              )}
            </article>
          ))}

          {findingsResp.next_cursor && (
            <button
              type="button"
              onClick={() =>
                onFilterChange({
                  severity: severityFilter,
                  category: categoryFilter,
                  status: statusFilter,
                  cursor: findingsResp.next_cursor ?? undefined,
                })
              }
              className="rounded-md border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700"
            >
              Load Next Page
            </button>
          )}
        </div>
      )}

      {artifact && (
        <div className="mt-4 rounded-md border border-slate-700 bg-slate-950 p-3">
          <div className="flex items-center justify-between text-xs text-slate-300">
            <span>Artifact: {artifact.artifact_id}</span>
            <span className="font-mono">SHA-256: {artifact.checksum_sha256.slice(0, 16)}…</span>
          </div>
          <pre className="mt-2 max-h-48 overflow-auto font-mono text-xs text-slate-200">
            {artifact.content}
          </pre>
        </div>
      )}
    </section>
  );
}
