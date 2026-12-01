"""POST /projects/{id}/chat endpoint (P5-12, P5-13, G-08)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.authentication.security import get_db, require_project_access
from apps.api.chat.service import GroundedChatService
from apps.api.idempotency import (
    check_idempotent_replay,
    require_idempotency_key,
    store_idempotency_record,
)
from core.contracts import ChatRequest, ChatResponse
from core.project_state.models import EventORM, ProjectORM

router = APIRouter(prefix="/projects", tags=["Chat"])


@router.post("/{id}/chat", response_model=ChatResponse)
def query_project_chat(
    request: Request,
    body: ChatRequest,
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    # G-08: Scope idempotency replay to the current project event sequence so stale answers
    # are never replayed after project state advances.
    current_seq = int(
        session.execute(
            select(func.coalesce(func.max(EventORM.sequence), 0)).where(
                EventORM.project_id == project.id
            )
        ).scalar_one()
    )
    scoped_key = f"{idempotency_key}:seq{current_seq}"[:128]
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        session, request=request, idempotency_key=scoped_key, payload=raw_body
    )
    if replay is not None:
        return replay

    model_router = getattr(request.app.state, "model_router", None)
    service = GroundedChatService(model_router=model_router)
    resp = service.answer_question(session, project=project, request=body)
    content = resp.model_dump_contract()

    store_idempotency_record(
        session,
        request=request,
        idempotency_key=scoped_key,
        payload=raw_body,
        status_code=200,
        response_body=content,
        project_id=project.id,
    )
    return JSONResponse(status_code=200, content=content)
