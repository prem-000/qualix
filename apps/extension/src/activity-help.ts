import * as vscode from 'vscode';
import type { AgentSessionSummary } from '@qag/api-contracts/client';
import type { MasterPlanResponse, ProjectSummaryResponse } from '@qag/api-contracts';
import type { ProjectEvent } from '@qag/event-schemas';
import type { Task } from '@qag/shared-types';
import { escapeHtml } from './plan-treeview.js';

export type ExecutionStatus =
  | 'Idle'
  | 'Planning'
  | 'Running'
  | 'Waiting for Approval'
  | 'Verifying'
  | 'Blocked'
  | 'Failed'
  | 'Completed (Unverified)'
  | 'Completed';

export type ActivityConnectionState =
  | 'disconnected'
  | 'loading'
  | 'ready'
  | 'offline'
  | 'error';

export interface QuickHelpItem {
  title: string;
  command: string;
  description: string;
}

export const QUICK_HELP_ITEMS: readonly QuickHelpItem[] = [
  {
    title: 'Connect Workspace',
    command: 'qag.connect',
    description: 'Connect the current project to QAG.',
  },
  {
    title: 'View Master Plan',
    command: 'qag.showPlan',
    description: 'Inspect the authoritative project plan.',
  },
  {
    title: 'Refresh Plan',
    command: 'qag.refreshPlan',
    description: 'Retrieve the latest plan state.',
  },
  {
    title: 'Review Patch',
    command: 'qag.reviewPatch',
    description: 'Request a review of current changes.',
  },
  {
    title: 'Open Dashboard',
    command: 'qag.openDashboard',
    description: 'Open the QAG web dashboard.',
  },
];

export interface CurrentActivityView {
  projectName: string | null;
  projectId: string | null;
  phase: string | null;
  taskId: string | null;
  taskName: string | null;
  assignedAgent: string | null;
  description: string;
  status: ExecutionStatus;
  lastActivityAt: string | null;
}

export interface AgentActivityView {
  agentKey: string;
  displayName: string;
  environment: string;
  status: ExecutionStatus;
  taskId: string | null;
  description: string;
  lastActivityAt: string;
}

export interface ActivityHistoryItem {
  id: string;
  sequence: number;
  type: string;
  label: string;
  actor: string;
  taskId: string | null;
  occurredAt: string;
}

export interface ActivitySnapshot {
  connectionState: ActivityConnectionState;
  errorMessage: string | null;
  current: CurrentActivityView;
  agents: AgentActivityView[];
  history: ActivityHistoryItem[];
  quickHelp: readonly QuickHelpItem[];
}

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

export function formatEventLabel(event: ProjectEvent): string {
  switch (event.type) {
    case 'agent.assigned':
      return 'Agent assigned to task';
    case 'agent.started':
      return 'Agent execution started';
    case 'agent.finished': {
      const status = event.payload.status;
      if (status === 'completed_unverified') {
        return 'Agent execution completed (unverified)';
      }
      return `Agent execution ${status.replaceAll('_', ' ')}`;
    }
    case 'agent.handoff':
      return 'Agent handoff recorded';
    case 'tool.started':
      return 'Tool execution started';
    case 'tool.finished':
      return 'Tool executed';
    case 'approval.requested':
      return 'Approval requested';
    case 'approval.recorded':
      return 'Approval decision recorded';
    case 'verification.started':
      return 'Verification started';
    case 'verification.passed':
      return 'Verification passed';
    case 'verification.failed':
      return 'Verification failed';
    case 'task.status_changed': {
      return `Task status changed (${event.payload.from_status ?? '?'} -> ${event.payload.to_status})`;
    }
    case 'task.next_selected':
      return 'Next eligible task selected';
    case 'plan.revised':
      return 'Master Plan revised';
    case 'attempt.retry':
      return 'Task attempt retried';
    case 'change.detected':
      return 'Workspace file change synced';
    default:
      return String((event as { type?: unknown }).type ?? 'event');
  }
}

