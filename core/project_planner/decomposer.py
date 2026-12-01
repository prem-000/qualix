"""Task Decomposition Engine (P3-10): splits coarse tasks into scoped dependent subtasks."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import Actor, ActorKind, TaskStatus
from core.contracts.generated import ContractModel
from core.decision_engine.dependency_graph import validate_dependency_graph
from core.decision_engine.state_machine import create_planned_task
from core.decision_engine.validators import validate_planning_fields
from core.model_router.prompt_hygiene import (
    ModelOutputValidationError,
    PromptEnvelope,
    UntrustedBlock,
    parse_and_validate_json,
)
from core.model_router.router import ModelRouter
from core.project_planner.master_planner import PlannedTaskSpec
from core.project_planner.versioning import record_plan_revision
from core.project_state.errors import (
    InvalidTransitionError,
    PlanGenerationError,
    PlanningValidationError,
)
from core.project_state.manager import ProjectStateManager
from core.project_state.models import ProjectORM, TaskDependencyORM, TaskORM


class DecompositionSpec(ContractModel):
    summary: str = Field(min_length=1, max_length=2000)
    subtasks: list[PlannedTaskSpec] = Field(min_length=2)


class TaskDecompositionEngine:
    """Decomposes a large task into smaller scoped subtasks while preserving dependency integrity."""

    def __init__(
        self,
        model_router: ModelRouter | None = None,
        state_manager: ProjectStateManager | None = None,
    ) -> None:
        self.model_router = model_router
        self.state_manager = state_manager or ProjectStateManager()

    def decompose_task(
        self,
        session: Session,
        *,
        project_id: str,
        parent_task_id: str,
        actor: Actor | None = None,
        subtask_specs: list[PlannedTaskSpec] | None = None,
        use_model: bool = False,
        max_retries: int = 2,
    ) -> list[TaskORM]:
        """Decompose a Planned or Ready task into subtasks and archive the coarse parent task."""
        project = self.state_manager.get_project(session, project_id)
        parent = self.state_manager.get_task(session, project_id, parent_task_id)

        if parent.status not in (TaskStatus.PLANNED.value, TaskStatus.READY.value):
            raise InvalidTransitionError(
                f"Cannot decompose task {parent_task_id} in status {parent.status!r}; "
                "must be Planned or Ready."
            )

        act = actor or Actor(kind=ActorKind.SYSTEM, name="task-decomposition-engine")
        parent_deps = list(
            session.execute(
                select(TaskDependencyORM.depends_on_task_id).where(
                    TaskDependencyORM.task_id == parent_task_id
                )
            ).scalars()
        )
        downstream_edges = list(
            session.execute(
                select(TaskDependencyORM).where(
                    TaskDependencyORM.depends_on_task_id == parent_task_id
                )
            ).scalars()
        )

        if subtask_specs is not None:
            spec = DecompositionSpec(
                summary=f"Decomposed {parent_task_id} into {len(subtask_specs)} subtasks",
                subtasks=subtask_specs,
            )
        elif use_model and self.model_router is not None:
            spec = self._decompose_with_model(
                session, project=project, parent=parent, max_retries=max_retries
            )
        else:
            spec = self._deterministic_decompose(parent, parent_deps)

        # Validate subtasks and verify acyclic full-project dependency graph
        all_tasks = self.state_manager.list_tasks(session, project_id)
        existing_deps = self.state_manager.get_dependencies_map(session, project_id)

        sub_ids = [s.id for s in spec.subtasks]
        if len(set(sub_ids)) != len(sub_ids):
            raise PlanningValidationError("Duplicate subtask IDs in decomposition.")
        existing_all_ids = {t.id for t in all_tasks}
        if any(sid in existing_all_ids for sid in sub_ids):
            raise PlanningValidationError("Subtask ID collides with existing task ID.")

        # Archive parent, preserve upstream deps on root subtasks, and rewire downstream to leaf subtasks
        sub_id_set = set(sub_ids)
        referenced_inside = {
            dep for s in spec.subtasks for dep in s.depends_on if dep in sub_id_set
        }
        leaf_subtasks = [s.id for s in spec.subtasks if s.id not in referenced_inside] or [sub_ids[-1]]

        # Inherit parent's prerequisites on subtasks that have no internal prerequisite
        normalized_subtasks: list[PlannedTaskSpec] = []
        for s in spec.subtasks:
            validate_planning_fields(
                owner=s.owner,
                scope=list(s.scope),
                acceptance_criteria=list(s.acceptance_criteria),
            )
            deps = list(s.depends_on)
            if not any(d in sub_id_set for d in deps):
                for pd in parent_deps:
                    if pd not in deps:
                        deps.append(pd)
            normalized_subtasks.append(s.model_copy(update={"depends_on": deps}))

        new_task_ids = (existing_all_ids - {parent_task_id}) | sub_id_set
        new_deps_map: dict[str, list[str]] = {}
        for tid, deps in existing_deps.items():
            if tid == parent_task_id:
                continue
            updated_deps = []
            for d in deps:
                if d == parent_task_id:
                    updated_deps.extend(leaf_subtasks)
                else:
                    updated_deps.append(d)
            new_deps_map[tid] = list(dict.fromkeys(updated_deps))
        for s in normalized_subtasks:
            new_deps_map[s.id] = list(dict.fromkeys(s.depends_on))

        validate_dependency_graph(new_task_ids, new_deps_map)

        decision = self.state_manager.record_decision(
            session,
            project_id=project_id,
            kind="plan_revised",
            task_id=parent_task_id,
            rationale=spec.summary,
        )

        # Archive parent task instead of destructive delete (TASK_CONTRACT rule 4)
        parent.archived_at = datetime.now(UTC)
        session.flush()

        # Create new subtasks in topological order
        sub_map = {s.id: s for s in normalized_subtasks}
        sub_order = validate_dependency_graph(
            sub_id_set,
            {s.id: [d for d in s.depends_on if d in sub_id_set] for s in normalized_subtasks},
        )

        created: list[TaskORM] = []
        for sid in sub_order:
            s = sub_map[sid]
            row = create_planned_task(
                session,
                project_id=project_id,
                task_id=s.id,
                name=s.name,
                description=s.description,
                phase=s.phase or parent.phase,
                priority=s.priority,
                owner=s.owner,
                scope=list(s.scope),
                acceptance_criteria=list(s.acceptance_criteria),
                depends_on=list(s.depends_on),
                requirement_refs=list(s.requirement_refs or parent.requirement_refs_json or []),
                actor=act,
                decision_id=decision.id,
            )
            created.append(row)

        # Rewire downstream TaskDependencyORM edges
        for edge in downstream_edges:
            session.delete(edge)
        session.flush()
        for edge in downstream_edges:
            for leaf_id in leaf_subtasks:
                session.add(TaskDependencyORM(task_id=edge.task_id, depends_on_task_id=leaf_id))
        session.flush()

        record_plan_revision(
            session,
            project=project,
            revision_kind="task_added",
            summary=spec.summary,
            affected_task_ids=[parent_task_id] + [c.id for c in created],
            actor=act,
            decision_id=decision.id,
        )
        return created

    def _decompose_with_model(
        self,
        session: Session,
        *,
        project: ProjectORM,
        parent: TaskORM,
        max_retries: int,
    ) -> DecompositionSpec:
        assert self.model_router is not None
        last_err: str | None = None
        for attempt in range(max_retries + 1):
            repair = f"\nPrevious error: {last_err}" if last_err else ""
            envelope = PromptEnvelope(
                system_instructions=(
                    "Decompose the task into 2 or more focused subtasks as strict JSON: "
                    '{"summary": "...", "subtasks": [{id, name, description, priority, owner, scope, acceptance_criteria, depends_on, requirement_refs}]}.'
                ),
                task_instruction=f"Split task {parent.id} into independent or sequential subtasks.{repair}",
                untrusted_blocks=[
                    UntrustedBlock(
                        source=f"task:{parent.id}",
                        content=json.dumps(
                            {
                                "id": parent.id,
                                "name": parent.name,
                                "description": parent.description,
                                "scope": parent.scope_json,
                                "acceptance_criteria": parent.acceptance_criteria_json,
                            },
                            indent=2,
                        ),
                    )
                ],
            )
            resp = self.model_router.invoke(
                session,
                project_id=project.id,
                envelope=envelope,
                task_id=parent.id,
                purpose="task_decomposition",
            )
            try:
                return parse_and_validate_json(resp.text, DecompositionSpec)
            except ModelOutputValidationError as exc:
                last_err = str(exc)
                if attempt >= max_retries:
                    raise PlanGenerationError(
                        f"Task decomposition failed schema validation: {last_err}"
                    ) from exc
        raise PlanGenerationError("Task decomposition failed unexpectedly.")

    def _deterministic_decompose(
        self, parent: TaskORM, parent_deps: list[str]
    ) -> DecompositionSpec:
        """Split a coarse task into implementation + verification subtasks."""
        impl_id = f"{parent.id}-A"
        test_id = f"{parent.id}-B"
        criteria = list(parent.acceptance_criteria_json)
        sub1 = PlannedTaskSpec(
            id=impl_id,
            name=f"{parent.name} (Implementation)",
            description=parent.description or parent.name,
            phase=parent.phase,  # type: ignore[arg-type]
            priority=parent.priority,  # type: ignore[arg-type]
            owner=parent.owner,
            scope=list(parent.scope_json),
            acceptance_criteria=[criteria[0]],
            depends_on=list(parent_deps),
            requirement_refs=list(parent.requirement_refs_json or []),
        )
        sub2 = PlannedTaskSpec(
            id=test_id,
            name=f"{parent.name} (Tests & Validation)",
            description=f"Verify all acceptance criteria for {parent.name}.",
            phase=parent.phase,  # type: ignore[arg-type]
            priority=parent.priority,  # type: ignore[arg-type]
            owner="testing",
            scope=list(parent.scope_json),
            acceptance_criteria=criteria[1:] if len(criteria) > 1 else criteria,
            depends_on=[impl_id],
            requirement_refs=list(parent.requirement_refs_json or []),
        )
        return DecompositionSpec(
            summary=f"Decomposed {parent.id} into {impl_id} and {test_id}.",
            subtasks=[sub1, sub2],
        )
