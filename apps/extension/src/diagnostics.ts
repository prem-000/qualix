import path from 'node:path';
import * as vscode from 'vscode';
import type { FileRef, Finding, Severity } from '@qag/shared-types';

function readVscode<K extends keyof typeof vscode>(key: K): (typeof vscode)[K] | undefined {
  try {
    return Object.prototype.hasOwnProperty.call(vscode, key) ? vscode[key] : undefined;
  } catch {
    return undefined;
  }
}

export function mapFindingSeverity(severity: Severity): vscode.DiagnosticSeverity {
  const sev = readVscode('DiagnosticSeverity');
  if (severity === 'critical' || severity === 'high') {
    return sev?.Error ?? 0;
  }
  if (severity === 'medium') {
    return sev?.Warning ?? 1;
  }
  if (severity === 'low') {
    return sev?.Information ?? 2;
  }
  return sev?.Hint ?? 3;
}

export function buildDiagnosticRange(ref: FileRef): vscode.Range {
  const startLine = Math.max(0, (ref.line ?? 1) - 1);
  const startCol = Math.max(0, (ref.column ?? 1) - 1);
  const endLine = Math.max(startLine, (ref.end_line ?? ref.line ?? 1) - 1);
  const endCol =
    ref.end_column !== undefined
      ? Math.max(0, ref.end_column - 1)
      : Math.max(startCol + 1, 80);

  const RangeCtor = readVscode('Range');
  if (typeof RangeCtor === 'function') {
    return new RangeCtor(startLine, startCol, endLine, endCol);
  }
  return {
    start: { line: startLine, character: startCol },
    end: { line: endLine, character: endCol },
  } as unknown as vscode.Range;
}

function resolveUri(workspaceRoot: string, relPath: string): vscode.Uri {
  const abs = path.resolve(workspaceRoot, relPath);
  const UriNs = readVscode('Uri');
  if (typeof UriNs?.file === 'function') {
    return UriNs.file(abs);
  }
  return vscode.Uri.parse(`file://${abs}`);
}

export interface DiagnosticFindingEntry {
  finding: Finding;
  range: vscode.Range;
}

export class FindingsDiagnosticsManager {
  private readonly collection: vscode.DiagnosticCollection | null;
  private entriesByPath = new Map<string, DiagnosticFindingEntry[]>();

  constructor(
    private workspaceRoot: string,
    collection?: vscode.DiagnosticCollection | null,
  ) {
    const languagesNs = readVscode('languages');
    if (collection !== undefined) {
      this.collection = collection;
    } else if (typeof languagesNs?.createDiagnosticCollection === 'function') {
      this.collection = languagesNs.createDiagnosticCollection('qag-findings');
    } else {
      this.collection = null;
    }
  }

  setWorkspaceRoot(root: string): void {
    this.workspaceRoot = root;
  }

  getEntriesForPath(fsPathOrUri: string): DiagnosticFindingEntry[] {
    const normalized = path.resolve(fsPathOrUri);
    return this.entriesByPath.get(normalized) ?? this.entriesByPath.get(fsPathOrUri) ?? [];
  }

  updateFindings(findings: Finding[]): void {
    this.collection?.clear();
    this.entriesByPath.clear();

    const activeStatuses = new Set(['open', 'confirmed', 'rework_requested']);
    const grouped = new Map<
      string,
      { uri: vscode.Uri; diagnostics: vscode.Diagnostic[]; entries: DiagnosticFindingEntry[] }
    >();

    for (const finding of findings) {
      if (!activeStatuses.has(finding.status) || !finding.file_refs || finding.file_refs.length === 0) {
        continue;
      }

      for (const ref of finding.file_refs) {
        const uri = resolveUri(this.workspaceRoot, ref.path);
        const key = path.resolve(uri.fsPath || path.resolve(this.workspaceRoot, ref.path));
        const range = buildDiagnosticRange(ref);
        const msg = `[QAG ${finding.severity.toUpperCase()} · ${finding.certainty}] ${finding.message}`;
        const DiagnosticCtor = readVscode('Diagnostic');
        const diag: vscode.Diagnostic =
          typeof DiagnosticCtor === 'function'
            ? new DiagnosticCtor(range, msg, mapFindingSeverity(finding.severity))
            : ({
                range,
                message: msg,
                severity: mapFindingSeverity(finding.severity),
              } as vscode.Diagnostic);

        diag.source = 'qag';
        diag.code = finding.rule_id ? `${finding.id}:${finding.rule_id}` : finding.id;

        const bucket = grouped.get(key) ?? { uri, diagnostics: [], entries: [] };
        bucket.diagnostics.push(diag);
        bucket.entries.push({ finding, range });
        grouped.set(key, bucket);
      }
    }

    for (const [key, bucket] of grouped.entries()) {
      this.entriesByPath.set(key, bucket.entries);
      this.collection?.set(bucket.uri, bucket.diagnostics);
    }
  }

  clear(): void {
    this.collection?.clear();
    this.entriesByPath.clear();
  }

  dispose(): void {
    this.clear();
    this.collection?.dispose();
  }
}

function rangesOverlap(a: vscode.Range, b: vscode.Range): boolean {
  const aStart = a.start?.line ?? 0;
  const aEnd = a.end?.line ?? aStart;
  const bStart = b.start?.line ?? 0;
  const bEnd = b.end?.line ?? bStart;
  return aStart <= bEnd && bStart <= aEnd;
}

export class ProposedFixCodeActionProvider implements vscode.CodeActionProvider {
  constructor(private readonly diagnosticsManager: FindingsDiagnosticsManager) {}

  provideCodeActions(
    document: vscode.TextDocument,
    range: vscode.Range,
    _context: vscode.CodeActionContext,
  ): vscode.CodeAction[] {
    const entries = this.diagnosticsManager.getEntriesForPath(
      document.uri.fsPath || document.uri.path,
    );
    const actions: vscode.CodeAction[] = [];

    for (const entry of entries) {
      const fix = entry.finding.proposed_fix;
      if (!fix || !rangesOverlap(entry.range, range)) {
        continue;
      }

      const requiresApproval = fix.requires_approval ?? true;
      const title = requiresApproval
        ? `Review QAG Proposed Fix (Approval Required): ${fix.description}`
        : `Review QAG Proposed Fix: ${fix.description}`;

      const CodeActionKindNs = readVscode('CodeActionKind');
      const CodeActionCtor = readVscode('CodeAction');
      const quickFixKind =
        CodeActionKindNs?.QuickFix ?? ('quickfix' as unknown as vscode.CodeActionKind);
      const action: vscode.CodeAction =
        typeof CodeActionCtor === 'function'
          ? new CodeActionCtor(title, quickFixKind)
          : ({ title, kind: quickFixKind } as vscode.CodeAction);

      // Never mutate workspace files directly from a code action; open approval-gated Patch Review.
      action.command = {
        command: 'qag.reviewPatch',
        title,
        arguments: [
          {
            projectId: entry.finding.project_id,
            subjectRef: `finding:${entry.finding.id}`,
            actionType: 'apply_patch',
            taskId: entry.finding.task_id ?? null,
            agentName: entry.finding.agent ?? 'verification_agent',
            summary: `${entry.finding.message} — Proposed fix: ${fix.description}`,
            diffRef: fix.diff_ref ?? null,
            evidenceRefs: [
              entry.finding.evidence_ref ?? `evidence:${entry.finding.evidence_id}`,
            ],
          },
        ],
      };
      actions.push(action);
    }

    return actions;
  }
}
