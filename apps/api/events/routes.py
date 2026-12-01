"""GET /projects/{id}/events/stream SSE endpoint with gap-free Last-Event-ID replay."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

from apps.api.authentication.security import get_current_user, get_db, require_project_access
from core.contracts import EventEnvelope, EventListResponse
from core.project_state.database import get_session_factory
from core.project_state.event_log import event_orm_to_dict, get_broadcaster, query_events_after
from core.project_state.models import ProjectORM, UserORM

router = APIRouter(prefix="/projects", tags=["Events"])


@router.get("/{id}/events", response_model=EventListResponse)
def list_project_events(
    after_sequence: int = Query(default=0, ge=0),
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    rows = query_events_after(session, project.id, after_sequence)
    events = [EventEnvelope.model_validate(event_orm_to_dict(r)) for r in rows]
    next_seq = (rows[-1].sequence + 1) if rows else None
    resp = EventListResponse(
        project_id=project.id,
        events=events,
        next_sequence=next_seq,
    )
    return JSONResponse(status_code=200, content=resp.model_dump_contract())


def _format_sse(event_dict: dict[str, object]) -> str:
    return (
        f"id: {event_dict['sequence']}\n"
        f"event: {event_dict['type']}\n"
        f"data: {json.dumps(event_dict)}\n\n"
    )


@router.get("/{id}/events/stream")
async def stream_project_events(
    request: Request,
    last_event_id_query: str | None = Query(default=None, alias="last_event_id"),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    replay_only: bool = Query(default=False),
    project: ProjectORM = Depends(require_project_access),
    _user: UserORM = Depends(get_current_user),
) -> StreamingResponse:
    marker = last_event_id_header or last_event_id_query
    factory = getattr(request.app.state, "session_factory", None) or get_session_factory()
    with factory() as session:
        replayed_rows = query_events_after(session, project.id, marker)
        replayed_dicts = [event_orm_to_dict(r) for r in replayed_rows]
    seen_seq = max((int(d["sequence"]) for d in replayed_dicts), default=0)

    broadcaster = get_broadcaster()
    queue = broadcaster.subscribe(project.id)

    async def event_generator() -> AsyncGenerator[str, None]:
        nonlocal seen_seq
        try:
            for evt in replayed_dicts:
                yield _format_sse(evt)
            if replay_only:
                return
            while True:
                if await request.is_disconnected():
                    break
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                seq = int(evt["sequence"])
                if seq > seen_seq:
                    seen_seq = seq
                    yield _format_sse(evt)
        finally:
            broadcaster.unsubscribe(project.id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
