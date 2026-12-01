"""Dependency graph cycle detection, readiness evaluation, and downstream unblock scoring (P3-02)."""

from __future__ import annotations

from collections import defaultdict, deque

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import Actor, TaskStatus
from core.decision_engine.state_machine import DEFAULT_SYSTEM_ACTOR, transition_task
from core.project_state.errors import DependencyCycleError, PlanningValidationError
from core.project_state.models import ProjectORM, TaskDependencyORM, TaskORM


def validate_dependency_graph(
    task_ids: set[str],
    deps_map: dict[str, list[str]],
) -> list[str]:
    """Validate that all dependency references exist and contain no cycles.

    Returns a topological order where prerequisites appear before dependent tasks.
    """
    for task_id, prereqs in deps_map.items():
        if task_id not in task_ids:
            raise PlanningValidationError(
                f"Dependency edge references unknown task {task_id!r}.",
                field="depends_on",
            )
        for dep_id in prereqs:
            if dep_id == task_id:
                raise DependencyCycleError(
                    f"Task {task_id!r} cannot depend on itself.",
                    field="depends_on",
                )
            if dep_id not in task_ids:
                raise PlanningValidationError(
                    f"Task {task_id!r} depends on unknown task {dep_id!r}.",
                    field="depends_on",
                )

    # 3-color DFS for exact cycle path reporting
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {tid: WHITE for tid in task_ids}
    stack: list[str] = []

    def dfs(node: str) -> None:
        color[node] = GRAY
        stack.append(node)
        for dep in deps_map.get(node, ()):
            if color[dep] == GRAY:
                cycle_start = stack.index(dep)
                cycle = stack[cycle_start:] + [dep]
                raise DependencyCycleError(
                    f"Dependency cycle detected: {' -> '.join(cycle)}.",
                    field="depends_on",
                )
            if color[dep] == WHITE:
                dfs(dep)
        stack.pop()
        color[node] = BLACK

    for tid in sorted(task_ids):
        if color[tid] == WHITE:
            dfs(tid)

    # Topological order (prerequisites first) via Kahn's algorithm
    in_degree: dict[str, int] = {tid: len(set(deps_map.get(tid, ()))) for tid in task_ids}
    dependents: dict[str, list[str]] = defaultdict(list)
    for tid in task_ids:
        for dep in set(deps_map.get(tid, ())):
            dependents[dep].append(tid)

    queue = deque(sorted(tid for tid, deg in in_degree.items() if deg == 0))
    order: list[str] = []
    while queue:
        cur = queue.popleft()
        order.append(cur)
        for nxt in sorted(dependents.get(cur, ())):
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                queue.append(nxt)
    return order


def are_dependencies_verified(
    task_id: str,
    tasks_by_id: dict[str, TaskORM],
    deps_map: dict[str, list[str]],
) -> bool:
    """Return True iff every prerequisite in `depends_on` is non-archived and Verified."""
    for dep_id in deps_map.get(task_id, ()):
        dep = tasks_by_id.get(dep_id)
        if dep is None or dep.archived_at is not None or dep.status != TaskStatus.VERIFIED.value:
            return False
    return True


def compute_unblock_counts(
    tasks_by_id: dict[str, TaskORM],
    deps_map: dict[str, list[str]],
) -> dict[str, int]:
    """Compute transitive downstream non-Verified task count unblocked by completing each task."""
    reverse_adj: dict[str, list[str]] = defaultdict(list)
    for task_id, prereqs in deps_map.items():
        if task_id in tasks_by_id and tasks_by_id[task_id].archived_at is None:
            for dep in prereqs:
                reverse_adj[dep].append(task_id)

    counts: dict[str, int] = {}
    for tid in tasks_by_id:
        visited: set[str] = set()
        queue = deque(reverse_adj.get(tid, ()))
        while queue:
            downstream = queue.popleft()
            if downstream in visited or downstream == tid:
                continue
            d_task = tasks_by_id.get(downstream)
            if d_task is None or d_task.archived_at is not None:
                continue
            if d_task.status != TaskStatus.VERIFIED.value:
                visited.add(downstream)
                queue.extend(reverse_adj.get(downstream, ()))
        counts[tid] = len(visited)
    return counts


def promote_unblocked_planned_tasks(
    session: Session,
    project_id: str,
    *,
    actor: Actor | None = None,
) -> list[TaskORM]:
    """Promote Planned tasks to Ready once plan is active and all depends_on are Verified."""
    project = session.get(ProjectORM, project_id)
    if project is None or project.plan_status != "active":
        return []

    tasks = list(
        session.execute(
            select(TaskORM)
            .where(TaskORM.project_id == project_id, TaskORM.archived_at.is_(None))
            .order_by(TaskORM.created_at.asc(), TaskORM.id.asc())
        ).scalars()
    )
    tasks_by_id = {t.id: t for t in tasks}

    dep_rows = list(
        session.execute(
            select(TaskDependencyORM).where(TaskDependencyORM.task_id.in_(list(tasks_by_id.keys())))
        ).scalars()
    )
    deps_map: dict[str, list[str]] = {tid: [] for tid in tasks_by_id}
    for row in dep_rows:
        deps_map.setdefault(row.task_id, []).append(row.depends_on_task_id)

    promoted: list[TaskORM] = []
    act = actor or DEFAULT_SYSTEM_ACTOR
    for task in tasks:
        if task.status != TaskStatus.PLANNED.value:
            continue
        if are_dependencies_verified(task.id, tasks_by_id, deps_map):
            updated = transition_task(
                session,
                project_id=project_id,
                task_id=task.id,
                to_status=TaskStatus.READY,
                actor=act,
                expected_version=task.version,
                reason="All task dependencies verified and plan active",
                check_dependencies_on_ready=False,
            )
            promoted.append(updated)
            tasks_by_id[task.id] = updated
    return promoted
