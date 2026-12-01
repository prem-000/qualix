# QUALIX Google OAuth Integration Report

**Date:** 2026-12-01  
**Scope:** Local Google OAuth 2.0 Web Application integration across FastAPI backend, Next.js web dashboard, and VS Code extension.

## 1. Existing Implementation Discovered
- **Backend Auth:** `apps/api/authentication/routes.py` and `security.py` provided email/password login (`/api/v1/auth/login`), refresh (`/api/v1/auth/refresh`), and revocation (`/api/v1/auth/revoke`) backed by `UserORM` and `RevokedTokenORM` with HS256 JWTs.
- **Database Model:** `UserORM` (`core/project_state/models.py`) stores `id`, unique `email`, non-null `password_hash`, `display_name`, and `created_at`.
- **Google OAuth:** None existed prior to this integration (the only `google` references were `google-genai` in `core/model_router/provider.py`).
- **VS Code Extension:** `AuthenticationManager` (`apps/extension/src/authentication.ts`) manages `qag.accessToken` and `qag.refreshToken` in VS Code `SecretStorage` with automatic refresh and `clearCredentials()`.
- **Web Dashboard:** `AuthProjectBar.tsx` and `QagWorkspaceApp.tsx` supported email/password login and `localStorage` access-token storage.
- **Local `.env` Check:** Verified (without printing values) that `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_REDIRECT_URI` were not yet saved in `.env` on disk during this check (`.env` was open in the editor).

## 2. Files Changed
- **Backend:**
  - `apps/api/authentication/google_oauth.py` (new): OAuth config loader, signed CSRF state JWTs, open-redirect allowlist, server-side Google code exchange & `id_token` verification (`openid email profile`), `UserORM` provisioning/lookup, and single-use 60-second handoff code cache.
  - `apps/api/authentication/routes.py`: Added `GET /api/v1/auth/google/start`, `GET /api/v1/auth/google/callback`, and `POST /api/v1/auth/google/exchange`.
  - `apps/api/main.py`: Added `_load_root_dotenv()` so local `uvicorn` reads `.env` defaults without overriding explicit process env vars.
- **Contracts & Codegen:**
  - `scripts/codegen.py` & `packages/api-contracts/src/client.ts`: Added `getGoogleOAuthStartUrl` and `authGoogleExchange` with zero codegen drift.
- **VS Code Extension:**
  - `apps/extension/src/google-oauth.ts` (new): Ephemeral `127.0.0.1` loopback HTTP callback server, system browser launch, handoff code exchange, and `SecretStorage` token persistence.
  - `apps/extension/src/extension.ts` & `apps/extension/package.json`: Registered `qag.signInWithGoogle` (`"QUALIX: Sign in with Google"`).
- **Web Dashboard:**
  - `apps/web/src/components/AuthProjectBar.tsx` & `apps/web/src/components/QagWorkspaceApp.tsx`: Added `"Sign in with Google"` button and `?oauth_code=` / `?oauth_error=` callback handling.
- **Tests:**
  - `tests/test_google_oauth.py` (new)
  - `apps/extension/src/__tests__/google-oauth.test.ts` (new)
  - `apps/extension/src/__tests__/extension-host.test.ts` (updated expected command list)

## 3. Authentication Flow
1. User clicks **Sign in with Google** in the web dashboard (`client=web`) or runs **QUALIX: Sign in with Google** in VS Code (`client=vscode_extension`, binding an ephemeral `http://127.0.0.1:<port>/callback` listener).
2. Browser opens `GET /api/v1/auth/google/start?client=...&redirect_to=...`.
3. Backend validates `redirect_to` against the local/CORS allowlist, mints a 5-minute signed JWT `state` containing a random `nonce`, `client`, and `redirect_to`, and redirects (`302`) to Google (`scope=openid email profile`).
4. Google redirects back to `http://localhost:8000/api/v1/auth/google/callback`.
5. Backend verifies `state`, exchanges `code` server-side using `GOOGLE_CLIENT_SECRET`, validates `id_token` (`aud == GOOGLE_CLIENT_ID`, `email_verified == true`), finds or creates `UserORM`, issues a QUALIX JWT pair, and redirects to `redirect_to?oauth_code=<single_use_code>`.
6. Client (dashboard or extension) exchanges `oauth_code` via `POST /api/v1/auth/google/exchange` for the QUALIX `TokenResponse` and stores it (`SecretStorage` in VS Code; session token in dashboard).

## 4. Security Protections
- **CSRF Protection:** Signed short-lived JWT `state` with random `nonce` (`verify_oauth_state`).
- **Open Redirect Prevention:** `is_allowed_redirect_target` restricts post-OAuth redirects to `localhost`/`127.0.0.1` or configured `CORS_ORIGINS`.
- **Secret Isolation:** `GOOGLE_CLIENT_SECRET` is read only on the backend and never sent to the browser, extension, logs, or API responses.
- **No Tokens in URLs:** Redirects carry only a single-use, 60-second `oauth_code` exchanged via `POST /api/v1/auth/google/exchange`, preventing JWT leakage in browser history or server logs.
- **Minimal Scopes & Claim Checks:** Requests only `openid email profile` and enforces `aud == GOOGLE_CLIENT_ID` and `email_verified == true`.

## 5. Database Changes
- **None.** Existing `UserORM` (`users` table) is reused. Google-provisioned users receive a non-loginable `oauth_google$<random_hex>` `password_hash` placeholder, and existing users with a matching verified email map to their existing `UserORM` record.

## 6. Tests Executed & Results
- `pytest tests/test_google_oauth.py tests/test_api_and_lifecycle.py -q` → **7 passed in 8.27s** (mocked Google token exchange; covers state validation, invalid state, open redirect, callback user creation, existing-user login, denied consent, failed token verification, single-use code exchange, and unauthenticated `401`).
- `npm test -w apps/extension` → **9 files, 36 passed** (includes `google-oauth.test.ts` loopback callback, `SecretStorage`, error handling, and logout).
- `npm run build -w apps/extension` → succeeded (`dist/extension.js`, `125.9kb`).
- `npm test -w apps/web` → **3 files, 10 passed**.
- `npm run build -w apps/web` (`Next.js 16.4.6`) → compiled, typechecked, and built cleanly.
- `mypy apps/api/authentication/google_oauth.py apps/api/authentication/routes.py apps/api/main.py` → **Success: no issues found in 3 source files**.
- `scripts/codegen.py --check` → **Codegen verified with zero drift: 10 files**.

## 7. Manual Verification Status & Remaining Blockers
- **Live Browser Google OAuth Flow:** **Not Verified** in this automated turn — requires saving `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `GOOGLE_REDIRECT_URI=http://localhost:8000/api/v1/auth/google/callback` in `.env`, starting FastAPI (`localhost:8000`) and Dashboard (`localhost:3000`) / VS Code Extension Host, and signing in interactively with a Google account.
