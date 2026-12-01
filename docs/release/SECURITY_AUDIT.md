# QUALIX Security Audit

**Date:** 2026-12-01  
**Scope:** Authentication, authorization, isolation, secrets, path traversal, MCP, SSE, sandbox, and dependency audit.

## 1. Security Controls Reviewed

| Control Area | Status | Findings & Notes |
| --- | --- | --- |
| 1. Auth & JWT Secret Handling | **Fixed (High)** | `apps/api/authentication/security.py` previously fell back to `_DEFAULT_DEV_SECRET` unconditionally. Updated `get_jwt_secret()` to raise `RuntimeError` when `QAG_ENV`/`ENVIRONMENT` is `production` and `JWT_SECRET` is missing, default, or `<32` chars. Verified via `test_production_jwt_secret_guard`. |
| 2. Cross-Project & Cross-User Isolation | **Verified** | `require_project_access` and `get_current_user` enforce ownership/membership checks across project, task, routing, reassessment, and agent endpoints (`test_m8_end_to_end.py` verifies `401` unauthenticated and `403` cross-user). |
| 3. Token Storage & Env Handling | **Verified** | `.env` and `*.db` are in `.gitignore`; added `debug.log` to `.gitignore`. Extension uses VS Code `SecretStorage`; web dashboard never receives provider API keys. |
| 4. Sensitive File Exclusions | **Verified** | `.gitignore` excludes `.env`, `.env.local`, `.env.*.local`, `*.db`, `*.sqlite*`, `*.vsix`, `debug.log`. |
| 5. Path Traversal & Workspace Scope | **Verified** | `core/contracts/scope.py` (`resolve_within_workspace`, `normalize_relative_path`) and `infrastructure/sandbox/policy.py` (`validate_host_mounts`) reject traversal outside workspace roots (`test_sandbox_isolation.py`). |
| 6. MCP Tool Authorization | **Verified (Live)** | Live `qag-bridge` invocation without `QAG_ACCESS_TOKEN` was rejected with HTTP `401 authentication_required`. Agents cannot transition tasks directly to `Verified`. |
| 7. API Input Validation | **Verified** | Pydantic v2 models + OpenAPI 3.1.0 parity (`scripts/validate_contracts.py`) and `Idempotency-Key` validation enforced across mutating routes. |
| 8. Approval Enforcement | **Verified** | High-risk / unapproved tasks halt in `approval_required` until explicit human approval (`test_autonomous_execution.py`, `test_m8_end_to_end.py`). |
| 9. Sandbox Isolation & Limits | **Verified (Unit) / Blocked (Live Docker)** | Seccomp profile (`infrastructure/sandbox/seccomp-qag.json`), non-root/no-network defaults, and `ExecutionLimits` timeouts verified in unit tests; live Docker daemon was unavailable on host. |
| 10. SSE Authorization & Scoping | **Verified** | `apps/api/events/routes.py` enforces `Depends(require_project_access)` and `Depends(get_current_user)` on both `/events` and `/events/stream`. |
| 11. Secret Leakage in Logs/Errors | **Verified** | No credentials printed in error handlers or API responses; `RequestContextMiddleware` attaches `request_id` without dumping `Authorization` headers. |
| 12. Dependency Vulnerabilities | **Resolved (`npm audit` = 0)** / **Not Run (Python scanners)** | Upgraded `next` in `apps/web` to `^16.4.6` (after confirming `next@15.5.29` pre-bundled `postcss@8.4.31` inside its nested package tree). `npm audit --omit=dev` now reports **0 vulnerabilities**, and `apps/web` tests (`10/10`) + `next build` pass. Python `semgrep`, `pip-audit`, and `bandit` are not installed in `.venv` (not run). |

## 2. Recommended Follow-Up Before Public Release

1. Install `pip-audit` and `semgrep` in CI and gate releases on zero high/critical findings.
2. Require explicit `CORS_ORIGINS` (no localhost fallback) and TLS termination at the reverse proxy in production.
