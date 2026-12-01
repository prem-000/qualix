'use client';

import React, { useState } from 'react';
import type { ChatResponse } from '@qag/api-contracts';
import type { Task } from '@qag/shared-types';
import { CertaintyBadge, EmptyState } from './StateBanners';

export interface ChatViewProps {
  tasks: Task[];
  onAsk: (question: string, focusTaskId: string | null) => Promise<ChatResponse>;
  onSelectTask: (taskId: string) => void;
}

export function ChatView({ tasks, onAsk, onSelectTask }: ChatViewProps) {
  const [question, setQuestion] = useState('');
  const [focusTaskId, setFocusTaskId] = useState<string>('');
  const [history, setHistory] = useState<Array<{ question: string; response: ChatResponse }>>([]);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!question.trim()) {
      return;
    }
    setAsking(true);
    setError(null);
    try {
      const resp = await onAsk(question.trim(), focusTaskId || null);
      setHistory((prev) => [{ question: question.trim(), response: resp }, ...prev]);
      setQuestion('');
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setAsking(false);
    }
  };

  return (
    <section aria-labelledby="chat-heading" className="space-y-4 rounded-lg border border-slate-800 bg-slate-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 id="chat-heading" className="text-sm font-semibold text-slate-100">
            Project Intelligence Chat
          </h2>
          <p className="text-xs text-slate-300">
            Answers cite stored project records and label certainty. Private IDE chats are never accessed.
          </p>
        </div>
      </div>

      <form onSubmit={(e) => void handleAsk(e)} className="grid gap-3 sm:grid-cols-4">
        <div className="sm:col-span-3">
          <label htmlFor="qag-chat-input" className="block text-xs text-slate-300">
            Ask a project question
          </label>
          <input
            id="qag-chat-input"
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="e.g., What has been completed? What is the next eligible task?"
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          />
        </div>
        <div>
          <label htmlFor="qag-chat-focus" className="block text-xs text-slate-300">
            Focus task (optional)
          </label>
          <select
            id="qag-chat-focus"
            value={focusTaskId}
            onChange={(e) => setFocusTaskId(e.target.value)}
            className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-2.5 py-2 text-sm text-slate-100"
          >
            <option value="">All tasks</option>
            {tasks.map((t) => (
              <option key={t.id} value={t.id}>
                {t.id}
              </option>
            ))}
          </select>
        </div>
        <div className="sm:col-span-4 flex items-center gap-3">
          <button
            type="submit"
            disabled={asking}
            className="rounded-md bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-60"
          >
            {asking ? 'Grounding answer...' : 'Ask Project Intelligence'}
          </button>
          {error && (
            <span role="alert" className="text-xs text-rose-300">
              {error}
            </span>
          )}
        </div>
      </form>

      {history.length === 0 ? (
        <EmptyState
          title="Ask about project state, findings, or coverage"
          description="Every verified fact segment includes citations to stored tasks, evidence, findings, or decisions."
        />
      ) : (
        <div className="space-y-4">
          {history.map(({ question: q, response }) => (
            <article key={response.answer_id} className="rounded-md border border-slate-800 bg-slate-950 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2 text-xs">
                <strong className="text-slate-100">Q: {q}</strong>
                <span className="text-slate-400">
                  seq #{response.context_sequence ?? 0} · private_ide_chat_accessed:{' '}
                  {String(response.private_ide_chat_accessed)}
                </span>
              </div>

              {response.data_stale && (
                <p role="status" className="mt-2 rounded border border-amber-700 bg-amber-950/60 px-2 py-1 text-xs text-amber-200">
                  Warning: IDE workspace data may be stale.
                </p>
              )}

              <div className="mt-3 space-y-2">
                {response.segments.map((seg, idx) => (
                  <div key={`${response.answer_id}-${idx}`} className="rounded border border-slate-800 bg-slate-900 p-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <CertaintyBadge certainty={seg.certainty} />
                      {seg.record_refs.map((ref) => (
                        <button
                          key={ref}
                          type="button"
                          onClick={() => {
                            if (ref.startsWith('task:')) {
                              onSelectTask(ref.slice('task:'.length));
                            }
                          }}
                          className="rounded border border-slate-700 bg-slate-950 px-1.5 py-0.5 font-mono text-xs text-sky-300 hover:border-sky-500"
                        >
                          {ref}
                        </button>
                      ))}
                    </div>
                    <p className="mt-1.5 text-sm text-slate-100">{seg.text}</p>
                  </div>
                ))}
              </div>

              {response.citations.length > 0 && (
                <div className="mt-3 border-t border-slate-800 pt-2">
                  <p className="text-xs font-semibold text-slate-300">Citations</p>
                  <ul className="mt-1 space-y-1 text-xs text-slate-400">
                    {response.citations.map((cit) => (
                      <li key={cit.record_ref}>
                        <span className="font-mono text-slate-200">{cit.record_ref}</span>:{' '}
                        {cit.summary}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
