# QUALIX Live Google OAuth Verification Report

**Date:** 2026-12-01  
**Target Environment:** Local FastAPI (`http://127.0.0.1:8000`), Next.js Dashboard (`http://localhost:3000`), VS Code Extension (`qag-vscode@0.1.1`).

## Verification Results

| # | Check | Status | Observed Evidence |
| --- | --- | --- | --- |
| 1 | Local `.env` contains Google OAuth variables | **FAIL** (Not saved on disk) | Boolean check of `.env` on disk returned `GOOGLE_CLIENT_ID_EXISTS: False`, `GOOGLE_CLIENT_SECRET_EXISTS: False`, `GOOGLE_REDIRECT_URI_EXISTS: False`. (`.env` is open in editor; values may be unsaved or not yet added.) |
| 2 | Backend Google OAuth routes registered | **PASS** | Live `GET /openapi.json` confirmed `/api/v1/auth/google/start`, `/api/v1/auth/google/callback`, and `/api/v1/auth/google/exchange` are registered. |
| 3 | Google OAuth start endpoint (`/auth/google/start`) | **BLOCKED** | Live `GET /api/v1/auth/google/start?client=web&redirect_to=http://localhost:3000` returned HTTP `503` (`Google OAuth is not configured on this server`) because `.env` on disk lacks `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`. |
| 4 | Browser-based Google login with local credentials | **BLOCKED** | Blocked on Check 1/3 (`.env` credentials not saved on disk) and requires interactive Google browser consent. |
| 5 | Account creation / existing-account login | **NOT TESTED** (Live) | Automated `TestClient` tests passed with mocked Google exchange; live Google account test is blocked on Check 4. |
| 6 | Dashboard session after Google OAuth | **NOT TESTED** (Live) | Blocked on Check 4. |
| 7 | VS Code extension sign-in via loopback callback | **NOT TESTED** (Live) | Automated Vitest loopback test passed (`google-oauth.test.ts`); live Extension Host test is blocked on Check 4. |
| 8 | QUALIX token storage via VS Code `SecretStorage` | **NOT TESTED** (Live) | Automated Vitest tests verified `SecretStorage` persistence; live Extension Host test is blocked on Check 4. |
| 9 | Logout and expired-session behavior | **NOT TESTED** (Live) | Automated tests verified `clearCredentials()` and `401` handling; live Google session expiry/logout is blocked on Check 4. |
| 10 | Invalid OAuth state & invalid/expired handoff code | **PASS** | Live `GET /api/v1/auth/google/callback?code=x&state=invalid.state` returned `400 validation_error`; live `POST /api/v1/auth/google/exchange` with invalid code returned `401 authentication_required`. |
| 11 | No Google Client Secret or raw JWT in logs/URLs/extension | **PASS** | `apps/extension/package.json` and `apps/extension/dist/extension.js` contain `0` matches for `GOOGLE_CLIENT_SECRET` / `GOCSPX-`; backend redirects use single-use `oauth_code` instead of raw JWTs. |
| 12 | Extension accesses authenticated QUALIX API after login | **NOT TESTED** (Live) | Blocked on Check 4 & Check 7. |

## Required User Actions to Complete Live Verification

1. Save `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/google/callback` in `C:\Users\ADMIN\python\QUALIX\.env` (`Ctrl+S`).
2. Start FastAPI (`uvicorn apps.api.main:app --host 127.0.0.1 --port 8000`) and Next.js (`npm run dev -w apps/web`).
3. Open `http://localhost:3000`, click **Sign in with Google**, complete Google consent, and confirm the dashboard signs in.
4. Launch the VS Code Extension Development Host (`F5` in `apps/extension`), run **QUALIX: Sign in with Google**, complete browser consent, and confirm `QAG: Connect Workspace` / `QAG: Refresh Plan & Findings` succeeds.
