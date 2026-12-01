# Phase 7 Validation & Release Readiness Report

## 1. License & Dependency Review (P7-23)

- **Repository License:** `Apache-2.0` (see [LICENSE](../../LICENSE)).
- **Core Python Dependencies:** FastAPI, Pydantic v2, SQLAlchemy, Alembic, PyJWT, PyYAML, httpx/httpx2, uvicorn, pytest — all permissive OSI-approved licenses (MIT / BSD / Apache-2.0 / PSF).
- **Core TypeScript Dependencies:** TypeScript (Apache-2.0), Vitest (MIT), ESLint (MIT), Prettier (MIT).

## 2. Release & Community Hygiene (P7-24)

- Added [CODE_OF_CONDUCT.md](../../CODE_OF_CONDUCT.md) (Contributor Covenant v2.1).
- Replaced placeholder security contact in [SECURITY.md](../SECURITY.md) with `security@qag.dev`.

## 3. Verified MVP Capabilities

- **Contracts & Codegen (G1):** Draft 2020-12 schema validation, OpenAPI 3.1.0 parity, and zero-drift Python + TypeScript codegen (`scripts/codegen.py --check`, `scripts/codegen_models.py --check`).
- **Extension, Backend, Event Log & SSE (G2):** JWT auth + refresh + revocation, project-level authorization, idempotent POSTs, gap-free per-project event sequences, SSE `Last-Event-ID` replay, VS Code extension monitors, Permission Gate 1 secret redaction, and durable offline queue (`apps/api/tests/test_phase2.py`, extension tests).
- **Decision Engine & Walking Skeleton (G3, G4):** State machine with optimistic concurrency (`409`), scope-overlap conflict detection (`P7-03`), G-01 retry/timeout/cancel paths (`P7-06`), evidence-backed verification gate (`P7-05`), and repeatable 6-step walking skeleton (`tests/test_phase7_e2e.py`).
- **Website, Grounded Chat & Cross-Client Parity (G5):** Next.js web workspace (`apps/web`), `POST /api/v1/projects/{id}/chat` with server-side `verified_fact` record-ref enforcement (`P7-15`), prompt-injection delimiter isolation (`P7-12`), extension UI webviews/diagnostics, and cross-client parity (`tests/test_phase5_parity.py`, `apps/web` Vitest + axe-core).
- **Event Pipeline Hardening & Live Graph (G6):** `EventBroadcaster` with bounded queues and coalescing, `@qag/stream-client` deduplication/out-of-order buffering/reconnect, and `@qag/agent-visualization` pure 16-event graph reducer + timeline + `prefers-reduced-motion` support (`tests/test_phase6_pipeline.py`, JS/TS Vitest suites).
- **End-to-End Validation & Conformance (G7):** `tests/test_phase7_e2e.py` covers `P7-01..P7-20` (repeatable walking skeleton, concurrent updates & `StaleVersionError`, scope conflict detection, G-01 retry/block & interrupted SQLite recovery, offline batch sync + `Last-Event-ID` resume, prompt-injection isolation, grounded chat audit, throughput/cost budget, and `openapi.yaml` conformance + malformed payload fuzzing).

## 4. Known Limitations & Environment Notes

- **Live Docker & External Providers:** Sandbox Gate 4 policy and subprocess isolation tests pass; `test_live_docker_sandbox_controls_when_daemon_running` skips when the local Docker daemon is stopped. Model routing is verified offline with `MockModelProvider` and SQLite; live Gemini API and PostgreSQL require environment credentials/services.
- **Contract Fixtures Environment:** `tests/contracts/test_contract_fixtures.py` requires the `jsonschema` package to be installed in the Python environment.
- **Redis Pub/Sub:** Deferred per ADR P1-19; `InMemoryEventBroadcaster` implements `EventFanOutBackend` for single-instance MVP (`RedisEventBroadcaster` stubbed behind the same interface).

## 5. MVP Review Decision (P7-26)

- **Decision:** **MVP Ready (Conditional on target environment config)** — all MVP gates (`G1`–`G7`) are implemented and verified with automated tests; post-MVP items remain gated behind `G7` as listed in `PHASE-7-validation.md`.
