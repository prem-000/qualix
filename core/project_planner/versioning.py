"""Plan versioning, immutable PlanRevision records, and plan.revised events (P3-05)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import Actor, EventType
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import to_task_model
from core.project_state.models import PlanRevisionORM, ProjectORM, TaskDependencyORM, TaskORM


def build_plan_snapshot(session: Session, project_id: str) -> dict[str, Any]:
    """Build deterministic snapshot of tasks and dependency edges for PlanRevision history."""
    tasks = list(
        session.execute(
            select(TaskORM)
            .where(TaskORM.project_id == project_id, TaskORM.archived_at.is_(None))
            .order_by(TaskORM.id.asc())
        ).scalars()
    )
    task_ids = [t.id for t in tasks]
    deps_map: dict[str, list[str]] = {tid: [] for tid in task_ids}
    if task_ids:
        for edge in session.execute(
            select(TaskDependencyORM).where(TaskDependencyORM.task_id.in_(task_ids))
        ).scalars():
            deps_map.setdefault(edge.task_id, []).append(edge.depends_on_task_id)
    for tid in deps_map:
        deps_map[tid].sort()

    return {
        "tasks": [
            to_task_model(t, deps_map.get(t.id, [])).model_dump(mode="json") for t in tasks
        ],
        "dependencies": [
            {"task_id": tid, "depends_on_task_id": dep}
            for tid in sorted(deps_map)
            for dep in deps_map[tid]
        ],
    }


def record_plan_revision(
    session: Session,
    *,
    project: ProjectORM,
    revision_kind: str,
    summary: str,
    affected_task_ids: list[str],
    actor: Actor,
    decision_id: str | None = None,
    set_initial_version: bool = False,
) -> PlanRevisionORM:
    """Record an immutable PlanRevision, bump plan_version, and emit `plan.revised`."""
    deduped_ids = list(dict.fromkeys(affected_task_ids))
    if not deduped_ids:
        raise ValueError("Plan revision must affect at least one task_id.")

    now = datetime.now(UTC)
    existing_rev_count = len(
        list(
            session.execute(
                select(PlanRevisionORM.id).where(PlanRevisionORM.project_id == project.id)
            ).scalars()
        )
    )
    if set_initial_version and existing_rev_count == 0:
        new_version = project.plan_version
    else:
        new_version = project.plan_version + 1
        project.plan_version = new_version

    project.updated_at = now
    session.flush()

    snapshot = build_plan_snapshot(session, project.id)
    rev = PlanRevisionORM(
        id=new_id("rev"),
        project_id=project.id,
        plan_version=new_version,
        revision_kind=revision_kind,
        summary=summary,
        affected_task_ids_json=deduped_ids,
        decision_id=decision_id,
        actor_json=actor.model_dump(exclude_none=True, mode="json"),
        snapshot_json=snapshot,
        created_at=now,
    )
    session.add(rev)
    session.flush()

    payload: dict[str, Any] = {
        "plan_version": new_version,
        "revision_kind": revision_kind,
        "summary": summary,
        "affected_task_ids": deduped_ids,
    }
    if decision_id:
        payload["decision_id"] = decision_id

    append_event(
        session,
        project_id=project.id,
        event_type=EventType.PLAN_REVISED,
        actor=actor,
        task_id=None,
        attempt=None,
        payload=payload,
        occurred_at=now,
    )
    return rev
