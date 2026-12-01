# QUALIX Public Release Checklist

**Current Status:** Ready for **Private Testing / Internal Staging**; **Not Ready** for Public Release until manual/live items below are completed.

## 1. Automated Quality & Contract Gates
- [x] `python scripts/validate_contracts.py` passes (38 schemas + OpenAPI parity)
- [x] `python scripts/codegen.py --check` passes (zero drift across 10 files)
- [x] `pytest` M2–M8 suite passes (`20 passed, 1 skipped`) + `test_api_and_lifecycle.py` passes
- [x] `npm test -w apps/web` passes (`10 passed`, `axe-core` 0 violations)
- [x] `npm test -w apps/extension` passes (`34 passed`)
- [x] `npm run build -w apps/web` (Next.js `16.4.6`) & `npm run build -w apps/extension` pass
- [x] `npm audit --omit=dev` reports `0 vulnerabilities`
- [x] `mypy apps/api core infrastructure` passes (`0` errors across 90 files); `ruff check --ignore E501` passes (`0` errors)
- [x] Production `JWT_SECRET` guard enforced in `apps/api/authentication/security.py`
- [x] Staging deployment files prepared (`infrastructure/Dockerfile.api`, `infrastructure/docker-compose.staging.yml`, `.env.staging.example`, `apps/web/.env.staging.example`)
- [x] Live integration manual test plan documented in [LIVE_INTEGRATION_TEST_PLAN.md](LIVE_INTEGRATION_TEST_PLAN.md)

## 2. Live Integration & Security Gates Remaining Before Public Release
- [ ] **Antigravity MCP Live Authenticated Smoke Test:** Execute procedure in [LIVE_INTEGRATION_TEST_PLAN.md](LIVE_INTEGRATION_TEST_PLAN.md) §2.
- [ ] **VS Code Extension Host Interactive Test:** Execute procedure in [LIVE_INTEGRATION_TEST_PLAN.md](LIVE_INTEGRATION_TEST_PLAN.md) §3–§4.
- [ ] **Live Docker Sandbox Test:** Execute procedure in [LIVE_INTEGRATION_TEST_PLAN.md](LIVE_INTEGRATION_TEST_PLAN.md) §1.
- [ ] **Run Python Security Scanners in CI:** Install and run `pip-audit` and `semgrep`.

## 3. Packaging & Publishing Prep (Do Not Publish Without Explicit Approval)
- [ ] Update `README.md` to reflect M1–M8 architecture (`apps/web`, `integrations/qag_mcp`, `docs/release/*`).
- [ ] Update `apps/extension/package.json`: set real Marketplace `"publisher"` (currently missing / `undefined_publisher`) and set `"private": false` when ready to publish.
- [ ] Verify `.vsix` contents with `npx @vscode/vsce ls` in `apps/extension` (ensure no `.env`, `*.db`, or test artifacts are bundled).
- [ ] Create `CHANGELOG.md` and bump version (`0.1.1` -> `0.2.0` or `1.0.0`).
- [ ] Provision production PostgreSQL + backend container + Vercel dashboard per [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md).
- [ ] Publish VS Code extension (`npx @vscode/vsce publish`) only after explicit user approval.
