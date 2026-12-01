# Traceability and Contract Gaps

> Maps contracts, diagrams, events, and endpoints to the tasks that build and test them, and lists gaps found while planning.

Part of the [phase plan](README.md). Diagram links assume `docs/architecture/diagrams/`; adjust if yours live elsewhere.

---

## 1. Contract Invariants to Tasks

| Invariant | Contract | Built in | Tested in |
|---|---|---|---|
| Agents never output `verified`; allowed statuses are fixed | [AGENT](../contracts/AGENT_CONTRACT.md#1-core-invariants) | P4-14 | P1-02, P1-11, P7-05, P7-20 |
| Agents get task-scoped context only | AGENT | P3-12 | P4-07, P7-11 |
| Agent claims stay `agent_reported_unverified` until audited | AGENT, [FINDING](../contracts/FINDING_CONTRACT.md#2-taxonomies) | P4-05, P4-18 | P7-05 |
| Content read by agents cannot change permissions, scope, tools, or limits | AGENT | P3-07, P4-04 | P7-12 |
| Task needs owner, scope, criteria | [TASK](../contracts/TASK_CONTRACT.md#1-task-contract-rules) | P3-03 | P1-02, P3-19 |
| `Verified` needs auditor and at least one evidence ref | TASK | P3-04, P4-18 | P1-02, P3-19, P7-05 |
| Optimistic concurrency; stale write returns `409` | TASK | P2-15 | P2-17, P7-02 |
| Soft history; retries create new Attempts | TASK | P2-06, P3-13 | P7-06 |
| Only evidence-backed change-to-task links; otherwise `unassigned` | TASK | P2-12, P4-15 | P1-13, P7-03 |
| Overlapping edits set `conflict_detected` and Block | TASK | P2-12, P3-17 | P7-03 |
| Diffs secret-scanned and minimized | TASK | P2-21 | P2-23, P7-11 |
| Event `id` unique; `sequence` monotonic per project | [EVENT](../contracts/EVENT_CONTRACT.md#1-core-guarantees) | P2-13 | P2-17, P6-15 |
| Gap-free resume via `Last-Event-ID` | EVENT | P2-14 | P2-17, P6-17, P7-08 |
| Real activity only; graph is a pure function of the log | EVENT | P6-06 | P6-14, P6-16 |
| Idempotent writes with `Idempotency-Key` | [API](../contracts/API_CONTRACT.md#1-cross-cutting-api-rules) | P2-10 | P7-09 |
| Typed errors; no secrets in responses | API | P2-05 | P2-17, P7-13 |
| `verified_fact` chat segments need record refs | API | P5-13 | P1-02, P5-15, P7-15 |
| `private_ide_chat_accessed` is always false | API | P5-13 | P1-02, P5-15 |
| Tool output validated before leaving the registry | FINDING | P4-04 | P4-07 |
| Proposed fixes require approval by default | FINDING | P4-06, P4-17 | P7-11 |
| Failed verification creates a Finding, emits `verification.failed`, moves to Rework | FINDING | P3-15 | P3-19, P7-04 |

## 2. Diagrams to Tasks

| Diagram | Defines | Built in | Verified in |
|---|---|---|---|
| [database-er](../architecture/diagrams/database-er.svg) | 12 entities and keys | P2-06 | P1-04, P2-17 |
| [extension-backend-sync](../architecture/diagrams/extension-backend-sync.svg) | Connect, SSE, batches, offline retry | P2-12, P2-14, P2-22 | P2-23, P2-25, P7-08 |
| [event-flow](../architecture/diagrams/event-flow.svg) | Persist, publish, replay, stream; client rules; graph reducer | P2-13, P2-14, P6-01, P6-06 | P6-03, P6-14, P7-14 |
| [full-task-flow](../architecture/diagrams/full-task-flow.svg) | Six-step lifecycle | Phases 2 to 4 | P4-25, P7-01 |
| [sandbox-trust-boundary](../architecture/diagrams/sandbox-trust-boundary.svg) | Four permission gates, trust zones | P2-21 (Gate 1), P2-09 and P4-06 (Gate 2), P4-04 (Gate 3), P4-01 (Gate 4) | P7-10, P7-11 |
| [deployment](../architecture/diagrams/deployment.svg) | Tiers, Redis, worker, artifact store | P2-03, P4-02, P4-03, P6-01 | P6-05, P7-16 |

## 3. Event Type Coverage Matrix

Each row must be complete before G6 (P6-03).

| Event type | Emitted by (task) | Timeline | Graph reducer |
|---|---|---|---|
| `plan.revised` | P3-05 | P5-08 | P6-06 |
| `task.status_changed` | P3-01, P3-18 | P5-08 | P6-06 |
| `task.next_selected` | P3-16 | P5-08 | P6-06 |
| `agent.assigned` | P3-12 | P5-08 | P6-06 |
| `agent.started` | P4-02, P4-19 | P5-08 | P6-06 |
| `agent.handoff` | P4-14, P4-19 | P5-08 | P6-06 |
| `agent.finished` | P3-13, P4-19 | P5-08 | P6-06 |
| `attempt.retry` | P3-12, P3-13 | P5-08 | P6-10 |
| `tool.started` | P4-04 | P5-08 | P6-06 |
| `tool.finished` | P4-04 | P5-08 | P6-06 |
| `verification.started` | P4-18 | P5-08 | P6-06 |
| `verification.passed` | P4-18 | P5-08 | P6-06 |
| `verification.failed` | P3-15, P4-18 | P5-08 | P6-10 |
| `change.detected` | P2-12 | P5-08 | P6-06 |
| `approval.requested` | P4-06 | P5-08 | P6-06 |
| `approval.recorded` | P3-18 | P5-08 | P6-06 |

## 4. Contract Gaps to Resolve in Phase 1

Found by comparing the contract documents, docs, and diagram text. The JSON Schemas and `openapi.yaml` were **not** available, so check each item against them first (task P1-04); some may already be handled there. Resolve all in P1-05.

| ID | Gap | Evidence | Why it matters | Suggested resolution |
|---|---|---|---|---|
| G-01 | **No legal transition for a failed, timed-out, or cancelled attempt.** The state table lets `InProgress` go only to `Verification` or `Blocked`, yet agents return `failed`, `timed_out`, `cancelled`, and the docs say retries create a new Attempt and emit `attempt.retry` | [TASK](../contracts/TASK_CONTRACT.md#2-task-state-machine), [AGENT](../contracts/AGENT_CONTRACT.md#5-failure-timeout-and-conflict-semantics), [AGENTS.md](../AGENTS.md#6-handling-failure) | Retries cannot be represented in the state machine; the supervisor has no rule to follow | Add `InProgress` to `Ready` for retryable failures (new Attempt, `current_attempt` up, `attempt.retry`), and `InProgress` to `Blocked` when retries are exhausted. Update TASK contract, ER notes, diagrams |
| G-02 | **API lacks endpoints the UIs need:** list projects, trigger or submit planning, plan approval, pending approvals and patch diffs, evidence artifacts, task list, event history for timeline and playback, settings, token revocation | [API](../contracts/API_CONTRACT.md#2-endpoints) vs [WEBSITE](../WEBSITE.md#3-views) and [EXTENSION](../EXTENSION.md#7-developer-approval) | Dashboard, quality center, settings, patch review, and playback cannot be built from the listed 11 endpoints | Decide the MVP subset; add to `openapi.yaml`; implement in P5-01 |
| G-03 | **No approval action type for plans.** Action types seen: `apply_patch`, `run_command`, `install_dependencies`, `network_access`, `model_consent_granted` | [sandbox-trust-boundary](../architecture/diagrams/sandbox-trust-boundary.svg) | P3-11 needs developers to approve generated plans | Add a plan-approval action type (and plan-rework) to `approval.schema.json` |
| G-04 | **Topology mismatch:** deployment diagram shows Redis and a separate execution worker as baseline; docs say Redis "when needed" | [deployment](../architecture/diagrams/deployment.svg), [ARCHITECTURE](../ARCHITECTURE.md#9-design-decisions-to-record-as-adrs) | Affects Phase 2 infra and Phase 6 fan-out | ADR P1-19; mark the diagram's MVP vs target components |
| G-05 | **Transport wording:** API contract fixes SSE; EVENTS.md and event-flow still say "SSE or WebSocket" | [API](../contracts/API_CONTRACT.md#2-endpoints), [EVENTS](../EVENTS.md#4-delivery-and-reliability) | Avoids building two transports | ADR P1-18: confirm SSE; update docs and diagram |
| G-06 | **`Decision.kind` coverage.** Only `next_task_selected`, `verification_passed`, `rework_triggered` appear | [TASK](../contracts/TASK_CONTRACT.md#3-next-task-selection-rules), [full-task-flow](../architecture/diagrams/full-task-flow.svg) | Plan approval, retry and escalation, conflict reconciliation, and provider selection also need recorded decisions | Confirm the enum covers them; add missing kinds |
| G-07 | **`approval.requested` payload must carry the diff reference and supporting evidence** (full-task-flow says "diff + supporting evidence") | [full-task-flow](../architecture/diagrams/full-task-flow.svg), [EVENT](../contracts/EVENT_CONTRACT.md#3-event-catalog-16-event-types) | Patch review UI depends on it | Verify `approval-requested.schema.json` includes `patch_ref` and `evidence_refs` |
| G-08 | **Chat requires `Idempotency-Key`.** Replaying a cached answer after project state changed would return stale content | [API](../contracts/API_CONTRACT.md#1-cross-cutting-api-rules) | Conflicts with "grounded in current records" | Scope keys to the question and state version, or limit replay to a short window |

Implementation note (not a contract gap): JSON Schema can require `evidence_refs` for `Verified` but cannot say **who** may set it. P3-04 enforces that with server authorization and a database constraint.

## 5. Endpoint Matrix

| Endpoint | Implemented in | Consumed by |
|---|---|---|
| `POST /auth/login`, `/auth/refresh` | P2-08 | P2-18, P5-03 |
| `POST /projects` | P2-11 | Extension, web |
| `GET /projects/{id}` | P2-11 | P2-22, P5-06 |
| `POST /projects/{id}/changes` | P2-12 | P2-22 |
| `GET /projects/{id}/plan` | P3-18 | P5-06, P5-16 |
| `GET /projects/{id}/tasks/{task_id}` | P3-18 | P5-07 |
| `POST /projects/{id}/approvals` | P3-18 | P5-11, P5-18 |
| `GET /projects/{id}/findings` | P3-18 | P5-09, P5-17 |
| `POST /projects/{id}/chat` | P5-13 | P5-14 |
| `GET /projects/{id}/events/stream` | P2-14 | P2-22, P5-05, P6-07 |
| Endpoints added for G-02 | P5-01 | Phase 5 views |

## 6. README Success Criteria to Evidence

| Success criterion | Evidence |
|---|---|
| Projects register and sync reliably | P2-25, P7-08, P7-09 |
| Changes link to tasks without unsupported assumptions | P1-13, P7-03 |
| Plan is consistent across extension and website | P5-19 |
| Dependencies prevent premature starts | P3-02, P3-19 |
| Completion needs criteria and evidence | P3-04, P7-05 |
| Failed verification gives a traceable rework path | P3-15, P7-04 |
| Only tasks with satisfied dependencies are selected | P3-16, P3-19 |
| Chat is grounded and cites evidence | P5-13, P5-15, P7-15 |
| Visualization never fabricates activity | P6-16, P7-14 |
| Untrusted code stays within the sandbox | P4-07, P7-10 |
| Developers can inspect and approve consequential changes | P4-06, P5-18, P7-11 |
