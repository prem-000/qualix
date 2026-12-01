# P1-04 Cross-Consistency Audit

> Audit of JSON Schemas (`packages/`), OpenAPI 3.1.0 (`openapi.yaml`), contract docs (`docs/Contracts/`), system docs (`docs/*.md`), and the six architecture SVGs (`docs/architecture/*.svg`).

---

## 1. ER Diagram (`database-er.svg`) vs. Schemas vs. `BACKEND.md#5`

| Entity | Mismatch / Observation | Severity |
|---|---|---|
| **Project** | Concurrent edits added `plan_status` (`draft \| pending_approval \| active \| rework_requested`) to `packages/shared-types/schemas/project.schema.json` and `plan.schema.json`, but `database-er.svg` (`PROJECT` table) and `BACKEND.md#5` do not include `plan_status`. | Medium |
| **PlanRevision** | Concurrent edits added `PlanRevision` to `project.schema.json` and `revisions[]` to `plan.schema.json`. Neither `database-er.svg` (12 entities) nor `BACKEND.md#5` lists a `PLAN_REVISION` entity/table. | Medium |
| **Task** | `task.schema.json` defines `description`, `phase`, `requirement_refs`, `rework_reason`, `blocked_reason`, and `evidence_refs`, which are omitted from the `TASK` entity box in `database-er.svg` and `BACKEND.md#5` (`TASK_REQUIREMENT` join table is also absent from `database-er.svg`, shown only as a `shapes` relationship). | Low |
| **Attempt** | `common.schema.json#/$defs/AttemptOutcome` includes `"verified"`, whereas `AGENT_CONTRACT.md` and `agent-output.schema.json` forbid `"verified"` on agent output. Clarify that `Attempt.outcome` may only be promoted to `"verified"` by the Verification Engine (or keep `Attempt` execution-only and track verification on `Task`/`Evidence`). | Low |
| **ChangeRecord** | `change-record.schema.json` includes `previous_path`, `diff_summary`, `branch`, and `commit_sha`, omitted from `database-er.svg` `CHANGE_RECORD`. Also, schema has no `if/then` preventing `task_id: null` with non-`unassigned` `association_evidence` or requiring `previous_path` when `change_type: "renamed"`. | Low |
| **Evidence / Approval / AuditLog** | `database-er.svg` shows `project_id` as a non-null `FK` on `EVIDENCE`, `APPROVAL`, and `AUDIT_LOG`, while `evidence.schema.json` and `project.schema.json` (`Approval`, `AuditLog`) leave `project_id` optional (not in `required`). | Medium |
| **Finding** | `finding.schema.json` allows `certainty: "verified_fact"` without requiring `verified_by_auditor: true` (no `if/then` constraint). | Low |
| **Event** | `BACKEND.md#5` lists `Event.created_at`, whereas `database-er.svg`, `EVENTS.md`, `EVENT_CONTRACT.md`, and `event-envelope.schema.json` all use `occurred_at`. | Medium |

---

## 2. Events (16 Types) vs. `EVENTS.md`, `EVENT_CONTRACT.md`, and `event-flow.svg`

- **Event type parity:** All 16 canonical event types match 1-to-1 across `event-envelope.schema.json`, `event.schema.json`, `EVENT_CONTRACT.md`, `event-flow.svg`, and `EVENTS.md` (where `approval.requested` / `approval.recorded` share one table row).
- **Transport wording mismatch (G-05):** `openapi.yaml` and `API_CONTRACT.md` fix SSE (`text/event-stream`), while `event-envelope.schema.json` description, `EVENTS.md#4`, `BACKEND.md#2` & `#4`, `ARCHITECTURE.md#7` & `#9`, and `event-flow.svg` still say `SSE or WebSocket` / `SSE / WS`.
- **`task.next_selected` nullability:** `EVENT_CONTRACT.md` and `event.schema.json` allow `task_id: string | null` on `task.next_selected`, whereas `task-next-selected.schema.json` requires non-null `selected_task_id`.
- **`oneOf` branch `required` omission:** `event.schema.json` (`oneOf`), `task.schema.json` (`TaskTransition`), and `task-status-changed.schema.json` (`oneOf`) omit `required` inside each branch, producing 177 `@redocly/cli` `no-illogical-composition-keywords` warnings.
- **`event-envelope.schema.json#/properties/payload`:** Intentionally omits `additionalProperties: false` so `event.schema.json` `allOf` + `oneOf` payload schemas can add properties.

