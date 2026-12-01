'use client';

import React, { useState } from 'react';
import type { Project } from '@qag/shared-types';
import type { StreamConnectionStatus } from '@qag/stream-client';
import { StreamStatusBadge } from './StateBanners';

export interface AuthProjectBarProps {
  authenticated: boolean;
  projects: Project[];
  selectedProjectId: string | null;
  streamStatus: StreamConnectionStatus;
  onSelectProject: (projectId: string) => void;
  onLogin: (email: string, password: string) => Promise<void>;
  onGoogleSignIn?: () => void;
  onLogout: () => Promise<void>;
  onRefresh: () => void;
  authError: string | null;
}

export function AuthProjectBar({
  authenticated,
  projects,
  selectedProjectId,
  streamStatus,
  onSelectProject,
  onLogin,
  onGoogleSignIn,
  onLogout,
  onRefresh,
  authError,
}: AuthProjectBarProps) {
  const [email, setEmail] = useState('dev1@example.com');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      await onLogin(email, password);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <header className="border-b border-slate-800 bg-slate-950 px-6 py-4">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-slate-50">
            Quality Assurance Guardian
          </h1>
          <p className="text-xs text-slate-300">
            Single source of truth · Evidence-backed verification
          </p>
        </div>

        {authenticated ? (
          <div className="flex flex-wrap items-center gap-3">
            <label htmlFor="qag-project-switcher" className="text-xs font-medium text-slate-200">
              Project
            </label>
            <select
              id="qag-project-switcher"
              value={selectedProjectId ?? ''}
              onChange={(e) => onSelectProject(e.target.value)}
              className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-100"
            >
              {projects.length === 0 && <option value="">No projects found</option>}
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name} ({p.id})
                </option>
              ))}
            </select>

            <StreamStatusBadge status={streamStatus} />

            <button
              type="button"
              onClick={onRefresh}
              className="rounded-md border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700"
            >
              Refresh
            </button>
            <button
              type="button"
              onClick={() => void onLogout()}
              className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            >
              Sign out
            </button>
          </div>
        ) : (
          <form onSubmit={(e) => void handleSubmit(e)} className="flex flex-wrap items-end gap-2">
            <div>
              <label htmlFor="qag-login-email" className="block text-xs text-slate-300">
                Email
              </label>
              <input
                id="qag-login-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-sm text-slate-100"
              />
            </div>
            <div>
              <label htmlFor="qag-login-password" className="block text-xs text-slate-300">
                Password
              </label>
              <input
                id="qag-login-password"
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-sm text-slate-100"
              />
            </div>
            <button
              type="submit"
              disabled={submitting}
              className="rounded-md bg-indigo-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-60"
            >
              {submitting ? 'Signing in...' : 'Sign in'}
            </button>
            {onGoogleSignIn && (
              <button
                type="button"
                disabled={submitting}
                onClick={onGoogleSignIn}
                className="rounded-md border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-60"
              >
                Sign in with Google
              </button>
            )}
            {authError && (
              <span role="alert" className="text-xs text-rose-300">
                {authError}
              </span>
            )}
          </form>
        )}
      </div>
    </header>
  );
}
