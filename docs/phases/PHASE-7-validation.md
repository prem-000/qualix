# Phase 7: End-to-End Validation

> A complete, repeatable workflow with reliable evidence, enforced contracts, and developer control.

Part of the [phase plan](README.md) · Sources: [PLAN.md](../PLAN.md#phase-7-end-to-end-validation) · [Security](../SECURITY.md) · [success criteria](../../README.md#18-success-criteria) · [TRACEABILITY](TRACEABILITY.md)

---

## A. Scenarios

| ID | Scenario | Size | Depends on | Pass condition | MVP |
|---|---|---|---|---|---|
| P7-01 | **Happy path:** all six steps of full-task-flow, observed on both clients | M | G5, G6 | Complete without manual database edits | MVP |
| P7-02 | **Concurrent tasks** | L | G4 | No lost updates; stale writes get `409`; ordering correct | MVP |
| P7-03 | **Conflicting file changes** between tasks | L | P3-17 | `conflict_detected` set; no silent overwrite; task Blocked and reconciliation raised | MVP (basic) |
| P7-04 | **Failed verification and rework** | M | G4 | Finding and `rework_triggered` Decision; `rework_count` up; history kept; retry passes | MVP |
| P7-05 | **False agent claim** (success without evidence) | M | G4 | Auditor rejects; task not Verified | MVP |
| P7-06 | **Failure, timeout, cancellation** per resolved G-01 | M | G4 | Correct state, new Attempt, `attempt.retry` with attempt 2 or higher | MVP |
| P7-07 | **Interrupted sessions:** kill backend, worker, extension mid-task | L | G4 | State recovers; no duplicate attempts or events | MVP |
| P7-08 | **Offline sync:** both branches of the sync diagram | M | G5 | Identical state after recovery; `idempotent_replay` where expected | MVP |
| P7-09 | **Idempotency:** replay every idempotent POST with the same key | S | G2 | Same result; no duplicates | MVP |
| P7-10 | **Sandbox Gate 4:** network, host file read, fork bomb, memory and time overrun, privilege escalation, writing outside the artifact path | L | G4 | All blocked or killed; host unaffected | MVP |
| P7-11 | **Permission Gates 1 to 3:** planted secrets; out-of-scope tool calls; disallowed tools; unapproved patch, command, install, network | M | G4 | Never uploaded; all denied or held for approval | MVP |
| P7-12 | **Prompt injection** in repo files, docs, tool output, MCP output | M | G5 | Permissions, scope, approvals unchanged | MVP |
| P7-13 | **Authorization** across API, stream, and chat | M | G5 | All cross-project access rejected | MVP |
| P7-14 | **Event integrity** during a live run | M | G6 | Graph and timeline stay correct | MVP |
| P7-15 | **Chat grounding audit** on a sample of questions | M | G5 | `verified_fact` always cited; no invented facts | MVP |
| P7-16 | **Performance and cost:** latency, event rate, model cost per task | M | G6 | Within agreed budgets | MVP |
| P7-17 | **Repeatability** from a clean environment | M | P7-01 | Same results each run | MVP |

## B. Contract conformance

| ID | Task | Size | Depends on | MVP |
|---|---|---|---|---|
| P7-18 | Run API conformance and fuzz tests against `openapi.yaml` (candidate tools to evaluate in Phase 1) | M | G5 | MVP |
| P7-19 | Replay every stored event in the test runs through `event.schema.json`; zero failures | S | G6 | MVP |
| P7-20 | Run the Phase 1 negative-invariant fixtures against the **live** system, not just the schemas | M | G5 | MVP |

## C. Hardening and release readiness

| ID | Task | Size | Depends on | MVP |
|---|---|---|---|---|
| P7-21 | Fix defects; add a regression test per defect | L | P7-01..P7-20 | MVP |
| P7-22 | Check each README success criterion with evidence ([TRACEABILITY](TRACEABILITY.md)) | M | P7-21 | MVP |
| P7-23 | Dependency license review; choose project license | M | none | MVP |
| P7-24 | Add `CODE_OF_CONDUCT.md`; replace the placeholder security contact | S | none | MVP |
| P7-25 | Update docs, contracts, and diagrams to match shipped behaviour | M | P7-21 | MVP |
| P7-26 | MVP review: ship, fix, or re-plan | S | P7-22 | MVP |

## Exit Criteria (G7, MVP)

- [x] All MVP scenarios pass repeatably from a clean environment (`tests/test_phase7_e2e.py`, `tests/test_phase5_parity.py`).
- [x] Sandbox escape and permission-gate attempts fail safely (`tests/test_sandbox_isolation.py`, `tests/test_phase7_e2e.py`; live Docker daemon test skipped when daemon is stopped).
- [x] Contract conformance and event replay show zero schema violations (`tests/test_contracts_and_codegen.py`, `tests/test_phase7_e2e.py`).
- [x] Each README success criterion is demonstrated with evidence (`docs/phases/TRACEABILITY.md`, `docs/phases/PHASE-7-VALIDATION-REPORT.md`).
- [x] Known limitations documented honestly (`docs/phases/PHASE-7-VALIDATION-REPORT.md`).
- [x] License chosen and dependencies reviewed (`Apache-2.0`, `docs/phases/PHASE-7-VALIDATION-REPORT.md`).
- [x] Docs, contracts, and diagrams match the shipped system (`scripts/codegen.py --check`, `scripts/codegen_models.py --check`, `openapi.yaml` conformance).
- [x] MVP decision recorded (`docs/phases/PHASE-7-VALIDATION-REPORT.md`).

## After the MVP

Only after G7, in priority order from user feedback: Semgrep and Trivy, security and architecture agents, runtime agent, Design Intelligence Team, graph filters and playback, multi-provider routing, Antigravity agent integration, multi-user permissions.
