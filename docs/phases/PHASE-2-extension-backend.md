# Phase 2: Extension, Backend, Event Log, and SSE

> A workspace connects, syncs changes idempotently, survives going offline, and resumes the event stream with no gaps.

Part of the [phase plan](README.md) · Contracts: [API](../contracts/API_CONTRACT.md) · [Event](../contracts/EVENT_CONTRACT.md) · [Task](../contracts/TASK_CONTRACT.md) · Diagrams: [database-er](../architecture/diagrams/database-er.svg) · [extension-backend-sync](../architecture/diagrams/extension-backend-sync.svg) · [event-flow](../architecture/diagrams/event-flow.svg)

---

## Objective

Build the foundation both clients depend on. The basic SSE stream with `Last-Event-ID` replay is **here, not in Phase 6**, because the extension needs it at connect time to show Synced or Offline/Stale.

## A. Repository, infrastructure, codegen

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P2-01 | Monorepo skeleton (only needed directories), lint, format, `.env.example`, license decision | M | G1 | Repo | MVP |
| P2-02 | CI: contract validation, codegen drift check, lint, unit tests | M | P2-01 | Green CI | MVP |
| P2-03 | Docker Compose: PostgreSQL; Redis only if the P1-19 ADR says so | S | P2-01 | `infrastructure/` | MVP |
| P2-04 | Wire codegen: Pydantic models, TypeScript types, API client generated from contracts | M | P1-03 | Generated packages | MVP |

## B. Backend ([BACKEND.md](../BACKEND.md))

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P2-05 | FastAPI skeleton under `/api/v1`; typed `ErrorResponse` (`code`, `message`, `details`, `request_id`, `timestamp`); structured logging | M | P2-01 | `apps/api` | MVP |
| P2-06 | Migrations for the 12 ER entities: Project (incl. `plan_version`), Requirement, Task (`version`, `current_attempt`, `rework_count`, `archived_at`), TaskDependency (composite PK), Attempt, Evidence (`checksum_sha256`, `verified_by_auditor`), Finding, ChangeRecord (`association_evidence`, `conflict_detected`), Decision, Approval, Event (**unique `(project_id, sequence)`**), AuditLog | L | P2-03, P2-04 | Alembic migrations | MVP |
| P2-07 | Request and response validation from generated models; test that served OpenAPI matches `openapi.yaml` | M | P2-05 | Drift test | MVP |
| P2-08 | Auth: `POST /auth/login`, `POST /auth/refresh`, short-lived revocable JWT | M | P2-05 | Auth module | MVP |
| P2-09 | Project-level authorization dependency on every `/projects/**` route | M | P2-08 | Authz | MVP |
| P2-10 | `Idempotency-Key` store and middleware for `POST /projects`, `/changes`, `/approvals`, `/chat`; replay returns the original result with `idempotent_replay: true` | M | P2-05 | Middleware | MVP |
| P2-11 | `POST /projects` and `GET /projects/{id}` (summary, phase, `plan_version`) | M | P2-09, P2-10 | Project API | MVP |
| P2-12 | `POST /projects/{id}/changes`: validate `SyncChangesRequest`, link `task_id` only via evidence (else `unassigned`), detect overlapping-scope conflicts, persist ChangeRecords, append `change.detected`; respond with `accepted_count`, `conflicts[]` | L | P2-10, P2-13 | Sync API | MVP |
| P2-13 | Event log: envelope builder (`id`, per-project `sequence`, `occurred_at`, `actor`, `schema_version`); **persist event atomically with the state change**; validate payload against `event.schema.json` before storing | L | P2-06 | `events/` module | MVP |
| P2-14 | `GET /projects/{id}/events/stream` (SSE): `Last-Event-ID` or `last_event_id` gap replay, then live | M | P2-13 | Stream endpoint | MVP |
| P2-15 | Project State Manager v1 with optimistic concurrency; stale writes return `409` | M | P2-06 | `core/project-state` | MVP |
| P2-16 | AuditLog writes for sensitive actions | S | P2-06 | Audit trail | MVP |
| P2-17 | Pytest suite: authz boundaries, idempotent replay, `409`, sequence has no gaps under concurrency, SSE resume, contract conformance to `openapi.yaml` | M | P2-10..P2-15 | Tests | MVP |

## C. Extension ([EXTENSION.md](../EXTENSION.md))

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P2-18 | Scaffold: activation, commands (connect, disconnect, open dashboard), short-lived JWT in SecretStorage | M | P2-01 | `apps/extension` | MVP |
| P2-19 | `workspace-monitor`: create, modify, delete, rename; debounce | M | P2-18 | Module | MVP |
| P2-20 | `git-monitor`: diff summaries, branch, commit metadata | M | P2-18 | Module | MVP |
| P2-21 | **Collection gate** (Permission Gate 1): ignore rules, secret scan, diff redaction, `upload_diff_mode`, explicit workspace scope | M | P2-19, P2-20 | Module and tests | MVP |
| P2-22 | `project-sync`: connect via `GET /projects/{id}`; SSE client (dedupe by `id`, advance `last_event_id`); batches with `batch_id` and `Idempotency-Key`; durable offline queue; backoff retry with the **same keys**; evict on ack; Offline/Stale status | L | P2-12, P2-14, P2-21 | Module | MVP |
| P2-23 | Extension tests: fixture workspace; both offline branches from the sync diagram (batch already committed before the drop, batch not yet processed); reordered and duplicate events; secrets never uploaded | M | P2-22 | Tests | MVP |
| P2-24 | Per-project data consent settings | S | P2-22 | Settings | MVP |

## D. Integration

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P2-25 | End-to-end demo of the full sync diagram: connect, edit, sync, go offline, retry, reconnect, replay | S | P2-22 | Demo script | MVP |

## Exit Criteria (G2)

- [x] Sync diagram scenario works end to end, including both offline branches (`apps/extension/src/__tests__/project-sync.test.ts`).
- [x] Retrying a committed batch returns `idempotent_replay: true` and creates no duplicates (`tests/test_api_and_lifecycle.py`, `tests/test_phase7_e2e.py`).
- [x] Every state change writes an event atomically; sequences have no gaps (`tests/test_contracts_and_events.py`, `tests/test_phase6_pipeline.py`).
- [x] SSE reconnect with `Last-Event-ID` replays missed events in order, then streams live (`tests/test_api_and_lifecycle.py`, `packages/stream-client`).
- [x] Stale task updates return `409` (`tests/test_api_and_lifecycle.py`, `tests/test_state_machine_and_rules.py`).
- [x] Cross-project access is rejected (tested in `tests/test_api_and_lifecycle.py`, `tests/test_phase7_e2e.py`).
- [x] Secrets and ignored paths never leave the workspace (`apps/extension/src/__tests__/collection-gate.test.ts`).
- [x] Served OpenAPI matches the contract; migrations apply from scratch (`tests/test_contracts_and_codegen.py`).

## Risks

| Risk | Mitigation |
|---|---|
| Event sequence gaps under concurrent writers | Allocate sequence inside the same transaction; concurrency tests |
| Large repos flood sync | Batching, debouncing, size limits, summaries |
| Contract and implementation drift | Generated models and OpenAPI drift test in CI |
