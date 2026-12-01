"""Phase 3 API routes (P3-18): GET /plan, GET /tasks/{task_id}, POST /approvals, GET /findings."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import UTC

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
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
from core.contracts import (
    ApprovalListResponse,
    ApprovalResponse,
    ArtifactDetailResponse,
    FindingCategory,
    FindingsListResponse,
    FindingStatus,
    MasterPlanResponse,
    PendingApprovalItem,
    PlanActionRequest,
    Priority,
    ProjectPhase,
    RecordApprovalRequest,
    Severity,
    TaskDetailResponse,
    TaskListResponse,
    TaskStatus,
)
from core.decision_engine.dependency_graph import promote_unblocked_planned_tasks
from core.decision_engine.next_step import NextStepEngine
from core.project_planner.approval import ApprovalService
from core.project_planner.master_planner import (
    GeneratedPlanSpec,
    MasterPlanner,
    PlannedTaskSpec,
)
from core.project_planner.understanding import ProjectUnderstandingEngine
from core.project_state.manager import (
    ProjectStateManager,
    to_approval_model,
    to_attempt_model,
    to_change_record_model,
    to_decision_model,
    to_evidence_model,
    to_finding_model,
    to_plan_revision_model,
    to_task_model,
)
from core.project_state.models import (
    ApprovalORM,
    AttemptORM,
    ChangeRecordORM,
    DecisionORM,
    EventORM,
    EvidenceORM,
    FindingORM,
    PlanRevisionORM,
    ProjectORM,
    TaskDependencyORM,
    TaskORM,
    UserORM,
)

router = APIRouter(prefix="/projects", tags=["Plan"])
_state_manager = ProjectStateManager()
_next_step = NextStepEngine(_state_manager)
_approval_service = ApprovalService(_state_manager)


def _build_plan_response(session: Session, project: ProjectORM) -> MasterPlanResponse:
    tasks = _state_manager.list_tasks(session, project.id)
    deps_map = _state_manager.get_dependencies_map(session, project.id)
    edges = _state_manager.list_dependency_edges(session, project.id)
    eligible_ids = _next_step.list_eligible_task_ids(session, project.id)

    recent_decisions = list(
        session.execute(
            select(DecisionORM)
            .where(DecisionORM.project_id == project.id)
            .order_by(DecisionORM.created_at.desc())
            .limit(20)
        ).scalars()
    )
    revisions = list(
        session.execute(
            select(PlanRevisionORM)
            .where(PlanRevisionORM.project_id == project.id)
            .order_by(PlanRevisionORM.plan_version.asc())
        ).scalars()
    )
    updated_at = project.updated_at
    if updated_at.tzinfo is None:
        updated_at = updated_at.replace(tzinfo=UTC)

    return MasterPlanResponse(
        schema_version=1,
        project_id=project.id,
        plan_version=project.plan_version,
        plan_status=project.plan_status,  # type: ignore[arg-type]
        current_phase=ProjectPhase(project.current_phase),
        tasks=[to_task_model(t, deps_map.get(t.id, [])) for t in tasks],
        dependencies=edges,
        next_eligible_task_ids=eligible_ids,
        recent_decisions=[to_decision_model(d) for d in recent_decisions],
        revisions=[to_plan_revision_model(r) for r in revisions],
        updated_at=updated_at,
    )


@router.get("/{id}/plan", response_model=MasterPlanResponse)
def get_project_plan(
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    resp = _build_plan_response(session, project)
    return JSONResponse(status_code=200, content=resp.model_dump_contract())


@router.post("/{id}/plan", response_model=MasterPlanResponse)
def create_or_submit_plan(
    request: Request,
    body: PlanActionRequest,
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JSONResponse:
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        session, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    actor = user_to_actor(current_user)
    model_router = getattr(request.app.state, "model_router", None)
    understanding = ProjectUnderstandingEngine(model_router)
    planner = MasterPlanner(model_router, _state_manager)

    if body.mode == "submit":
        if not body.tasks:
            raise ApiHttpError(
                status_code=422,
                code="validation_error",
                message="Submitted plan requires at least one task.",
                details=[{"field": "tasks", "reason": "tasks must be non-empty when mode='submit'"}],
            )
        deps_by_task: dict[str, list[str]] = defaultdict(list)
        for edge in body.dependencies or []:
            deps_by_task[edge.task_id].append(edge.depends_on_task_id)

        specs = [
            PlannedTaskSpec(
                id=t.id,
                name=t.name,
                description=t.description or "",
                phase=t.phase,
                priority=t.priority,
                owner=t.owner,
                scope=list(t.scope),
                acceptance_criteria=list(t.acceptance_criteria),
                depends_on=list(dict.fromkeys(list(t.depends_on or []) + deps_by_task.get(t.id, []))),
                requirement_refs=list(t.requirement_refs or []),
            )
            for t in body.tasks
        ]
        ctx = understanding.build_context(session, project.id)
        planner.generate_plan(
            session,
            project_id=project.id,
            context=ctx,
            actor=actor,
            authored_plan=GeneratedPlanSpec(
                summary=body.summary or f"Developer-submitted plan ({len(specs)} task(s))",
                tasks=specs,
            ),
            require_developer_approval=False,
        )
        promote_unblocked_planned_tasks(session, project.id, actor=actor)
    else:
        use_model = bool(
            model_router is not None
            and (project.settings_json or {}).get("model_consent_granted", False)
        )
        ctx = understanding.build_context(session, project.id, use_model=use_model)
        planner.generate_plan(
            session,
            project_id=project.id,
            context=ctx,
            actor=actor,
            use_model=use_model,
            require_developer_approval=True,
        )

    plan_resp = _build_plan_response(session, project)
    content = plan_resp.model_dump_contract()
    store_idempotency_record(
        session,
        request=request,
        idempotency_key=idempotency_key,
        payload=raw_body,
        status_code=200,
        response_body=content,
        project_id=project.id,
    )
    return JSONResponse(status_code=200, content=content)


@router.get("/{id}/tasks", response_model=TaskListResponse, tags=["Tasks"])
def list_project_tasks(
    status: TaskStatus | None = Query(default=None),
    priority: Priority | None = Query(default=None),
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    stmt = select(TaskORM).where(
        TaskORM.project_id == project.id,
        TaskORM.archived_at.is_(None),
    )
    if status is not None:
        stmt = stmt.where(TaskORM.status == status.value)
    if priority is not None:
        stmt = stmt.where(TaskORM.priority == priority.value)
    stmt = stmt.order_by(TaskORM.created_at.asc(), TaskORM.id.asc())
    rows = list(session.execute(stmt).scalars())
    deps_map = _state_manager.get_dependencies_map(session, project.id)
    resp = TaskListResponse(
        project_id=project.id,
        tasks=[to_task_model(r, deps_map.get(r.id, [])) for r in rows],
        total=len(rows),
    )
    return JSONResponse(status_code=200, content=resp.model_dump_contract())


@router.get("/{id}/tasks/{task_id}", response_model=TaskDetailResponse, tags=["Tasks"])
def get_task_detail(
    task_id: str = Path(...),
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    task = _state_manager.get_task(session, project.id, task_id)

    deps = list(
        session.execute(
            select(TaskDependencyORM.depends_on_task_id)
            .where(TaskDependencyORM.task_id == task.id)
            .order_by(TaskDependencyORM.depends_on_task_id.asc())
        ).scalars()
    )
    dependents = list(
        session.execute(
            select(TaskDependencyORM.task_id)
            .where(TaskDependencyORM.depends_on_task_id == task.id)
            .order_by(TaskDependencyORM.task_id.asc())
        ).scalars()
    )
    attempts = list(
        session.execute(
            select(AttemptORM)
            .where(AttemptORM.task_id == task.id)
            .order_by(AttemptORM.attempt.asc())
        ).scalars()
    )
    evidence = list(
        session.execute(
            select(EvidenceORM)
            .where(EvidenceORM.project_id == project.id, EvidenceORM.task_id == task.id)
            .order_by(EvidenceORM.created_at.asc())
        ).scalars()
    )
    findings = list(
        session.execute(
            select(FindingORM)
            .where(FindingORM.project_id == project.id, FindingORM.task_id == task.id)
            .order_by(FindingORM.created_at.asc())
        ).scalars()
    )
    linked_changes = list(
        session.execute(
            select(ChangeRecordORM)
            .where(ChangeRecordORM.project_id == project.id, ChangeRecordORM.task_id == task.id)
            .order_by(ChangeRecordORM.detected_at.asc())
        ).scalars()
    )
    approvals = list(
        session.execute(
            select(ApprovalORM)
            .where(
                ApprovalORM.project_id == project.id,
                ApprovalORM.subject_ref == f"task:{task.id}",
            )
            .order_by(ApprovalORM.created_at.asc())
        ).scalars()
    )
    decisions = list(
        session.execute(
            select(DecisionORM)
            .where(DecisionORM.project_id == project.id, DecisionORM.task_id == task.id)
            .order_by(DecisionORM.created_at.asc())
        ).scalars()
    )

    resp = TaskDetailResponse(
        schema_version=1,
        task=to_task_model(task, deps),
        dependencies=deps,
        dependents=dependents,
        attempts=[to_attempt_model(a) for a in attempts],
        evidence=[to_evidence_model(e) for e in evidence],
        findings=[to_finding_model(f) for f in findings],
        linked_changes=[to_change_record_model(c) for c in linked_changes],
        approvals=[to_approval_model(ap) for ap in approvals],
        decisions=[to_decision_model(d) for d in decisions],
    )
    return JSONResponse(status_code=200, content=resp.model_dump_contract())


@router.get("/{id}/approvals", response_model=ApprovalListResponse, tags=["Approvals"])
def list_project_approvals(
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    recorded_rows = list(
        session.execute(
            select(ApprovalORM)
            .where(ApprovalORM.project_id == project.id)
            .order_by(ApprovalORM.created_at.asc())
        ).scalars()
    )
    latest_recorded_by_subject: dict[str, ApprovalORM] = {}
    for row in recorded_rows:
        latest_recorded_by_subject[row.subject_ref] = row

    req_events = list(
        session.execute(
            select(EventORM)
            .where(EventORM.project_id == project.id, EventORM.type == "approval.requested")
            .order_by(EventORM.sequence.asc())
        ).scalars()
    )
    pending_items: list[PendingApprovalItem] = []
    for ev in req_events:
        payload = ev.payload_json or {}
        subj = str(payload.get("subject_ref", ""))
        rec = latest_recorded_by_subject.get(subj)
        ev_ts = ev.occurred_at.replace(tzinfo=UTC) if ev.occurred_at.tzinfo is None else ev.occurred_at
        if rec is not None:
            rec_ts = rec.created_at.replace(tzinfo=UTC) if rec.created_at.tzinfo is None else rec.created_at
            if rec_ts >= ev_ts:
                continue
        pending_items.append(
            PendingApprovalItem(
                approval_id=str(payload["approval_id"]),
                action_type=str(payload["action_type"]),  # type: ignore[arg-type]
                subject_ref=subj,
                task_id=ev.task_id,
                summary=str(payload["summary"]),
                diff_ref=payload.get("diff_ref"),
                evidence_refs=list(payload.get("evidence_refs", [])),
                requested_at=ev_ts,
            )
        )

    resp = ApprovalListResponse(
        project_id=project.id,
        pending=pending_items,
        recorded=[to_approval_model(r) for r in recorded_rows],
    )
    return JSONResponse(status_code=200, content=resp.model_dump_contract())


@router.get(
    "/{id}/artifacts/{artifact_id}",
    response_model=ArtifactDetailResponse,
    tags=["Artifacts"],
)
def get_artifact_detail(
    request: Request,
    artifact_id: str = Path(...),
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    store = getattr(request.app.state, "artifact_store", None)
    if store is not None:
        try:
            raw = store.read_bytes(artifact_id)
            meta = store.get_metadata(artifact_id)
            resp = ArtifactDetailResponse(
                artifact_id=artifact_id,
                project_id=project.id,
                content_type=meta.content_type,
                checksum_sha256=meta.checksum_sha256,
                content=raw.decode("utf-8", errors="replace"),
                created_at=meta.created_at,
            )
            return JSONResponse(status_code=200, content=resp.model_dump_contract())
        except FileNotFoundError:
            pass

    ev = session.execute(
        select(EvidenceORM).where(
            EvidenceORM.project_id == project.id,
            (
                (EvidenceORM.id == artifact_id)
                | (EvidenceORM.artifact_ref == f"artifact:{artifact_id}")
                | (EvidenceORM.artifact_ref == artifact_id)
            ),
        )
    ).scalar_one_or_none()
    if ev is None:
        raise ApiHttpError(
            status_code=404,
            code="resource_not_found",
            message=f"Artifact {artifact_id!r} not found in project {project.id!r}.",
        )

    content = json.dumps(
        {
            "evidence_id": ev.id,
            "task_id": ev.task_id,
            "attempt_id": ev.attempt_id,
            "type": ev.type,
            "artifact_ref": ev.artifact_ref,
            "result": ev.result,
            "tool": ev.tool,
            "summary": ev.summary,
            "verified_by_auditor": ev.verified_by_auditor,
            "metadata": ev.metadata_json or {},
        },
        indent=2,
    )
    checksum = ev.checksum_sha256 or hashlib.sha256(content.encode("utf-8")).hexdigest()
    created = ev.created_at.replace(tzinfo=UTC) if ev.created_at.tzinfo is None else ev.created_at
    resp = ArtifactDetailResponse(
        artifact_id=artifact_id,
        project_id=project.id,
        content_type="application/json",
        checksum_sha256=checksum,
        content=content,
        created_at=created,
    )
    return JSONResponse(status_code=200, content=resp.model_dump_contract())


@router.post(
    "/{id}/approvals",
    status_code=201,
    response_model=ApprovalResponse,
    tags=["Approvals"],
)
def record_approval(
    request: Request,
    body: RecordApprovalRequest,
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> JSONResponse:
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        session, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    response = _approval_service.record_approval(
        session,
        project_id=project.id,
        request=body,
        actor=user_to_actor(current_user),
    )
    content = response.model_dump_contract()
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


@router.get("/{id}/findings", response_model=FindingsListResponse, tags=["Findings"])
def list_project_findings(
    severity: Severity | None = Query(default=None),
    category: FindingCategory | None = Query(default=None),
    status: FindingStatus | None = Query(default=None),
    task_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    project: ProjectORM = Depends(require_project_access),
    session: Session = Depends(get_db),
) -> JSONResponse:
    offset = 0
    if cursor is not None:
        if not cursor.isdigit():
            raise ApiHttpError(
                status_code=422,
                code="validation_error",
                message="Invalid pagination cursor.",
                details=[{"field": "cursor", "reason": "Cursor must be a non-negative integer offset"}],
            )
        offset = int(cursor)

    filters = [FindingORM.project_id == project.id]
    if severity is not None:
        filters.append(FindingORM.severity == severity.value)
    if category is not None:
        filters.append(FindingORM.category == category.value)
    if status is not None:
        filters.append(FindingORM.status == status.value)
    if task_id is not None:
        filters.append(FindingORM.task_id == task_id)

    total = int(
        session.execute(select(func.count(FindingORM.id)).where(*filters)).scalar_one()
    )
    rows = list(
        session.execute(
            select(FindingORM)
            .where(*filters)
            .order_by(FindingORM.created_at.desc(), FindingORM.id.asc())
            .offset(offset)
            .limit(limit)
        ).scalars()
    )
    next_cursor = str(offset + limit) if (offset + len(rows)) < total else None

    resp = FindingsListResponse(
        schema_version=1,
        project_id=project.id,
        findings=[to_finding_model(r) for r in rows],
        total=total,
        next_cursor=next_cursor,
    )
    return JSONResponse(status_code=200, content=resp.model_dump_contract())
