# QUALIX Google Authentication and Cross-Platform Task Sync E2E Report

**Audit date:** 2026-12-01  
**Outcome:** Backend identity and project isolation are automated-tested with mocked Google identity. Task lifecycle and replay have backend/client tests. A full live Google + dashboard + VS Code Extension Host scenario was not performed.

## Classification key

- **IMPLEMENTED** — present in the inspected implementation.
- **AUTOMATED_TESTED** — exercised by a passing automated test.
- **LIVE_VERIFIED** — observed end-to-end against real Google and both running clients.
- **PARTIAL** — some behavior works, but there is a known gap.
- **MISSING** — no corresponding implementation was found.
- **BLOCKED** — requires an external prerequisite or interactive run not performed here.

## Requested scenario

| Scenario step / assertion | Classification | Evidence |
|---|---|---|
| Sign into dashboard with Google | PARTIAL | Dashboard has a Google button and exchanges the backend handoff code. OAuth callback and token exchange are mocked in tests; no browser-based Google login was run. |
| Sign into VS Code with the same Google account | PARTIAL | Extension opens a loopback callback, exchanges the same backend handoff code, and stores the returned tokens. OAuth is mocked in unit tests; no Extension Host/Google sign-in was run. |
| Confirm same stable QUALIX identity | AUTOMATED_TESTED | The added test compares returned `user.id` and verified JWT `sub` for `web` and `vscode_extension`. It confirms one backend user record for the same verified email. Provider `sub` is not persisted, so account binding is email-based. |
| Open the same authorized project in both clients | AUTOMATED_TESTED | The same test creates a project with the web OAuth token and lists it/reads tasks with the extension OAuth token. Both access the same backend project. |
| Confirm another user cannot read project tasks/events | AUTOMATED_TESTED | A distinct Google-mocked account receives 403 for the project task and event routes. Existing API tests cover unauthenticated and cross-project denial. |
| Create a task from dashboard and see it in extension | PARTIAL | Dashboard plan submission/generation and extension plan refresh use the same project APIs and persisted task records. Task creation emits `task.status_changed`, which prompts extension refresh. No automated test drives both UI clients together, and project registration itself emits no project-created event. |
| Trigger execution and observe planning/running/waiting/blocked/failed/completed outcomes | PARTIAL | Backend lifecycle tests cover task creation, assignment/in-progress, verification, rework/failure, timeout, and blocked transitions. Canonical event types are persisted and streamed. There is no browser-plus-Extension Host test proving simultaneous rendering of every outcome. |
| Observe agent progress events in both clients | PARTIAL | Agent/tool/task event types exist and both clients consume project events. There is no generic `agent.progress` event; bridge agent registration/heartbeat do not append events. Extension stream consumption is one-shot and lacks automatic reconnect. |
| Submit evidence and see updated evidence in both clients | PARTIAL | Evidence is persisted and task detail reads from backend. Autonomous execution emits `agent.finished` with evidence references, and verification reads evidence. The bridge `POST /api/v1/projects/{id}/evidence` writes `EvidenceORM` and an audit record but emits no dedicated event, so evidence-only changes do not guarantee immediate SSE-driven refresh. |
| Ensure `completed_unverified` is not shown as independently verified | AUTOMATED_TESTED | Dashboard operation presentation already maps this to **Completed (Unverified)**. The extension activity mapper now also emits **Completed (Unverified)**, and its test asserts it is not **Completed**. Backend task `Verified` remains an independent verification state. |
| Refresh both clients and confirm state remains consistent | IMPLEMENTED | Both clients reload plan/task/event state from backend REST APIs. Dashboard reloads on events/manual refresh; extension reloads through explicit refresh and task-event handling. Stale-stream automatic recovery is incomplete for extension and for dashboard sequence gaps. |
| SSE reconnect recovers missed events | PARTIAL | Backend supports durable `Last-Event-ID` replay; shared `QagStreamClient` has a passing reconnect/replay test and dashboard reconnects. Extension does not auto-reconnect. Dashboard does not wire its gap callback to history replay, and backend replay query/subscription has a small race window. |
| Duplicate delivery does not duplicate displayed event state | AUTOMATED_TESTED | Extension and shared stream-client tests cover ID deduplication; dashboard merges/deduplicates IDs in its hook. |
| Real Google and simultaneous live UI confirmation | BLOCKED | No actual Google login, deployment, Cloud setting, credential handling, or live interactive client run was performed. |

