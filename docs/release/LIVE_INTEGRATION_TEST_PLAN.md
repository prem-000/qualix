# QUALIX Live Integration Test Procedures

**Purpose:** Step-by-step manual verification procedures for external integrations that cannot be fully exercised inside mocked or headless CI environments.  
**Rule:** Do not mark any item as Passed until the actual live output is observed.

---

## 1. Docker Sandbox Execution & Rollback (M7)

**Prerequisites:** Docker Desktop / Docker Engine running on the host.

1. Verify Docker daemon is active:
   ```bash
   docker info --format "{{.ServerVersion}}"
   ```
2. Build the sandbox image:
   ```bash
   docker build -f infrastructure/sandbox/Dockerfile -t qag-sandbox:latest .
   ```
3. Start the FastAPI backend in another terminal:
   ```bash
   .\.venv\Scripts\python.exe -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000
   ```
4. Authenticate and execute an approved task via API (`POST /api/v1/projects/{id}/tasks/{task_id}/execute`), or via the `Agent Ops & Routing` tab in `apps/web`.
5. **Verify:**
   - `DockerSandboxRunner.is_daemon_available()` returns `True`.
   - Container runs with `--network=none`, `--cap-drop=ALL`, `--security-opt=seccomp=infrastructure/sandbox/seccomp-qag.json`, memory/PID limits, and timeout enforcement.
   - A deliberate test failure triggers rollback (`rolled_back_files` populated) and transitions task to `Rework` (not `Verified`).
   - An agent attempting to mark its own task `Verified` is rejected.

---

## 2. Authenticated Antigravity MCP & Hooks (M2)

**Prerequisites:** FastAPI backend running on `http://127.0.0.1:8000`, seeded user in database, and target `QAG_PROJECT_ID`.

1. Obtain a short-lived Bearer token in PowerShell (do **not** print or commit the token):
   ```powershell
   $resp = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/v1/auth/login" `
     -ContentType "application/json" `
     -Body '{"email":"dev1@example.com","password":"<YOUR_DEV_PASSWORD>","client":"antigravity"}'
   [Environment]::SetEnvironmentVariable("QAG_ACCESS_TOKEN", $resp.access_token, "Process")
   [Environment]::SetEnvironmentVariable("QAG_PROJECT_ID", "<PROJECT_ID>", "Process")
   [Environment]::SetEnvironmentVariable("QAG_SERVER_URL", "http://127.0.0.1:8000/api/v1", "Process")
   ```
2. Launch Antigravity from that same authenticated PowerShell session.
3. Verify in Antigravity:
   - `qag-bridge` connects and exposes all 10 tools (`qag_get_context`, `qag_register_agent`, `qag_check_scope`, `qag_claim_task`, `qag_update_task_status`, `qag_sync_changes`, `qag_submit_evidence`, `qag_submit_finding`, `qag_record_decision`, `qag_close_session`).
   - Call `qag_get_context` -> returns authoritative plan, tasks, findings, and sessions.
   - Call `qag_register_agent` -> `qag_claim_task` -> `qag_check_scope` -> `qag_sync_changes` -> `qag_submit_evidence` -> `qag_update_task_status` (`Verification`).
   - Confirm `qag_update_task_status` rejects setting `Verified` directly.
   - Verify `SessionStart`, `PreToolUse`, `PostToolUse`, and `Stop` hooks emit persisted backend events (`GET /api/v1/projects/{id}/events`).
   - Call `qag_close_session` and verify session status transitions to `closed`.

---

## 3. VS Code Extension Host Activation & Commands (M3)

**Prerequisites:** `undefined_publisher.qag-vscode@0.1.1` (or Extension Development Host via `F5` in `apps/extension`).

1. Open the QUALIX workspace in VS Code (or press `F5` from `apps/extension` to launch Extension Development Host).
2. Confirm `qag.taskTree` (`QAG Tasks & Plan`) and `qag.activityView` (`QUALIX Activity & Help`) appear in the Explorer sidebar.
3. Run via Command Palette (`Ctrl+Shift+P`):
   - `QAG: Connect Workspace` -> authenticate against `http://127.0.0.1:8000/api/v1` and select project.
   - `QAG: Show Master Plan` / `QAG: Refresh Plan & Findings`.
   - `QAG: Show Activity & Quick Help` -> verify current activity, registered agent statuses, recent backend SSE events, and Quick Help items.
   - `QAG: Reassess Project Phases` -> verify reassessment view/output.
   - `QAG: Open Dashboard` -> verify browser opens `apps/web`.
   - `QAG: Disconnect Workspace` -> verify clean disconnect and status update.

---

## 4. VS Code Language Model (`vscode.lm`) Discovery & Invocation (M5)

**Prerequisites:** VS Code `>= 1.90.0` with an official LM provider extension (e.g., GitHub Copilot Chat) signed in.

1. Run `QAG: Request IDE Model Assistance for Task`.
2. **Discovery check:** Verify `vscode.lm.selectChatModels()` lists only officially exposed models (never private chat histories).
3. **Consent & Invocation check:**
   - Grant per-project consent when prompted.
   - Confirm assistance response is returned and submitted to `POST /api/v1/projects/{id}/tasks/{task_id}/ide-assistance` without exposing tokens.
4. **Negative paths:**
   - Cancel the model request mid-flight -> verify `CancellationToken` aborts cleanly.
   - Deny consent or test with no LM provider signed in -> verify clear unavailable/permission-denied message without crashing.
