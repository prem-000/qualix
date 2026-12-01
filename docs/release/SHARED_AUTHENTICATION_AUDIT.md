# QUALIX Shared Google Authentication Audit

**Audit date:** 2026-12-01  
**Scope:** FastAPI OAuth/JWT identity, Next.js dashboard, VS Code extension, and project authorization.  
**Live Google sign-in:** Not performed. Google authentication was mocked in automated tests; no Google credentials were used.

## Classification key

- **IMPLEMENTED** — present in the inspected implementation.
- **AUTOMATED_TESTED** — exercised by a passing automated test.
- **LIVE_VERIFIED** — observed against real Google authentication and running clients.
- **PARTIAL** — implemented, but with a material gap or incomplete coverage.
- **MISSING** — no corresponding implementation was found.
- **BLOCKED** — could not be verified without an external prerequisite or interactive environment.

## Findings

| Requirement | Classification | Evidence and limitations |
|---|---|---|
| Dashboard Google login creates or retrieves a QUALIX user | AUTOMATED_TESTED | `GET /api/v1/auth/google/callback` verifies the Google identity, looks up `UserORM` by normalized email, and creates a row only when absent. The dashboard exchanges the one-time code and stores the access token. The mocked cross-client test exercises both client values; a browser-driven dashboard OAuth test is not present. |
| Extension Google login creates or retrieves the same QUALIX user | AUTOMATED_TESTED | The extension uses the same callback/exchange routes and stores the returned token pair in VS Code `SecretStorage`. Backend test compares IDs and JWT subjects from `web` and `vscode_extension` exchanges. Extension loopback/OAuth tests mock the exchange. |
| Both clients resolve to the same stable QUALIX user ID | AUTOMATED_TESTED | `tests/test_google_oauth.py::test_web_and_extension_google_oauth_share_user_and_project_access` compares the returned `user.id` and decoded JWT `sub` values. It verifies the canonical QUALIX ID, not only email equality. Each client receives a separate token pair; they do not share one token/session. |
| Both clients use the same backend identity and authorization model | IMPLEMENTED | Both acquire backend-signed Bearer JWTs with `sub=UserORM.id`. `get_current_user` resolves that ID against the same `users` table. The `client` JWT claim differs by client but is not used as the authorization identity. |
| Both clients can access a project when authorized | AUTOMATED_TESTED | The new mocked-OAuth test creates a project with the web token and reads it and its tasks with the extension token for the same QUALIX ID. |
| Users cannot access another user's projects or tasks | AUTOMATED_TESTED | Project routes use `require_project_access`; access is granted to the owner ID/email or a `ProjectMembershipORM` row. The new test confirms another account receives 403 for task and event endpoints. Existing API tests also cover owner access and cross-project denial. |
| Logout and access-token expiration behave correctly | PARTIAL | The API expires access JWTs (default 900 seconds), supports refresh-token rotation and revocation, and the extension refresh manager rotates tokens and clears credentials after a refresh 401. The dashboard stores only the access token in `sessionStorage` and does not wire refresh-token rotation; its visual authenticated state can outlive an expired token. Extension disconnect clears local secrets; it does not revoke the server-side refresh token. The dashboard attempts best-effort access-token revocation before clearing local state. |
| Google provider identity is bound by Google's stable `sub` claim | PARTIAL | The backend validates the Google ID-token audience and verified email, and receives `sub`, but `find_or_create_google_user` persists/matches only normalized email. Cross-client identity continuity is proven for the same verified email; provider-subject linking and email-change continuity are not implemented. |
| Real Google login and shared project access in both live clients | BLOCKED | No interactive Google account sign-in, running browser dashboard, or VS Code Extension Host was exercised in this audit. |

## Identity and token path

1. Both clients call `GET /api/v1/auth/google/start`, passing `client=web` or `client=vscode_extension` and a validated local redirect.
2. The backend signs OAuth `state`, exchanges Google's code server-side, validates `aud` and `email_verified`, and normalizes the verified email.
3. `find_or_create_google_user` retrieves or creates one `UserORM`; `issue_token_pair` sets both JWTs' `sub` to `UserORM.id`.
4. The callback redirects a short-lived, single-use handoff code. Both clients exchange it at `POST /api/v1/auth/google/exchange`.
5. The web client stores only `access_token` at `qag.web.accessToken` in `sessionStorage`. The extension stores access and refresh tokens in VS Code `SecretStorage` under `qag.accessToken` and `qag.refreshToken`.
6. API requests use `Authorization: Bearer <access_token>`. The common API client does not make the OAuth handoff token the authenticated session; the backend JWT is the session credential.

## API routes and enforcement points

- `GET /api/v1/auth/google/start`
- `GET /api/v1/auth/google/callback`
- `POST /api/v1/auth/google/exchange`
- `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/revoke`
- `GET/POST /api/v1/projects`
- Project-scoped routes such as `GET /api/v1/projects/{id}/tasks` and `GET /api/v1/projects/{id}/events`
- `get_current_user` validates Bearer JWT type, expiration, revocation, and that the `sub` still exists as a `UserORM`.
- `require_project_access` checks project ownership or membership; event-list and SSE routes use this dependency as well.

## Principal files

- `apps/api/authentication/google_oauth.py` — Google identity verification, email-to-user lookup, handoff codes.
- `apps/api/authentication/routes.py` — OAuth, login, refresh, and revoke routes.
- `apps/api/authentication/security.py` — JWT issue/verify/revoke and project authorization.
- `core/project_state/models.py` — `UserORM`, `ProjectORM`, `ProjectMembershipORM`, and revoked-token persistence.
- `apps/extension/src/google-oauth.ts`, `apps/extension/src/authentication.ts` — loopback callback and token storage/rotation.
- `apps/web/src/components/QagWorkspaceApp.tsx`, `apps/web/src/lib/api.ts` — dashboard OAuth callback and access-token storage.
- `packages/api-contracts/src/client.ts` — shared Bearer API client and raw event-stream request.
- `tests/test_google_oauth.py` — mocked backend OAuth tests, including cross-client QUALIX ID and project access.

## Test evidence

- `.venv\Scripts\python.exe -m pytest tests\test_google_oauth.py tests\test_api_and_lifecycle.py apps\api\tests\test_phase2.py -q` — **18 passed**.
- `npm test -w apps/extension` — **9 files, 37 passed**.
- `npm test -w apps/web` — **3 files, 10 passed**.
- `npm test -w packages/stream-client` — **1 file, 2 passed**.
- `npm run typecheck -w apps/extension` — passed.

These are mocked/unit/API tests, not evidence of live Google sign-in.

## Remaining blockers and risks

- Dashboard refresh-token persistence/rotation and expired-token sign-out handling are not wired.
- The raw SSE request does not participate in the common API client's refresh retry path; stream authentication can expire independently of successful REST refresh.
- Google `sub` is not persisted or used as the account key; the canonical ID lookup is by verified email.
- Real browser and Extension Host sign-in with the same Google account remains unverified.
