# QUALIX Cross-Platform Task Synchronization Audit

**Audit date:** 2026-12-01  
**Scope:** Backend task lifecycle, durable events, SSE, dashboard refresh, extension refresh, evidence, and project isolation.

## Classification key

- **IMPLEMENTED** — present in the inspected implementation.
- **AUTOMATED_TESTED** — exercised by a passing automated test.
- **LIVE_VERIFIED** — observed against live dashboard and extension clients.
- **PARTIAL** — some path works, but there is a material gap.
- **MISSING** — no corresponding implementation was found.
- **BLOCKED** — could not be verified without an external prerequisite or interactive environment.

## Lifecycle audit

| Lifecycle step | Persistence and event behavior | Dashboard | VS Code extension | Classification |
|---|---|---|---|---|
| Project creation | `POST /api/v1/projects` persists `ProjectORM` and owner information. Project registration itself does not append a project-created event. | Uses the same project list/summary API. | Uses the same project API and configured project ID. | IMPLEMENTED |
| Task creation / planning | `POST /api/v1/projects/{id}/plan` creates tasks in `TaskORM`. The task state machine appends `task.status_changed` for initial `Planned`; plan approval can append `approval.requested`, and plan revision emits `plan.revised`. There is no separate single-task creation endpoint in this flow. | Generate-plan action refreshes plan from backend. | Generate-plan command uses the same API and refreshes the plan. | AUTOMATED_TESTED |
| Agent registration | `POST /api/v1/projects/{id}/agents/register` persists `AgentSessionORM` and an audit log. It does not append an event to the project event log. | Agent session list is loaded on project refresh. | Agent sessions are loaded on plan refresh. | PARTIAL |
| Agent claim and start | `POST /api/v1/projects/{id}/tasks/{task_id}/claim` persists an attempt and performs `Ready -> Assigned -> InProgress`, producing `task.status_changed` events. Scheduler paths can emit `agent.assigned` and `agent.started`. | SSE events trigger authoritative state reloads. | Task events refresh the tree and activity state. | AUTOMATED_TESTED |
| Progress during execution | Canonical event types include `agent.started`, `tool.started`, `tool.finished`, `agent.handoff`, `task.status_changed`, and `task.next_selected`. There is no general `agent.progress` event. | Displays the backend event timeline/graph and refreshes current project records on received events. | Consumes the same project stream and refreshes task/plan data for `task.*` events. | PARTIAL |
| Findings and evidence | Autonomous execution persists evidence and findings and the central verifier reads those records. The agent bridge `POST /api/v1/projects/{id}/evidence` persists `EvidenceORM`, task references, and an audit log, but does not append a dedicated evidence event. | A later relevant task/verification event or manual refresh retrieves evidence from the backend. No immediate evidence-only event is available from the bridge route. | Same: refresh retrieves authoritative task/evidence records, but bridge evidence submission alone does not produce an SSE notification. | PARTIAL |
| Task status changes | `transition_task` updates `TaskORM` with optimistic versioning and appends `task.status_changed` in the same DB transaction. | Event receipt calls `loadProjectState`. | Tree provider refreshes for `task.*`; active event list and plan are reloaded. | AUTOMATED_TESTED |
| Independent verification | `VerificationEvaluator` emits `verification.started`, and then `verification.passed` or `verification.failed`; successful verification transitions to `Verified` through verification authority. ORM checks also prohibit `Verified` without evidence and verifier actor. | Task statuses and event timeline come from the backend; operations distinguishes `completed_unverified` from `Verified`. | Task status is refreshed from backend. The activity UI now distinguishes `Completed (Unverified)` from `Completed`. | AUTOMATED_TESTED |
| Completion, failure, and blocked state | `TaskStatus` includes `Verified`, `Rework`, and `Blocked`. Attempt outcomes include `completed_unverified`, `failed`, `timed_out`, `cancelled`, and `conflict_detected`. Verification failure emits `verification.failed`; state changes emit `task.status_changed`. | Shows authoritative task status and execution outcome. | Shows authoritative task status and event state; failure outcomes are represented in activity status. | AUTOMATED_TESTED |

## Event source of truth

- Durable events are `EventORM` rows with a stable event `id`, project ID, per-project `sequence`, type, UTC timestamp (`occurred_at`), task/attempt IDs, actor, payload, and schema version.
- `append_event` validates the envelope, inserts it in the caller's transaction, and places it in a pending list.
- The SQLAlchemy `after_commit` hook publishes pending events. Rollback clears them, so clients are not notified of an uncommitted event.
- Task records, evidence, findings, agent sessions, and event rows are all backend-owned. Dashboard local state and extension `globalState` are caches/credentials/offline workspace-change queues, not alternate authoritative task stores.
- Agent workspace sync has a durable offline queue; task status is not written as an independent local task state.
- Event delivery is project-scoped. Both `GET /projects/{id}/events` and `GET /projects/{id}/events/stream` enforce `require_project_access`.

## SSE and client refresh

