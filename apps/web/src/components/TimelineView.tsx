'use client';

import React from 'react';
import type { TimelineEntry } from '@qag/agent-visualization';
import { EmptyState } from './StateBanners';

const SEVERITY_ACCENT: Record<TimelineEntry['severity'], string> = {
  info: 'border-slate-700',
  success: 'border-emerald-700',
  warning: 'border-amber-700',
  error: 'border-rose-700',
};

export function TimelineView({ entries }: { entries: TimelineEntry[] }) {
  return (
    <section aria-labelledby="timeline-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
      <h2 id="timeline-heading" className="text-sm font-semibold text-slate-100">
        Task & Development Timeline ({entries.length} events)
      </h2>

      {entries.length === 0 ? (
        <div className="mt-3">
          <EmptyState
            title="No recorded events yet"
            description="Only real backend events appear in the timeline."
          />
        </div>
      ) : (
        <ol className="mt-3 space-y-2">
          {entries.map((entry) => (
            <li
              key={entry.eventId}
              className={`rounded-md border bg-slate-950 p-3 text-xs ${SEVERITY_ACCENT[entry.severity]}`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-slate-400">#{entry.sequence}</span>
                  <span className="font-mono font-semibold text-indigo-300">{entry.type}</span>
                  {entry.taskId && (
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-slate-200">
                      {entry.taskId}
                    </span>
                  )}
                </div>
                <span className="text-slate-400">
                  {entry.actorName} · {entry.occurredAt}
                </span>
              </div>
              <p className="mt-1 text-sm text-slate-100">{entry.summary}</p>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