---

## 3. Agent Identifiers vs. `AGENTS.md` and `AGENT_CONTRACT.md`

- **19 Agent IDs:** All 9 core agents (`AGENTS.md#2`) and 10 Design Intelligence Team agents (`AGENTS.md#3`) match `common.schema.json#/$defs/AgentIdentifier` and `AGENT_CONTRACT.md#2` 1-to-1.
- **Timeout status mismatch:** `AGENTS.md#6` (`Handling Failure` table) states timeouts `"mark attempt failed"`, whereas `AGENT_CONTRACT.md#5`, `common.schema.json` (`AttemptOutcome`), and `agent-output.schema.json` (`status`) specify `timed_out`.
- **Tool naming convention:** `common.schema.json` examples use dotted registry names (`fs.read`, `test.pytest`, `scan.semgrep`), while `normalized-finding.schema.json` uses short tool names (`semgrep`, `pytest`, `vitest`, `playwright`, `trivy`, `axe-core`) in `tool`. Both match `ToolName` (`^[a-z][a-z0-9_.-]*$`), but the distinction between registry `tool_name` and finding `tool` should be documented.

---

## 4. Endpoints (`openapi.yaml`) vs. `WEBSITE.md` and `EXTENSION.md` (G-02)

`openapi.yaml` currently defines 11 endpoints under `/api/v1`. Comparing against `WEBSITE.md#3`–`#4`, `EXTENSION.md#3`–`#8`, `PHASE-3`, and `PHASE-5` identifies 8 missing endpoint capabilities:

| Missing Capability | Consumed By | Gap Reference |
|---|---|---|
| `GET /projects` (list connected projects) | `WEBSITE.md#3.1` Project Dashboard, `EXTENSION.md` project switcher | G-02 |
| `POST /projects/{id}/plan` (trigger planner or submit plan) | `PHASE-3` P3-09 / P3-11 | G-02 |
| `GET /projects/{id}/tasks` (filtered task list) | `WEBSITE.md#3.1` Dashboard, `TRACEABILITY.md` G-02 | G-02 |
| `GET /projects/{id}/approvals` (list pending/past approvals) | `EXTENSION.md#7`, `WEBSITE.md` approval UI | G-02 |
| `GET /projects/{id}/artifacts/{artifact_id}` (patch diffs & evidence artifacts) | `EXTENSION.md#7` Patch Review, `WEBSITE.md#3.4` Quality Center | G-02 |
| `GET /projects/{id}/events` (paginated event history) | `WEBSITE.md#3.3` Timeline, `WEBSITE.md#4` polling fallback, `PHASE-6` P6-12 | G-02 |
| `GET` / `PATCH /projects/{id}/settings` | `WEBSITE.md#3.6` Settings, `EXTENSION.md` consent settings (P2-24) | G-02 |
| `POST /auth/logout` or `/auth/revoke` (token revocation) | `EXTENSION.md#8`, `SECURITY.md#2` | G-02 |
| `GET /projects/{id}/changes` (list recent/unassigned changes) | `WEBSITE.md#3.1` Dashboard ("Recent changes and decisions") | G-02 |

Additionally, in `openapi.yaml`:
- `GET /projects/{id}/findings` and `GET /projects/{id}/events/stream` lack a `422` (`ValidationError`) response entry for invalid query parameters.
- `POST /projects/{id}/chat` requires `Idempotency-Key` without scoping to state version or documenting `409` / stale-answer handling (G-08).

---

## 5. Additional Codebase Consistency Observations

- **`core/contracts/__init__.py` broken imports:** Existing code in `core/artifact_store/store.py` (`ENTITY_ID_PATTERN`), `core/approvals/gate.py` (`ApprovalActionType`), and `tests/test_contracts_and_events.py` (`default_validator`) fails at collection time because `core/contracts/__init__.py` was switched to export only from `core/contracts/generated.py` and `core/contracts/schema_validator.py`.
- **Diagram path convention:** `docs/phases/*.md` links to `../architecture/diagrams/*.svg`, whereas the SVG files actually live in `docs/architecture/*.svg`.
