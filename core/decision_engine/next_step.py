"""Next-Step Decision Engine (P3-16): dependency, readiness, priority, unblock, and conflict ranking."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from core.contracts import Actor, ActorKind, EventType, Priority, TaskStatus
from core.decision_engine.dependency_graph import (
    are_dependencies_verified,
    compute_unblock_counts,
)
from core.decision_engine.scope_overlap import ScopeConflict, find_active_scope_conflicts
from core.project_state.event_log import append_event
from core.project_state.manager import ProjectStateManager
from core.project_state.models import TaskORM

_PRIORITY_WEIGHT: dict[str, int] = {
    Priority.CRITICAL.value: 4,
    Priority.HIGH.value: 3,
    Priority.MEDIUM.value: 2,
    Priority.LOW.value: 1,
}

_ACTIVE_STATUSES = frozenset(
    {
        TaskStatus.ASSIGNED.value,
        TaskStatus.IN_PROGRESS.value,
        TaskStatus.VERIFICATION.value,
    }
)


@dataclass(frozen=True)
class RankedCandidate:
    """Candidate Ready task with computed deterministic ranking signals."""

    task: TaskORM
    priority_weight: int
    unblock_count: int
    rework_count: int


@dataclass(frozen=True)
class NextStepSelection:
    """Selected next eligible task along with recorded Decision and rationale."""

    task: TaskORM
    decision_id: str
    rationale: str
    eligible_task_ids: list[str]
    unblocks_count: int


class NextStepEngine:
    """Deterministically ranks and selects the next eligible Ready task."""

    def __init__(self, state_manager: ProjectStateManager | None = None) -> None:
        self.state_manager = state_manager or ProjectStateManager()

    def rank_eligible_tasks(
        self,
        session: Session,
        project_id: str,
    ) -> tuple[list[RankedCandidate], dict[str, list[ScopeConflict]]]:
        """Filter Ready tasks with Verified deps, exclude active conflicts, and rank."""
        project = self.state_manager.get_project(session, project_id)
        if project.plan_status != "active":
            return [], {}

        tasks = self.state_manager.list_tasks(session, project_id)
        tasks_by_id = {t.id: t for t in tasks}
        deps_map = self.state_manager.get_dependencies_map(session, project_id)
        unblock_counts = compute_unblock_counts(tasks_by_id, deps_map)

        active_tasks = [t for t in tasks if t.status in _ACTIVE_STATUSES]
        candidates: list[RankedCandidate] = []
        conflicts_by_task: dict[str, list[ScopeConflict]] = {}

        for task in tasks:
            if task.status != TaskStatus.READY.value:
                continue
            if not are_dependencies_verified(task.id, tasks_by_id, deps_map):
                continue

            conflicts = find_active_scope_conflicts(task, active_tasks)
            if conflicts:
                conflicts_by_task[task.id] = conflicts
                continue

            candidates.append(
                RankedCandidate(
                    task=task,
                    priority_weight=_PRIORITY_WEIGHT.get(task.priority, 2),
                    unblock_count=unblock_counts.get(task.id, 0),
                    rework_count=task.rework_count,
                )
            )

        candidates.sort(
            key=lambda c: (
                -c.priority_weight,
                -c.unblock_count,
                -(1 if c.rework_count > 0 else 0),
                -c.rework_count,
                c.task.created_at,
                c.task.id,
            )
        )
        return candidates, conflicts_by_task

    def list_eligible_task_ids(self, session: Session, project_id: str) -> list[str]:
        candidates, _ = self.rank_eligible_tasks(session, project_id)
        return [c.task.id for c in candidates]

    def select_next_task(
        self,
        session: Session,
        project_id: str,
        *,
        actor: Actor | None = None,
    ) -> NextStepSelection | None:
        """Select the top eligible Ready task, record Decision, and emit `task.next_selected`."""
        candidates, conflicts = self.rank_eligible_tasks(session, project_id)
        if not candidates:
            return None

        top = candidates[0]
        eligible_ids = [c.task.id for c in candidates]
        conflict_note = (
            f" Excluded {len(conflicts)} task(s) due to active scope overlap."
            if conflicts
            else ""
        )
        rationale = (
            f"Selected {top.task.id} (priority={top.task.priority}, "
            f"unblocks={top.unblock_count}, rework_count={top.rework_count}; "
            f"all dependencies Verified).{conflict_note}"
        )

        decision = self.state_manager.record_decision(
            session,
            project_id=project_id,
            kind="next_task_selected",
            task_id=top.task.id,
            rationale=rationale,
            evidence_refs=[f"task:{top.task.id}"],
        )

        act = actor or Actor(kind=ActorKind.SYSTEM, name="next-step-engine")
        append_event(
            session,
            project_id=project_id,
            event_type=EventType.TASK_NEXT_SELECTED,
            actor=act,
            task_id=top.task.id,
            payload={
                "selected_task_id": top.task.id,
                "rationale": rationale,
                "decision_id": decision.id,
                "eligible_task_ids": eligible_ids,
                "priority": top.task.priority,
                "unblocks_count": top.unblock_count,
            },
        )

        return NextStepSelection(
            task=top.task,
            decision_id=decision.id,
            rationale=rationale,
            eligible_task_ids=eligible_ids,
            unblocks_count=top.unblock_count,
        )
