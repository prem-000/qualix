import * as vscode from 'vscode';
import type { QagApiClient } from '@qag/api-contracts/client';
import type { MasterPlanResponse, ProjectSummaryResponse } from '@qag/api-contracts';
import type { ProjectEvent } from '@qag/event-schemas';
import type { Task } from '@qag/shared-types';

export function escapeHtml(raw: string): string {
  return raw
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
}

export type QagTreeNode =
  | { kind: 'overview'; summaryText: string; detailText: string }
  | { kind: 'group'; groupId: 'eligible' | 'all'; label: string; count: number }
  | { kind: 'task'; task: Task; isEligible: boolean }
  | { kind: 'empty'; label: string };

function readVscode<K extends keyof typeof vscode>(key: K): (typeof vscode)[K] | undefined {
  try {
    return Object.prototype.hasOwnProperty.call(vscode, key) ? vscode[key] : undefined;
  } catch {
    return undefined;
  }
}

function makeTreeItem(
  label: string,
  collapsibleState: vscode.TreeItemCollapsibleState,
): vscode.TreeItem {
  const TreeItemCtor = readVscode('TreeItem');
  if (typeof TreeItemCtor === 'function') {
    return new TreeItemCtor(label, collapsibleState);
  }
  return { label, collapsibleState };
}

export class TaskTreeDataProvider implements vscode.TreeDataProvider<QagTreeNode> {
  private readonly emitter = (() => {
    const EmitterCtor = readVscode('EventEmitter');
    return typeof EmitterCtor === 'function'
      ? new EmitterCtor<QagTreeNode | undefined | void>()
      : null;
  })();

  readonly onDidChangeTreeData: vscode.Event<QagTreeNode | undefined | void> =
    this.emitter?.event ??
    (() => ({
      dispose: () => {},
    }));

  private plan: MasterPlanResponse | null = null;
  private summary: ProjectSummaryResponse | null = null;
  private onRefreshPlan?: () => Promise<void>;

  setRefreshHandler(handler: () => Promise<void>): void {
    this.onRefreshPlan = handler;
  }

  getPlan(): MasterPlanResponse | null {
    return this.plan;
  }

  updatePlan(plan: MasterPlanResponse | null, summary?: ProjectSummaryResponse | null): void {
    this.plan = plan;
    if (summary !== undefined) {
      this.summary = summary;
    }
    this.emitter?.fire();
  }

  async applyEvent(event: ProjectEvent): Promise<void> {
    if (
      event.type.startsWith('task.') ||
      event.type.startsWith('plan.') ||
      event.type === 'approval.recorded' ||
      event.type === 'verification.failed'
    ) {
      if (this.onRefreshPlan) {
        await this.onRefreshPlan();
      } else {
        this.emitter?.fire();
      }
    }
  }

  getTreeItem(element: QagTreeNode): vscode.TreeItem {
    const states = readVscode('TreeItemCollapsibleState');
    const collapsed = states?.Collapsed ?? 1;
    const expanded = states?.Expanded ?? 2;
    const none = states?.None ?? 0;

    if (element.kind === 'overview') {
      const item = makeTreeItem(element.summaryText, none);
      item.description = element.detailText;
      item.contextValue = 'qagOverview';
      item.command = {
        command: 'qag.showPlan',
        title: 'Show Master Plan Webview',
      };
      return item;
    }

    if (element.kind === 'group') {
      const item = makeTreeItem(`${element.label} (${element.count})`, element.count > 0 ? expanded : collapsed);
      item.contextValue = `qagGroup:${element.groupId}`;
      return item;
    }

    if (element.kind === 'task') {
      const t = element.task;
      const prefix = element.isEligible ? '★ ' : '';
      const item = makeTreeItem(`${prefix}${t.id}: ${t.name}`, none);
      item.description = `[${t.status}] · ${t.priority} · ${t.owner} · v${t.version}`;
      item.tooltip = [
        `${t.id}: ${t.name}`,
        `Status: ${t.status}`,
        `Owner: ${t.owner}`,
        `Priority: ${t.priority}`,
        `Evidence refs: ${t.evidence_refs?.length ?? 0}`,
        t.scope.length > 0 ? `Scope: ${t.scope.join(', ')}` : 'Scope: (none)',
      ].join('\n');
      item.contextValue = 'qagTask';
      return item;
    }

    const empty = makeTreeItem(element.label, none);
    empty.contextValue = 'qagEmpty';
    return empty;
  }