function statusFromTask(task: Task): ExecutionStatus {
  switch (task.status) {
    case 'Verification':
      return 'Verifying';
    case 'Blocked':
      return 'Blocked';
    case 'Rework':
      return 'Failed';
    case 'Assigned':
    case 'InProgress':
      return 'Running';
    case 'Verified':
      return 'Completed';
    default:
      return 'Idle';
  }
}

function statusFromEvent(event: ProjectEvent): ExecutionStatus {
  switch (event.type) {
    case 'approval.requested':
      return 'Waiting for Approval';
    case 'verification.started':
      return 'Verifying';
    case 'verification.passed':
      return 'Completed';
    case 'agent.finished':
      if (event.payload.status === 'completed_unverified') {
        return 'Completed (Unverified)';
      }
      return event.payload.status === 'blocked' ? 'Blocked' : 'Failed';
    case 'verification.failed':
      return 'Failed';
    case 'agent.assigned':
    case 'agent.started':
    case 'tool.started':
    case 'tool.finished':
    case 'attempt.retry':
      return 'Running';
    case 'plan.revised':
      return 'Planning';
    case 'task.status_changed': {
      const to = event.payload.to_status;
      if (to === 'Blocked') return 'Blocked';
      if (to === 'Verification') return 'Verifying';
      if (to === 'Verified') return 'Completed';
      if (to === 'Rework') return 'Failed';
      if (to === 'InProgress' || to === 'Assigned') return 'Running';
      return 'Idle';
    }
    default:
      return 'Idle';
  }
}

