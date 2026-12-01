'use client';

import React from 'react';
import type { CertaintyLabel, Severity, TaskStatus } from '@qag/shared-types';
import type { StreamConnectionStatus } from '@qag/stream-client';

const TASK_STATUS_STYLES: Record<TaskStatus, string> = {
  Planned: 'bg-slate-800 text-slate-200 border-slate-600',
  Ready: 'bg-sky-950 text-sky-200 border-sky-700',
  Assigned: 'bg-indigo-950 text-indigo-200 border-indigo-700',
  InProgress: 'bg-indigo-900 text-indigo-100 border-indigo-500',
  Verification: 'bg-amber-950 text-amber-200 border-amber-700',
  Verified: 'bg-emerald-950 text-emerald-200 border-emerald-700',
  Rework: 'bg-orange-950 text-orange-200 border-orange-700',
  Blocked: 'bg-rose-950 text-rose-200 border-rose-700',
};

const CERTAINTY_META: Record<CertaintyLabel, { label: string; cls: string }> = {
  verified_fact: {
    label: 'Verified Fact',
    cls: 'bg-emerald-950 text-emerald-200 border-emerald-600',
  },
  agent_reported_unverified: {
    label: 'Agent Reported (Unverified)',
    cls: 'bg-amber-950 text-amber-200 border-amber-600',
  },
  inference: {
    label: 'Inference',
    cls: 'bg-sky-950 text-sky-200 border-sky-600',
  },
  recommendation: {
    label: 'Recommendation',
    cls: 'bg-purple-950 text-purple-200 border-purple-600',
  },
};

const SEVERITY_STYLES: Record<Severity, string> = {
  critical: 'bg-rose-950 text-rose-200 border-rose-600',
  high: 'bg-orange-950 text-orange-200 border-orange-600',
  medium: 'bg-amber-950 text-amber-200 border-amber-600',
  low: 'bg-sky-950 text-sky-200 border-sky-600',
  info: 'bg-slate-800 text-slate-200 border-slate-600',
};

const STREAM_STYLES: Record<StreamConnectionStatus, { label: string; cls: string }> = {
  connected: { label: 'Live Connected', cls: 'bg-emerald-950 text-emerald-200 border-emerald-700' },
  catching_up: { label: 'Catching Up', cls: 'bg-amber-950 text-amber-200 border-amber-700' },
  disconnected: { label: 'Disconnected', cls: 'bg-slate-800 text-slate-200 border-slate-600' },
  stale: { label: 'Stale / Polling Fallback', cls: 'bg-rose-950 text-rose-200 border-rose-700' },
};

export function TaskStatusBadge({ status }: { status: TaskStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium ${TASK_STATUS_STYLES[status]}`}
    >
      {status}
    </span>
  );
}

export function CertaintyBadge({ certainty }: { certainty: CertaintyLabel }) {
  const meta = CERTAINTY_META[certainty];
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium ${meta.cls}`}
    >
      {meta.label}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <span
      className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-semibold uppercase ${SEVERITY_STYLES[severity]}`}
    >
      {severity}
    </span>
  );
}

export function StreamStatusBadge({ status }: { status: StreamConnectionStatus }) {
  const meta = STREAM_STYLES[status];
  return (
    <span
      role="status"
      aria-live="polite"
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${meta.cls}`}
    >
      {meta.label}
    </span>
  );
}

export function LoadingState({ label = 'Loading project state...' }: { label?: string }) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="rounded-lg border border-slate-700 bg-slate-900 p-6 text-sm text-slate-300"
    >
      {label}
    </div>
  );
}

export function EmptyState({ title, description }: { title: string; description: string }) {
  return (
    <div className="rounded-lg border border-dashed border-slate-700 bg-slate-900/70 p-6 text-center">
      <p className="text-sm font-medium text-slate-100">{title}</p>
      <p className="mt-1 text-xs text-slate-300">{description}</p>
    </div>
  );
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-rose-700 bg-rose-950/60 p-4 text-sm text-rose-100"
    >
      <span>{message}</span>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="rounded-md border border-rose-500 bg-rose-900 px-3 py-1 text-xs font-medium text-white hover:bg-rose-800"
        >
          Retry
        </button>
      )}
    </div>
  );
}

export function StaleDisconnectedBanner({
  status,
  detail,
  pollingFallbackActive,
}: {
  status: StreamConnectionStatus;
  detail: string;
  pollingFallbackActive: boolean;
}) {
  if (status === 'connected') {
    return null;
  }
  const tone =
    status === 'catching_up'
      ? 'border-amber-700 bg-amber-950/60 text-amber-100'
      : 'border-rose-700 bg-rose-950/60 text-rose-100';
  return (
    <div role="status" className={`rounded-lg border px-4 py-2 text-xs ${tone}`}>
      <strong className="font-semibold">Stream status ({status}):</strong> {detail}
      {pollingFallbackActive ? ' — Polling fallback active.' : ''}
    </div>
  );
}
