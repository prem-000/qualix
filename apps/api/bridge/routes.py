"""Universal Agent Bridge routes: agent sessions, context bundle, task claim, evidence/findings."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api.authentication.security import (
    get_current_user,
    get_db,
    require_project_access,
)
from apps.api.bridge.schemas import (
    AgentHeartbeatRequest,
    AgentListResponse,
    AgentSessionResponse,
    ClaimTaskRequest,
    ClaimTaskResponse,
    ProjectContextBundleResponse,
    RecordDecisionRequest,
    RecordDecisionResponse,
    RegisterAgentRequest,
    ReportIdeCapabilitiesRequest,
    ReportIdeCapabilitiesResponse,
    ScopeCheckRequest,
    ScopeCheckResponse,
    ScopeConflictItem,
    SubmitEvidenceRequest,
    SubmitEvidenceResponse,
    SubmitFindingRequest,
    SubmitFindingResponse,
    SubmitIdeAssistanceRequest,
    SubmitIdeAssistanceResponse,
    UpdateTaskStatusRequest,
    UpdateTaskStatusResponse,
)
from apps.api.chat.retriever import retrieve_project_context
from apps.api.errors import ApiHttpError
from apps.api.idempotency import (
    check_idempotent_replay,
    require_idempotency_key,
    store_idempotency_record,
)
from core.contracts import (
    Actor,
    ActorKind,
    AttemptOutcome,
    FindingStatus,
    TaskStatus,
)
from qag_event_schemas.models import EventType
from core.contracts.scope import is_sensitive_host_path, normalize_relative_path
from core.decision_engine.dependency_graph import are_dependencies_verified
from core.decision_engine.next_step import NextStepEngine
from core.decision_engine.scope_overlap import (
    find_active_scope_conflicts,
    path_matches_scope,
    scopes_overlap,
)
from core.decision_engine.state_machine import transition_task
from core.project_state.errors import (
    InvalidTransitionError,
    PlanApprovalRequiredError,
    TaskNotFoundError,
)
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import ProjectStateManager
from core.project_state.models import (
    AgentSessionORM,
    AttemptORM,
    AuditLogORM,
    DecisionORM,
    EvidenceORM,
    FindingORM,
    ProjectORM,
    TaskDependencyORM,
    TaskORM,
    UserORM,
)

router = APIRouter(prefix="/projects", tags=["Bridge"])
_state_manager = ProjectStateManager()
_next_step = NextStepEngine(_state_manager)
_SESSION_STALE_AFTER = timedelta(minutes=30)


def _to_session_response(row: AgentSessionORM) -> AgentSessionResponse:
    return AgentSessionResponse(
        id=row.id,
        project_id=row.project_id,
        user_id=row.user_id,
        agent_name=row.agent_name,
        environment=row.environment,
        client_kind=row.client_kind,
        status=row.status,  # type: ignore[arg-type]
        current_task_id=row.current_task_id,
        leased_scope=list(row.leased_scope_json or []),
        metadata=dict(row.metadata_json or {}),
        started_at=row.started_at,
        last_heartbeat_at=row.last_heartbeat_at,
        ended_at=row.ended_at,
    )


def _agent_actor(session_row: AgentSessionORM) -> Actor:
    return Actor(
        kind=ActorKind.AGENT,
        name=session_row.agent_name,
        id=session_row.id,
    )


def _require_active_session(
    db: Session, *, project_id: str, session_id: str
) -> AgentSessionORM:
    row = db.get(AgentSessionORM, session_id)
    if row is None or row.project_id != project_id:
        raise ApiHttpError(
            status_code=404,
            code="resource_not_found",
            message=f"Agent session {session_id!r} not found in project {project_id!r}.",
        )
    if row.status in ("closed", "expired"):
        raise ApiHttpError(
            status_code=409,
            code="conflict",
            message=f"Agent session {session_id!r} is {row.status}.",
        )
    return row


def _validate_scope_patterns(patterns: list[str]) -> list[str]:
    cleaned: list[str] = []
    for raw in patterns:
        norm = raw.replace("\\", "/").strip()
        while norm.startswith("./"):
            norm = norm[2:]
        if not norm or norm.startswith("/") or ".." in norm.split("/"):
            raise ApiHttpError(
                status_code=422,
                code="validation_error",
                message=f"Invalid workspace scope pattern: {raw!r}.",
            )
        if is_sensitive_host_path(norm.replace("*", "x")):
            raise ApiHttpError(
                status_code=403,
                code="forbidden",
                message=f"Scope pattern {raw!r} targets a protected/sensitive path.",
            )
        cleaned.append(norm)
    return cleaned


def _active_other_sessions(
    db: Session, *, project_id: str, exclude_session_id: str | None = None
) -> list[AgentSessionORM]:
    cutoff = datetime.now(UTC) - _SESSION_STALE_AFTER
    rows = list(
        db.execute(
            select(AgentSessionORM).where(
                AgentSessionORM.project_id == project_id,
                AgentSessionORM.status.in_(("active", "idle")),
                AgentSessionORM.last_heartbeat_at >= cutoff,
            )
        ).scalars()
    )
    if exclude_session_id is None:
        return rows
    return [r for r in rows if r.id != exclude_session_id]


def _record_audit(
    db: Session,
    *,
    project_id: str,
    actor: Actor,
    action: str,
    target: str,
    details: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditLogORM(
            id=new_id("aud"),
            project_id=project_id,
            actor_json=actor.model_dump(mode="json"),
            action=action,
            target=target,
            details_json=details,
            created_at=datetime.now(UTC),
        )
    )


@router.post("/{id}/agents/register", status_code=201, response_model=AgentSessionResponse)
def register_agent_session(
    request: Request,
    body: RegisterAgentRequest,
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

    leased_scope = _validate_scope_patterns(body.leased_scope)
    now = datetime.now(UTC)
    row = AgentSessionORM(
        id=new_id("agt"),
        project_id=project.id,
        user_id=current_user.id,
        agent_name=body.agent_name,
        environment=body.environment,
        client_kind=body.client_kind,
        status="active",
        current_task_id=None,
        leased_scope_json=leased_scope,
        metadata_json=body.metadata,
        started_at=now,
        last_heartbeat_at=now,
    )
    db.add(row)
    db.flush()

    actor = _agent_actor(row)
    _record_audit(
        db,
        project_id=project.id,
        actor=actor,
        action="agent.session_registered",
        target=f"agent_session:{row.id}",
        details={"environment": row.environment, "client_kind": row.client_kind},
    )

    resp = _to_session_response(row).model_dump(mode="json")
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


@router.get("/{id}/agents", response_model=AgentListResponse)
def list_agent_sessions(
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    rows = list(
        db.execute(
            select(AgentSessionORM)
            .where(AgentSessionORM.project_id == project.id)
            .order_by(AgentSessionORM.last_heartbeat_at.desc())
        ).scalars()
    )
    resp = AgentListResponse(
        project_id=project.id,
        sessions=[_to_session_response(r) for r in rows],
        total=len(rows),
    )
    return JSONResponse(status_code=200, content=resp.model_dump(mode="json"))


@router.post("/{id}/agents/{session_id}/heartbeat", response_model=AgentSessionResponse)
def heartbeat_agent_session(
    body: AgentHeartbeatRequest,
    session_id: str = Path(...),
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    row = _require_active_session(db, project_id=project.id, session_id=session_id)
    row.status = body.status
    if body.current_task_id is not None:
        row.current_task_id = body.current_task_id
    if body.leased_scope is not None:
        row.leased_scope_json = _validate_scope_patterns(body.leased_scope)
    row.last_heartbeat_at = datetime.now(UTC)
    db.flush()
    return JSONResponse(status_code=200, content=_to_session_response(row).model_dump(mode="json"))


@router.post("/{id}/agents/{session_id}/close", response_model=AgentSessionResponse)
def close_agent_session(
    session_id: str = Path(...),
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    row = _require_active_session(db, project_id=project.id, session_id=session_id)
    now = datetime.now(UTC)
    row.status = "closed"
    row.ended_at = now
    row.last_heartbeat_at = now
    row.leased_scope_json = []
    db.flush()

    actor = _agent_actor(row)
    _record_audit(
        db,
        project_id=project.id,
        actor=actor,
        action="agent.session_closed",
        target=f"agent_session:{row.id}",
    )
    return JSONResponse(status_code=200, content=_to_session_response(row).model_dump(mode="json"))


@router.post("/{id}/agents/scope-check", response_model=ScopeCheckResponse)
def check_agent_scope(
    body: ScopeCheckRequest,
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    norm_paths: list[str] = []
    for p in body.paths:
        try:
            norm = normalize_relative_path(p)
        except ValueError as exc:
            raise ApiHttpError(
                status_code=422, code="validation_error", message=str(exc)
            ) from exc
        if is_sensitive_host_path(norm):
            raise ApiHttpError(
                status_code=403,
                code="forbidden",
                message=f"Access to sensitive path {norm!r} is forbidden.",
            )
        norm_paths.append(norm)

    other_sessions = _active_other_sessions(
        db, project_id=project.id, exclude_session_id=body.session_id
    )
    current_task_id: str | None = None
    if body.session_id:
        sess = db.get(AgentSessionORM, body.session_id)
        if sess and sess.project_id == project.id:
            current_task_id = sess.current_task_id

    active_tasks = list(
        db.execute(
            select(TaskORM).where(
                TaskORM.project_id == project.id,
                TaskORM.archived_at.is_(None),
                TaskORM.status.in_(
                    (
                        TaskStatus.ASSIGNED.value,
                        TaskStatus.IN_PROGRESS.value,
                        TaskStatus.VERIFICATION.value,
                    )
                ),
            )
        ).scalars()
    )

    conflicts: list[ScopeConflictItem] = []
    for norm in norm_paths:
        for sess in other_sessions:
            leased = list(sess.leased_scope_json or [])
            if leased and path_matches_scope(norm, leased):
                conflicts.append(
                    ScopeConflictItem(
                        path=norm,
                        conflict_source="agent_session",
                        conflicting_id=sess.id,
                        conflicting_label=f"{sess.agent_name} ({sess.environment})",
                        overlapping_patterns=leased,
                    )
                )
        for task in active_tasks:
            if task.id == current_task_id:
                continue
            scope = list(task.scope_json or [])
            if scope and path_matches_scope(norm, scope):
                conflicts.append(
                    ScopeConflictItem(
                        path=norm,
                        conflict_source="active_task",
                        conflicting_id=task.id,
                        conflicting_label=task.name,
                        overlapping_patterns=scope,
                    )
                )

    resp = ScopeCheckResponse(
        project_id=project.id,
        allowed=len(conflicts) == 0,
        conflicts=conflicts,
    )
    return JSONResponse(status_code=200, content=resp.model_dump(mode="json"))


@router.get("/{id}/context", response_model=ProjectContextBundleResponse)
def get_project_context_bundle(
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    ctx = retrieve_project_context(db, project=project, question="project context bundle")
    eligible_ids = _next_step.list_eligible_task_ids(db, project.id)
    active_sessions = _active_other_sessions(db, project_id=project.id)

    resp = ProjectContextBundleResponse(
        project_id=project.id,
        project_name=project.name,
        repository_url=project.repository_url,
        plan_version=project.plan_version,
        plan_status=project.plan_status,
        current_phase=project.current_phase,
        context_sequence=ctx.context_sequence,
        data_stale=ctx.data_stale,
        next_eligible_task_ids=eligible_ids,
        tasks=[
            {
                "id": t.id,
                "name": t.name,
                "description": t.description,
                "status": t.status,
                "priority": t.priority,
                "owner": t.owner,
                "scope": list(t.scope_json or []),
                "acceptance_criteria": list(t.acceptance_criteria_json or []),
                "evidence_count": t.evidence_count,
                "rework_reason": t.rework_reason,
                "blocked_reason": t.blocked_reason,
            }
            for t in ctx.tasks
        ],
        requirements=[
            {"id": r.id, "text": r.text, "source": r.source, "status": r.status}
            for r in ctx.requirements
        ],
        open_findings=[
            {
                "id": f.id,
                "task_id": f.task_id,
                "category": f.category,
                "severity": f.severity,
                "status": f.status,
                "title": f.title,
                "message": f.message,
                "file_refs": list(f.file_refs_json or []),
            }
            for f in ctx.findings
            if f.status in ("open", "confirmed", "rework_requested")
        ],
        recent_changes=[
            {
                "id": c.id,
                "task_id": c.task_id,
                "path": c.path,
                "change_type": c.change_type,
                "conflict_detected": c.conflict_detected,
                "diff_summary": c.diff_summary,
                "detected_at": c.detected_at.isoformat(),
            }
            for c in ctx.changes[:25]
        ],
        recent_decisions=[
            {
                "id": d.id,
                "task_id": d.task_id,
                "kind": d.kind,
                "rationale": d.rationale,
                "evidence_refs": list(d.evidence_refs_json or []),
            }
            for d in ctx.decisions[:20]
        ],
        recent_evidence=[
            {
                "id": e.id,
                "task_id": e.task_id,
                "type": e.type,
                "result": e.result,
                "artifact_ref": e.artifact_ref,
                "summary": e.summary,
            }
            for e in ctx.evidence[:20]
        ],
        active_agent_sessions=[_to_session_response(s) for s in active_sessions],
    )
    return JSONResponse(status_code=200, content=resp.model_dump(mode="json"))


@router.post("/{id}/tasks/{task_id}/claim", response_model=ClaimTaskResponse)
def claim_task(
    body: ClaimTaskRequest,
    task_id: str = Path(...),
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    if project.plan_status != "active":
        raise ApiHttpError(
            status_code=409,
            code="conflict",
            message=f"Cannot claim tasks while plan_status is {project.plan_status!r}.",
        )

    session_row = _require_active_session(db, project_id=project.id, session_id=body.session_id)
    try:
        task = _state_manager.get_task(db, project.id, task_id)
    except TaskNotFoundError as exc:
        raise ApiHttpError(status_code=404, code="task_not_found", message=str(exc)) from exc

    if task.status != TaskStatus.READY.value:
        raise ApiHttpError(
            status_code=409,
            code="invalid_state_transition",
            message=f"Task {task_id!r} must be Ready to claim (current={task.status!r}).",
        )

    all_tasks = list(
        db.execute(
            select(TaskORM).where(TaskORM.project_id == project.id, TaskORM.archived_at.is_(None))
        ).scalars()
    )
    tasks_by_id = {t.id: t for t in all_tasks}
    dep_rows = list(
        db.execute(
            select(TaskDependencyORM).where(TaskDependencyORM.task_id == task.id)
        ).scalars()
    )
    deps_map = {task.id: [d.depends_on_task_id for d in dep_rows]}
    if not are_dependencies_verified(task.id, tasks_by_id, deps_map):
        raise ApiHttpError(
            status_code=409,
            code="conflict",
            message=f"Task {task_id!r} has unverified prerequisite dependencies.",
        )

    active_tasks = [
        t
        for t in all_tasks
        if t.status
        in (
            TaskStatus.ASSIGNED.value,
            TaskStatus.IN_PROGRESS.value,
            TaskStatus.VERIFICATION.value,
        )
    ]
    task_conflicts = find_active_scope_conflicts(task, active_tasks)
    if task_conflicts:
        conflict_id = task_conflicts[0].conflicting_task_id
        raise ApiHttpError(
            status_code=409,
            code="conflict",
            message=f"Task {task_id!r} scope overlaps active task {conflict_id!r}.",
        )

    lease_scope = (
        _validate_scope_patterns(body.leased_scope)
        if body.leased_scope is not None
        else list(task.scope_json or [])
    )
    other_sessions = _active_other_sessions(
        db, project_id=project.id, exclude_session_id=session_row.id
    )
    for other in other_sessions:
        other_scope = list(other.leased_scope_json or [])
        if other_scope and scopes_overlap(lease_scope, other_scope):
            raise ApiHttpError(
                status_code=409,
                code="conflict",
                message=f"Scope overlaps active agent session {other.id!r} ({other.agent_name}).",
            )

    max_attempt = int(
        db.execute(
            select(func.coalesce(func.max(AttemptORM.attempt), 0)).where(
                AttemptORM.task_id == task.id
            )
        ).scalar_one()
    )
    next_attempt = max_attempt + 1
    attempt_row = AttemptORM(
        id=new_id("att"),
        task_id=task.id,
        attempt=next_attempt,
        agent=session_row.agent_name,
        outcome=AttemptOutcome.IN_PROGRESS.value,
        tool_calls_used=0,
        evidence_refs_json=[],
        started_at=datetime.now(UTC),
    )
    db.add(attempt_row)
    db.flush()

    actor = _agent_actor(session_row)
    try:
        task = transition_task(
            db,
            project_id=project.id,
            task_id=task.id,
            to_status=TaskStatus.ASSIGNED,
            expected_version=task.version,
            actor=actor,
        )
        task.current_attempt = next_attempt
        task = transition_task(
            db,
            project_id=project.id,
            task_id=task.id,
            to_status=TaskStatus.IN_PROGRESS,
            expected_version=task.version,
            actor=actor,
        )
    except (InvalidTransitionError, PlanApprovalRequiredError) as exc:
        raise ApiHttpError(
            status_code=409, code="invalid_state_transition", message=str(exc)
        ) from exc

    session_row.current_task_id = task.id
    session_row.leased_scope_json = lease_scope
    session_row.last_heartbeat_at = datetime.now(UTC)
    db.flush()

    _record_audit(
        db,
        project_id=project.id,
        actor=actor,
        action="task.claimed",
        target=f"task:{task.id}",
        details={"session_id": session_row.id, "attempt": next_attempt, "scope": lease_scope},
    )

    resp = ClaimTaskResponse(
        project_id=project.id,
        task_id=task.id,
        task_status=TaskStatus(task.status),
        attempt_id=attempt_row.id,
        attempt=next_attempt,
        session=_to_session_response(session_row),
    )
    return JSONResponse(status_code=200, content=resp.model_dump(mode="json"))


@router.patch("/{id}/tasks/{task_id}/status", response_model=UpdateTaskStatusResponse)
def update_task_status_from_agent(
    body: UpdateTaskStatusRequest,
    task_id: str = Path(...),
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    session_row = _require_active_session(db, project_id=project.id, session_id=body.session_id)
    try:
        task = _state_manager.get_task(db, project.id, task_id)
    except TaskNotFoundError as exc:
        raise ApiHttpError(status_code=404, code="task_not_found", message=str(exc)) from exc

    if body.status == TaskStatus.VERIFIED:
        raise ApiHttpError(
            status_code=403,
            code="forbidden",
            message=(
                "External agents cannot mark tasks Verified directly; "
                "transition to Verification."
            ),
        )

    prev = TaskStatus(task.status)
    actor = _agent_actor(session_row)
    try:
        updated = transition_task(
            db,
            project_id=project.id,
            task_id=task.id,
            to_status=body.status,
            expected_version=task.version,
            actor=actor,
            blocked_reason=body.blocked_reason,
            rework_reason=body.rework_reason,
        )
    except (InvalidTransitionError, PlanApprovalRequiredError) as exc:
        raise ApiHttpError(
            status_code=409, code="invalid_state_transition", message=str(exc)
        ) from exc

    if body.status in (TaskStatus.VERIFICATION, TaskStatus.BLOCKED, TaskStatus.READY):
        if session_row.current_task_id == task.id:
            session_row.current_task_id = None
            session_row.leased_scope_json = []
    session_row.last_heartbeat_at = datetime.now(UTC)
    db.flush()

    resp = UpdateTaskStatusResponse(
        project_id=project.id,
        task_id=updated.id,
        previous_status=prev,
        status=TaskStatus(updated.status),
        version=updated.version,
    )
    return JSONResponse(status_code=200, content=resp.model_dump(mode="json"))


@router.post("/{id}/evidence", status_code=201, response_model=SubmitEvidenceResponse)
def submit_evidence(
    request: Request,
    body: SubmitEvidenceRequest,
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        db, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    session_row = _require_active_session(db, project_id=project.id, session_id=body.session_id)
    try:
        task = _state_manager.get_task(db, project.id, body.task_id)
    except TaskNotFoundError as exc:
        raise ApiHttpError(status_code=404, code="task_not_found", message=str(exc)) from exc

    attempt_row: AttemptORM | None = None
    if body.attempt_id:
        attempt_row = db.get(AttemptORM, body.attempt_id)
        if attempt_row is None or attempt_row.task_id != task.id:
            raise ApiHttpError(
                status_code=404, code="resource_not_found", message="Attempt not found for task."
            )
    else:
        attempt_row = db.execute(
            select(AttemptORM)
            .where(AttemptORM.task_id == task.id)
            .order_by(AttemptORM.attempt.desc())
            .limit(1)
        ).scalar_one_or_none()
        if attempt_row is None:
            attempt_row = AttemptORM(
                id=new_id("att"),
                task_id=task.id,
                attempt=1,
                agent=session_row.agent_name,
                outcome=AttemptOutcome.IN_PROGRESS.value,
                started_at=datetime.now(UTC),
            )
            db.add(attempt_row)
            db.flush()

    ev = EvidenceORM(
        id=new_id("ev"),
        project_id=project.id,
        task_id=task.id,
        attempt_id=attempt_row.id,
        attempt=attempt_row.attempt,
        type=body.type.value,
        artifact_ref=body.artifact_ref,
        result=body.result.value,
        tool=body.tool,
        summary=body.summary,
        verified_by_auditor=False,
        metadata_json=body.metadata,
        created_at=datetime.now(UTC),
    )
    db.add(ev)

    refs = list(task.evidence_refs_json or [])
    if ev.artifact_ref not in refs:
        refs.append(ev.artifact_ref)
    task.evidence_refs_json = refs
    task.evidence_count = len(refs)
    db.flush()

    actor = _agent_actor(session_row)
    # append_event validates and persists the event in this same transaction. The
    # post-commit broadcaster therefore cannot notify clients about uncommitted evidence.
    append_event(
        db,
        project_id=project.id,
        event_type=EventType.EVIDENCE_SUBMITTED.value,
        actor=actor,
        task_id=task.id,
        attempt=attempt_row.attempt,
        payload={
            "evidence_id": ev.id,
            "artifact_ref": ev.artifact_ref,
            "type": ev.type,
            "result": ev.result,
            "tool": ev.tool,
        },
    )
    _record_audit(
        db,
        project_id=project.id,
        actor=actor,
        action="evidence.submitted",
        target=f"evidence:{ev.id}",
        details={"task_id": task.id, "type": ev.type, "result": ev.result},
    )

    resp = SubmitEvidenceResponse(
        id=ev.id,
        project_id=project.id,
        task_id=task.id,
        attempt_id=attempt_row.id,
        type=body.type,
        artifact_ref=ev.artifact_ref,
        result=body.result,
        created_at=ev.created_at,
    ).model_dump(mode="json")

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


@router.post("/{id}/findings", status_code=201, response_model=SubmitFindingResponse)
def submit_finding(
    request: Request,
    body: SubmitFindingRequest,
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        db, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    session_row = _require_active_session(db, project_id=project.id, session_id=body.session_id)
    ev = db.get(EvidenceORM, body.evidence_id)
    if ev is None or ev.project_id != project.id:
        raise ApiHttpError(
            status_code=404,
            code="resource_not_found",
            message=f"Evidence {body.evidence_id!r} not found in project {project.id!r}.",
        )

    finding = FindingORM(
        id=new_id("fnd"),
        project_id=project.id,
        task_id=body.task_id,
        category=body.category.value,
        severity=body.severity.value,
        status=FindingStatus.OPEN.value,
        title=body.title,
        message=body.message,
        tool=body.tool,
        agent=session_row.agent_name,
        rule_id=body.rule_id,
        evidence_id=ev.id,
        evidence_ref=ev.artifact_ref,
        file_refs_json=[r.model_dump(mode="json") for r in body.file_refs],
        reproducible=body.reproducible,
        reproduction_steps_json=list(body.reproduction_steps),
        certainty=body.certainty,
        verified_by_auditor=False,
        created_at=datetime.now(UTC),
    )
    db.add(finding)
    db.flush()

    actor = _agent_actor(session_row)
    _record_audit(
        db,
        project_id=project.id,
        actor=actor,
        action="finding.submitted",
        target=f"finding:{finding.id}",
        details={"severity": finding.severity, "category": finding.category},
    )

    resp = SubmitFindingResponse(
        id=finding.id,
        project_id=project.id,
        task_id=finding.task_id,
        category=body.category,
        severity=body.severity,
        status=finding.status,
        evidence_id=finding.evidence_id,
        created_at=finding.created_at,
    ).model_dump(mode="json")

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


@router.post("/{id}/decisions", status_code=201, response_model=RecordDecisionResponse)
def record_decision(
    request: Request,
    body: RecordDecisionRequest,
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        db, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    session_row = _require_active_session(db, project_id=project.id, session_id=body.session_id)
    dec = DecisionORM(
        id=new_id("dec"),
        project_id=project.id,
        task_id=body.task_id,
        kind=body.kind,
        rationale=body.rationale,
        evidence_refs_json=list(body.evidence_refs),
        created_at=datetime.now(UTC),
    )
    db.add(dec)
    db.flush()

    _record_audit(
        db,
        project_id=project.id,
        actor=_agent_actor(session_row),
        action="decision.recorded",
        target=f"decision:{dec.id}",
        details={"kind": dec.kind, "task_id": dec.task_id},
    )

    resp = RecordDecisionResponse(
        id=dec.id,
        project_id=project.id,
        task_id=dec.task_id,
        kind=dec.kind,
        rationale=dec.rationale,
        evidence_refs=list(dec.evidence_refs_json),
        created_at=dec.created_at,
    ).model_dump(mode="json")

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


@router.post("/{id}/ide-capabilities", response_model=ReportIdeCapabilitiesResponse)
def report_ide_capabilities(
    body: ReportIdeCapabilitiesRequest,
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    from apps.api.authentication.security import user_to_actor

    now = datetime.now(UTC)
    if body.session_id:
        sess = db.get(AgentSessionORM, body.session_id)
        if sess is not None and sess.project_id == project.id:
            meta = dict(sess.metadata_json or {})
            meta["ide_capabilities"] = body.model_dump(mode="json")
            sess.metadata_json = meta
            sess.last_heartbeat_at = now

    _record_audit(
        db,
        project_id=project.id,
        actor=user_to_actor(current_user),
        action="ide.capabilities_reported",
        target=f"project:{project.id}",
        details={
            "host_kind": body.host_kind,
            "available": body.available,
            "model_count": len(body.models),
        },
    )
    db.flush()
    resp = ReportIdeCapabilitiesResponse(
        project_id=project.id,
        host_kind=body.host_kind,
        available=body.available,
        model_count=len(body.models),
        recorded_at=now,
    )
    return JSONResponse(status_code=200, content=resp.model_dump(mode="json"))


@router.post("/{id}/tasks/{task_id}/ide-assistance", status_code=201, response_model=SubmitIdeAssistanceResponse)
def submit_ide_assistance(
    request: Request,
    body: SubmitIdeAssistanceRequest,
    task_id: str = Path(...),
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    from apps.api.authentication.security import user_to_actor
    from core.orchestrator.engine import CentralDecisionEngine

    raw_body = body.model_dump(mode="json")
    replay = check_idempotent_replay(
        db, request=request, idempotency_key=idempotency_key, payload=raw_body
    )
    if replay is not None:
        return replay

    engine = CentralDecisionEngine(state_manager=_state_manager)
    try:
        task, ev_id = engine.record_ide_assistance(
            db,
            project_id=project.id,
            task_id=task_id,
            actor=user_to_actor(current_user),
            provider=body.provider,
            model=body.model,
            status=body.status,
            summary=body.summary,
            proposed_changes=[c.model_dump(mode="json") for c in body.proposed_changes],
            verification_notes=list(body.verification_notes),
            duration_ms=body.duration_ms,
            submit_for_verification=body.submit_for_verification,
        )
    except TaskNotFoundError as exc:
        raise ApiHttpError(status_code=404, code="task_not_found", message=str(exc)) from exc
    except InvalidTransitionError as exc:
        raise ApiHttpError(status_code=409, code="invalid_state_transition", message=str(exc)) from exc

    resp = SubmitIdeAssistanceResponse(
        project_id=project.id,
        task_id=task.id,
        evidence_id=ev_id,
        task_status=TaskStatus(task.status),
        provider=body.provider,
        model=body.model,
        recorded_at=datetime.now(UTC),
    ).model_dump(mode="json")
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


@router.post("/{id}/tasks/{task_id}/route")
def route_project_task(
    task_id: str = Path(...),
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    from dataclasses import asdict

    from apps.api.authentication.security import user_to_actor
    from core.orchestrator.engine import CentralDecisionEngine

    engine = CentralDecisionEngine(state_manager=_state_manager)
    try:
        result = engine.route_task(
            db,
            project_id=project.id,
            task_id=task_id,
            actor=user_to_actor(current_user),
        )
    except TaskNotFoundError as exc:
        raise ApiHttpError(status_code=404, code="task_not_found", message=str(exc)) from exc
    return JSONResponse(status_code=200, content=asdict(result))


@router.get("/{id}/routing")
def get_routing_observability(
    project: ProjectORM = Depends(require_project_access),
    db: Session = Depends(get_db),
) -> JSONResponse:
    from dataclasses import asdict

    from core.orchestrator.routing import build_capability_registry

    models, agents = build_capability_registry(db, project)
    decisions = list(
        db.execute(
            select(DecisionORM)
            .where(DecisionORM.project_id == project.id, DecisionORM.kind == "provider_selected")
            .order_by(DecisionORM.created_at.desc())
            .limit(20)
        ).scalars()
    )
    return JSONResponse(
        status_code=200,
        content={
            "project_id": project.id,
            "models": [asdict(m) for m in models],
            "agents": [asdict(a) for a in agents],
            "recent_routing_decisions": [
                {
                    "id": d.id,
                    "task_id": d.task_id,
                    "rationale": d.rationale,
                    "created_at": d.created_at.isoformat(),
                }
                for d in decisions
            ],
        },
    )


@router.post("/{id}/tasks/{task_id}/execute")
def execute_task_autonomously_route(
    request: Request,
    task_id: str = Path(...),
    workspace_path: str | None = None,
    idempotency_key: str = Depends(require_idempotency_key),
    project: ProjectORM = Depends(require_project_access),
    current_user: UserORM = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> JSONResponse:
    from dataclasses import asdict
    from pathlib import Path as FsPath

    from apps.api.authentication.security import user_to_actor
    from core.orchestrator.engine import CentralDecisionEngine

    payload = {"task_id": task_id, "workspace_path": workspace_path}
    replay = check_idempotent_replay(
        db, request=request, idempotency_key=idempotency_key, payload=payload
    )
    if replay is not None:
        return replay

    ws_dir = FsPath(workspace_path) if workspace_path and FsPath(workspace_path).is_dir() else None
    engine = CentralDecisionEngine(state_manager=_state_manager)
    try:
        res = engine.execute_task_autonomously(
            db,
            project_id=project.id,
            task_id=task_id,
            actor=user_to_actor(current_user),
            workspace_dir=ws_dir,
        )
    except TaskNotFoundError as exc:
        raise ApiHttpError(status_code=404, code="task_not_found", message=str(exc)) from exc

    body = asdict(res)
    store_idempotency_record(
        db,
        request=request,
        idempotency_key=idempotency_key,
        payload=payload,
        status_code=200,
        response_body=body,
        project_id=project.id,
    )
    return JSONResponse(status_code=200, content=body)