export function deriveActivitySnapshot(params: {
  connectionState: ActivityConnectionState;
  summary: ProjectSummaryResponse | null;
  plan: MasterPlanResponse | null;
  sessions: AgentSessionSummary[];
  events: ProjectEvent[];
  pendingApprovalsCount?: number;
  errorMessage?: string | null;
}): ActivitySnapshot {
  const {
    connectionState,
    summary,
    plan,
    sessions,
    events,
    pendingApprovalsCount = 0,
    errorMessage = null,
  } = params;

  const sortedEvents = [...events].sort((a, b) => b.sequence - a.sequence);
  const latestEvent = sortedEvents[0] ?? null;
  const tasks = plan?.tasks ?? [];
  const tasksById = new Map(tasks.map((t) => [t.id, t]));

  const activeTask =
    tasks.find((t) => t.status === 'InProgress') ??
    tasks.find((t) => t.status === 'Verification') ??
    tasks.find((t) => t.status === 'Assigned') ??
    tasks.find((t) => t.status === 'Blocked') ??
    null;

  const activeSession =
    sessions.find((s) => s.status === 'active' && s.current_task_id) ??
    sessions.find((s) => s.status === 'active') ??
    null;

  let overallStatus: ExecutionStatus = 'Idle';
  let description = 'No active task or agent execution.';

  if (connectionState === 'ready') {
    if (pendingApprovalsCount > 0) {
      overallStatus = 'Waiting for Approval';
      description = `${pendingApprovalsCount} pending approval request(s) awaiting developer review.`;
    } else if (plan?.plan_status === 'pending_approval') {
      overallStatus = 'Planning';
      description = `Master Plan v${plan.plan_version} is awaiting developer approval.`;
    } else if (activeTask) {
      overallStatus = statusFromTask(activeTask);
      description =
        activeTask.status === 'Blocked' && activeTask.blocked_reason
          ? `Task ${activeTask.id} is blocked: ${activeTask.blocked_reason}`
          : `${activeTask.status}: ${activeTask.name}`;
    } else if (latestEvent) {
      const evtStatus = statusFromEvent(latestEvent);
      overallStatus = evtStatus === 'Running' ? 'Idle' : evtStatus;
      description = `${formatEventLabel(latestEvent)}${latestEvent.task_id ? ` (${latestEvent.task_id})` : ''}.`;
    } else if (tasks.length > 0 && tasks.every((t) => t.status === 'Verified')) {
      overallStatus = 'Completed';
      description = `All ${tasks.length} Master Plan task(s) are independently verified.`;
    }
  } else if (connectionState === 'loading') {
    description = 'Loading project activity from QUALIX backend...';
  } else if (connectionState === 'disconnected') {
    description = 'Connect a workspace to view live QUALIX activity.';
  } else if (connectionState === 'offline') {
    description = 'QUALIX backend is currently unreachable.';
  } else if (connectionState === 'error') {
    description = errorMessage ?? 'Failed to retrieve project activity.';
  }

  const assignedAgent =
    activeSession?.agent_name ??
    (activeTask ? activeTask.owner : null) ??
    (latestEvent?.actor.kind === 'agent' ? latestEvent.actor.name : null);

  const agentMap = new Map<string, AgentActivityView>();

  for (const s of sessions) {
    const claimedTask = s.current_task_id ? tasksById.get(s.current_task_id) : undefined;
    let status: ExecutionStatus = 'Idle';
    let desc = `Session ${s.status} (${s.environment})`;

    if (s.status === 'closed' || s.status === 'expired') {
      status = 'Completed';
      desc = `Session ${s.status} (${s.environment}).`;
    } else if (claimedTask) {
      status = statusFromTask(claimedTask);
      desc = `${claimedTask.status} on ${claimedTask.id}: ${claimedTask.name}`;
    } else if (s.status === 'active') {
      status = 'Idle';
      desc = `Connected (${s.environment}); no active task claimed.`;
    }

    agentMap.set(s.id, {
      agentKey: s.id,
      displayName: s.agent_name,
      environment: s.environment,
      status,
      taskId: s.current_task_id ?? null,
      description: desc,
      lastActivityAt: s.last_heartbeat_at,
    });
  }

  for (const evt of sortedEvents) {
    if (evt.actor.kind !== 'agent') {
      continue;
    }
    const key = evt.actor.id ?? `agent:${evt.actor.name}`;
    if (agentMap.has(key)) {
      continue;
    }
    agentMap.set(key, {
      agentKey: key,
      displayName: evt.actor.name,
      environment: 'qag',
      status: statusFromEvent(evt),
      taskId: evt.task_id ?? null,
      description: `${formatEventLabel(evt)}${evt.task_id ? ` (${evt.task_id})` : ''}`,
      lastActivityAt: evt.occurred_at,
    });
  }

  const history: ActivityHistoryItem[] = sortedEvents.slice(0, 25).map((e) => ({
    id: e.id,
    sequence: e.sequence,
    type: e.type,
    label: formatEventLabel(e),
    actor: `${e.actor.kind}:${e.actor.name}`,
    taskId: e.task_id ?? null,
    occurredAt: e.occurred_at,
  }));

  return {
    connectionState,
    errorMessage,
    current: {
      projectName: summary?.project.name ?? null,
      projectId: summary?.project.id ?? null,
      phase: summary?.project.current_phase ?? null,
      taskId: activeTask?.id ?? null,
      taskName: activeTask?.name ?? null,
      assignedAgent,
      description,
      status: overallStatus,
      lastActivityAt: latestEvent?.occurred_at ?? summary?.project.updated_at ?? null,
    },
    agents: Array.from(agentMap.values()),
    history,
    quickHelp: QUICK_HELP_ITEMS,
  };
}

export type ActivityTreeNode =
  | { kind: 'group'; groupId: 'current' | 'agents' | 'history' | 'help'; label: string }
  | { kind: 'info'; label: string; description?: string; tooltip?: string }
  | { kind: 'agent'; agent: AgentActivityView }
  | { kind: 'history'; item: ActivityHistoryItem }
  | { kind: 'help'; item: QuickHelpItem };

export class ActivityTreeDataProvider implements vscode.TreeDataProvider<ActivityTreeNode> {
  private readonly emitter = (() => {
    const EmitterCtor = readVscode('EventEmitter');
    return typeof EmitterCtor === 'function'
      ? new EmitterCtor<ActivityTreeNode | undefined | void>()
      : null;
  })();

