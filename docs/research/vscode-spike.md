# P1-07: VS Code Extension & Collection Gate Spike

- **Date:** 2026-11-29
- **Status:** Completed (Passed)
- **Sources exercised:**
  - [workspace-monitor.ts](../../apps/extension/src/workspace-monitor.ts)
  - [git-monitor.ts](../../apps/extension/src/git-monitor.ts)
  - [collection-gate.ts](../../apps/extension/src/collection-gate.ts)
  - [consent-settings.ts](../../apps/extension/src/consent-settings.ts)
  - Diagram: [extension-backend-sync.svg](../architecture/extension-backend-sync.svg)

## 1. Objective

Validate the VS Code extension client pipeline against a local mock HTTP server:
1. SecretStorage / Bearer token attachment and `Idempotency-Key` header delivery.
2. File-change debouncing (`WorkspaceMonitor`).
3. Git metadata collection (`GitMonitor`: branch, commit SHA, `--numstat`).
4. Ignore rules, project scope filtering, secret scanning, and redaction (`CollectionGate`).

## 2. Spike Execution & Observed Results

Ran a Node.js ESM spike harness against the compiled extension modules (`apps/extension/dist/*.js`) and an in-process HTTP mock server listening on `127.0.0.1`:

- **Debounce:** Recorded 2 rapid `modified` events on `src/app.ts` within a `50ms` debounce window; `WorkspaceMonitor` coalesced them into 1 change item.
- **Ignore rules:** `.env` (built-in sensitive path pattern) and `dist/app.js` (`.gitignore` pattern `dist/**`) were both dropped (`droppedIgnored: [".env", "dist/app.js"]`).
- **Scope filtering:** `README.md` outside `explicitScopes: ["src/**"]` was dropped (`droppedOutOfScope: ["README.md"]`).
- **Secret scanning & redaction:** `sk-1234567890123456789012345` in `src/app.ts` was detected and replaced with `[REDACTED_SECRET]` (`redactedCount: 1`).
- **Mock server delivery:** `POST /api/v1/projects/proj-spike/changes` received `1` batch containing `batch_id: "spike-batch-001"` and `1` sanitized `SyncChangeItem` with `Authorization: Bearer ...` and `Idempotency-Key` headers.
- **GitMonitor:** `collectMetadata()` executed `git rev-parse --abbrev-ref HEAD`, `git rev-parse HEAD`, and `git diff --numstat` cleanly with a `3000ms` timeout.

## 3. Findings & Gaps

- `npm run build -w apps/extension` currently fails `tsc` only because `@types/vscode` is not installed in the root workspace; the non-VS-Code modules (`workspace-monitor.ts`, `git-monitor.ts`, `collection-gate.ts`) already have compiled JS in `apps/extension/dist/`.
- `upload_diff_mode` default should be `diff_summary` (or `metadata_only` for strict privacy) with explicit developer consent required before `approved_content`.
