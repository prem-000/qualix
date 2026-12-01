"""Task Scheduler (P3-12): creates Attempts, builds task-scoped AgentInput, emits agent.assigned."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    AgentInput,
    AgentInputReworkContext,
    AgentPermissions,
    AttemptOutcome,
    EventType,
    ExecutionLimits,
    TaskStatus,
    validate_against_schema,
)
from core.decision_engine.dependency_graph import are_dependencies_verified
from core.decision_engine.scope_overlap import find_active_scope_conflicts
from core.decision_engine.state_machine import transition_task
from core.decision_engine.validators import validate_planning_fields
from core.project_state.errors import (
    InvalidTransitionError,
    PlanApprovalRequiredError,
    ScopeConflictError,
)
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import ProjectStateManager
from core.project_state.models import AttemptORM, FindingORM, TaskORM

_DEFAULT_TOOLS_BY_AGENT: dict[AgentIdentifier, list[str]] = {
    AgentIdentifier.CHANGE_INTELLIGENCE: ["fs.read", "git.diff"],
    AgentIdentifier.REQUIREMENT_TRACEABILITY: ["fs.read"],
    AgentIdentifier.IMPLEMENTATION: ["fs.read", "fs.write", "test.pytest"],
    AgentIdentifier.ARCHITECTURE: ["fs.read"],
    AgentIdentifier.SECURITY: ["fs.read", "scan.semgrep", "scan.trivy"],
    AgentIdentifier.TESTING: ["fs.read", "test.pytest", "test.vitest"],
    AgentIdentifier.RUNTIME_BEHAVIOUR: ["fs.read", "browser.playwright"],
    AgentIdentifier.EVIDENCE_AUDITOR: ["fs.read", "test.pytest"],
    AgentIdentifier.DESIGN_INTELLIGENCE_SUPERVISOR: ["fs.read", "browser.playwright"],
}

_READ_ONLY_AGENTS = frozenset(
    {
        AgentIdentifier.CHANGE_INTELLIGENCE,
        AgentIdentifier.REQUIREMENT_TRACEABILITY,
        AgentIdentifier.ARCHITECTURE,
        AgentIdentifier.EVIDENCE_AUDITOR,
    }
)


def resolve_agent_identifier(owner: str) -> AgentIdentifier:
    """Map task owner string to a registered AgentIdentifier."""
    normalized = owner.strip().lower()
    for member in AgentIdentifier:
        if member.value == normalized:
            return member
    return AgentIdentifier.IMPLEMENTATION


@dataclass(frozen=True)
class ScheduledAssignment:
    """Result of scheduling a task to an agent attempt."""

    task: TaskORM
    attempt: AttemptORM
    agent_input: AgentInput


class TaskScheduler:
    """Creates immutable Attempt records and task-scoped AgentInput envelopes."""

    def __init__(self, state_manager: ProjectStateManager | None = None) -> None:
        self.state_manager = state_manager or ProjectStateManager()

    def schedule_task(
        self,
        session: Session,
        *,
        project_id: str,
        task_id: str,
        actor: Actor | None = None,
        agent_override: AgentIdentifier | None = None,
        limits: ExecutionLimits | None = None,
        allowed_tools: list[str] | None = None,
    ) -> ScheduledAssignment:
        """Assign an eligible Ready task, create Attempt, and emit `agent.assigned`."""
        project = self.state_manager.get_project(session, project_id)
        if project.plan_status != "active":
            raise PlanApprovalRequiredError(
                f"Cannot schedule tasks while plan_status is {project.plan_status!r}."
            )

        task = self.state_manager.get_task(session, project_id, task_id)
        if task.status != TaskStatus.READY.value:
            raise InvalidTransitionError(
                f"Task {task_id} must be Ready to schedule; current status is {task.status!r}."
            )

        validate_planning_fields(
            owner=task.owner,
            scope=list(task.scope_json),
            acceptance_criteria=list(task.acceptance_criteria_json),
        )

        tasks = self.state_manager.list_tasks(session, project_id)
        tasks_by_id = {t.id: t for t in tasks}
        deps_map = self.state_manager.get_dependencies_map(session, project_id)
        if not are_dependencies_verified(task_id, tasks_by_id, deps_map):
            raise InvalidTransitionError(
                f"Task {task_id} has unsatisfied dependencies and cannot be scheduled."
            )

        active_tasks = [
            t
            for t in tasks
            if t.status
            in (
                TaskStatus.ASSIGNED.value,
                TaskStatus.IN_PROGRESS.value,
                TaskStatus.VERIFICATION.value,
            )
        ]
        conflicts = find_active_scope_conflicts(task, active_tasks)
        if conflicts:
            raise ScopeConflictError(
                f"Task {task_id} scope overlaps active task(s): "
                f"{[c.conflicting_task_id for c in conflicts]}"
            )

        agent_id = agent_override or resolve_agent_identifier(task.owner)
        tools = list(
            dict.fromkeys(
                allowed_tools or _DEFAULT_TOOLS_BY_AGENT.get(agent_id, ["fs.read"])
            )
        )
        exec_limits = (
            ExecutionLimits.model_validate(limits)
            if isinstance(limits, dict)
            else (limits or ExecutionLimits(timeout_s=600, max_tool_calls=40))
        )

        # Build least-privilege permissions defaulting to no network and no dependency installs
        fs_mode: Literal["workspace:read", "scope:write"] = (
            "workspace:read" if agent_id in _READ_ONLY_AGENTS else "scope:write"
        )
        permissions = AgentPermissions(
            network=False,
            network_allowlist=[],
            install_dependencies=False,
            filesystem=fs_mode,
            requires_approval_for_patches=True,
            sensitive_commands=False,
        )

        now = datetime.now(UTC)
        attempt_num = (task.current_attempt or 0) + 1
        attempt_id = new_id("att")

        attempt_row = AttemptORM(
            id=attempt_id,
            task_id=task.id,
            attempt=attempt_num,
            agent=agent_id.value,
            outcome=AttemptOutcome.IN_PROGRESS.value,
            tool_calls_used=0,
            evidence_refs_json=[],
            failure_reason=None,
            started_at=now,
            ended_at=None,
        )
        session.add(attempt_row)
        session.flush()

        # Build task-scoped context_refs (never competing plans or unrelated files)
        context_refs: list[str] = [f"req:{r}" for r in (task.requirement_refs_json or [])]

        rework_context: AgentInputReworkContext | None = None
        if attempt_num >= 2 or task.rework_count > 0:
            open_findings = list(
                session.execute(
                    select(FindingORM)
                    .where(
                        FindingORM.project_id == project_id,
                        FindingORM.task_id == task.id,
                        FindingORM.status.in_(["open", "confirmed", "rework_requested"]),
                    )
                    .order_by(FindingORM.created_at.desc())
                ).scalars()
            )
            finding_refs = [f"finding:{f.id}" for f in open_findings]
            for ref in finding_refs:
                if ref not in context_refs:
                    context_refs.append(ref)

            prev_attempt_row = session.execute(
                select(AttemptORM)
                .where(AttemptORM.task_id == task.id, AttemptORM.attempt == attempt_num - 1)
            ).scalar_one_or_none()

            rework_reason = (
                task.rework_reason
                or (prev_attempt_row.failure_reason if prev_attempt_row else None)
                or "Retry/rework execution required"
            )
            rework_context = AgentInputReworkContext(
                reason=rework_reason,
                finding_refs=finding_refs,
                previous_attempt=max(1, attempt_num - 1),
            )

        decision = self.state_manager.record_decision(
            session,
            project_id=project_id,
            kind="task_assigned",
            task_id=task.id,
            rationale=f"Assigned {agent_id.value} to {task.id} attempt #{attempt_num}.",
            evidence_refs=[f"attempt:{attempt_id}"],
        )

        act = actor or Actor(kind=ActorKind.SYSTEM, name="task-scheduler")
        updated_task = transition_task(
            session,
            project_id=project_id,
            task_id=task.id,
            to_status=TaskStatus.ASSIGNED,
            actor=act,
            expected_version=task.version,
            reason=f"Assigned to specialist agent {agent_id.value} (attempt {attempt_num})",
            decision_id=decision.id,
            current_attempt=attempt_num,
            attempt_for_event=attempt_num,
        )

        if attempt_num >= 2:
            retry_reason = (
                rework_context.reason if rework_context else "Retrying task execution"
            )
            append_event(
                session,
                project_id=project_id,
                event_type=EventType.ATTEMPT_RETRY,
                actor=act,
                task_id=task.id,
                attempt=attempt_num,
                payload={
                    "previous_attempt": attempt_num - 1,
                    "new_attempt": attempt_num,
                    "agent": agent_id.value,
                    "reason": retry_reason,
                },
                occurred_at=now,
            )

        agent_input = AgentInput(
            schema_version=1,
            project_id=project_id,
            task_id=task.id,
            attempt=attempt_num,
            attempt_id=attempt_id,
            agent=agent_id,
            objective=task.description or task.name,
            scope=list(task.scope_json),
            acceptance_criteria=list(task.acceptance_criteria_json),
            context_refs=context_refs,
            allowed_tools=tools,
            permissions=permissions,
            limits=exec_limits,
            rework_context=rework_context,
            issued_at=now,
        )
        validate_against_schema(
            agent_input.model_dump(exclude_none=True, mode="json"),
            "shared-types/schemas/agent-input.schema.json",
        )

        append_event(
            session,
            project_id=project_id,
            event_type=EventType.AGENT_ASSIGNED,
            actor=act,
            task_id=task.id,
            attempt=attempt_num,
            payload={
                "agent": agent_id.value,
                "attempt_id": attempt_id,
                "allowed_tools": tools,
                "limits": exec_limits.model_dump(exclude_none=True, mode="json"),
                "rationale": decision.rationale,
            },
            occurred_at=now,
        )

        return ScheduledAssignment(
            task=updated_task,
            attempt=attempt_row,
            agent_input=agent_input,
        )