  readonly onDidChangeTreeData: vscode.Event<ActivityTreeNode | undefined | void> =
    this.emitter?.event ??
    (() => ({
      dispose: () => {},
    }));

  private snapshot: ActivitySnapshot = deriveActivitySnapshot({
    connectionState: 'disconnected',
    summary: null,
    plan: null,
    sessions: [],
    events: [],
  });

  updateSnapshot(snapshot: ActivitySnapshot): void {
    this.snapshot = snapshot;
    this.emitter?.fire();
  }

  getSnapshot(): ActivitySnapshot {
    return this.snapshot;
  }

  getTreeItem(element: ActivityTreeNode): vscode.TreeItem {
    const states = readVscode('TreeItemCollapsibleState');
    const expanded = states?.Expanded ?? 2;
    const collapsed = states?.Collapsed ?? 1;
    const none = states?.None ?? 0;

    if (element.kind === 'group') {
      const item = makeTreeItem(
        element.label,
        element.groupId === 'current' || element.groupId === 'help' ? expanded : collapsed,
      );
      item.contextValue = `qagActivityGroup:${element.groupId}`;
      return item;
    }

    if (element.kind === 'agent') {
      const a = element.agent;
      const item = makeTreeItem(`${a.displayName} [${a.status}]`, none);
      item.description = a.description;
      item.tooltip = `${a.displayName} (${a.environment})\nStatus: ${a.status}\nLast: ${a.lastActivityAt}`;
      return item;
    }

    if (element.kind === 'history') {
      const h = element.item;
      const item = makeTreeItem(`#${h.sequence} ${h.label}`, none);
      item.description = h.taskId ? `${h.taskId} · ${h.occurredAt}` : h.occurredAt;
      item.tooltip = `${h.type}\nActor: ${h.actor}\nAt: ${h.occurredAt}`;
      return item;
    }

    if (element.kind === 'help') {
      const item = makeTreeItem(element.item.title, none);
      item.description = element.item.description;
      item.command = { command: element.item.command, title: element.item.title };
      return item;
    }

    const item = makeTreeItem(element.label, none);
    item.description = element.description;
    item.tooltip = element.tooltip;
    return item;
  }

  getChildren(element?: ActivityTreeNode): ActivityTreeNode[] {
    if (!element) {
      return [
        { kind: 'group', groupId: 'current', label: 'Current Activity' },
        { kind: 'group', groupId: 'agents', label: `Agent Activity (${this.snapshot.agents.length})` },
        { kind: 'group', groupId: 'history', label: `Recent Activity (${this.snapshot.history.length})` },
        { kind: 'group', groupId: 'help', label: 'Extension Quick Help' },
      ];
    }

    if (element.kind !== 'group') {
      return [];
    }

    if (element.groupId === 'help') {
      return this.snapshot.quickHelp.map((item) => ({ kind: 'help', item }));
    }

    if (this.snapshot.connectionState !== 'ready') {
      if (element.groupId === 'current') {
        return [
          {
            kind: 'info',
            label: `Status: ${this.snapshot.connectionState}`,
            description: this.snapshot.current.description,
          },
        ];
      }
      return [{ kind: 'info', label: this.snapshot.current.description }];
    }

    if (element.groupId === 'current') {
      const c = this.snapshot.current;
      return [
        { kind: 'info', label: `Project: ${c.projectName ?? 'Unknown'}`, description: c.phase ?? undefined },
        { kind: 'info', label: `Status: ${c.status}`, description: c.description },
        {
          kind: 'info',
          label: `Task: ${c.taskId ? `${c.taskId} (${c.taskName})` : 'None'}`,
          description: c.assignedAgent ? `Agent: ${c.assignedAgent}` : undefined,
        },
        { kind: 'info', label: `Last Activity: ${c.lastActivityAt ?? 'None'}` },
      ];
    }

    if (element.groupId === 'agents') {
      if (this.snapshot.agents.length === 0) {
        return [{ kind: 'info', label: 'No registered agents or recent agent activity.' }];
      }
      return this.snapshot.agents.map((agent) => ({ kind: 'agent', agent }));
    }

    if (this.snapshot.history.length === 0) {
      return [{ kind: 'info', label: 'No recorded activity events yet.' }];
    }
    return this.snapshot.history.map((item) => ({ kind: 'history', item }));
  }

