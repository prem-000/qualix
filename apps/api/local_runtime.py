"""Loopback-only authentication and lifecycle endpoints for the extension-managed runtime."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
import uuid
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from apps.api.authentication.security import (
    get_current_user,
    get_db,
    hash_password,
    issue_token_pair,
    verify_password,
)
from apps.api.errors import ApiHttpError
from core.contracts import TokenResponse
from core.project_state.models import UserORM

router = APIRouter(prefix="/local", tags=["Local Runtime"])

_DASHBOARD_TICKET_TTL_SECONDS = 60
_dashboard_tickets: dict[str, tuple[str, float]] = {}
_dashboard_tickets_lock = threading.Lock()


class LocalBootstrapRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=16, max_length=256)
    display_name: str = Field(min_length=1, max_length=128)


class DashboardTicketRequest(BaseModel):
    pass


class DashboardTicketExchangeRequest(BaseModel):
    code: str = Field(min_length=32, max_length=128)


class DashboardTicketResponse(BaseModel):
    code: str
    expires_in: int


class LocalRuntimeStatus(BaseModel):
    status: str
    database: str
    orchestrator: str
    agents: list[str]


def _require_local_runtime() -> None:
    if os.environ.get("QAG_LOCAL_RUNTIME") != "1":
        raise ApiHttpError(
            status_code=404,
            code="not_found",
            message="Local runtime endpoints are disabled.",
        )


def _require_runtime_key(supplied_key: str | None) -> None:
    expected_key = os.environ.get("QAG_LOCAL_BOOTSTRAP_KEY", "")
    if not expected_key or not supplied_key or not hmac.compare_digest(supplied_key, expected_key):
        raise ApiHttpError(
            status_code=401,
            code="authentication_required",
            message="The local runtime credential is missing or invalid.",
        )


def _token_response(user: UserORM, client: str) -> TokenResponse:
    access_token, refresh_token, expires_in = issue_token_pair(user, client=client)
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="Bearer",
        expires_in=expires_in,
        scope=["projects:read", "projects:write"],
    )


@router.get("/status", response_model=LocalRuntimeStatus)
def local_runtime_status(
    request: Request,
    x_qag_runtime_key: str | None = Header(default=None),
    session: Session = Depends(get_db),
) -> LocalRuntimeStatus:
    _require_local_runtime()
    _require_runtime_key(x_qag_runtime_key)
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise ApiHttpError(
            status_code=503,
            code="runtime_not_ready",
            message="The local QAG database is not ready.",
        ) from exc

    orchestrator_ready = getattr(request.app.state, "central_decision_engine", None) is not None
    agents = list(getattr(request.app.state, "registered_agent_ids", ()))
    if not orchestrator_ready or not agents:
        raise ApiHttpError(
            status_code=503,
            code="runtime_not_ready",
            message="The local QAG orchestrator or specialist registry is not ready.",
        )
    return LocalRuntimeStatus(
        status="ok",
        database="ready",
        orchestrator="ready",
        agents=agents,
    )


@router.post("/bootstrap", response_model=TokenResponse)
def bootstrap_local_profile(
    body: LocalBootstrapRequest,
    x_qag_runtime_key: str | None = Header(default=None),
    session: Session = Depends(get_db),
) -> TokenResponse:
    _require_local_runtime()
    _require_runtime_key(x_qag_runtime_key)

    user = session.execute(select(UserORM).where(UserORM.email == body.email)).scalar_one_or_none()
    if user is None:
        existing_user = session.execute(select(UserORM.id).limit(1)).first()
        if existing_user is not None:
            raise ApiHttpError(
                status_code=409,
                code="local_profile_conflict",
                message="The local database already contains a different user profile.",
            )
        user = UserORM(
            id=f"usr_local_{uuid.uuid4().hex}",
            email=body.email,
            password_hash=hash_password(body.password),
            display_name=body.display_name,
        )
        session.add(user)
        session.flush()
    elif not verify_password(body.password, user.password_hash):
        raise ApiHttpError(
            status_code=409,
            code="local_profile_conflict",
            message="The stored local profile credentials do not match this database.",
        )

    return _token_response(user, client="vscode_extension")


@router.post("/dashboard/ticket", response_model=DashboardTicketResponse)
def create_dashboard_ticket(
    _body: DashboardTicketRequest,
    current_user: UserORM = Depends(get_current_user),
) -> DashboardTicketResponse:
    _require_local_runtime()
    raw_code = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw_code.encode("utf-8")).hexdigest()
    now = time.monotonic()
    with _dashboard_tickets_lock:
        expired = [key for key, (_, expires_at) in _dashboard_tickets.items() if expires_at <= now]
        for key in expired:
            del _dashboard_tickets[key]
        _dashboard_tickets[digest] = (
            current_user.id,
            now + _DASHBOARD_TICKET_TTL_SECONDS,
        )
    return DashboardTicketResponse(code=raw_code, expires_in=_DASHBOARD_TICKET_TTL_SECONDS)


@router.post("/dashboard/exchange", response_model=TokenResponse)
def exchange_dashboard_ticket(
    body: DashboardTicketExchangeRequest,
    session: Session = Depends(get_db),
) -> TokenResponse:
    _require_local_runtime()
    digest = hashlib.sha256(body.code.encode("utf-8")).hexdigest()
    now = time.monotonic()
    with _dashboard_tickets_lock:
        ticket = _dashboard_tickets.pop(digest, None)
    if ticket is None or ticket[1] <= now:
        raise ApiHttpError(
            status_code=401,
            code="invalid_dashboard_ticket",
            message="The local dashboard sign-in link is invalid or expired.",
        )
    user = session.get(UserORM, ticket[0])
    if user is None:
        raise ApiHttpError(
            status_code=401,
            code="invalid_dashboard_ticket",
            message="The local dashboard profile is no longer available.",
        )
    return _token_response(user, client="web")


def _stop_uvicorn_server(server: Any) -> None:
    server.should_exit = True


@router.post("/shutdown")
def request_local_shutdown(
    request: Request,
    background_tasks: BackgroundTasks,
    x_qag_runtime_key: str | None = Header(default=None),
) -> dict[str, str]:
    _require_local_runtime()
    _require_runtime_key(x_qag_runtime_key)
    server = getattr(request.app.state, "qag_uvicorn_server", None)
    if server is None:
        raise ApiHttpError(
            status_code=503,
            code="runtime_shutdown_unavailable",
            message="The local runtime launcher does not expose a shutdown controller.",
        )
    background_tasks.add_task(_stop_uvicorn_server, server)
    return {"status": "stopping"}
