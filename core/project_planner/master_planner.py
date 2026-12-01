"""Master Planner (P3-09): requirements & context -> validated Master Plan pending approval."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    EntityId,
    EventType,
    Priority,
    ProjectPhase,
    ScopeGlob,
    Task,
    TaskStatus,
    validate_against_schema,
)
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
from core.project_planner.understanding import ProjectContextSummary
from core.project_planner.versioning import record_plan_revision
from core.project_state.errors import (
    PlanGenerationError,
    PlanningValidationError,
    ProjectNotFoundError,
)
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import ProjectStateManager, to_task_model
from core.project_state.models import ProjectORM, RequirementORM, TaskORM


class PlannedTaskSpec(ContractModel):
    """Schema-checked task definition produced by the Master Planner or developer."""

    id: EntityId
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(default="", max_length=8000)
    phase: ProjectPhase | None = None
    priority: Priority = Priority.MEDIUM
    owner: str = Field(min_length=1, max_length=128)
    scope: list[ScopeGlob] = Field(min_length=1)
    acceptance_criteria: list[str] = Field(min_length=1)
    depends_on: list[EntityId] = Field(default_factory=list)
    requirement_refs: list[EntityId] = Field(default_factory=list)


class GeneratedPlanSpec(ContractModel):
    """Structured plan output expected from the model or developer-authored plan."""

    summary: str = Field(min_length=1, max_length=2000)
    tasks: list[PlannedTaskSpec] = Field(min_length=1)


_PLANNER_SYSTEM_PROMPT = """You are the QAG Master Planner.
Return ONLY valid JSON matching:
{
  "summary": "concise plan summary",
  "tasks": [
    {
      "id": "TASK-001",
      "name": "short title",
      "description": "objective",
      "phase": "decision_engine",
      "priority": "high",
      "owner": "implementation",
      "scope": ["apps/api/**"],
      "acceptance_criteria": ["Verifiable criterion"],
      "depends_on": [],
      "requirement_refs": ["REQ-001"]
    }
  ]
}
Rules:
- Every task must specify a valid owner (e.g. 'implementation', 'testing', 'architecture', 'security', 'change_intelligence', 'evidence_auditor'), non-empty workspace-relative scope globs (no '..' or leading slashes), and non-empty checkable acceptance_criteria.
- Dependencies must form an acyclic DAG referencing only task IDs in this plan.
- Tasks always start in Planned status; never include Verified status."""


class MasterPlanner:
    """Converts project context and requirements into a validated, approval-gated Master Plan."""

    def __init__(
        self,
        model_router: ModelRouter | None = None,
        state_manager: ProjectStateManager | None = None,
    ) -> None:
        self.model_router = model_router
        self.state_manager = state_manager or ProjectStateManager()

    def _validate_plan_spec(self, project_id: str, spec: GeneratedPlanSpec) -> None:
        task_ids: set[str] = set()
        deps_map: dict[str, list[str]] = {}
        now = datetime.now(UTC)

        for t in spec.tasks:
            if t.id in task_ids:
                raise PlanningValidationError(f"Duplicate task id in plan: {t.id!r}")
            task_ids.add(t.id)
            validate_planning_fields(
                owner=t.owner,
                scope=list(t.scope),
                acceptance_criteria=list(t.acceptance_criteria),
            )
            deps_map[t.id] = list(t.depends_on)
            # Validate full Task contract against task.schema.json
            candidate_task = Task(
                id=t.id,
                project_id=project_id,
                name=t.name,
                description=t.description,
                phase=t.phase,
                status=TaskStatus.PLANNED,
                priority=t.priority,
                owner=t.owner,
                scope=list(t.scope),
                acceptance_criteria=list(t.acceptance_criteria),
                depends_on=list(t.depends_on),
                requirement_refs=list(t.requirement_refs),
                version=1,
                created_at=now,
                updated_at=now,
            )
            validate_against_schema(
                candidate_task.model_dump(exclude_none=True, mode="json"),
                "shared-types/schemas/task.schema.json",
            )

        validate_dependency_graph(task_ids, deps_map)

    def generate_plan(
        self,
        session: Session,
        *,
        project_id: str,
        context: ProjectContextSummary,
        actor: Actor | None = None,
        authored_plan: GeneratedPlanSpec | None = None,
        use_model: bool = True,
        max_retries: int = 2,
        require_developer_approval: bool = True,
    ) -> list[TaskORM]:
        """Generate or accept a developer-authored Master Plan, validate it, and persist as Planned."""
        project = session.get(ProjectORM, project_id)
        if project is None:
            raise ProjectNotFoundError(f"Project {project_id!r} not found")

        act = actor or Actor(kind=ActorKind.SYSTEM, name="master-planner")

        if authored_plan is not None:
            plan_spec = authored_plan
            self._validate_plan_spec(project_id, plan_spec)
        elif use_model and self.model_router is not None:
            plan_spec = self._generate_with_retries(
                session,
                project_id=project_id,
                context=context,
                max_retries=max_retries,
            )
        else:
            plan_spec = self._deterministic_plan_from_context(context)
            self._validate_plan_spec(project_id, plan_spec)

        # Ensure task IDs don't collide with existing active tasks in DB
        existing_ids = set(
            session.execute(
                select(TaskORM.id).where(TaskORM.project_id == project_id)
            ).scalars()
        )
        collisions = [t.id for t in plan_spec.tasks if t.id in existing_ids]
        if collisions:
            raise PlanGenerationError(
                f"Generated plan collides with existing task IDs: {collisions}"
            )

        decision = self.state_manager.record_decision(
            session,
            project_id=project_id,
            kind="plan_created",
            rationale=plan_spec.summary,
        )

        created_tasks: list[TaskORM] = []
        for spec in plan_spec.tasks:
            task_row = create_planned_task(
                session,
                project_id=project_id,
                task_id=spec.id,
                name=spec.name,
                description=spec.description,
                phase=spec.phase,
                priority=spec.priority,
                owner=spec.owner,
                scope=list(spec.scope),
                acceptance_criteria=list(spec.acceptance_criteria),
                depends_on=list(spec.depends_on),
                requirement_refs=list(spec.requirement_refs),
                actor=act,
                decision_id=decision.id,
            )
            created_tasks.append(task_row)

        # Update linked requirement status to planned
        for req_row in session.execute(
            select(RequirementORM).where(RequirementORM.project_id == project_id)
        ).scalars():
            if req_row.status == "draft":
                req_row.status = "planned"

        # P3-11: Generated plans require developer review before becoming active
        project.plan_status = "pending_approval" if require_developer_approval else "active"
        session.flush()

        is_initial = project.plan_version == 1
        revision = record_plan_revision(
            session,
            project=project,
            revision_kind="initial" if is_initial else "task_added",
            summary=plan_spec.summary,
            affected_task_ids=[t.id for t in created_tasks],
            actor=act,
            decision_id=decision.id,
            set_initial_version=is_initial,
        )

        if require_developer_approval:
            approval_id = new_id("appr")
            subject_ref = f"plan:{project.id}-v{revision.plan_version}"
            append_event(
                session,
                project_id=project_id,
                event_type=EventType.APPROVAL_REQUESTED,
                actor=act,
                payload={
                    "approval_id": approval_id,
                    "action_type": "plan_approval",
                    "subject_ref": subject_ref,
                    "summary": f"Review and approve Master Plan v{revision.plan_version} ({len(created_tasks)} tasks).",
                },
            )

        # Validate overall MasterPlanResponse shape
        _ = [to_task_model(t, []) for t in created_tasks]
        return created_tasks

    def _generate_with_retries(
        self,
        session: Session,
        *,
        project_id: str,
        context: ProjectContextSummary,
        max_retries: int,
    ) -> GeneratedPlanSpec:
        assert self.model_router is not None
        last_error: str | None = None

        for attempt in range(max_retries + 1):
            repair_note = (
                f"\nPrevious attempt failed validation: {last_error}\nFix all errors and return valid JSON."
                if last_error
                else ""
            )
            envelope = PromptEnvelope(
                system_instructions=_PLANNER_SYSTEM_PROMPT,
                task_instruction=(
                    "Decompose the project requirements and workspace context into an acyclic Master Plan."
                    + repair_note
                ),
                untrusted_blocks=[
                    UntrustedBlock(
                        source="project_context",
                        content=json.dumps(context.model_dump(mode="json"), indent=2),
                    )
                ],
            )
            resp = self.model_router.invoke(
                session,
                project_id=project_id,
                envelope=envelope,
                purpose="master_planning",
            )
            try:
                spec = parse_and_validate_json(resp.text, GeneratedPlanSpec)
                self._validate_plan_spec(project_id, spec)
                return spec
            except (ModelOutputValidationError, PlanningValidationError, Exception) as exc:
                last_error = str(exc)
                if attempt >= max_retries:
                    raise PlanGenerationError(
                        f"Master Planner failed validation after {max_retries + 1} attempt(s): {last_error}"
                    ) from exc

        raise PlanGenerationError("Master Planner failed unexpectedly.")

    def _deterministic_plan_from_context(
        self, context: ProjectContextSummary
    ) -> GeneratedPlanSpec:
        """Fallback deterministic planner when no model is invoked."""
        if not context.requirements:
            if context.components:
                tasks: list[PlannedTaskSpec] = []
                component_ids: list[str] = []
                for idx, component in enumerate(context.components[:8], start=1):
                    task_id = f"TASK-{idx:03d}"
                    component_ids.append(task_id)
                    component_scope = (
                        f"{component}/**"
                        if "/" in component or "." not in component
                        else component
                    )
                    component_phase = (
                        ProjectPhase.WEBSITE
                        if component.startswith(("apps/web/", "apps/web"))
                        or component.startswith(("packages/design", "apps/extension"))
                        else ProjectPhase.DECISION_ENGINE
                    )
                    owner = (
                        AgentIdentifier.TESTING.value
                        if component.startswith(("tests/", "test"))
                        else AgentIdentifier.IMPLEMENTATION.value
                    )
                    tasks.append(
                        PlannedTaskSpec(
                            id=task_id,
                            name=f"Implement and verify {component}",
                            description=f"Analyze and implement the workspace component rooted at {component}.",
                            phase=component_phase,
                            priority=Priority.HIGH if idx == 1 else Priority.MEDIUM,
                            owner=owner,
                            scope=[component_scope],
                            acceptance_criteria=[
                                f"Code under {component}/ passes the relevant automated tests.",
                                f"No unresolved high-severity findings remain under {component}/.",
                            ],
                            depends_on=[],
                            requirement_refs=[],
                        )
                    )

                verification_id = f"TASK-{len(tasks) + 1:03d}"
                tasks.append(
                    PlannedTaskSpec(
                        id=verification_id,
                        name=f"Verify integrated {context.project_name}",
                        description="Run repository-level verification across the generated component tasks.",
                        phase=ProjectPhase.END_TO_END_VALIDATION,
                        priority=Priority.CRITICAL,
                        owner=AgentIdentifier.TESTING.value,
                        scope=["**/*"],
                        acceptance_criteria=[
                            "The complete relevant test suite passes.",
                            "All generated component acceptance criteria have evidence.",
                            "No generated task has an unresolved dependency.",
                        ],
                        depends_on=component_ids,
                        requirement_refs=[],
                    )
                )
            else:
                tasks = [
                    PlannedTaskSpec(
                        id="TASK-001",
                        name=f"Analyze and verify {context.project_name}",
                        description=context.architecture_summary,
                        phase=ProjectPhase.DECISION_ENGINE,
                        priority=Priority.HIGH,
                        owner=AgentIdentifier.IMPLEMENTATION.value,
                        scope=context.workspace_paths[:5] or ["src/**"],
                        acceptance_criteria=[
                            "Project implementation satisfies core functional checks and automated tests pass.",
                        ],
                        depends_on=[],
                        requirement_refs=[],
                    )
                ]
        else:
            tasks = []
            prev_id: str | None = None
            for idx, req in enumerate(context.requirements, start=1):
                tid = f"TASK-{idx:03d}"
                scope_hint = (
                    [context.workspace_paths[idx - 1]]
                    if idx - 1 < len(context.workspace_paths)
                    else ["src/**"]
                )
                tasks.append(
                    PlannedTaskSpec(
                        id=tid,
                        name=f"Implement requirement {req.id}",
                        description=req.text,
                        phase=ProjectPhase.DECISION_ENGINE,
                        priority=Priority.HIGH if idx == 1 else Priority.MEDIUM,
                        owner=AgentIdentifier.IMPLEMENTATION.value,
                        scope=scope_hint,
                        acceptance_criteria=[
                            f"Requirement {req.id} behavior implemented and verified by automated test evidence."
                        ],
                        depends_on=[prev_id] if prev_id else [],
                        requirement_refs=[req.id],
                    )
                )
                prev_id = tid

        return GeneratedPlanSpec(
            summary=f"Deterministic plan generated for {context.project_name} ({len(tasks)} task(s)).",
            tasks=tasks,
        )
