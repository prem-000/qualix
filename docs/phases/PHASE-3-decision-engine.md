# Phase 3: Central Decision Engine

> A project moves through the task lifecycle on stored state, with the rules enforced on the server.

Part of the [phase plan](README.md) · Contracts: [Task](../contracts/TASK_CONTRACT.md) · [Agent](../contracts/AGENT_CONTRACT.md) · [Finding](../contracts/FINDING_CONTRACT.md) · Diagram: [full-task-flow](../architecture/diagrams/full-task-flow.svg) steps 1, 2, 5, 6 · Docs: [Architecture](../ARCHITECTURE.md#4-central-decision-engine)

---

## Objective

Build the logic that owns the plan. Keep rules deterministic and testable without a model; use the model only where judgment is needed (understanding, planning, decomposition).

## A. Rules and state (deterministic, build first)

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P3-01 | Task state machine from the [transition table](../contracts/TASK_CONTRACT.md#2-task-state-machine), including the resolution of gap **G-01** (failed, timed-out, cancelled attempts); reject illegal transitions | M | G2 | Module and tests | MVP |
| P3-02 | Dependency graph: cycle detection; readiness when all `depends_on` are `Verified` | M | P3-01 | Module | MVP |
| P3-03 | Planning-field rules: owner, non-empty scope, non-empty acceptance criteria before leaving `Planned` | S | P3-01 | Validation | MVP |
| P3-04 | **Verified guard:** only the verification engine may set it, only with `evidence_refs` of at least 1. Enforce by server authorization plus a database constraint (JSON Schema alone cannot enforce "who") | S | P3-01 | Guard and tests | MVP |
| P3-05 | Plan versioning: `plan_version`, revision records, `plan.revised` events; no silent edits | M | P3-01 | Revision history | MVP |

## B. Model access

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P3-06 | Provider abstraction in `core/model-router` with one provider; **consent check** (`model_consent_granted`); usage and cost logging | M | G2 | Router v1 | MVP |
| P3-07 | Prompt hygiene: separate system instructions from untrusted project content; validate all model output against schemas | M | P3-06 | Shared utilities | MVP |

## C. Understanding and planning

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P3-08 | Project Understanding Engine v1 from stored requirements, docs, and workspace structure | M | P3-06 | Context builder | MVP |
| P3-09 | Master Planner: requirements to tasks (owner, scope, criteria, dependencies) that validate against task and plan schemas; invalid output retried or surfaced | L | P3-05, P3-07, P3-08 | Planner | MVP |
| P3-10 | Task Decomposition Engine | M | P3-09 | Decomposer | MVP |
| P3-11 | Developer review before a generated plan becomes active (needs gap **G-03**: approval action type for plans) | M | P3-09 | Plan approval | MVP |

## D. Scheduling, supervision, evaluation

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P3-12 | Scheduler: create the Attempt, build the task-scoped `AgentInput` (scope, criteria, `allowed_tools`, permissions defaulting to no network and no installs, limits, `rework_context` on retry); emit `agent.assigned` | M | P3-02 | Scheduler | MVP |
| P3-13 | Execution Supervisor: map `AgentOutput.status` to transitions (`completed_unverified` to Verification; `blocked` and `conflict_detected` to Blocked; `failed`, `timed_out`, `cancelled` per G-01); enforce timeouts and tool-call budgets; record `tool_calls_used` and `failure_reason` | M | P3-12 | Supervisor | MVP |
| P3-14 | Completion Evaluator: check each acceptance criterion against immutable Evidence; pass or fail with reasons | L | P3-04 | Evaluator | MVP |
| P3-15 | Failure path: persisted Finding (certainty `verified_fact` only when auditor-confirmed), `rework_triggered` Decision, `rework_count` increment, `verification.failed`, back to Ready | M | P3-14 | Rework flow | MVP |
| P3-16 | Next-Step Engine: filter by Verified dependencies; exclude Blocked and active tasks; rank by priority (critical to low), unblock value, rework urgency; record `next_task_selected` Decision; emit `task.next_selected` | M | P3-02, P3-12 | Selector | MVP |
| P3-17 | Scope-overlap check between concurrently active tasks (basic); full reconciliation workflow | M | P3-16 | Conflict check | Basic MVP, reconciliation Later |

## E. API and tests

| ID | Task | Size | Depends on | Output | MVP |
|---|---|---|---|---|---|
| P3-18 | `GET /plan`, `GET /tasks/{task_id}`, `POST /approvals` (idempotent), `GET /findings` with filters (`severity`, `category`, `status`, `task_id`, `limit`, `cursor`); emit `task.status_changed` on every transition | M | P3-01, P3-16 | API | MVP |
| P3-19 | Lifecycle test: Planned to Verified using stored state and a fake agent; plus failure, timeout, and blocked paths | M | P3-13..P3-16 | Test | MVP |

## Exit Criteria (G3)

- [x] A task goes Planned to Verified in an automated test using stored state.
- [x] Illegal transitions are rejected; stale versions return `409`.
- [x] A task with unsatisfied dependencies is never selected.
- [x] An evidence-free claim cannot produce `Verified` (API and database layers).
- [x] Failed, timed-out, and cancelled attempts have a defined, tested path (G-01 resolved).
- [x] Failed verification creates a Finding, a Decision, and a rework path.
- [x] Generated plans are schema-valid and require developer approval.
- [x] Every decision records its rationale and emits an event.
- [x] Model usage and cost are logged; consent is enforced (tested with `MockModelProvider`; live Gemini & PostgreSQL execution pending external environment config).

## Risks

| Risk | Mitigation |
|---|---|
| Planner output vague or invalid | Schema validation; approval; allow developer-authored plans |
| Criteria cannot be machine-verified | Require checkable criteria; flag unverifiable ones for manual review |
| Engine turns into an opaque model call | Deterministic rules; log rationale for every decision |
