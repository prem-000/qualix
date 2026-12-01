import { randomUUID } from 'node:crypto';
import * as vscode from 'vscode';
import type { QagApiClient, ReassessmentItem } from '@qag/api-contracts/client';
import { escapeHtml } from './plan-treeview.js';

function readVscode<K extends keyof typeof vscode>(key: K): (typeof vscode)[K] | undefined {
  try {
    return Object.prototype.hasOwnProperty.call(vscode, key) ? vscode[key] : undefined;
  } catch {
    return undefined;
  }
}

export class ReassessmentWebviewController {
  private panel: vscode.WebviewPanel | null = null;
  private current: ReassessmentItem | null = null;
  private history: ReassessmentItem[] = [];

  constructor(
    private readonly getClient: () => QagApiClient | null,
    private readonly getProjectId: () => string | null,
    private readonly onApplied: () => Promise<void>,
  ) {}

  renderHtml(current: ReassessmentItem | null, history: ReassessmentItem[]): string {
    if (!current) {
      return `<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8" /><title>QUALIX Phase Reassessment</title>
<style>body{font-family:system-ui,sans-serif;background:#0f172a;color:#e2e8f0;padding:16px;}</style>
</head><body><h1>Project Phase Reassessment</h1><p>No reassessment loaded. Run <strong>QAG: Reassess Project Phases</strong>.</p></body></html>`;
    }

    const observed = current.observed_state as {
      phase_maturity?: Record<string, string>;
      workspace_file_count?: number;
    };
    const phaseRows = Object.entries(observed.phase_maturity ?? {})
      .map(
        ([phase, status]) =>
          `<tr><td><code>${escapeHtml(phase)}</code></td><td><span class="badge">${escapeHtml(String(status))}</span></td></tr>`,
      )
      .join('') || `<tr><td colspan="2" class="muted">No phases evaluated.</td></tr>`;

    const incRows =
      current.inconsistencies.length > 0
        ? current.inconsistencies
            .map(
              (inc) =>
                `<li><strong>[${escapeHtml(String(inc.severity ?? 'info'))}]</strong> ${escapeHtml(String(inc.message ?? ''))}</li>`,
            )
            .join('')
        : `<li class="muted">No inconsistencies detected.</li>`;

    const isPending = current.status === 'pending_approval';
    const changeRows =
      current.proposed_changes.length > 0
        ? current.proposed_changes
            .map((chg) => {
              const cid = String(chg.change_id ?? '');
              const checkbox = isPending
                ? `<input type="checkbox" class="chg-box" value="${escapeHtml(cid)}" checked />`
                : '';
              return `<div class="chg-item">
                <label>${checkbox} <strong>${escapeHtml(String(chg.action ?? ''))}</strong> (${escapeHtml(cid)}) — <span class="badge">${escapeHtml(String(chg.status ?? 'pending'))}</span></label>
                <div class="muted">${escapeHtml(String(chg.reason ?? ''))}</div>
              </div>`;
            })
            .join('')
        : `<p class="muted">No plan changes proposed.</p>`;

    const origTasks = ((current.original_plan as { tasks?: Array<{ id: string; name: string; status: string }> }).tasks ?? [])
      .map((t) => `<li><code>${escapeHtml(t.id)}</code> ${escapeHtml(t.name)} <span class="badge">${escapeHtml(t.status)}</span></li>`)
      .join('');
    const propTasks = ((current.proposed_plan as { tasks?: Array<{ id: string; name: string; status: string }> }).tasks ?? [])
      .map((t) => `<li><code>${escapeHtml(t.id)}</code> ${escapeHtml(t.name)} <span class="badge">${escapeHtml(t.status)}</span></li>`)
      .join('');

    const historyRows = history
      .map(
        (h) =>
          `<li><code>${escapeHtml(h.id)}</code> v${h.base_plan_version} → ${h.applied_plan_version ? `v${h.applied_plan_version}` : 'unapplied'} <span class="badge">${escapeHtml(h.status)}</span> · ${escapeHtml(h.summary)}</li>`,
      )
      .join('');

    const controls = isPending
      ? `<div class="actions">
          <button type="button" class="approve" data-decision="approve">Approve All</button>
          <button type="button" class="partial" data-decision="partial">Approve Selected</button>
          <button type="button" class="reject" data-decision="reject">Reject</button>
        </div>`
      : `<p class="muted">Decision recorded: <strong>${escapeHtml(current.status)}</strong></p>`;

    return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>QUALIX Phase Reassessment</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background:#0f172a; color:#e2e8f0; padding:16px; line-height:1.45; }
    .card { border:1px solid #334155; background:#1e293b; border-radius:6px; padding:12px; margin-bottom:12px; }
    .grid { display:grid; grid-template-columns: 1fr 1fr; gap:12px; }
    .muted { color:#94a3b8; font-size:12px; }
    .badge { display:inline-block; padding:2px 8px; border-radius:999px; background:#334155; font-size:12px; font-weight:600; }
    table { width:100%; border-collapse:collapse; font-size:13px; }
    th, td { text-align:left; padding:6px 8px; border-bottom:1px solid #334155; }
    .chg-item { padding:8px 0; border-bottom:1px solid #334155; }
    .actions { display:flex; gap:8px; margin-top:10px; }
    button { border:none; border-radius:4px; padding:8px 14px; font-weight:600; cursor:pointer; color:#fff; }
    .approve { background:#047857; }
    .partial { background:#0284c7; }
    .reject { background:#be123c; }
    ul { margin:0; padding-left:18px; }
  </style>
</head>
<body>
  <h1>Project Phase Reassessment</h1>
  <div class="card">
    <p><strong>ID:</strong> <code>${escapeHtml(current.id)}</code> · <strong>Status:</strong> <span class="badge">${escapeHtml(current.status)}</span> · <strong>Confidence:</strong> ${Math.round(current.confidence * 100)}%</p>
    <p>${escapeHtml(current.summary)}</p>
    ${current.uncertainties.length > 0 ? `<p class="muted">Uncertainties: ${escapeHtml(current.uncertainties.join(' | '))}</p>` : ''}
  </div>
  <div class="card">
    <h2 style="margin-top:0;">Phase Maturity</h2>
    <table><thead><tr><th>Phase</th><th>Maturity</th></tr></thead><tbody>${phaseRows}</tbody></table>
  </div>
  <div class="card">
    <h2 style="margin-top:0;">Detected Inconsistencies</h2>
    <ul>${incRows}</ul>
  </div>
  <div class="card">
    <h2 style="margin-top:0;">Proposed Changes</h2>
    ${changeRows}
    ${controls}
  </div>
  <div class="grid">
    <div class="card"><h3 style="margin-top:0;">Original Plan (v${current.base_plan_version})</h3><ul>${origTasks}</ul></div>
    <div class="card"><h3 style="margin-top:0;">Proposed Plan</h3><ul>${propTasks}</ul></div>
  </div>
  <div class="card">
    <h2 style="margin-top:0;">Reassessment History</h2>
    <ul>${historyRows}</ul>
  </div>
  <script>
    const vscode = typeof acquireVsCodeApi === 'function' ? acquireVsCodeApi() : null;
    document.querySelectorAll('button[data-decision]').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (!vscode) return;
        const selected = Array.from(document.querySelectorAll('.chg-box:checked')).map((el) => el.value);
        vscode.postMessage({ decision: btn.getAttribute('data-decision'), approvedChangeIds: selected });
      });
    });
  </script>
</body>
</html>`;
  }

  show(current: ReassessmentItem, history: ReassessmentItem[]): vscode.WebviewPanel | null {
    this.current = current;
    this.history = history;
    const windowNs = readVscode('window');
    if (typeof windowNs?.createWebviewPanel !== 'function') {
      return null;
    }
    if (!this.panel) {
      this.panel = windowNs.createWebviewPanel(
        'qagReassessment',
        'QUALIX Phase Reassessment',
        readVscode('ViewColumn')?.Beside ?? 2,
        { enableScripts: true },
      );
      this.panel.onDidDispose(() => {
        this.panel = null;
      });
      this.panel.webview.onDidReceiveMessage(
        async (msg: { decision?: 'approve' | 'reject' | 'partial'; approvedChangeIds?: string[] }) => {
          const client = this.getClient();
          const projectId = this.getProjectId();
          if (!client || !projectId || !this.current || !msg.decision) {
            return;
          }
          const updated = await client.decideReassessment(
            projectId,
            this.current.id,
            {
              decision: msg.decision,
              approved_change_ids: msg.approvedChangeIds ?? [],
            },
            `reas_dec_${randomUUID().replace(/-/g, '')}`,
          );
          const listResp = await client.listReassessments(projectId);
          this.current = updated;
          this.history = listResp.reassessments;
          if (this.panel) {
            this.panel.webview.html = this.renderHtml(this.current, this.history);
          }
          await this.onApplied();
        },
      );
    }
    this.panel.webview.html = this.renderHtml(this.current, this.history);
    this.panel.reveal();
    return this.panel;
  }

  dispose(): void {
    this.panel?.dispose();
    this.panel = null;
  }
}
