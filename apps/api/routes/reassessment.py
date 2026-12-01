"""API routes for M4 Intelligent Project Phase Reassessment."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path as FsPath
from typing import Any, Literal

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.authentication.security import (
    get_current_user,
    get_db,
    require_project_access,
    user_to_actor,
)
from apps.api.errors import ApiHttpError
from apps.api.idempotency import (
    check_idempotent_replay,
    require_idempotency_key,
    store_idempotency_record,
)
from core.orchestrator.engine import CentralDecisionEngine
from core.project_state.errors import InvalidTransitionError
from core.project_state.models import PhaseReassessmentORM, ProjectORM, UserORM

router = APIRouter(prefix="/projects", tags=["Reassessment"])
_engine = CentralDecisionEngine()


class ReassessmentModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TriggerReassessmentRequest(ReassessmentModel):
    workspace_path: str | None = Field(default=None, max_length=1024)


class DecideReassessmentRequest(ReassessmentModel):
    decision: Literal["approve", "reject", "partial"]
    approved_change_ids: list[str] = Field(default_factory=list)
    comment: str | None = Field(default=None, max_length=4000)


class ReassessmentResponse(ReassessmentModel):
    id: str
    project_id: str
    base_plan_version: int
    applied_plan_version: int | None = None
    status: str
    responsible_agent: str
    confidence: float
    uncertainties: list[str]
    summary: str
    observed_state: dict[str, Any]
    inconsistencies: list[dict[str, Any]]
    proposed_changes: list[dict[str, Any]]
    original_plan: dict[str, Any]
    proposed_plan: dict[str, Any]
    decision_comment: str | None = None
    created_at: datetime
    decided_at: datetime | None = None


class ReassessmentListResponse(ReassessmentModel):
    project_id: str
    reassessments: list[ReassessmentResponse]
    total: int


def _to_response(row: PhaseReassessmentORM) -> ReassessmentResponse:
    return ReassessmentResponse(
        id=row.id,
        project_id=row.project_id,
        base_plan_version=row.base_plan_version,
        applied_plan_version=row.applied_plan_version,
        status=row.status,
        responsible_agent=row.responsible_agent,
        confidence=row.confidence,
        uncertainties=list(row.uncertainties_json or []),
        summary=row.summary,
        observed_state=dict(row.observed_state_json or {}),
        inconsistencies=list(row.inconsistencies_json or []),
        proposed_changes=list(row.proposed_changes_json or []),
        original_plan=dict(row.original_plan_json or {}),
        proposed_plan=dict(row.proposed_plan_json or {}),
        decision_comment=row.decision_comment,
        created_at=row.created_at,
        decided_at=row.decided_at,
    )


@router.post("/{id}/reassessments", status_code=201, response_model=ReassessmentResponse)
def trigger_reassessment(
    request: Request,
    body: TriggerReassessmentRequest,
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        db, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    ws_dir: FsPath | None = None
    if body.workspace_path:
        cand = FsPath(body.workspace_path)
        if cand.is_dir():
            ws_dir = cand

    row = _engine.reassess_project(
        db,
        project_id=project.id,
        workspace_dir=ws_dir,
        actor=user_to_actor(current_user),
    )
    resp = _to_response(row).model_dump(mode="json")
    store_idempotency_record(
        db,
        request=request,
        idempotency_key=idempotency_key,
        payload=raw_body,
        status_code=201,
        response_body=resp,
        project_id=project.id,
    )
    return JSONResponse(status_code=201, content=resp)


@router.get("/{id}/reassessments", response_model=ReassessmentListResponse)
def list_reassessments(
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    rows = list(
        db.execute(
            select(PhaseReassessmentORM)
            .where(PhaseReassessmentORM.project_id == project.id)
            .order_by(PhaseReassessmentORM.created_at.desc())
        ).scalars()
    )
    resp = ReassessmentListResponse(
        project_id=project.id,
        reassessments=[_to_response(r) for r in rows],
        total=len(rows),
    )
    return JSONResponse(status_code=200, content=resp.model_dump(mode="json"))


@router.get("/{id}/reassessments/{reassessment_id}", response_model=ReassessmentResponse)
def get_reassessment(
    reassessment_id: str = Path(...),
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    row = db.get(PhaseReassessmentORM, reassessment_id)
    if row is None or row.project_id != project.id:
        raise ApiHttpError(
            status_code=404,
            code="resource_not_found",
            message=f"Reassessment {reassessment_id!r} not found.",
        )
    return JSONResponse(status_code=200, content=_to_response(row).model_dump(mode="json"))


@router.post("/{id}/reassessments/{reassessment_id}/decision", response_model=ReassessmentResponse)
def decide_reassessment(
    request: Request,
    body: DecideReassessmentRequest,
    reassessment_id: str = Path(...),
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        db, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    try:
        row = _engine.reassessment.decide_reassessment(
            db,
            project_id=project.id,
            reassessment_id=reassessment_id,
            decision=body.decision,
            approved_change_ids=body.approved_change_ids,
            comment=body.comment,
            actor=user_to_actor(current_user),
        )
    except InvalidTransitionError as exc:
        raise ApiHttpError(status_code=409, code="conflict", message=str(exc)) from exc

    resp = _to_response(row).model_dump(mode="json")
    store_idempotency_record(
        db,
        request=request,
        idempotency_key=idempotency_key,
        payload=raw_body,
        status_code=200,
        response_body=resp,
        project_id=project.id,
    )
    return JSONResponse(status_code=200, content=resp)