| Requirement | Classification | Evidence and limitation |
|---|---|---|
| Same backend source of truth | AUTOMATED_TESTED | Both apps use `QagApiClient`; project/task/evidence reads are backend REST reads. The cross-client auth test creates a project with one client's token and reads it with the other. |
| Stable event IDs and timestamps | IMPLEMENTED | `append_event` generates `evt_...` IDs, a monotonic project sequence, and UTC `occurred_at`; event schemas require these fields. |
| Project-scoped authorization | AUTOMATED_TESTED | SSE and event history share `require_project_access`; tests assert another user gets 403 for task and event history. |
| Persistent event replay | AUTOMATED_TESTED | `GET /projects/{id}/events` and SSE `Last-Event-ID` replay query durable rows after a sequence/ID. Backend tests verify ordered replay after sequence 1. |
| Dashboard reconnect | AUTOMATED_TESTED | `QagStreamClient` reconnects with backoff and resumes using its last event ID; shared stream-client test verifies replay of missed rows. Dashboard hook polls history when stream reports disconnected or stale. |
| Dashboard missed-event and stale-state recovery | PARTIAL | Gap detection buffers out-of-order events, but `useProjectStream` does not provide `onGapDetected`. The polling fallback runs only for disconnected/stale, not `catching_up`. The backend performs replay query before subscription, leaving a query/subscribe race; no explicit reconciliation closes that race on an otherwise healthy connection. |
| Extension reconnect and stale-state recovery | PARTIAL | `ProjectSyncEngine.startEventStream()` opens and consumes one stream; it has no reconnect loop or event-history polling on stream failure. A manual/explicit project refresh fetches the plan and all event history; automatic recovery after stream interruption is not implemented. |
| Duplicate event handling | AUTOMATED_TESTED | Dashboard stream client deduplicates by ID and sequence; extension sync engine deduplicates IDs. Unit tests cover duplicate/reordered input. |
| SSE authorization failures | IMPLEMENTED | The endpoint requires an authenticated user and project access before returning the stream. Expired/invalid Bearer tokens are rejected by the common auth dependency; UI refresh handling differs by client as recorded in the authentication audit. |
| Redis fan-out mode | PARTIAL | `QAG_ENABLE_REDIS_FANOUT` selects a `RedisEventBroadcaster`, but `get_broadcaster()` constructs it on each call and the synchronous post-commit publisher does not initialize/use the Redis client. Do not assume multi-process live fan-out or replay from this optional mode. |

### Event names found in the contracts and emitting paths

- Planning/task lifecycle: `task.status_changed`, `task.next_selected`, `plan.revised`
- Agent and tool execution: `agent.assigned`, `agent.started`, `agent.finished`, `tool.started`, `tool.finished`, `agent.handoff`, `attempt.retry`
- Verification: `verification.started`, `verification.passed`, `verification.failed`
- Human approval and workspace changes: `approval.requested`, `approval.recorded`, `change.detected`
- No `evidence.submitted` or general `agent.progress` event exists in the canonical event schema.

`agent.finished` is an execution outcome and does not itself mean `TaskStatus.Verified`. The extension activity mapping now renders `completed_unverified` explicitly as **Completed (Unverified)**. Independent completion remains the server's `Verified` task status and verifier event.

## Principal files and routes

- `apps/api/events/routes.py` — `GET /api/v1/projects/{id}/events`, `GET /api/v1/projects/{id}/events/stream`, replay and SSE framing.
- `apps/api/bridge/routes.py` — agent registration, claim, status, evidence, finding, and execution bridge routes.
- `apps/api/routes/decision_engine.py` — plan/task listing, task detail, route, and autonomous execute routes.
- `core/project_state/event_log.py`, `core/project_state/database.py` — durable event IDs/sequences and post-commit fan-out.
- `core/decision_engine/state_machine.py`, `core/verification/evaluator.py` — task transition and independent verification event generation.
- `apps/web/src/lib/use-project-stream.ts`, `apps/web/src/components/QagWorkspaceApp.tsx` — dashboard stream and state reload.
- `packages/stream-client/src/index.ts` — shared reconnect/replay/deduplication behavior.
- `apps/extension/src/project-sync.ts`, `apps/extension/src/extension.ts` — extension event consumer and state refresh.
- `apps/extension/src/activity-help.ts` — extension interpretation of lifecycle outcomes.

## Automated evidence

- `.venv\Scripts\python.exe -m pytest tests\test_google_oauth.py tests\test_api_and_lifecycle.py apps\api\tests\test_phase2.py -q` — **18 passed**, including project isolation, lifecycle transitions, persisted event ordering/schema validation, and authenticated SSE replay.
- `npm test -w packages/stream-client` — **2 passed**, including reconnect/replay and duplicate/out-of-order sequence tests.
- `npm test -w apps/extension` — **37 passed**, including extension event deduplication and the unverified-completion distinction.
- `npm test -w apps/web` — **10 passed**. Existing UI tests exercise dashboard state and operations, but not a live SSE/browser connection to a backend.
- `npm run typecheck -w apps/extension` — passed.

No live dashboard-plus-extension execution was performed.