  getChildren(element?: QagTreeNode): QagTreeNode[] {
    if (!this.plan) {
      return element
        ? []
        : [{ kind: 'empty', label: 'Connect to QAG to inspect the Master Plan' }];
    }

    if (!element) {
      const verified = this.plan.tasks.filter((t) => t.status === 'Verified').length;
      const detail = this.summary
        ? `${verified}/${this.plan.tasks.length} Verified · seq #${this.summary.last_sequence}`
        : `${verified}/${this.plan.tasks.length} Verified`;
      return [
        {
          kind: 'overview',
          summaryText: `Plan v${this.plan.plan_version} (${this.plan.plan_status ?? 'active'})`,
          detailText: `${this.plan.current_phase} · ${detail}`,
        },
        {
          kind: 'group',
          groupId: 'eligible',
          label: 'Next Eligible Tasks',
          count: this.plan.next_eligible_task_ids.length,
        },
        {
          kind: 'group',
          groupId: 'all',
          label: 'Master Plan Tasks',
          count: this.plan.tasks.length,
        },
      ];
    }

    if (element.kind === 'group') {
      const eligibleSet = new Set(this.plan.next_eligible_task_ids);
      if (element.groupId === 'eligible') {
        const eligibleTasks = this.plan.tasks.filter((t) => eligibleSet.has(t.id));
        if (eligibleTasks.length === 0) {
          return [{ kind: 'empty', label: 'No eligible Ready tasks' }];
        }
        return eligibleTasks.map((task) => ({ kind: 'task', task, isEligible: true }));
      }

      if (this.plan.tasks.length === 0) {
        return [{ kind: 'empty', label: 'No tasks in master plan' }];
      }
      return this.plan.tasks.map((task) => ({
        kind: 'task',
        task,
        isEligible: eligibleSet.has(task.id),
      }));
    }

    return [];
  }

  dispose(): void {
    this.emitter?.dispose();
  }
}

export class PlanWebviewController {
  private panel: vscode.WebviewPanel | null = null;
  private currentPlan: MasterPlanResponse | null = null;

  constructor(
    private readonly clientFactory?: () => Pick<QagApiClient, 'getProjectPlan'> | null,
    private readonly onError?: (error: unknown) => Promise<void> | void,
  ) {}

