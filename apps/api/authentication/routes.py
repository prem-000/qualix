"""Auth endpoints: POST /auth/login and POST /auth/refresh."""

from __future__ import annotations

from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.authentication.google_oauth import (
    build_google_authorization_url,
    consume_handoff_code,
    create_handoff_code,
    exchange_code_and_verify_google_identity,
    find_or_create_google_user,
    is_allowed_redirect_target,
    verify_oauth_state,
)
from apps.api.authentication.security import (
    decode_and_verify_token,
    get_current_user,
    get_db,
    issue_token_pair,
    revoke_token,
    verify_password,
)
from apps.api.errors import ApiHttpError
from core.contracts import (
    LoginRequest,
    RefreshRequest,
    RevokeTokenRequest,
    RevokeTokenResponse,
    TokenResponse,
)
from core.project_state.models import UserORM

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/login", response_model=TokenResponse)
def auth_login(body: LoginRequest, session: Session = Depends(get_db)) -> TokenResponse:
    user = session.execute(select(UserORM).where(UserORM.email == body.email)).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise ApiHttpError(
            status_code=401,
            code="invalid_credentials",
            message="Invalid email or password.",
        )
    access_token, refresh_token, expires_in = issue_token_pair(user, client=body.client)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="Bearer",
        expires_in=expires_in,
        scope=["projects:read", "projects:write"],
    )


@router.post("/refresh", response_model=TokenResponse)
def auth_refresh(body: RefreshRequest, session: Session = Depends(get_db)) -> TokenResponse:
    payload = decode_and_verify_token(session, body.refresh_token, expected_type="refresh")
    user_id = str(payload.get("sub", ""))
    user = session.get(UserORM, user_id)
    if user is None:
        raise ApiHttpError(
            status_code=401,
            code="invalid_credentials",
            message="User associated with refresh token not found.",
        )
    revoke_token(session, body.refresh_token)
    client = str(payload.get("client", "vscode_extension"))
    access_token, refresh_token, expires_in = issue_token_pair(user, client=client)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="Bearer",
        expires_in=expires_in,
        scope=["projects:read", "projects:write"],
    )


@router.post("/revoke", response_model=RevokeTokenResponse)
def auth_revoke(
    body: RevokeTokenRequest,
    _current_user: UserORM = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> RevokeTokenResponse:
    revoke_token(session, body.token)
    return RevokeTokenResponse(revoked=True)


class GoogleExchangeRequest(BaseModel):
    code: str


def _append_query_param(url: str, params: dict[str, str]) -> str:
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}{urlencode(params)}"


@router.get("/google/start")
def google_oauth_start(
    client: str = Query(default="web"),
    redirect_to: str = Query(default="http://localhost:3000"),
) -> RedirectResponse:
    target_client = client if client in ("web", "vscode_extension") else "web"
    auth_url = build_google_authorization_url(client=target_client, redirect_to=redirect_to)
    return RedirectResponse(url=auth_url, status_code=302)


@router.get("/google/callback")
def google_oauth_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    session: Session = Depends(get_db),
) -> RedirectResponse:
    if not state:
        raise ApiHttpError(
            status_code=400,
            code="invalid_oauth_state",
            message="Missing OAuth state parameter.",
        )
    state_payload = verify_oauth_state(state)
    redirect_to = str(state_payload.get("redirect_to") or "http://localhost:3000")
    client = str(state_payload.get("client") or "web")
    if not is_allowed_redirect_target(redirect_to):
        raise ApiHttpError(
            status_code=400,
            code="invalid_redirect_target",
            message="Redirect target is not permitted.",
        )

    if error:
        return RedirectResponse(
            url=_append_query_param(redirect_to, {"oauth_error": error}),
            status_code=302,
        )
    if not code:
        return RedirectResponse(
            url=_append_query_param(redirect_to, {"oauth_error": "missing_authorization_code"}),
            status_code=302,
        )

    try:
        identity = exchange_code_and_verify_google_identity(code)
        user = find_or_create_google_user(
            session,
            email=identity["email"],
            display_name=identity["display_name"],
        )
        handoff_code = create_handoff_code(session, user=user, client=client)
        return RedirectResponse(
            url=_append_query_param(redirect_to, {"oauth_code": handoff_code}),
            status_code=302,
        )
    except ApiHttpError as exc:
        return RedirectResponse(
            url=_append_query_param(redirect_to, {"oauth_error": exc.code}),
            status_code=302,
        )


@router.post("/google/exchange")
def google_oauth_exchange(body: GoogleExchangeRequest) -> dict[str, object]:
    return consume_handoff_code(body.code.strip())