## Test evidence collected

### Backend

Command:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_google_oauth.py tests\test_api_and_lifecycle.py apps\api\tests\test_phase2.py -q
```

Result: **18 passed**.

Coverage includes mocked OAuth state/callback/exchange, same Google-mocked account resolving to one QUALIX ID for both clients, shared project access, cross-user task/event 403, backend task lifecycle and verification, event persistence/schema/sequence, and SSE `Last-Event-ID` replay.

### VS Code extension

- `npm test -w apps/extension` — **9 files, 37 passed**.
- `npm run typecheck -w apps/extension` — passed.
- Activity test explicitly asserts `agent.finished` with `completed_unverified` produces **Completed (Unverified)** rather than **Completed**.
- Google OAuth extension tests use a mocked exchange and loopback HTTP callback; they do not contact Google.

### Dashboard and shared stream client

- `npm test -w apps/web` — **3 files, 10 passed**.
- `npm test -w packages/stream-client` — **1 file, 2 passed**, including reconnect/replay and duplicate/out-of-order event behavior.
- Existing dashboard tests use mocked API responses and do not run a real authenticated SSE stream against FastAPI.

## Evidence sources

- Authentication: `apps/api/authentication/google_oauth.py`, `apps/api/authentication/routes.py`, `apps/api/authentication/security.py`.
- Dashboard OAuth/state: `apps/web/src/components/QagWorkspaceApp.tsx`, `apps/web/src/lib/api.ts`.
- Extension OAuth/state: `apps/extension/src/google-oauth.ts`, `apps/extension/src/authentication.ts`.
- Project/task authorization: `apps/api/projects/routes.py`, `apps/api/routes/decision_engine.py`, `apps/api/authentication/security.py`.
- Agent/evidence bridge: `apps/api/bridge/routes.py`.
- Events/replay: `apps/api/events/routes.py`, `core/project_state/event_log.py`, `core/project_state/database.py`.
- Task and verification lifecycle: `core/decision_engine/state_machine.py`, `core/verification/evaluator.py`.
- Dashboard stream: `apps/web/src/lib/use-project-stream.ts`.
- Shared SSE client: `packages/stream-client/src/index.ts`.
- Extension stream and activity: `apps/extension/src/project-sync.ts`, `apps/extension/src/extension.ts`, `apps/extension/src/activity-help.ts`.
- Added tests: `tests/test_google_oauth.py`, `apps/extension/src/__tests__/activity-help.test.ts`.

## Key blockers before claiming full cross-platform live synchronization

1. **No live verification:** Actual Google login and simultaneous dashboard/extension operation must be performed manually with a configured local backend and Google OAuth application. This audit did not inspect or disclose OAuth secrets and made no external configuration changes.
2. **Dashboard token lifecycle:** The dashboard stores only the short-lived access token and has no refresh rotation wired into its API client. Expired API calls can leave its local authenticated UI state stale.
3. **SSE token lifecycle:** `openEventStream` sends the current Bearer token but does not use the REST client's refresh/retry path.
4. **Extension stream recovery:** The extension consumes one SSE response and does not automatically reconnect or poll event history after interruption. Explicit refresh/reconnect is required to recover.
5. **Dashboard sequence-gap recovery:** Gap detection is not wired to a history fetch; polling is limited to disconnected/stale states and may not repair a healthy connection stuck in `catching_up`.
6. **Evidence bridge notification:** `POST /api/v1/projects/{id}/evidence` persists evidence but emits no dedicated `evidence.submitted` event. A later task/verification event or manual refresh is needed for immediate client visibility.
7. **Google account mapping:** The OAuth handler uses verified email to find the QUALIX user and does not persist Google's `sub`; stable identity is established between these clients for the same verified email, but provider-subject binding is not implemented.
8. **Optional Redis fan-out:** The inspected Redis broadcaster selection does not provide verified multi-process live fan-out. Do not claim this configuration is reliable without fixing and testing it.

## Scope decisions

- No deployment, publishing, Google Cloud configuration, or credential exposure occurred.
- No architecture redesign was made.
- The only behavior adjustment was the extension's explicit display of unverified agent completion; the rest of the gaps are recorded for a follow-up decision.