  dispose(): void {
    this.emitter?.dispose();
  }
}

export class ActivityHelpWebviewController {
  private panel: vscode.WebviewPanel | null = null;
  private snapshot: ActivitySnapshot = deriveActivitySnapshot({
    connectionState: 'disconnected',
    summary: null,
    plan: null,
    sessions: [],
    events: [],
  });

  constructor(
    private readonly onRefresh: () => Promise<void>,
    private readonly onRunCommand: (command: string) => Promise<void>,
  ) {}

  renderHtml(snapshot: ActivitySnapshot): string {
    const c = snapshot.current;
    const stateBanner =
      snapshot.connectionState !== 'ready'
        ? `<div class="banner banner-${escapeHtml(snapshot.connectionState)}">${escapeHtml(c.description)}</div>`
        : '';

    const agentsHtml =
      snapshot.agents.length > 0
        ? snapshot.agents
            .map(
              (a) => `<tr>
                <td><strong>${escapeHtml(a.displayName)}</strong><br/><span class="muted">${escapeHtml(a.environment)}</span></td>
                <td><span class="badge">${escapeHtml(a.status)}</span></td>
                <td>${escapeHtml(a.taskId ?? '—')}</td>
                <td>${escapeHtml(a.description)}</td>
                <td class="muted">${escapeHtml(a.lastActivityAt)}</td>
              </tr>`,
            )
            .join('')
        : `<tr><td colspan="5" class="muted">No registered agents or recent agent activity.</td></tr>`;

    const historyHtml =
      snapshot.history.length > 0
        ? snapshot.history
            .map(
              (h) => `<li>
                <span class="badge">#${h.sequence}</span>
                <strong>${escapeHtml(h.label)}</strong>
                ${h.taskId ? `<code>${escapeHtml(h.taskId)}</code>` : ''}
                <span class="muted">· ${escapeHtml(h.actor)} · ${escapeHtml(h.occurredAt)}</span>
              </li>`,
            )
            .join('')
        : `<li class="muted">No recorded activity events yet.</li>`;

    const helpHtml = snapshot.quickHelp
      .map(
        (q) => `<div class="help-row">
          <div>
            <strong>${escapeHtml(q.title)}</strong>
            <div class="muted">${escapeHtml(q.description)}</div>
          </div>
          <button type="button" data-cmd="${escapeHtml(q.command)}">Run</button>
        </div>`,
      )
      .join('');

    return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>QUALIX Activity &amp; Help</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background:#0f172a; color:#e2e8f0; padding:16px; line-height:1.45; }
    .header { display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; }
    .card { border:1px solid #334155; background:#1e293b; border-radius:6px; padding:12px; margin-bottom:14px; }
    .banner { padding:10px 12px; border-radius:6px; margin-bottom:14px; border:1px solid #475569; background:#1e293b; }
    .banner-error, .banner-offline { border-color:#be123c; background:#4c0519; }
    .banner-loading { border-color:#0ea5e9; background:#0c4a6e; }
    .grid { display:grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap:8px; }
    .kv { background:#0f172a; border:1px solid #334155; border-radius:4px; padding:8px; }
    .muted { color:#94a3b8; font-size:12px; }
    .badge { display:inline-block; padding:2px 8px; border-radius:999px; background:#334155; font-size:12px; font-weight:600; }
    table { width:100%; border-collapse:collapse; font-size:13px; }
    th, td { text-align:left; padding:8px; border-bottom:1px solid #334155; vertical-align:top; }
    ul { list-style:none; padding:0; margin:0; }
    li { padding:6px 0; border-bottom:1px solid #334155; font-size:13px; }
    .help-row { display:flex; justify-content:space-between; align-items:center; padding:8px 0; border-bottom:1px solid #334155; }
    button { background:#0284c7; color:#fff; border:none; border-radius:4px; padding:6px 12px; font-weight:600; cursor:pointer; }
  </style>
</head>
<body>
  <div class="header">
    <div>
      <h1 style="margin:0;">QUALIX Activity &amp; Help</h1>
      <div class="muted">Live orchestrator, agent status, event timeline, and command reference</div>
    </div>
    <button type="button" id="refresh-btn">Refresh</button>
  </div>
  ${stateBanner}
  <div class="card">
    <h2 style="margin-top:0;">Current Activity</h2>
    <div class="grid">
      <div class="kv"><div class="muted">Project</div><strong>${escapeHtml(c.projectName ?? 'Disconnected')}</strong></div>
      <div class="kv"><div class="muted">Phase</div><strong>${escapeHtml(c.phase ?? '—')}</strong></div>
      <div class="kv"><div class="muted">Execution Status</div><span class="badge">${escapeHtml(c.status)}</span></div>
      <div class="kv"><div class="muted">Current Task</div><strong>${escapeHtml(c.taskId ? `${c.taskId}: ${c.taskName ?? ''}` : 'None')}</strong></div>
      <div class="kv"><div class="muted">Assigned Agent</div><strong>${escapeHtml(c.assignedAgent ?? 'None')}</strong></div>
      <div class="kv"><div class="muted">Last Activity</div><strong>${escapeHtml(c.lastActivityAt ?? '—')}</strong></div>
    </div>
    <p style="margin-bottom:0;">${escapeHtml(c.description)}</p>
  </div>
  <div class="card">
    <h2 style="margin-top:0;">Agent Activity</h2>
    <table>
      <thead><tr><th>Agent</th><th>Status</th><th>Task</th><th>Activity</th><th>Last Seen</th></tr></thead>
      <tbody>${agentsHtml}</tbody>
    </table>
  </div>
  <div class="card">
    <h2 style="margin-top:0;">Recent Activity History</h2>
    <ul>${historyHtml}</ul>
  </div>
  <div class="card">
    <h2 style="margin-top:0;">Extension Quick Help</h2>
    ${helpHtml}
  </div>
  <script>
    const vscode = typeof acquireVsCodeApi === 'function' ? acquireVsCodeApi() : null;
    document.getElementById('refresh-btn')?.addEventListener('click', () => {
      vscode?.postMessage({ command: 'refresh' });
    });
    document.querySelectorAll('button[data-cmd]').forEach((btn) => {
      btn.addEventListener('click', () => {
        vscode?.postMessage({ command: 'runCommand', target: btn.getAttribute('data-cmd') });
      });
    });
  </script>
</body>
</html>`;
  }

  updateSnapshot(snapshot: ActivitySnapshot): void {
    this.snapshot = snapshot;
    if (this.panel) {
      this.panel.webview.html = this.renderHtml(snapshot);
    }
  }

  show(): vscode.WebviewPanel | null {
    const windowNs = readVscode('window');
    if (typeof windowNs?.createWebviewPanel !== 'function') {
      return null;
    }
    if (!this.panel) {
      this.panel = windowNs.createWebviewPanel(
        'qagActivityHelp',
        'QUALIX Activity & Help',
        readVscode('ViewColumn')?.Beside ?? 2,
        { enableScripts: true },
      );
      this.panel.onDidDispose(() => {
        this.panel = null;
      });
      this.panel.webview.onDidReceiveMessage((msg: { command?: string; target?: string }) => {
        if (msg?.command === 'refresh') {
          void this.onRefresh();
        } else if (msg?.command === 'runCommand' && typeof msg.target === 'string') {
          void this.onRunCommand(msg.target);
        }
      });
    }
    this.panel.webview.html = this.renderHtml(this.snapshot);
    this.panel.reveal();
    return this.panel;
  }

  dispose(): void {
    this.panel?.dispose();
    this.panel = null;
  }
}
