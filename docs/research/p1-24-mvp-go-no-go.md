# P1-24: MVP Slice Definition & Phase 1 Go / No-Go Review

- **Date:** 2026-11-29
- **Status:** **Conditional GO** (Technical & Contract Foundations Verified; 3 Explicit Carry-Over Items Tracked)
- **Related:** [PHASE-1-validation.md](../phases/PHASE-1-validation.md), [walking_skeleton](../../core/walking_skeleton/runner.py)

## 1. MVP Slice (The 6 Walking-Skeleton Steps)

1. **Workspace Sync:** IDE extension debounces, filters (`CollectionGate`), redacts secrets, and syncs `ChangeRecord`s via `POST /projects/{id}/changes`.
2. **Task & Plan Setup:** Developer-authored or LLM-generated plan validated against `plan.schema.json` and `task.schema.json` (`Planned` → `Ready`).
3. **Assignment & Supervision:** Scheduler assigns `Task` (`Ready` → `Assigned` → `InProgress`) and builds `AgentInput` with `ExecutionLimits` and `AgentPermissions`.
4. **Sandboxed Tool Execution:** `ExecutionWorker` runs deterministic tools (Pytest / Vitest / Playwright) inside Gate 4 sandbox (`--network none`), storing SHA-256 artifacts in `ProtectedArtifactStore`.
5. **Two-Stage Verification & Audit:** Specialist emits `completed_unverified` `AgentOutput`; `VerificationEngine` + `EvidenceAuditor` validate criteria and set `Verified` (with `evidence_refs`) or `Rework` (with `Finding`s).
6. **Event Stream & Grounded UI:** Every transition appends a sequenced `ProjectEvent` streamed over SSE (`GET /projects/{id}/events/stream`) with `Last-Event-ID` replay.

## 2. G1 Exit Criteria Checklist

| Criterion | Status | Evidence / Notes |
|---|---|---|
| All 38 schemas validate (Draft 2020-12, `$ref`, strict lint, OpenAPI 3.1.0) | **PASS** | `validate_schemas.py` & `validate_contracts.py` pass (38 schemas) |
| All 9 negative invariants + fixture coverage (170 tests) | **PASS** | `pytest -q tests/contracts/` → 170 passed |
| Codegen pipeline (Pydantic v2 + TS types + OpenAPI client) | **PASS** | `codegen.py --check`, `codegen_models.py --check`, `npm run build` on 3 TS packages pass |
| Cross-consistency audit & Gaps G-01 to G-08 resolved | **PASS** | Schemas, OpenAPI, and docs updated ([p1-05-gap-resolutions-draft.md](p1-05-gap-resolutions-draft.md)) |
| Contract freeze & CI version-bump guard | **PASS** | [check_version_guard.py](../../scripts/contracts/check_version_guard.py) + [.github/workflows/contracts.yml](../../.github/workflows/contracts.yml) |
| Technical spikes P1-07 through P1-13 | **PASS** | All 7 spike reports written; P1-08 decided workspace-only integration for MVP |
| Sandbox Gate 4 controls | **PARTIAL** | 5/6 unit/policy tests pass; live Docker container test skipped locally (Docker daemon not running on host — run in Linux CI) |
| Competitive matrix & core tools adoption checklist | **PASS** | [comparison.md](comparison.md), [core-tools-adoption.md](../integrations/core-tools-adoption.md) |
| Developer interviews (P1-16) | **OPEN (Human)** | Protocol ready ([p1-16-developer-interviews.md](p1-16-developer-interviews.md)); requires human interviews |
| ADRs P1-03, P1-17 through P1-23 | **PASS** | All 8 ADRs recorded under `docs/architecture/` |
| OpenAPI vs `apps/api` route parity | **PASS** | `test_served_fastapi_paths_cover_phase2_and_phase3_openapi` passes across all Phase 2/3 & G-02 endpoints |

## 3. Decision

**GO** to proceed with Phase 4/5/6 work, tracking two remaining operational items:
1. Running `test_live_docker_sandbox_controls_when_daemon_running` in CI/Linux with Docker Engine active.
2. Completing P1-16 human developer interviews in parallel.
