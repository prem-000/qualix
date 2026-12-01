# P1-05 Contract Gap Resolutions (Draft for Review)

> Proposed resolutions for Gaps **G-01 through G-08** from [TRACEABILITY.md](../phases/TRACEABILITY.md#4-contract-gaps-to-resolve-in-phase-1).
> **Status:** Draft for review prior to finalizing contract updates, updating docs/diagrams, and tagging v1.0.0/v1.1.0 (P1-06).

---

## Summary Table

| Gap | Current Repo State | Proposed Final Resolution | Files to Update (Pending Approval) |
|---|---|---|---|
| **G-01** | **Partially applied** in `task.schema.json`, `task-status-changed.schema.json`, and `TASK_CONTRACT.md` (`InProgress -> Ready` added). | Confirm `InProgress -> Ready` (retryable failure/timeout/cancel with new `Attempt` and `attempt.retry`) and `InProgress -> Blocked` (retries exhausted). Update `BACKEND.md#6` Mermaid diagram and `full-task-flow.svg` note; update `AGENTS.md#6` timeout outcome from `failed` to `timed_out`. | `docs/BACKEND.md`, `docs/AGENTS.md`, `docs/architecture/full-task-flow.svg` |
| **G-02** | **Open** (`openapi.yaml` still has 11 endpoints). | Add the MVP UI endpoints to `openapi.yaml` and `API_CONTRACT.md`: `GET /projects`, `POST /projects/{id}/plan`, `GET /projects/{id}/tasks`, `GET /projects/{id}/approvals`, `GET /projects/{id}/artifacts/{artifact_id}`, `GET /projects/{id}/events`, `PATCH /projects/{id}/settings`, `GET /projects/{id}/changes`, and `POST /auth/revoke`. | `packages/api-contracts/openapi.yaml`, `openapi.json`, new/updated `packages/api-contracts/schemas/*.schema.json`, `docs/Contracts/API_CONTRACT.md` |
| **G-03** | **Partially applied** in `project.schema.json`, `approval.schema.json`, and `approval-requested.schema.json` (`plan_approval`, `plan_rework`, `model_consent_granted` added). | Keep those 3 `action_type` enum values; also document `plan_status` and `PlanRevision` in `BACKEND.md#5`, `TASK_CONTRACT.md`, and `database-er.svg`. | `docs/BACKEND.md`, `docs/Contracts/TASK_CONTRACT.md`, `docs/architecture/database-er.svg` |
| **G-04** | **Decided in ADR** ([adr-p1-19-topology.md](../architecture/adr-p1-19-topology.md): PostgreSQL-only in Phase 2; Redis/worker deferred to Phase 4/6). | Mark Redis and separate worker as **Phase 4/6 Target** vs **Phase 2 MVP** in `deployment.svg` and `ARCHITECTURE.md` / `BACKEND.md`. | `docs/architecture/deployment.svg`, `docs/BACKEND.md`, `docs/ARCHITECTURE.md` |
| **G-05** | **Open** (docs and `event-flow.svg` still mention WebSocket). | Record ADR P1-18 confirming **SSE (`text/event-stream`)** as the sole event transport; remove `"or WebSocket"` / `"SSE / WS"` from `EVENTS.md`, `BACKEND.md`, `ARCHITECTURE.md`, `event-envelope.schema.json` description, and `event-flow.svg`. | `docs/EVENTS.md`, `docs/BACKEND.md`, `docs/ARCHITECTURE.md`, `packages/event-schemas/schemas/event-envelope.schema.json`, `docs/architecture/event-flow.svg` |
| **G-06** | **Partially applied** in `project.schema.json` (`plan_approved`, `attempt_retry`, `provider_selected` added to `Decision.kind`). | Confirm the 11-value `Decision.kind` enum (`plan_created`, `plan_revised`, `plan_approved`, `next_task_selected`, `task_assigned`, `verification_passed`, `rework_triggered`, `attempt_retry`, `provider_selected`, `conflict_reconciliation`, `escalation`) and document it in `TASK_CONTRACT.md`. | `docs/Contracts/TASK_CONTRACT.md` |
| **G-07** | **Already present** as optional `diff_ref` and `evidence_refs` in `approval-requested.schema.json`. | Add an `if`/`then` rule in `approval-requested.schema.json` requiring `diff_ref` when `action_type == "apply_patch"` (so patch review UIs always receive a diff reference), and align `EVENT_CONTRACT.md` wording (`diff_ref` + `evidence_refs`). | `packages/event-schemas/schemas/payloads/approval-requested.schema.json`, `docs/Contracts/EVENT_CONTRACT.md` |
| **G-08** | **Open** (`POST /projects/{id}/chat` requires `Idempotency-Key` with no state-version scope). | Scope chat idempotency to `(project_id, Idempotency-Key, last_sequence)` so a retry at the same project state replays safely, while a retry after state changes returns `409 Conflict` (`idempotency_mismatch`) or recomputes. Add `context_sequence` / `idempotent_replay` to `ChatResponse` or `409` to `openapi.yaml`. | `packages/api-contracts/schemas/chat.schema.json`, `packages/api-contracts/openapi.yaml`, `docs/Contracts/API_CONTRACT.md` |

---

## Additional Schema Hygiene Items Recommended Before P1-06 Freeze

1. **Add `required` keys inside `oneOf` branches** in `task.schema.json#/$defs/TaskTransition`, `task-status-changed.schema.json`, and `event.schema.json` to clear all 177 `@redocly/cli` `no-illogical-composition-keywords` warnings.
2. **Require `project_id`** in `evidence.schema.json`, `project.schema.json#/$defs/Approval`, and (nullable or required) `AuditLog` to match `database-er.svg` foreign keys.
3. **Add `422 ValidationError` responses** to `GET /projects/{id}/findings` and `GET /projects/{id}/events/stream` in `openapi.yaml`.
4. **Enforce `certainty == "verified_fact" => verified_by_auditor == true`** via `if`/`then` in `finding.schema.json`.
5. **Fix `scripts/codegen.py` TypeScript generation** (`ExecutionLimits` import and generic `EventEnvelope<TPayload>`) so `npm run build` and `npm run typecheck` pass in CI.
