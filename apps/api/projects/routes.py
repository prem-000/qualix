"""POST /projects and GET /projects/{id} endpoints."""

from __future__ import annotations

from datetime import UTC

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.authentication.security import (
    get_current_user,
    get_db,
    require_project_access,
)
from apps.api.errors import ApiHttpError
from apps.api.idempotency import (
    check_idempotent_replay,
    require_idempotency_key,
    store_idempotency_record,
)
from core.contracts import (
    ProjectListResponse,
    ProjectSettings,
    ProjectSummaryResponse,
    RegisterProjectRequest,
    TaskCountsByStatus,
    TaskStatus,
    UpdateSettingsRequest,
)
from core.project_state.manager import ProjectStateManager, to_project_model
from core.project_state.models import (
    ChangeRecordORM,
    EventORM,
    FindingORM,
    ProjectMembershipORM,
    ProjectORM,
    TaskORM,
    UserORM,
)

router = APIRouter(prefix="/projects", tags=["Projects"])
_state_manager = ProjectStateManager()


def _build_project_summary(session: Session, project: ProjectORM) -> ProjectSummaryResponse:
    counts = {status.value: 0 for status in TaskStatus}
    rows = session.execute(
        select(TaskORM.status, func.count(TaskORM.id))
        .where(TaskORM.project_id == project.id, TaskORM.archived_at.is_(None))
        .group_by(TaskORM.status)
    ).all()
    for st, cnt in rows:
        counts[str(st)] = int(cnt)

    open_findings = session.execute(
        select(func.count(FindingORM.id)).where(
            FindingORM.project_id == project.id,
            FindingORM.status.in_(["open", "confirmed", "rework_requested"]),
        )
    ).scalar_one()

    last_seq = session.execute(
        select(func.coalesce(func.max(EventORM.sequence), 0)).where(
            EventORM.project_id == project.id
        )
    ).scalar_one()

    last_sync_at = session.execute(
        select(func.max(ChangeRecordORM.detected_at)).where(
            ChangeRecordORM.project_id == project.id
        )
    ).scalar_one()
    if last_sync_at is not None and last_sync_at.tzinfo is None:
        last_sync_at = last_sync_at.replace(tzinfo=UTC)

    return ProjectSummaryResponse(
        project=to_project_model(project),
        task_counts=TaskCountsByStatus(**counts),
        open_findings_count=int(open_findings),
        pending_approvals_count=1 if project.plan_status == "pending_approval" else 0,
        last_sequence=int(last_seq),
        last_sync_at=last_sync_at,
    )


@router.get("", response_model=ProjectListResponse)
def list_projects(
    current_user: UserORM = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JSONResponse:
    member_pids = select(ProjectMembershipORM.project_id).where(
        ProjectMembershipORM.user_id == current_user.id
    )
    rows = list(
        session.execute(
            select(ProjectORM)
            .where(
                (ProjectORM.owner.in_([current_user.id, current_user.email]))
                | (ProjectORM.id.in_(member_pids))
            )
            .order_by(ProjectORM.created_at.desc(), ProjectORM.id.asc())
        ).scalars()
    )
    resp = ProjectListResponse(
        projects=[to_project_model(r) for r in rows],
        total=len(rows),
    )
    return JSONResponse(status_code=200, content=resp.model_dump_contract())


@router.post("", status_code=201, response_model=ProjectSummaryResponse)
def register_project(
    request: Request,
    body: RegisterProjectRequest,
    idempotency_key: str = Depends(require_idempotency_key),
    current_user: UserORM = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JSONResponse:
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        session, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    if body.id and session.get(ProjectORM, body.id) is not None:
        raise ApiHttpError(
            status_code=409,
            code="conflict",
            message=f"Project {body.id!r} already exists.",
        )

    project = _state_manager.create_project(
        session,
        project_id=body.id,
        name=body.name,
        owner=current_user.id,
        owner_user_id=current_user.id,
        repository_url=body.repository_url,
        settings=body.settings,
        requirements=[r.model_dump() for r in body.requirement_texts],
    )
    summary = _build_project_summary(session, project)
    content = summary.model_dump_contract()
    store_idempotency_record(
        session,
        request=request,
        idempotency_key=idempotency_key,
        payload=raw_body,
        status_code=201,
        response_body=content,
        project_id=project.id,
    )
    return JSONResponse(status_code=201, content=content)


@router.get("/{id}", response_model=ProjectSummaryResponse)
def get_project_summary(
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    return JSONResponse(
        status_code=200, content=_build_project_summary(session, project).model_dump_contract()
    )


@router.get("/{id}/settings", response_model=ProjectSettings, tags=["Settings"])
def get_project_settings(
    project: ProjectORM = Depends(require_project_access),
) -> JSONResponse:
    settings = ProjectSettings.model_validate(project.settings_json or {})
    return JSONResponse(status_code=200, content=settings.model_dump_contract())


@router.patch("/{id}/settings", response_model=ProjectSettings, tags=["Settings"])
def update_project_settings(
    body: UpdateSettingsRequest,
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JSONResponse:
    current = ProjectSettings.model_validate(project.settings_json or {})
    updates = body.model_dump(exclude_none=True, mode="json")
    updated = current.model_copy(update=updates)
    project.settings_json = updated.model_dump(mode="json")
    _state_manager.record_audit_log(
        session,
        project_id=project.id,
        actor={"kind": "user", "name": current_user.display_name, "id": current_user.id},
        action="project.settings.updated",
        target=f"plan:{project.id}",
        details=updates,
    )
    session.flush()
    return JSONResponse(status_code=200, content=updated.model_dump_contract())
