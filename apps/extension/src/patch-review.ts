import { randomUUID } from 'node:crypto';
import * as vscode from 'vscode';
import { QagApiError, type QagApiClient } from '@qag/api-contracts/client';
import type { ApprovalResponse } from '@qag/api-contracts';
import type { ApprovalDecision, EntityId, TypedRef } from '@qag/shared-types';
import { escapeHtml } from './plan-treeview.js';

export interface PatchReviewRequest {
  projectId: EntityId;
  subjectRef: TypedRef;
  actionType?:
    | 'apply_patch'
    | 'run_command'
    | 'install_dependencies'
    | 'network_access'
    | 'plan_approval'
    | 'plan_rework'
    | 'model_consent_granted'
    | 'other';
  taskId?: string | null;
  taskVersion?: number | null;
  agentName?: string;
  summary: string;
  diffRef?: string | null;
  diffContent?: string | null;
  evidenceRefs: string[];
}

export interface PatchReviewMessage {
  command: ApprovalDecision;
  comment?: string;
  idempotencyKey?: string;
}

export class PatchReviewWebview {
  private panel: vscode.WebviewPanel | null = null;
  private currentItem: PatchReviewRequest | null = null;
  private onDecisionRecorded?: (resp: ApprovalResponse) => Promise<void> | void;
  private onError?: (operation: string, error: unknown) => Promise<void> | void;

  constructor(
    private readonly client: Pick<QagApiClient, 'recordApproval' | 'getArtifactDetail'>,
    opts?: {
      onDecisionRecorded?: (resp: ApprovalResponse) => Promise<void> | void;
      onError?: (operation: string, error: unknown) => Promise<void> | void;
    },
  ) {
    this.onDecisionRecorded = opts?.onDecisionRecorded;
    this.onError = opts?.onError;
  }

