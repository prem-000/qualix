# IDE Extension

> The developer-facing side of Quality Assurance Guardian (QAG). It manages a local backend by default, connects the active workspace, and surfaces tasks, findings, and approvals inside the IDE.

Part of the [QAG documentation](../README.md). See also: [Backend](BACKEND.md) · [Agents](AGENTS.md) · [Security](SECURITY.md) · [Events](EVENTS.md).

---

## 1. Purpose

The extension is a **thin, trustworthy bridge** between the developer's workspace and QAG. It observes, reports, displays, and asks for approval. It does **not**:

- Maintain its own project plan.
- Decide independently that a task is complete.
- Read private IDE chat histories or undocumented agent internals.

All planning and completion decisions belong to the [Central Decision Engine](ARCHITECTURE.md#central-decision-engine) behind the backend.

## 2. Supported IDEs

| IDE | Status | Notes |
|---|---|---|
| VS Code | Primary target | Built with TypeScript and the VS Code Extension API. |
| Antigravity | Compatibility to be validated | Through supported extension and agent interfaces only (see [section 9](#9-antigravity-integration-boundary)). |

## 3. Capabilities

1. Monitor file creation, modification, and deletion.
2. Read Git diffs and workspace structure.
3. Detect project documentation and task-plan files.
4. Associate changes with QAG task IDs **when supported by evidence**.
5. Send approved metadata and change summaries to the backend.
6. Display findings through diagnostics and inline code actions.
7. Show the master plan and current task status.
8. Let developers review and approve proposed patches.
9. Receive project events and progress updates.
10. Open the connected web dashboard.

## 4. Module Layout

Target structure under `apps/extension/src/`:

```text
src/
├── activation/        # Activation events, lifecycle, dependency wiring
├── workspace-monitor/ # File create/modify/delete watchers
├── git-monitor/       # Diffs, branches, commit metadata
├── project-sync/      # Authenticated sync with the backend
├── diagnostics/       # Problems panel entries, inline findings, code actions
├── commands/          # Command palette commands
├── webviews/          # Plan/task panels, patch review UI
└── acp-adapter/       # Optional, experimental: Antigravity ACP (validated separately)
```

| Module | Responsibility |
|---|---|
| `activation` | Starts services, restores connection state, registers commands and views. |
| `workspace-monitor` | Emits normalized change events; debounces and filters ignored paths. |
| `git-monitor` | Reads diffs and repo state using supported APIs or the Git CLI. |
| `project-sync` | Sends approved metadata, retries safely, and receives backend events. |
| `diagnostics` | Maps backend findings to file/line locations and quick fixes. |
| `commands` | Connect project, disconnect, refresh plan, open dashboard, review patch. |
| `webviews` | Task tree, plan view, and patch review interface. |
| `acp-adapter` | Isolated adapter so unsupported assumptions never leak into core modules. |

## 5. Data Flow

```mermaid
flowchart LR
    WS["Workspace files"] --> MON["workspace-monitor"]
    GIT["Git repository"] --> GM["git-monitor"]
    MON --> SYNC["project-sync"]
    GM --> SYNC
    SYNC <--> API["Backend API"]
    API --> EVT["Project event stream"]
    EVT --> UI["Diagnostics, task tree, webviews"]
    UI --> APPR["Developer review and approval"]
    APPR --> SYNC
```

### Sync, Event, and Offline Retry Sequence

![Extension to Backend Sync Sequence Diagram](architecture/extension-backend-sync.svg)

Source diagram: [extension-backend-sync.svg](architecture/extension-backend-sync.svg). See also: [Event Flow](architecture/event-flow.svg) · [Sandbox & Trust Boundary](architecture/sandbox-trust-boundary.svg).

### What is sent to the backend

Only data the developer has approved for the project. By default prefer:

- File paths, change types, and timestamps.
- Diff summaries rather than full file contents, unless the policy allows more.
- Git branch/commit metadata.
- Detected documentation and plan file locations.

### What is never collected

- Private IDE chat content, unless a supported integration is explicitly enabled by the user.
- Secrets, `.env` contents, credentials, or key material (apply ignore rules and secret scanning before upload).
- Files outside the registered workspace.

## 6. Change-to-Task Association

The extension suggests links between changes and tasks, but it must not over-claim.

- Associate a change with a task only when there is **supporting evidence** (for example the task's declared scope, a branch name, or an explicit developer selection).
- When evidence is ambiguous, mark the change as **unassigned** and let the backend or developer resolve it.
- Overlapping changes from multiple agents or chats are flagged as potential conflicts, never silently merged.

## 7. Developer Approval

Consequential actions require explicit approval, per project policy:

- Applying a proposed patch.
- Running sensitive commands.
- Installing dependencies.
- Allowing external network access.

The patch review view should show: the task, the proposing agent, a diff, the evidence supporting the change, and Approve / Reject / Request rework actions. Every decision is sent to the backend for the audit trail.

## 8. Authentication and Connectivity

- Local mode is the default. The VS Code extension provisions a Python 3.11+ environment from the bundled hash-pinned lockfile, runs SQLite under VS Code global storage, applies migrations, and starts the bundled backend on loopback. Dependency installation requires an explicit first-run confirmation and does not change the opened project's dependencies.
- Runtime and local-profile credentials are generated per VS Code profile and stored in SecretStorage. Dashboard sign-in uses a short-lived, single-use ticket; the browser never receives the runtime key.
- The backend binds to `127.0.0.1`; it must not bind to a public or LAN interface. Extension-to-backend requests authenticate with the locally stored runtime key.
- The optional Gemini API key is entered through the extension command and stored in SecretStorage, not in settings or logs. Configure a model provider only when the developer consents to sending model prompts to that provider.
- Agent command execution in the public local runtime requires Docker isolation. If Docker is unavailable, the runtime rejects execution rather than falling back to host subprocesses.
- Remote mode remains available for a separately managed backend through `qag.runtime.mode = remote`; use the normal remote URL, project, and account settings.
- Treat connectivity as unreliable: queue events locally, resend idempotently, and show a clear **offline/stale** state.

## 9. Antigravity Integration Boundary

QAG must not depend on undocumented access to Antigravity's private chat sessions. Two separate paths are evaluated:

- **Workspace integration:** use supported IDE APIs and file/Git monitoring to observe changes.
- **Agent integration:** evaluate Antigravity's documented CLI and Agent Client Protocol (ACP) for supported session interaction.

ACP must be tested for session creation, resumption, permissions, event streaming, and compatibility. Do not assume it exposes or controls every existing IDE chat. Findings go in `docs/integrations/`.

## 10. Testing

| Area | Approach |
|---|---|
| Unit | Vitest for pure logic (filtering, debouncing, event normalization). |
| Extension host | VS Code extension test runner against a fixture workspace. |
| Sync | Simulated backend: offline, duplicate events, reordered events. |
| Security | Verify ignore rules and that secrets are never uploaded. |

## 11. Local Development

Run the extension build, type check, and tests from the repository root:

```bash
npm run build -w apps/extension
npm run typecheck -w apps/extension
npm test -w apps/extension
npm run package:vsix -w apps/extension
```

The build emits the extension entry point at `apps/extension/dist/extension.js` and bundles QAG workspace runtime packages with esbuild. The VS Code API remains external. `package:vsix` builds the static dashboard, copies the backend, migrations, schemas, and pinned Python lock into the package staging area, then verifies required files in the VSIX. Python 3.11+ is required on developer machines; end users do not need Node.js. See [the extension setup guide](../apps/extension/README.md) for user prerequisites, dependency consent, local runtime behavior, Docker requirements, and remote mode.

## 12. Acceptance Criteria (MVP)

- A fresh VS Code profile can set up and start the bundled local runtime after explicit approval to download its pinned Python dependencies.
- A workspace can connect to a QAG project and report changes into a persistent record without installing QAG dependencies into the project.
- File and Git changes appear in the backend with correct metadata.
- Findings show as diagnostics at the right locations.
- Patches can only be applied after explicit approval.
- Disconnecting stops all data collection.
