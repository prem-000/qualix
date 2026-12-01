# Backend API Contract

> OpenAPI 3.1.0 REST and Server-Sent Events contract serving both the IDE extension and the web application.

Derived from [BACKEND.md](../BACKEND.md), [ARCHITECTURE.md](../ARCHITECTURE.md), [WEBSITE.md](../WEBSITE.md), [EXTENSION.md](../EXTENSION.md), and [SECURITY.md](../SECURITY.md). See also: [Extension-to-Backend Sync](../architecture/extension-backend-sync.svg).

## Schema & OpenAPI Files

- [`packages/api-contracts/openapi.yaml`](../../packages/api-contracts/openapi.yaml)
- [`packages/api-contracts/openapi.json`](../../packages/api-contracts/openapi.json)
- [`packages/api-contracts/schemas/`](../../packages/api-contracts/schemas)

---

## 1. Cross-Cutting API Rules

1. **Versioned base path**: `/api/v1` (`info.version: "1.0.0"`).
2. **Authentication & authorization**: All `/projects/**` endpoints require `Authorization: Bearer <JWT>` and enforce server-side project-level authorization.
3. **Idempotent writes**: `POST /projects`, `POST /projects/{id}/changes`, `POST /projects/{id}/approvals`, and `POST /projects/{id}/chat` require the `Idempotency-Key` header (`syncWorkspaceChanges` also carries `batch_id`). Safe retries return the original result with `idempotent_replay: true` where applicable.
4. **Typed errors**: Non-2xx responses use `error-response.schema.json` (`code`, `message`, `details`, `request_id`, `timestamp`).
5. **No secrets exposed**: Backend credentials and model provider API keys are never returned in any endpoint response.

## 2. Endpoints

| Area | Method & Path | Request Schema | Success Response Schema |
|---|---|---|---|
| Auth | `POST /auth/login` | `auth.schema.json#/$defs/LoginRequest` | `200` `TokenResponse` |
| Auth | `POST /auth/refresh` | `auth.schema.json#/$defs/RefreshRequest` | `200` `TokenResponse` |
| Projects | `POST /projects` | `project.schema.json#/$defs/RegisterProjectRequest` | `201` / `200` `ProjectSummaryResponse` |
| Projects | `GET /projects/{id}` | — | `200` `ProjectSummaryResponse` |
| Sync | `POST /projects/{id}/changes` | `workspace-changes.schema.json#/$defs/SyncChangesRequest` | `200` `SyncChangesResponse` |
| Plan | `GET /projects/{id}/plan` | — | `200` `plan.schema.json` |
| Tasks | `GET /projects/{id}/tasks/{task_id}` | — | `200` `task-detail.schema.json` |
| Approvals | `POST /projects/{id}/approvals` | `approval.schema.json#/$defs/RecordApprovalRequest` | `201` / `200` `ApprovalResponse` |
| Findings | `GET /projects/{id}/findings` | Query filters (`severity`, `category`, `status`, `task_id`, `limit`, `cursor`) | `200` `findings-response.schema.json` |
| Chat | `POST /projects/{id}/chat` | `chat.schema.json#/$defs/ChatRequest` | `200` `ChatResponse` |
| Events | `GET /projects/{id}/events/stream` | `last_event_id` query / `Last-Event-ID` header | `200` `text/event-stream` (`event.schema.json`) |

## 3. Project Intelligence Chat Grounding Contract (`chat.schema.json`)

Per [BACKEND.md Section 8](../BACKEND.md#8-project-intelligence-chat) and [WEBSITE.md Section 3.2](../WEBSITE.md#32-project-intelligence-chat):
- `ChatResponse.segments` decomposes answers into structured statements, each explicitly labeled with `certainty`:
  - `verified_fact` *(schema enforces `record_refs.length >= 1`)*
  - `agent_reported_unverified`
  - `inference`
  - `recommendation`
- `ChatResponse.citations` links to concrete stored `task`, `change`, `finding`, `evidence`, `decision`, `requirement`, `plan`, or `approval` records.
- `ChatResponse.private_ide_chat_accessed` is constrained to `const: false` unless an explicitly consented integration replaces this boundary.
- `ChatResponse.context_sequence` records the project event sequence at the time the answer was generated; `ChatResponse.idempotent_replay` indicates whether the response was replayed from an `Idempotency-Key` cache (stale replays with incompatible context return `409 Conflict`).
