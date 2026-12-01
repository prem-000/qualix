# Cross-Platform Synchronization Hardening Report

## Scope

This report covers the four requested hardening fixes in the existing FastAPI, PostgreSQL, SSE, and shared API-contract architecture. No deployment, publishing, Google Cloud credential changes, or live Google authentication was performed.

## Fix status

| Fix | Classification | Implementation and evidence |
|---|---|---|
| Dashboard access-token refresh and expired-session handling | **AUTOMATED_TESTED** | The web client stores access and refresh tokens in per-tab `sessionStorage`, rotates both on `/auth/refresh`, shares concurrent refreshes, and clears both tokens and notifies the app when refresh is unavailable or rejected. See `apps/web/src/lib/api.ts` and `apps/web/src/components/QagWorkspaceApp.tsx`. Regression coverage in `apps/web/src/__tests__/api.test.ts` verifies rotation, refresh rejection, concurrent requests using one refresh, and missing-refresh-token cleanup. |
| Extension SSE reconnection, backoff, and disposal | **AUTOMATED_TESTED** | `ProjectSyncEngine` reconnects using its persisted `Last-Event-ID` cursor with capped exponential backoff. Disposal aborts active reads, clears the retry timer, and resolves a pending retry wait so the reconnect loop exits. See `apps/extension/src/project-sync.ts`; tests in `apps/extension/src/__tests__/project-sync.test.ts` verify replay, backoff, and no retry after disposal. |
| Dashboard sequence-gap detection and authoritative recovery | **AUTOMATED_TESTED** | Missing sequences are fetched from the project event history and ingested through `QagStreamClient` ordering/deduplication. If history retrieval fails, polling continues while a gap remains; after recovery, the hook invokes the authoritative project-state refresh. See `apps/web/src/lib/use-project-stream.ts`; tests in `apps/web/src/__tests__/use-project-stream.test.tsx` cover normal replay and recovery after a failed history request. |
| Evidence-submission event emission | **AUTOMATED_TESTED** | The agent bridge persists the evidence and appends `evidence.submitted` in the same transaction; the session factory broadcasts pending events only after commit. The route passes the event's string value into the canonical event validator. Generated Python contracts now import `ExecutionLimits` and include the evidence event in the core event enum. See `apps/api/bridge/routes.py`, `core/project_state/event_log.py`, `core/project_state/database.py`, `scripts/codegen.py`, and `core/contracts/generated.py`. `tests/test_universal_agent_bridge.py` verifies the live project queue receives the event and the evidence row exists. |

## Automated validation

- Backend: `python -m pytest -q` — **260 passed, 1 skipped**.
  - The command used the local Python package sources for `event-schemas`, `shared-types`, and `api-contracts` through `PYTHONPATH`.
- Extension: **39 passed** across 9 test files.
- Dashboard: **16 passed** across 5 test files.
- Stream client: **2 passed**.
- Other npm workspace tests: agent visualization **4 passed**.
- Typechecks: `npm run typecheck` — **passed** for all workspaces.
- Generated contract drift:
  - `python scripts/codegen.py --check` — **zero drift; 10 generated files checked**.
  - `python scripts/codegen_models.py --check` — **up to date**.

The full npm workspace test run passed (61 tests across 16 test files). Focused regression runs for dashboard auth/gap recovery, extension reconnect/disposal, and stream-client tests also passed.

## Verification limits

These results are automated, not live verification. The web dashboard and VS Code extension were not simultaneously signed into Google or observed against a running QUALIX backend. No claim is made about live OAuth, multi-client SSE timing, or production behavior.
