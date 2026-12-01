"""Google OAuth 2.0 Web Application flow for QUALIX backend."""

from __future__ import annotations

import os
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.authentication.security import (
    get_jwt_algorithm,
    get_jwt_secret,
    issue_token_pair,
)
from apps.api.errors import ApiHttpError
from core.project_state.models import UserORM

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"
GOOGLE_SCOPES = "openid email profile"
_DEFAULT_REDIRECT_URI = "http://localhost:8000/api/v1/auth/google/callback"
_HANDOFF_TTL_SECONDS = 60.0
_STATE_TTL_SECONDS = 300


@dataclass
class _PendingHandoff:
    access_token: str
    refresh_token: str
    expires_in: int
    user_id: str
    email: str
    display_name: str
    expires_at: float


_HANDOFF_LOCK = threading.Lock()
_HANDOFF_CODES: dict[str, _PendingHandoff] = {}


def get_google_oauth_config() -> tuple[str, str, str]:
    """Read Google OAuth client configuration from environment variables."""
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    redirect_uri = os.environ.get("GOOGLE_REDIRECT_URI", _DEFAULT_REDIRECT_URI).strip()
    if not client_id or not client_secret:
        raise ApiHttpError(
            status_code=503,
            code="internal_error",
            message="Google OAuth is not configured on this server.",
        )
    return client_id, client_secret, redirect_uri


def is_allowed_redirect_target(target: str) -> bool:
    """Validate post-OAuth redirect targets to prevent open redirects."""
    if not target:
        return False
    parsed = urlparse(target)
    if parsed.scheme in ("http", "https") and parsed.hostname in ("localhost", "127.0.0.1"):
        return True
    allowed_origins = [
        o.strip()
        for o in os.environ.get("CORS_ORIGINS", "").split(",")
        if o.strip()
    ]
    for origin in allowed_origins:
        if target == origin or target.startswith(origin.rstrip("/") + "/"):
            return True
    return False


def create_oauth_state(*, client: str, redirect_to: str) -> str:
    """Create a signed, short-lived CSRF-protected OAuth state JWT."""
    now = datetime.now(UTC)
    payload = {
        "token_type": "google_oauth_state",
        "nonce": secrets.token_urlsafe(16),
        "client": client,
        "redirect_to": redirect_to,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=_STATE_TTL_SECONDS)).timestamp()),
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=get_jwt_algorithm())


def verify_oauth_state(state: str) -> dict[str, Any]:
    """Validate and decode the signed OAuth state JWT."""
    try:
        payload = jwt.decode(
            state,
            get_jwt_secret(),
            algorithms=[get_jwt_algorithm()],
        )
    except jwt.ExpiredSignatureError as exc:
        raise ApiHttpError(
            status_code=400,
            code="validation_error",
            message="OAuth state has expired. Please restart sign-in.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise ApiHttpError(
            status_code=400,
            code="validation_error",
            message="Invalid OAuth state parameter.",
        ) from exc

    if payload.get("token_type") != "google_oauth_state":
        raise ApiHttpError(
            status_code=400,
            code="validation_error",
            message="Invalid OAuth state token type.",
        )
    return payload


def build_google_authorization_url(*, client: str, redirect_to: str) -> str:
    """Construct the Google OAuth consent URL with CSRF state."""
    client_id, _secret, redirect_uri = get_google_oauth_config()
    if not is_allowed_redirect_target(redirect_to):
        raise ApiHttpError(
            status_code=400,
            code="validation_error",
            message="Redirect target is not permitted.",
        )
    state = create_oauth_state(client=client, redirect_to=redirect_to)
    params = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": GOOGLE_SCOPES,
            "state": state,
            "access_type": "offline",
            "prompt": "select_account",
        }
    )
    return f"{GOOGLE_AUTH_URL}?{params}"


