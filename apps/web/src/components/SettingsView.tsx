'use client';

import React, { useEffect, useState } from 'react';
import type { UpdateSettingsRequest } from '@qag/api-contracts';
import type { ProjectSettings } from '@qag/shared-types';

export interface SettingsViewProps {
  settings: ProjectSettings;
  onSave: (updates: UpdateSettingsRequest) => Promise<void>;
}

export function SettingsView({ settings, onSave }: SettingsViewProps) {
  const [form, setForm] = useState<ProjectSettings>(settings);
  const [saving, setSaving] = useState(false);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  useEffect(() => {
    setForm(settings);
  }, [settings]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setSavedNotice(null);
    try {
      await onSave(form);
      setSavedNotice('Settings saved.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <section aria-labelledby="settings-heading" className="rounded-lg border border-slate-800 bg-slate-900 p-4">
      <h2 id="settings-heading" className="text-sm font-semibold text-slate-100">
        Project & Agent Policy Settings
      </h2>
      <p className="mt-1 text-xs text-slate-300">
        Model API keys stay exclusively server-side and are never stored or exposed in the browser.
      </p>

      <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4 text-sm">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="flex items-center gap-2 rounded border border-slate-800 bg-slate-950 p-3">
            <input
              type="checkbox"
              checked={form.require_patch_approval ?? true}
              onChange={(e) => setForm({ ...form, require_patch_approval: e.target.checked })}
            />
            <span className="text-xs text-slate-100">Require approval for proposed patches</span>
          </label>

          <label className="flex items-center gap-2 rounded border border-slate-800 bg-slate-950 p-3">
            <input
              type="checkbox"
              checked={form.require_command_approval ?? true}
              onChange={(e) => setForm({ ...form, require_command_approval: e.target.checked })}
            />
            <span className="text-xs text-slate-100">Require approval for sensitive commands</span>
          </label>

          <label className="flex items-center gap-2 rounded border border-slate-800 bg-slate-950 p-3">
            <input
              type="checkbox"
              checked={form.allow_network_in_sandbox ?? false}
              onChange={(e) => setForm({ ...form, allow_network_in_sandbox: e.target.checked })}
            />
            <span className="text-xs text-slate-100">Allow outbound sandbox network</span>
          </label>

          <label className="flex items-center gap-2 rounded border border-slate-800 bg-slate-950 p-3">
            <input
              type="checkbox"
              checked={form.model_consent_granted ?? false}
              onChange={(e) => setForm({ ...form, model_consent_granted: e.target.checked })}
            />
            <span className="text-xs text-slate-100">Grant model provider consent</span>
          </label>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="qag-setting-provider" className="block text-xs text-slate-300">
              Model Provider
            </label>
            <select
              id="qag-setting-provider"
              value={form.model_provider ?? 'gemini'}
              onChange={(e) =>
                setForm({
                  ...form,
                  model_provider: e.target.value as ProjectSettings['model_provider'],
                })
              }
              className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
            >
              <option value="gemini">gemini</option>
              <option value="claude">claude</option>
              <option value="openai">openai</option>
              <option value="local">local</option>
            </select>
          </div>

          <div>
            <label htmlFor="qag-setting-diff-mode" className="block text-xs text-slate-300">
              Upload Diff Mode
            </label>
            <select
              id="qag-setting-diff-mode"
              value={form.upload_diff_mode ?? 'diff_summary'}
              onChange={(e) =>
                setForm({
                  ...form,
                  upload_diff_mode: e.target.value as ProjectSettings['upload_diff_mode'],
                })
              }
              className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
            >
              <option value="metadata_only">metadata_only</option>
              <option value="diff_summary">diff_summary</option>
              <option value="approved_content">approved_content</option>
            </select>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <button
            type="submit"
            disabled={saving}
            className="rounded-md bg-indigo-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-60"
          >
            {saving ? 'Saving...' : 'Save Settings'}
          </button>
          {savedNotice && (
            <span role="status" className="text-xs text-emerald-300">
              {savedNotice}
            </span>
          )}
        </div>
      </form>
    </section>
  );
}