  renderHtml(item: PatchReviewRequest, notice?: string | null): string {
    const evidenceList =
      item.evidenceRefs.length > 0
        ? item.evidenceRefs.map((ref) => `<li><code>${escapeHtml(ref)}</code></li>`).join('')
        : '<li>None attached</li>';

    const diffBody = item.diffContent
      ? escapeHtml(item.diffContent)
      : item.diffRef
        ? `Artifact reference: ${escapeHtml(item.diffRef)}`
        : 'No diff preview provided.';

    const statusBanner = notice
      ? `<p role="status" style="padding:8px;border:1px solid #0ea5e9;background:#0c4a6e;border-radius:4px;">${escapeHtml(notice)}</p>`
      : '';

    return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>QAG Patch Review</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background:#0f172a; color:#e2e8f0; padding:16px; }
    .card { border:1px solid #334155; background:#1e293b; border-radius:6px; padding:12px; margin-bottom:12px; }
    pre { background:#020617; border:1px solid #334155; padding:10px; overflow:auto; font-size:12px; }
    input[type="text"] { width:100%; padding:8px; background:#020617; color:#f8fafc; border:1px solid #475569; border-radius:4px; margin-bottom:10px; }
    .actions { display:flex; gap:8px; }
    button { border:none; border-radius:4px; padding:8px 14px; font-weight:600; cursor:pointer; color:#fff; }
    .approve { background:#047857; }
    .rework { background:#b45309; }
    .reject { background:#be123c; }
  </style>
</head>
<body>
  <h1>Patch & Approval Review</h1>
  ${statusBanner}
  <div class="card">
    <p><strong>Task:</strong> <code>${escapeHtml(item.taskId ?? 'N/A')}</code></p>
    <p><strong>Proposing Agent:</strong> <code>${escapeHtml(item.agentName ?? 'unknown')}</code></p>
    <p><strong>Subject:</strong> <code>${escapeHtml(item.subjectRef)}</code></p>
    <p><strong>Summary:</strong> ${escapeHtml(item.summary)}</p>
  </div>
  <div class="card">
    <h2>Supporting Evidence</h2>
    <ul>${evidenceList}</ul>
  </div>
  <div class="card">
    <h2>Proposed Diff</h2>
    <pre>${diffBody}</pre>
  </div>
  <div class="card">
    <label for="review-comment" style="display:block;margin-bottom:4px;">Decision Comment</label>
    <input id="review-comment" type="text" placeholder="Optional rationale or rework notes" />
    <div class="actions">
      <button type="button" class="approve" data-decision="approve">Approve</button>
      <button type="button" class="rework" data-decision="rework">Request rework</button>
      <button type="button" class="reject" data-decision="reject">Reject</button>
    </div>
  </div>
  <script>
    const vscode = typeof acquireVsCodeApi === 'function' ? acquireVsCodeApi() : null;
    document.querySelectorAll('button[data-decision]').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (!vscode) return;
        const comment = document.getElementById('review-comment')?.value || '';
        vscode.postMessage({
          command: btn.getAttribute('data-decision'),
          comment,
        });
      });
    });
  </script>
</body>
</html>`;
  }

  async handleMessage(
    item: PatchReviewRequest,
    message: PatchReviewMessage,
  ): Promise<ApprovalResponse> {
    const decision = message.command;
    if (decision !== 'approve' && decision !== 'reject' && decision !== 'rework') {
      throw new Error(`Unsupported patch review decision: ${String(decision)}`);
    }

    const idempotencyKey = message.idempotencyKey ?? `ext-appr-${randomUUID()}`;
    const response = await this.client.recordApproval(
      item.projectId,
      {
        subject_ref: item.subjectRef,
        action_type: item.actionType ?? 'apply_patch',
        decision,
        comment: message.comment?.trim() ? message.comment.trim() : null,
        expected_task_version: item.taskVersion ?? null,
      },
      idempotencyKey,
    );

    if (this.onDecisionRecorded) {
      try {
        await this.onDecisionRecorded(response);
      } catch (error) {
        await this.onError?.('Refreshing after patch review decision', error);
        await vscode.window.showWarningMessage(
          `QAG recorded the decision, but could not refresh plan data: ${
            error instanceof Error ? error.message : String(error)
          }`,
        );
      }
    }
    return response;
  }

  async open(item: PatchReviewRequest): Promise<vscode.WebviewPanel | null> {
    let hydrated: PatchReviewRequest = { ...item };
    if (!hydrated.diffContent && hydrated.diffRef?.startsWith('artifact:')) {
      try {
        const artifactId = hydrated.diffRef.slice('artifact:'.length);
        const artifact = await this.client.getArtifactDetail(hydrated.projectId, artifactId);
        hydrated = { ...hydrated, diffContent: artifact.content };
      } catch (error) {
        await this.onError?.('Fetching patch review artifact', error);
        await vscode.window.showWarningMessage(
          `QAG could not load the proposed diff artifact: ${
            error instanceof Error ? error.message : String(error)
          }`,
        );
      }
    }

    if (typeof vscode.window?.createWebviewPanel !== 'function') {
      return null;
    }

    this.currentItem = hydrated;
    if (!this.panel) {
      const viewCol = Object.prototype.hasOwnProperty.call(vscode, 'ViewColumn')
        ? vscode.ViewColumn.One
        : 1;
      this.panel = vscode.window.createWebviewPanel(
        'qag.patchReview',
        `QAG Review: ${hydrated.taskId ?? hydrated.subjectRef}`,
        viewCol,
        { enableScripts: true },
      );
      this.panel.onDidDispose(() => {
        this.panel = null;
        this.currentItem = null;
      });
      this.panel.webview.onDidReceiveMessage(async (msg: PatchReviewMessage) => {
        const active = this.currentItem;
        if (!active) {
          return;
        }
        try {
          const result = await this.handleMessage(active, msg);
          if (this.panel) {
            this.panel.webview.html = this.renderHtml(
              active,
              `Recorded decision "${result.approval.decision}" (idempotent_replay=${String(result.idempotent_replay)}).`,
            );
          }
          await vscode.window.showInformationMessage(
            `QAG approval recorded: ${result.approval.decision}`,
          );
        } catch (err) {
          await this.onError?.('Recording patch review decision', err);
          const notice =
            err instanceof QagApiError && err.status === 409
              ? 'Version conflict (409): plan or task changed on server. Refresh before retrying.'
              : err instanceof Error
                ? err.message
                : String(err);
          if (this.panel) {
            this.panel.webview.html = this.renderHtml(active, notice);
          }
          await vscode.window.showWarningMessage(`QAG patch review error: ${notice}`);
        }
      });
    } else {
      this.panel.title = `QAG Review: ${hydrated.taskId ?? hydrated.subjectRef}`;
      this.panel.reveal();
    }

    this.panel.webview.html = this.renderHtml(hydrated);

    return this.panel;
  }

  dispose(): void {
    this.panel?.dispose();
    this.panel = null;
  }
}