def exchange_code_and_verify_google_identity(code: str) -> dict[str, Any]:
    """Exchange Google authorization code server-side and verify identity claims."""
    client_id, client_secret, redirect_uri = get_google_oauth_config()
    try:
        with httpx.Client(timeout=10.0) as http:
            token_resp = http.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            if token_resp.status_code != 200:
                raise ApiHttpError(
                    status_code=401,
                    code="authentication_required",
                    message="Google authorization code exchange failed.",
                )
            token_data = token_resp.json()
            id_token = str(token_data.get("id_token") or "").strip()
            if not id_token:
                raise ApiHttpError(
                    status_code=401,
                    code="authentication_required",
                    message="Google did not return an ID token.",
                )

            info_resp = http.get(GOOGLE_TOKENINFO_URL, params={"id_token": id_token})
            if info_resp.status_code != 200:
                raise ApiHttpError(
                    status_code=401,
                    code="authentication_required",
                    message="Failed to verify Google ID token.",
                )
            claims = info_resp.json()
    except ApiHttpError:
        raise
    except httpx.HTTPError as exc:
        raise ApiHttpError(
            status_code=502,
            code="internal_error",
            message="Unable to reach Google OAuth services.",
        ) from exc

    if claims.get("aud") != client_id:
        raise ApiHttpError(
            status_code=401,
            code="authentication_required",
            message="Google ID token audience mismatch.",
        )
    email = str(claims.get("email") or "").strip().lower()
    email_verified = str(claims.get("email_verified") or "").lower() in ("true", "1")
    if not email or not email_verified:
        raise ApiHttpError(
            status_code=401,
            code="authentication_required",
            message="Google account email is missing or unverified.",
        )
    display_name = str(claims.get("name") or email.split("@")[0])[:128]
    return {"email": email, "display_name": display_name, "sub": claims.get("sub")}


def find_or_create_google_user(
    session: Session, *, email: str, display_name: str
) -> UserORM:
    """Find an existing QUALIX user by email or create one for Google OAuth."""
    existing = session.execute(
        select(UserORM).where(UserORM.email == email)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    user = UserORM(
        id=f"user_{uuid.uuid4().hex[:12]}",
        email=email,
        password_hash=f"oauth_google${secrets.token_hex(24)}",
        display_name=display_name,
        created_at=datetime.now(UTC),
    )
    session.add(user)
    session.flush()
    return user


def create_handoff_code(session: Session, *, user: UserORM, client: str) -> str:
    """Issue a QUALIX JWT pair and store it behind a single-use 60s handoff code."""
    access_token, refresh_token, expires_in = issue_token_pair(user, client=client)
    code = f"qag_oc_{secrets.token_urlsafe(24)}"
    now = time.monotonic()
    with _HANDOFF_LOCK:
        expired = [k for k, v in _HANDOFF_CODES.items() if v.expires_at <= now]
        for k in expired:
            _HANDOFF_CODES.pop(k, None)
        _HANDOFF_CODES[code] = _PendingHandoff(
            access_token=access_token,
            refresh_token=refresh_token,
            expires_in=expires_in,
            user_id=user.id,
            email=user.email,
            display_name=user.display_name,
            expires_at=now + _HANDOFF_TTL_SECONDS,
        )
    return code


def consume_handoff_code(code: str) -> dict[str, Any]:
    """Atomically consume a single-use OAuth handoff code and return QUALIX tokens."""
    now = time.monotonic()
    with _HANDOFF_LOCK:
        entry = _HANDOFF_CODES.pop(code, None)
    if entry is None or entry.expires_at <= now:
        raise ApiHttpError(
            status_code=401,
            code="authentication_required",
            message="OAuth handoff code is invalid or expired.",
        )
    return {
        "access_token": entry.access_token,
        "refresh_token": entry.refresh_token,
        "token_type": "Bearer",
        "expires_in": entry.expires_in,
        "scope": ["projects:read", "projects:write"],
        "user": {
            "id": entry.user_id,
            "email": entry.email,
            "display_name": entry.display_name,
        },
    }
