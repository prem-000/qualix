"""Server-enforced Task State Machine (P3-01) with G-01 resolution and optimistic concurrency."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from core.contracts import Actor, ActorKind, EventType, Priority, ProjectPhase, TaskStatus
from core.decision_engine.validators import validate_planning_fields
from core.decision_engine.verified_guard import VerificationAuthority, assert_verified_allowed
from core.project_state.errors import (
    InvalidTransitionError,
    PlanApprovalRequiredError,
    PlanningValidationError,
    StaleVersionError,
    TaskNotFoundError,
)
from core.project_state.event_log import append_event, new_id
from core.project_state.models import ProjectORM, TaskDependencyORM, TaskORM

LEGAL_TRANSITIONS: dict[TaskStatus | None, frozenset[TaskStatus]] = {
    None: frozenset({TaskStatus.PLANNED}),
    TaskStatus.PLANNED: frozenset({TaskStatus.READY}),
    TaskStatus.READY: frozenset({TaskStatus.ASSIGNED}),
    TaskStatus.ASSIGNED: frozenset({TaskStatus.IN_PROGRESS}),
    TaskStatus.IN_PROGRESS: frozenset(
        {TaskStatus.VERIFICATION, TaskStatus.BLOCKED, TaskStatus.READY}
    ),
    TaskStatus.VERIFICATION: frozenset({TaskStatus.VERIFIED, TaskStatus.REWORK}),
    TaskStatus.REWORK: frozenset({TaskStatus.READY}),
    TaskStatus.BLOCKED: frozenset({TaskStatus.READY}),
    TaskStatus.VERIFIED: frozenset(),
}

DEFAULT_SYSTEM_ACTOR = Actor(kind=ActorKind.SYSTEM, name="central-decision-engine")


def is_legal_transition(from_status: TaskStatus | None, to_status: TaskStatus) -> bool:
    """Return True if the Task State Machine permits `from_status -> to_status`."""
    return to_status in LEGAL_TRANSITIONS.get(from_status, frozenset())


def create_planned_task(
    session: Session,
    *,
    project_id: str,
    name: str,
    owner: str,
    scope: list[str],
    acceptance_criteria: list[str],
    task_id: str | None = None,
    description: str | None = None,
    phase: ProjectPhase | str | None = None,
    priority: Priority | str = Priority.MEDIUM,
    depends_on: list[str] | None = None,
    requirement_refs: list[str] | None = None,
    actor: Actor | None = None,
    decision_id: str | None = None,
) -> TaskORM:
    """Create a task in `Planned` (transition None -> Planned) and emit `task.status_changed`."""
    validate_planning_fields(
        owner=owner,
        scope=scope,
        acceptance_criteria=acceptance_criteria,
    )
    if not name or not name.strip():
        raise PlanningValidationError("Task name must be non-empty.", field="name")

    tid = task_id or new_id("TASK")
    now = datetime.now(UTC)
    phase_val = phase.value if isinstance(phase, ProjectPhase) else phase
    prio_val = priority.value if isinstance(priority, Priority) else priority
    act = actor or DEFAULT_SYSTEM_ACTOR

    row = TaskORM(
        id=tid,
        project_id=project_id,
        name=name.strip(),
        description=description,
        phase=phase_val,
        status=TaskStatus.PLANNED.value,
        priority=prio_val,
        owner=owner.strip(),
        scope_json=list(scope),
        acceptance_criteria_json=list(acceptance_criteria),
        requirement_refs_json=list(dict.fromkeys(requirement_refs or [])),
        evidence_refs_json=[],
        evidence_count=0,
        last_transition_actor=act.name,
        current_attempt=None,
        rework_count=0,
        rework_reason=None,
        blocked_reason=None,
        version=1,
        created_at=now,
        updated_at=now,
        archived_at=None,
    )
    session.add(row)
    session.flush()

    for dep_id in dict.fromkeys(depends_on or []):
        session.add(TaskDependencyORM(task_id=tid, depends_on_task_id=dep_id))
    session.flush()

    payload: dict[str, object] = {
        "from_status": None,
        "to_status": TaskStatus.PLANNED.value,
        "task_version": 1,
        "reason": "Task created by planner",
        "evidence_refs": [],
    }
    if decision_id:
        payload["decision_id"] = decision_id

    append_event(
        session,
        project_id=project_id,
        event_type=EventType.TASK_STATUS_CHANGED,
        actor=act,
        task_id=tid,
        payload=payload,
        occurred_at=now,
    )
    return row


def transition_task(
    session: Session,
    *,
    project_id: str,
    task_id: str,
    to_status: TaskStatus,
    actor: Actor,
    expected_version: int | None = None,
    reason: str | None = None,
    decision_id: str | None = None,
    evidence_refs: list[str] | None = None,
    verification_authority: VerificationAuthority | None = None,
    rework_reason: str | None = None,
    blocked_reason: str | None = None,
    increment_rework_count: bool = False,
    current_attempt: int | None = None,
    attempt_for_event: int | None = None,
    check_dependencies_on_ready: bool = True,
) -> TaskORM:
    """Enforce a legal task transition with optimistic concurrency and atomic event emission."""
    task = session.execute(
        select(TaskORM).where(TaskORM.project_id == project_id, TaskORM.id == task_id)
    ).scalar_one_or_none()
    if task is None:
        raise TaskNotFoundError(f"Task {task_id!r} not found in project {project_id!r}")

    if expected_version is not None and task.version != expected_version:
        raise StaleVersionError(
            f"Stale task version for {task_id}: expected {expected_version}, current {task.version}."
        )

    from_status = TaskStatus(task.status)
    if not is_legal_transition(from_status, to_status):
        raise InvalidTransitionError(
            f"Illegal task state transition: {from_status.value} -> {to_status.value}.",
            field="status",
        )

    if from_status == TaskStatus.PLANNED and to_status == TaskStatus.READY:
        project = session.get(ProjectORM, project_id)
        if project is not None and project.plan_status != "active":
            raise PlanApprovalRequiredError(
                f"Cannot move task {task_id} to Ready while plan_status is {project.plan_status!r}."
            )
        validate_planning_fields(
            owner=task.owner,
            scope=list(task.scope_json),
            acceptance_criteria=list(task.acceptance_criteria_json),
        )
        if check_dependencies_on_ready:
            dep_ids = list(
                session.execute(
                    select(TaskDependencyORM.depends_on_task_id).where(
                        TaskDependencyORM.task_id == task_id
                    )
                ).scalars()
            )
            if dep_ids:
                dep_rows = list(
                    session.execute(
                        select(TaskORM).where(
                            TaskORM.project_id == project_id, TaskORM.id.in_(dep_ids)
                        )
                    ).scalars()
                )
                dep_by_id = {d.id: d for d in dep_rows}
                unsatisfied = [
                    d_id
                    for d_id in dep_ids
                    if d_id not in dep_by_id
                    or dep_by_id[d_id].archived_at is not None
                    or dep_by_id[d_id].status != TaskStatus.VERIFIED.value
                ]
                if unsatisfied:
                    raise InvalidTransitionError(
                        f"Task {task_id} cannot become Ready; unsatisfied dependencies: {unsatisfied}.",
                        field="depends_on",
                    )

    merged_evidence = list(task.evidence_refs_json or [])
    if evidence_refs:
        for ref in evidence_refs:
            if ref not in merged_evidence:
                merged_evidence.append(ref)

    if to_status == TaskStatus.VERIFIED:
        merged_evidence = assert_verified_allowed(
            session,
            project_id=project_id,
            task_id=task_id,
            actor=actor,
            authority=verification_authority,
            evidence_refs=merged_evidence,
        )

    now = datetime.now(UTC)
    new_version = task.version + 1
    new_rework_count = task.rework_count + (1 if increment_rework_count else 0)
    new_rework_reason = rework_reason if rework_reason is not None else task.rework_reason
    new_blocked_reason = blocked_reason if blocked_reason is not None else task.blocked_reason
    if to_status == TaskStatus.READY:
        new_blocked_reason = None
    new_attempt = current_attempt if current_attempt is not None else task.current_attempt

    # Atomic optimistic concurrency update at the SQL row level
    stmt = (
        update(TaskORM)
        .where(
            TaskORM.id == task_id,
            TaskORM.project_id == project_id,
            TaskORM.version == task.version,
        )
        .values(
            status=to_status.value,
            version=new_version,
            evidence_refs_json=merged_evidence,
            evidence_count=len(merged_evidence),
            last_transition_actor=actor.name,
            rework_count=new_rework_count,
            rework_reason=new_rework_reason,
            blocked_reason=new_blocked_reason,
            current_attempt=new_attempt,
            updated_at=now,
        )
    )
    res = session.execute(stmt)
    if getattr(res, "rowcount", 0) != 1:
        raise StaleVersionError(
            f"Concurrent modification detected on task {task_id} at version {task.version}."
        )

    session.expire(task)
    updated_task = session.execute(
        select(TaskORM).where(TaskORM.project_id == project_id, TaskORM.id == task_id)
    ).scalar_one()

    event_evidence_refs = [
        ref if ":" in ref else f"evidence:{ref}" for ref in (evidence_refs or [])
    ]
    payload: dict[str, object] = {
        "from_status": from_status.value,
        "to_status": to_status.value,
        "task_version": new_version,
        "evidence_refs": event_evidence_refs,
    }
    if reason:
        payload["reason"] = reason
    if decision_id:
        payload["decision_id"] = decision_id

    append_event(
        session,
        project_id=project_id,
        event_type=EventType.TASK_STATUS_CHANGED,
        actor=actor,
        task_id=task_id,
        attempt=attempt_for_event if attempt_for_event is not None else new_attempt,
        payload=payload,
        occurred_at=now,
    )
    return updated_task