  renderPlanHtml(plan: MasterPlanResponse | null): string {
    if (!plan) {
      return `<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8" /><title>QAG Master Plan</title></head>
<body style="font-family: sans-serif; background:#0f172a; color:#e2e8f0; padding:16px;">
  <h1>QAG Master Plan</h1>
  <p>No project connected or plan loaded yet. Run <strong>QAG: Connect Workspace</strong>.</p>
</body>
</html>`;
    }

    const tasks = Array.isArray(plan.tasks) ? plan.tasks : [];
    const dependencies = Array.isArray(plan.dependencies) ? plan.dependencies : [];
    const nextEligibleTaskIds = Array.isArray(plan.next_eligible_task_ids)
      ? plan.next_eligible_task_ids
      : [];
    const eligibleSet = new Set(nextEligibleTaskIds);
    const taskRows = tasks
      .map((t) => {
        const badge = eligibleSet.has(t.id) ? ' (Next Eligible)' : '';
        return `<tr>
          <td><code>${escapeHtml(t.id)}</code></td>
          <td>${escapeHtml(t.name)}${escapeHtml(badge)}</td>
          <td><code>${escapeHtml(t.status)}</code></td>
          <td>${escapeHtml(t.priority)}</td>
          <td>${escapeHtml(t.owner)}</td>
          <td>${t.evidence_refs?.length ?? 0}</td>
          <td>v${t.version}</td>
        </tr>`;
      })
      .join('');

    const depRows =
      dependencies.length > 0
        ? dependencies
            .map(
              (d) =>
                `<li><code>${escapeHtml(d.depends_on_task_id)}</code> &rarr; <code>${escapeHtml(d.task_id)}</code></li>`,
            )
            .join('')
        : '<li>None</li>';

    return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>QAG Master Plan</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background:#0f172a; color:#e2e8f0; padding:16px; }
    h1, h2 { margin-bottom:8px; }
    .meta { color:#94a3b8; font-size:13px; margin-bottom:16px; }
    table { width:100%; border-collapse:collapse; margin-top:12px; }
    th, td { border:1px solid #334155; padding:8px; text-align:left; font-size:13px; }
    th { background:#1e293b; }
    button { background:#4f46e5; color:#fff; border:none; border-radius:4px; padding:6px 12px; cursor:pointer; }
  </style>
</head>
<body>
  <div style="display:flex;justify-content:space-between;align-items:center;">
    <h1>QAG Master Plan v${plan.plan_version}</h1>
    <button type="button" id="refresh-btn">Refresh Plan</button>
  </div>
  <p class="meta">
    Project: <code>${escapeHtml(plan.project_id)}</code> &middot;
    Status: <code>${escapeHtml(plan.plan_status ?? 'active')}</code> &middot;
    Phase: <code>${escapeHtml(plan.current_phase)}</code> &middot;
    Next Eligible: <code>${escapeHtml(nextEligibleTaskIds.join(', ') || 'none')}</code>
  </p>
  <h2>Tasks (${tasks.length})</h2>
  <table>
    <thead>
      <tr>
        <th>ID</th><th>Task</th><th>Status</th><th>Priority</th><th>Owner</th><th>Evidence</th><th>Version</th>
      </tr>
    </thead>
    <tbody>${taskRows || '<tr><td colspan="7">No tasks</td></tr>'}</tbody>
  </table>
  <h2>Dependencies</h2>
  <ul>${depRows}</ul>
  <script>
    const vscode = typeof acquireVsCodeApi === 'function' ? acquireVsCodeApi() : null;
    const btn = document.getElementById('refresh-btn');
    if (btn && vscode) {
      btn.addEventListener('click', () => vscode.postMessage({ command: 'refreshPlan' }));
    }
  </script>
</body>
</html>`;
  }

  updatePlan(plan: MasterPlanResponse | null): void {
    this.currentPlan = plan;
    if (this.panel) {
      this.panel.webview.html = this.renderPlanHtml(plan);
    }
  }

  show(projectId?: string, plan?: MasterPlanResponse | null): vscode.WebviewPanel | null {
    if (plan !== undefined) {
      this.currentPlan = plan;
    }
    if (typeof vscode.window?.createWebviewPanel !== 'function') {
      return null;
    }

    if (!this.panel) {
      const viewCol = readVscode('ViewColumn')?.One ?? 1;
      this.panel = vscode.window.createWebviewPanel(
        'qag.planView',
        'QAG: Master Plan',
        viewCol,
        { enableScripts: true },
      );
      this.panel.onDidDispose(() => {
        this.panel = null;
      });
      this.panel.webview.onDidReceiveMessage(async (msg: { command?: string }) => {
        if (msg?.command !== 'refreshPlan') {
          return;
        }
        try {
          if (!projectId || !this.clientFactory) {
            throw new Error('Connect a QAG project before refreshing the plan.');
          }
          const client = this.clientFactory();
          if (!client) {
            throw new Error('QAG is disconnected. Connect a workspace before refreshing the plan.');
          }
          const refreshed = await client.getProjectPlan(projectId);
          this.updatePlan(refreshed);
        } catch (error) {
          if (this.onError) {
            await this.onError(error);
          } else {
            await vscode.window.showErrorMessage(
              `QAG plan refresh failed: ${error instanceof Error ? error.message : String(error)}`,
            );
          }
        }
      });
    } else {
      this.panel.reveal();
    }

    this.panel.webview.html = this.renderPlanHtml(this.currentPlan);
    return this.panel;
  }

  dispose(): void {
    this.panel?.dispose();
    this.panel = null;
  }
}
