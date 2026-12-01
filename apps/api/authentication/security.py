"""JWT issue/verify/revoke and project-level authorization dependency."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, Header, Path, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.errors import ApiHttpError
from core.contracts import Actor, ActorKind
from core.project_state.database import get_session_factory
from core.project_state.models import ProjectMembershipORM, ProjectORM, RevokedTokenORM, UserORM

_DEFAULT_DEV_SECRET = "dev-only-insecure-secret-change-in-production-32bytes"


def get_jwt_secret() -> str:
    env = (os.environ.get("QAG_ENV") or os.environ.get("ENVIRONMENT") or "development").strip().lower()
    secret = os.environ.get("JWT_SECRET", "").strip()
    if env in {"prod", "production"}:
        if not secret or secret == _DEFAULT_DEV_SECRET or len(secret) < 32:
            raise RuntimeError(
                "JWT_SECRET must be set to a non-default secret (>=32 characters) in production."
            )
        return secret
    return secret or _DEFAULT_DEV_SECRET


def get_jwt_algorithm() -> str:
    return os.environ.get("JWT_ALGORITHM", "HS256")


def get_access_ttl_seconds() -> int:
    return int(os.environ.get("JWT_ACCESS_TTL_SECONDS", "900"))


def get_refresh_ttl_seconds() -> int:
    return int(os.environ.get("JWT_REFRESH_TTL_SECONDS", "604800"))


def hash_password(password: str) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 and per-user salt."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time verification of PBKDF2-HMAC-SHA256 password hash."""
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return False
    _, salt, expected_hex = parts
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return hmac.compare_digest(dk.hex(), expected_hex)


def ensure_user(
    session: Session,
    *,
    user_id: str,
    email: str,
    password: str,
    display_name: str,
) -> UserORM:
    """Create a user if not present (helper for seeding/tests)."""
    existing = session.execute(select(UserORM).where(UserORM.email == email)).scalar_one_or_none()
    if existing is not None:
        return existing
    user = UserORM(
        id=user_id,
        email=email,
        password_hash=hash_password(password),
        display_name=display_name,
        created_at=datetime.now(UTC),
    )
    session.add(user)
    session.flush()
    return user


def issue_token_pair(user: UserORM, client: str = "vscode_extension") -> tuple[str, str, int]:
    """Issue short-lived JWT access_token and refresh_token."""
    now = datetime.now(UTC)
    access_ttl = get_access_ttl_seconds()
    refresh_ttl = get_refresh_ttl_seconds()
    secret = get_jwt_secret()
    alg = get_jwt_algorithm()

    access_payload = {
        "sub": user.id,
        "email": user.email,
        "name": user.display_name,
        "client": client,
        "token_type": "access",
        "jti": f"jti_{uuid.uuid4().hex}",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=access_ttl)).timestamp()),
    }
    refresh_payload = {
        "sub": user.id,
        "email": user.email,
        "name": user.display_name,
        "client": client,
        "token_type": "refresh",
        "jti": f"jti_{uuid.uuid4().hex}",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=refresh_ttl)).timestamp()),
    }
    access_token = jwt.encode(access_payload, secret, algorithm=alg)
    refresh_token = jwt.encode(refresh_payload, secret, algorithm=alg)
    return access_token, refresh_token, access_ttl


def decode_and_verify_token(
    session: Session, token: str, *, expected_type: str = "access"
) -> dict[str, object]:
    """Decode JWT, check expiration/type, and ensure token JTI has not been revoked."""
    try:
        payload = jwt.decode(
            token,
            get_jwt_secret(),
            algorithms=[get_jwt_algorithm()],
        )
    except jwt.ExpiredSignatureError as exc:
        raise ApiHttpError(
            status_code=401, code="token_expired", message="Authentication token has expired."
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise ApiHttpError(
            status_code=401,
            code="authentication_required",
            message="Invalid authentication token.",
        ) from exc

    if payload.get("token_type") != expected_type:
        raise ApiHttpError(
            status_code=401,
            code="authentication_required",
            message=f"Expected {expected_type} token.",
        )

    jti = payload.get("jti")
    if isinstance(jti, str) and session.get(RevokedTokenORM, jti) is not None:
        raise ApiHttpError(
            status_code=401,
            code="authentication_required",
            message="Authentication token has been revoked.",
        )
    return payload


def revoke_token(session: Session, token: str) -> None:
    """Revoke a token by its JTI."""
    payload = jwt.decode(
        token,
        get_jwt_secret(),
        algorithms=[get_jwt_algorithm()],
        options={"verify_exp": False},
    )
    jti = payload.get("jti")
    if isinstance(jti, str) and session.get(RevokedTokenORM, jti) is None:
        session.add(RevokedTokenORM(jti=jti, revoked_at=datetime.now(UTC)))
        session.flush()


def get_db(request: Request) -> Generator[Session, None, None]:
    """FastAPI DB session dependency supporting app.state.session_factory override."""
    factory = getattr(request.app.state, "session_factory", None) or get_session_factory()
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_current_user(
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_db),
) -> UserORM:
    """Authenticate Bearer JWT and return the active UserORM."""
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiHttpError(
            status_code=401,
            code="authentication_required",
            message="Missing or malformed Bearer token.",
        )
    token = authorization[len("Bearer ") :].strip()
    payload = decode_and_verify_token(session, token, expected_type="access")
    user_id = str(payload.get("sub", ""))
    user = session.get(UserORM, user_id)
    if user is None:
        raise ApiHttpError(
            status_code=401,
            code="authentication_required",
            message="Authenticated user no longer exists.",
        )
    return user


def user_to_actor(user: UserORM) -> Actor:
    """Convert authenticated UserORM to canonical schema Actor."""
    return Actor(kind=ActorKind.USER, name=user.display_name, id=user.id)


def require_project_access(
    project_id: str = Path(..., alias="id"),
    current_user: UserORM = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ProjectORM:
    """Enforce project-level authorization on every /projects/{id}/** route."""
    project = session.get(ProjectORM, project_id)
    if project is None:
        raise ApiHttpError(
            status_code=404,
            code="project_not_found",
            message=f"Project {project_id!r} not found.",
        )
    membership = session.get(ProjectMembershipORM, (project_id, current_user.id))
    if membership is None and project.owner not in (current_user.id, current_user.email):
        raise ApiHttpError(
            status_code=403,
            code="forbidden",
            message=f"User {current_user.id!r} lacks access to project {project_id!r}.",
        )
    return project
