# QUALIX Clean-Environment Acceptance Test Report

**Date:** 2026-12-01  
**Environment:** Windows 11, Python 3.11 (`.venv`), Node/Vitest, temporary isolated SQLite DB per test, live FastAPI (`127.0.0.1:8000`) for health & MCP auth probe.

## 1. Execution Matrix (18-Step Acceptance Workflow)

| Step | Workflow Item | Verification Type | Status | Evidence |
| --- | --- | --- | --- | --- |
| 1 | Register / authenticate user | Automated (`TestClient`) | **Passed** | `tests/test_m8_end_to_end.py` (`auth_headers` -> `POST /api/v1/auth/login`) |
| 2 | Connect workspace / create project | Automated (`TestClient`) | **Passed** | `POST /api/v1/projects` -> `201 Created` |
| 3 | Load authoritative master plan | Automated (`TestClient`) | **Passed** | `POST /api/v1/projects/{id}/plan` -> `200/201` with tasks |
| 4 | Inspect requirements & tasks | Automated (`TestClient`) | **Passed** | Verified in `test_m8_end_to_end.py` & `test_api_and_lifecycle.py` |
| 5 | Run phase reassessment | Automated (`TestClient`) | **Passed** | `POST /api/v1/projects/{id}/reassessments` -> `201`; `GET /reassessments` -> `200` |
| 6 | Approve proposed plan change | Automated (`TestClient`) + Mocked UI | **Passed** | `tests/test_phase_reassessment.py` & `m8-operations.test.tsx` |
| 7 | Discover IDE capabilities | Automated + Mocked Extension | **Passed** (Mocked VS Code LM) | `tests/test_ide_ai_capabilities.py`, `apps/extension/src/__tests__/ai-capabilities.test.ts` (Live Extension Host: **Not Verified**) |
| 8 | Route task to eligible agent/model | Automated (`TestClient`) | **Passed** | `POST /api/v1/projects/{id}/tasks/TASK-M8-E2E/route` -> `200` with primary agent |
| 9 | Request execution | Automated (`TestClient`) | **Passed** | `POST /api/v1/projects/{id}/tasks/TASK-M8-E2E/execute` -> `200` |
| 10 | Approval enforcement | Automated (`TestClient`) | **Passed** | `tests/test_autonomous_execution.py` (`approval_required` gate) |
| 11 | Execute in isolated Docker environment | Automated (Unit) / **Blocked (Live Docker)** | **Blocked (Live)** | `DockerSandboxRunner.is_daemon_available()` returns `False`; `docker info` failed (`dockerDesktopLinuxEngine` not running) |
| 12 | Submit immutable evidence | Automated (`TestClient`) | **Passed** | `tests/test_autonomous_execution.py` & `test_universal_agent_bridge.py` |
| 13 | Independent verification | Automated (`TestClient`) | **Passed** | `tests/test_autonomous_execution.py` (agents cannot self-verify) |
| 14 | Confirm final task status | Automated (`TestClient`) | **Passed** | Verified across `test_autonomous_execution.py` & `test_m8_end_to_end.py` |
| 15 | Confirm dashboard updates | Mocked Integration (`Vitest`) + Build | **Passed** | `apps/web` (`10 passed`, `0` axe violations) + `next build` succeeded |
| 16 | Confirm SSE activity & audit events | Automated (`TestClient`) | **Passed** | `GET /api/v1/projects/{id}/events` (`test_m8_end_to_end.py`) & `test_api_and_lifecycle.py` |
| 17 | Auth denial & cross-project access denial | Automated (`TestClient`) + **Live MCP** | **Passed** | `test_m8_end_to_end.py` (`401` unauth, `403` cross-user); Live `qag_get_context` without token returned `401 authentication_required` |
| 18 | Failure, timeout, and rollback | Automated (`TestClient`) | **Passed** | `tests/test_autonomous_execution.py` (`ExecutionLimits(timeout_s=1)`) |

## 2. Summary of Automated Runs After Final Edits

- `mypy apps/api core infrastructure`: **Success: no issues found in 90 source files**.
- `ruff check --ignore E501 apps/api core infrastructure integrations`: **0 errors** (all 4 `F401` unused imports fixed; 204 `E501` line-length style warnings remain).
- `npm audit --omit=dev`: **found 0 vulnerabilities** (after upgrading `apps/web` to `next@^16.4.6`).
- `npm test -w apps/web`: **3 files, 10 tests passed**; `npm run build -w apps/web` (`Next.js 16.4.6 (Turbopack)`) succeeded.
- `npm test -w apps/extension`: **8 files, 34 tests passed**.
- `scripts/validate_contracts.py`: **38 JSON schemas + OpenAPI parity validated**.
- `scripts/codegen.py --check`: **Zero drift across 10 files**.
- Live manual integration procedures are documented in [LIVE_INTEGRATION_TEST_PLAN.md](LIVE_INTEGRATION_TEST_PLAN.md) and remain **Not Verified / Blocked** until executed interactively.
