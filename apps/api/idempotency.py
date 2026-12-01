"""Idempotency-Key validation and replay store for POST write endpoints."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Any

from fastapi import Header, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.errors import ApiHttpError
from core.project_state.event_log import new_id
from core.project_state.models import IdempotencyRecordORM

_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


def require_idempotency_key(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> str:
    """Validate required Idempotency-Key header per openapi.yaml."""
    if not idempotency_key or not _IDEMPOTENCY_KEY_RE.match(idempotency_key):
        raise ApiHttpError(
            status_code=422,
            code="validation_error",
            message="Valid 'Idempotency-Key' header (8..128 chars, [A-Za-z0-9._:-]) is required.",
            details=[{"field": "Idempotency-Key", "reason": "Missing or invalid Idempotency-Key"}],
        )
    return idempotency_key


def hash_request_payload(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def check_idempotent_replay(
    session: Session,
    *,
    request: Request,
    idempotency_key: str,
    payload: Any,
) -> JSONResponse | None:
    """Return cached replay JSONResponse (200) if key exists with identical payload; else 409 on mismatch."""
    req_hash = hash_request_payload(payload)
    existing = session.execute(
        select(IdempotencyRecordORM).where(
            IdempotencyRecordORM.idempotency_key == idempotency_key,
            IdempotencyRecordORM.method == request.method,
            IdempotencyRecordORM.path == request.url.path,
        )
    ).scalar_one_or_none()

    if existing is None:
        return None
    if existing.request_hash != req_hash:
        raise ApiHttpError(
            status_code=409,
            code="idempotency_mismatch",
            message="Idempotency-Key already used with a different request payload.",
        )

    body = dict(existing.response_body_json)
    if "idempotent_replay" in body:
        body["idempotent_replay"] = True
    return JSONResponse(status_code=200, content=body)


def store_idempotency_record(
    session: Session,
    *,
    request: Request,
    idempotency_key: str,
    payload: Any,
    status_code: int,
    response_body: dict[str, Any],
    project_id: str | None = None,
) -> None:
    """Persist idempotency response inside the active DB transaction."""
    req_hash = hash_request_payload(payload)
    session.add(
        IdempotencyRecordORM(
            id=new_id("idem"),
            idempotency_key=idempotency_key,
            method=request.method,
            path=request.url.path,
            project_id=project_id,
            request_hash=req_hash,
            status_code=status_code,
            response_body_json=response_body,
            created_at=datetime.now(UTC),
        )
    )
    session.flush()
