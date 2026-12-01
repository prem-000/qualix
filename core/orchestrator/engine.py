"""End-to-end Decision Engine Orchestrator tying Phase 3 components together."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.agent_supervisor.supervisor import DEFAULT_MAX_ATTEMPTS, ExecutionSupervisor
from core.contracts import (
    Actor,
    AgentInput,
    AgentOutput,
    AttemptOutcome,
    EvidenceResult,
    EvidenceType,
    TaskStatus,
)
from core.decision_engine.next_step import NextStepEngine
from core.decision_engine.state_machine import transition_task
from core.model_router.router import ModelRouter
from core.orchestrator.execution import AutonomousExecutionEngine, AutonomousExecutionResult
from core.orchestrator.routing import CapabilityRouter, RoutingDecisionResult
from core.project_planner.approval import ApprovalService
from core.project_planner.decomposer import TaskDecompositionEngine
from core.project_planner.master_planner import MasterPlanner
from core.project_planner.reassessment import PhaseReassessmentEngine
from core.project_planner.understanding import ProjectUnderstandingEngine
from core.project_state.event_log import new_id
from core.project_state.manager import ProjectStateManager
from core.project_state.models import (
    AttemptORM,
    EvidenceORM,
    ModelUsageLogORM,
    PhaseReassessmentORM,
    TaskORM,
)
from core.task_scheduler.scheduler import TaskScheduler
from core.verification.evaluator import CompletionEvaluator, EvaluationResult


@dataclass(frozen=True)
class CycleStepResult:
    """Result of one select -> assign -> execute -> evaluate cycle."""

    selected_task_id: str
    attempt: int
    task_status: TaskStatus
    evaluation: EvaluationResult | None


class CentralDecisionEngine:
    """Facade orchestrating understanding, planning, scheduling, supervision, and verification."""

    def __init__(
        self,
        *,
        model_router: ModelRouter | None = None,
        state_manager: ProjectStateManager | None = None,
    ) -> None:
        self.state_manager = state_manager or ProjectStateManager()
        self.model_router = model_router or ModelRouter()
        self.understanding = ProjectUnderstandingEngine(self.model_router)
        self.planner = MasterPlanner(self.model_router, self.state_manager)
        self.decomposer = TaskDecompositionEngine(self.model_router, self.state_manager)
        self.reassessment = PhaseReassessmentEngine(self.state_manager)
        self.routing = CapabilityRouter(self.state_manager)
        self.approvals = ApprovalService(self.state_manager)
        self.next_step = NextStepEngine(self.state_manager)
        self.scheduler = TaskScheduler(self.state_manager)
        self.supervisor = ExecutionSupervisor(self.state_manager)
        self.evaluator = CompletionEvaluator(self.state_manager)
        self.execution = AutonomousExecutionEngine(
            state_manager=self.state_manager,
            routing=self.routing,
            scheduler=self.scheduler,
            supervisor=self.supervisor,
            evaluator=self.evaluator,
        )

    def run_next_task_cycle(
        self,
        session: Session,
        *,
        project_id: str,
        executor: Callable[[AgentInput], AgentOutput | dict[str, Any]],
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> CycleStepResult | None:
        """Select the next eligible Ready task, schedule it, run executor, and verify if completed."""
        selection = self.next_step.select_next_task(session, project_id)
        if selection is None:
            return None

        scheduled = self.scheduler.schedule_task(
            session,
            project_id=project_id,
            task_id=selection.task.id,
        )
        supervised_task = self.supervisor.run_attempt(
            session,
            project_id=project_id,
            agent_input=scheduled.agent_input,
            executor=executor,
            max_attempts=max_attempts,
        )

        evaluation: EvaluationResult | None = None
        if supervised_task.status == TaskStatus.VERIFICATION.value:
            evaluation = self.evaluator.evaluate_task(
                session,
                project_id=project_id,
                task_id=supervised_task.id,
            )
            final_status = evaluation.task_status
        else:
            final_status = TaskStatus(supervised_task.status)

        return CycleStepResult(
            selected_task_id=selection.task.id,
            attempt=scheduled.attempt.attempt,
            task_status=final_status,
            evaluation=evaluation,
        )

    def reassess_project(
        self,
        session: Session,
        *,
        project_id: str,
        workspace_dir: Path | None = None,
        actor: Actor | None = None,
    ) -> PhaseReassessmentORM:
        """Evaluate project maturity and propose a revised plan pending approval."""
        return self.reassessment.reassess_project(
            session,
            project_id=project_id,
            workspace_dir=workspace_dir,
            actor=actor,
        )

    def record_ide_assistance(
        self,
        session: Session,
        *,
        project_id: str,
        task_id: str,
        actor: Actor,
        provider: str,
        model: str,
        status: str,
        summary: str,
        proposed_changes: list[dict[str, str]],
        verification_notes: list[str],
        duration_ms: int,
        submit_for_verification: bool = False,
    ) -> tuple[TaskORM, str | None]:
        """Store IDE model assistance as unverified evidence and optionally submit for verification."""
        task = self.state_manager.get_task(session, project_id, task_id)
        now = datetime.now(UTC)

        session.add(
            ModelUsageLogORM(
                id=new_id("mlog"),
                project_id=project_id,
                task_id=task_id,
                provider=provider,
                model=model,
                purpose="ide_task_assistance",
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
                estimated_cost_usd=0.0,
                latency_ms=duration_ms,
                success=(status == "completed"),
                error_message=None if status == "completed" else summary[:500],
                created_at=now,
            )
        )

        ev_id: str | None = None
        if status == "completed":
            attempt_row = session.execute(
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
                    agent=f"ide:{provider}",
                    outcome=AttemptOutcome.IN_PROGRESS.value,
                    started_at=now,
                )
                session.add(attempt_row)
                session.flush()

            ev_id = new_id("ev")
            art_ref = f"ide-assistance://{project_id}/{task.id}/{ev_id}"
            ev = EvidenceORM(
                id=ev_id,
                project_id=project_id,
                task_id=task.id,
                attempt_id=attempt_row.id,
                attempt=attempt_row.attempt,
                type=EvidenceType.LOG.value,
                artifact_ref=art_ref,
                result=EvidenceResult.INFO.value,
                tool=f"{provider}:{model}",
                summary=summary[:4000],
                verified_by_auditor=False,
                metadata_json={
                    "provider": provider,
                    "model": model,
                    "proposed_changes": proposed_changes,
                    "verification_notes": verification_notes,
                },
                created_at=now,
            )
            session.add(ev)
            refs = list(task.evidence_refs_json or [])
            if art_ref not in refs:
                refs.append(art_ref)
            task.evidence_refs_json = refs
            task.evidence_count = len(refs)
            session.flush()

            if submit_for_verification and task.status == TaskStatus.IN_PROGRESS.value:
                task = transition_task(
                    session,
                    project_id=project_id,
                    task_id=task.id,
                    to_status=TaskStatus.VERIFICATION,
                    expected_version=task.version,
                    actor=actor,
                    reason="IDE model assistance submitted for independent verification",
                )

        self.state_manager.record_audit_log(
            session,
            project_id=project_id,
            actor=actor,
            action="ide.model_assistance_recorded",
            target=f"task:{task.id}",
            details={"provider": provider, "model": model, "status": status, "evidence_id": ev_id},
        )
        return task, ev_id

    def route_task(
        self,
        session: Session,
        *,
        project_id: str,
        task_id: str,
        actor: Actor | None = None,
    ) -> RoutingDecisionResult:
        """Select the best available agent, model, and tools for a task."""
        return self.routing.route_task(session, project_id=project_id, task_id=task_id, actor=actor)

    def select_parallel_tasks(self, session: Session, project_id: str) -> list[TaskORM]:
        """Return dependency-satisfied Ready tasks with disjoint scopes for parallel execution."""
        return self.routing.select_parallel_tasks(session, project_id)

    def execute_task_autonomously(
        self,
        session: Session,
        *,
        project_id: str,
        task_id: str,
        actor: Actor | None = None,
        workspace_dir: Path | None = None,
        executor: Callable[[AgentInput], AgentOutput | dict[str, Any]] | None = None,
        extras: dict[str, Any] | None = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        rollback_on_failure: bool = True,
    ) -> AutonomousExecutionResult:
        """Execute a task via M6 routing, bounded retries, rollback, and independent verification."""
        return self.execution.execute_task(
            session,
            project_id=project_id,
            task_id=task_id,
            actor=actor,
            workspace_dir=workspace_dir,
            executor=executor,
            extras=extras,
            max_attempts=max_attempts,
            rollback_on_failure=rollback_on_failure,
        )
