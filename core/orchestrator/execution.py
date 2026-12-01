"""M7 Autonomous Execution Engine: M6 Routing -> Sandboxed Execution -> Independent Verification."""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from agents.architecture import ArchitectureAgent
from agents.base import AgentRuntimeContext, BaseAgent
from agents.change_intelligence import ChangeIntelligenceAgent
from agents.design_intelligence import DesignIntelligenceSupervisor
from agents.implementation import ImplementationAgent
from agents.requirement_traceability import RequirementTraceabilityAgent
from agents.runtime_behaviour import RuntimeBehaviourAgent
from agents.security import SecurityAgent
from agents.testing import TestingAgent
from core.agent_supervisor.supervisor import DEFAULT_MAX_ATTEMPTS, ExecutionSupervisor
from core.approvals import ApprovalGate
from core.artifact_store import ProtectedArtifactStore
from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    AgentInput,
    AgentOutput,
    ApprovalDecision,
    EventType,
    ExecutionLimits,
    TaskStatus,
)
from core.contracts.scope import is_sensitive_host_path
from core.decision_engine.scope_overlap import path_matches_scope
from core.decision_engine.state_machine import transition_task
from core.events import AuditLogStore, EventEmitter, EventLog
from core.execution_worker import ExecutionWorker, InMemoryJobQueue
from core.orchestrator.routing import CapabilityRouter, RoutingDecisionResult
from core.project_state.event_log import append_event, new_id
from core.project_state.manager import ProjectStateManager
from core.project_state.models import ApprovalORM
from core.task_scheduler.scheduler import TaskScheduler
from core.tool_registry import ToolRegistry
from core.verification.evaluator import CompletionEvaluator, EvaluationResult

_AGENT_CLASSES: dict[str, type[BaseAgent]] = {
    AgentIdentifier.CHANGE_INTELLIGENCE.value: ChangeIntelligenceAgent,
    AgentIdentifier.REQUIREMENT_TRACEABILITY.value: RequirementTraceabilityAgent,
    AgentIdentifier.IMPLEMENTATION.value: ImplementationAgent,
    AgentIdentifier.ARCHITECTURE.value: ArchitectureAgent,
    AgentIdentifier.SECURITY.value: SecurityAgent,
    AgentIdentifier.TESTING.value: TestingAgent,
    AgentIdentifier.RUNTIME_BEHAVIOUR.value: RuntimeBehaviourAgent,
    AgentIdentifier.DESIGN_INTELLIGENCE_SUPERVISOR.value: DesignIntelligenceSupervisor,
}


def builtin_agent_ids() -> tuple[str, ...]:
    """Return the specialist agents wired into the local orchestrator."""
    return tuple(_AGENT_CLASSES)


@dataclass
class WorkspaceSnapshot:
    """In-memory snapshot of scoped workspace files for safe rollback on failure."""

    workspace_dir: Path
    scope: list[str]
    original_bytes: dict[str, bytes] = field(default_factory=dict)
    existed_paths: set[str] = field(default_factory=set)

    @classmethod
    def capture(cls, workspace_dir: Path, scope: list[str]) -> WorkspaceSnapshot:
        snap = cls(workspace_dir=workspace_dir, scope=list(scope))
        if not workspace_dir.is_dir():
            return snap
        for item in workspace_dir.rglob("*"):
            if not item.is_file():
                continue
            rel = item.relative_to(workspace_dir).as_posix()
            try:
                if is_sensitive_host_path(rel):
                    continue
            except ValueError:
                continue
            if scope and not path_matches_scope(rel, scope):
                continue
            snap.existed_paths.add(rel)
            snap.original_bytes[rel] = item.read_bytes()
        return snap

    def rollback(self) -> list[str]:
        """Restore modified files and remove newly created files within captured scope."""
        restored: list[str] = []
        if not self.workspace_dir.is_dir():
            return restored

        # Restore original contents
        for rel, data in self.original_bytes.items():
            target = self.workspace_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists() or target.read_bytes() != data:
                target.write_bytes(data)
                restored.append(rel)

        # Remove newly created files within scope
        for item in list(self.workspace_dir.rglob("*")):
            if not item.is_file():
                continue
            rel = item.relative_to(self.workspace_dir).as_posix()
            try:
                if is_sensitive_host_path(rel):
                    continue
            except ValueError:
                continue
            if self.scope and not path_matches_scope(rel, self.scope):
                continue
            if rel not in self.existed_paths:
                item.unlink(missing_ok=True)
                restored.append(rel)
        return sorted(set(restored))


@dataclass(frozen=True)
class AutonomousExecutionResult:
    project_id: str
    task_id: str
    status: str  # "verified" | "rework" | "blocked" | "approval_required" | "failed"
    task_status: TaskStatus
    attempts_used: int
    routing: RoutingDecisionResult
    evaluation: EvaluationResult | None = None
    rolled_back_files: list[str] = field(default_factory=list)
    approval_id: str | None = None
    reason: str = ""


class AutonomousExecutionEngine:
    """Executes routed tasks under sandbox/approval controls and verifies them independently."""

    def __init__(
        self,
        *,
        state_manager: ProjectStateManager | None = None,
        routing: CapabilityRouter | None = None,
        scheduler: TaskScheduler | None = None,
        supervisor: ExecutionSupervisor | None = None,
        evaluator: CompletionEvaluator | None = None,
    ) -> None:
        self.state_manager = state_manager or ProjectStateManager()
        self.routing = routing or CapabilityRouter(self.state_manager)
        self.scheduler = scheduler or TaskScheduler(self.state_manager)
        self.supervisor = supervisor or ExecutionSupervisor(self.state_manager)
        self.evaluator = evaluator or CompletionEvaluator(self.state_manager)

    def _has_task_approval(self, session: Session, project_id: str, task_id: str) -> bool:
        rows = list(
            session.execute(
                select(ApprovalORM).where(
                    ApprovalORM.project_id == project_id,
                    ApprovalORM.subject_ref == f"task:{task_id}",
                    ApprovalORM.decision == ApprovalDecision.APPROVE.value,
                )
            ).scalars()
        )
        return len(rows) > 0

    def _build_default_executor(
        self,
        *,
        project_id: str,
        agent_id: str,
        workspace_dir: Path | None,
        tool_registry: ToolRegistry | None,
        extras: dict[str, Any] | None,
    ) -> Callable[[AgentInput], AgentOutput | dict[str, Any]]:
        agent_cls = _AGENT_CLASSES.get(agent_id, ImplementationAgent)
        agent_instance = agent_cls()

        def _exec(agent_input: AgentInput) -> AgentOutput | dict[str, Any]:
            with tempfile.TemporaryDirectory() as tmp_dir:
                tmp_path = Path(tmp_dir)
                emitter = EventEmitter(EventLog())
                audit = AuditLogStore()
                gate = ApprovalGate(emitter=emitter, audit_log=audit)
                store = ProtectedArtifactStore(tmp_path / "artifacts")
                reg = tool_registry or ToolRegistry(
                    approval_gate=gate, emitter=emitter, audit_log=audit
                )
                worker = ExecutionWorker(
                    job_queue=InMemoryJobQueue(),
                    artifact_store=store,
                )
                ctx = AgentRuntimeContext(
                    project_id=project_id,
                    attempt_id=agent_input.attempt_id or new_id("att"),
                    workspace_dir=workspace_dir,
                    tool_registry=reg,
                    worker=worker,
                    artifact_store=store,
                    emitter=emitter,
                    extras=dict(extras or {}),
                )
                return agent_instance.run(agent_input, ctx)

        return _exec

    def execute_task(
        self,
        session: Session,
        *,
        project_id: str,
        task_id: str,
        actor: Actor | None = None,
        workspace_dir: Path | None = None,
        executor: Callable[[AgentInput], AgentOutput | dict[str, Any]] | None = None,
        tool_registry: ToolRegistry | None = None,
        extras: dict[str, Any] | None = None,
        limits: ExecutionLimits | None = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        rollback_on_failure: bool = True,
    ) -> AutonomousExecutionResult:
        """Route, approve-gate, execute with bounded retries, and independently verify a task."""
        act = actor or Actor(kind=ActorKind.SYSTEM, name="autonomous-executor")
        routing = self.routing.route_task(session, project_id=project_id, task_id=task_id, actor=act)
        task = self.state_manager.get_task(session, project_id, task_id)

        if routing.requires_human_approval and not self._has_task_approval(session, project_id, task_id):
            appr_id = new_id("appr_req")
            append_event(
                session,
                project_id=project_id,
                event_type=EventType.APPROVAL_REQUESTED,
                actor=act,
                task_id=task.id,
                payload={
                    "approval_id": appr_id,
                    "action_type": "apply_patch" if routing.classification.requires_write else "run_command",
                    "subject_ref": f"task:{task.id}",
                    "summary": (
                        f"Human approval required before executing {routing.classification.risk_level}-risk "
                        f"task {task.id}."
                    ),
                },
            )
            return AutonomousExecutionResult(
                project_id=project_id,
                task_id=task.id,
                status="approval_required",
                task_status=TaskStatus(task.status),
                attempts_used=0,
                routing=routing,
                approval_id=appr_id,
                reason="Explicit human approval required before high-risk or write execution.",
            )

        snapshot = (
            WorkspaceSnapshot.capture(workspace_dir, list(task.scope_json or []))
            if workspace_dir is not None and rollback_on_failure
            else None
        )

        agent_enum = (
            AgentIdentifier(routing.primary.agent_id)
            if routing.primary.agent_id in _AGENT_CLASSES
            else AgentIdentifier.IMPLEMENTATION
        )
        run_fn = executor or self._build_default_executor(
            project_id=project_id,
            agent_id=agent_enum.value,
            workspace_dir=workspace_dir,
            tool_registry=tool_registry,
            extras=extras,
        )

        attempts_used = 0
        evaluation: EvaluationResult | None = None

        for attempt_idx in range(1, max_attempts + 1):
            task = self.state_manager.get_task(session, project_id, task_id)
            if task.status == TaskStatus.REWORK.value:
                task = transition_task(
                    session,
                    project_id=project_id,
                    task_id=task.id,
                    to_status=TaskStatus.READY,
                    expected_version=task.version,
                    actor=act,
                    reason="Re-queueing task for bounded retry attempt",
                )
            if task.status != TaskStatus.READY.value:
                break

            scheduled = self.scheduler.schedule_task(
                session,
                project_id=project_id,
                task_id=task.id,
                actor=act,
                agent_override=agent_enum,
                limits=limits,
            )
            attempts_used += 1
            supervised = self.supervisor.run_attempt(
                session,
                project_id=project_id,
                agent_input=scheduled.agent_input,
                executor=run_fn,
                max_attempts=max_attempts,
            )

            if supervised.status == TaskStatus.VERIFICATION.value:
                evaluation = self.evaluator.evaluate_task(
                    session,
                    project_id=project_id,
                    task_id=supervised.id,
                )
                if evaluation.passed:
                    return AutonomousExecutionResult(
                        project_id=project_id,
                        task_id=task.id,
                        status="verified",
                        task_status=evaluation.task_status,
                        attempts_used=attempts_used,
                        routing=routing,
                        evaluation=evaluation,
                        reason=evaluation.reason,
                    )
            elif supervised.status == TaskStatus.BLOCKED.value:
                break

            # Retry if still Rework and budget remains (try fallback agent on final retry if available)
            if (
                attempt_idx < max_attempts
                and routing.fallback is not None
                and routing.fallback.agent_id in _AGENT_CLASSES
                and executor is None
            ):
                agent_enum = AgentIdentifier(routing.fallback.agent_id)
                run_fn = self._build_default_executor(
                    project_id=project_id,
                    agent_id=agent_enum.value,
                    workspace_dir=workspace_dir,
                    tool_registry=tool_registry,
                    extras=extras,
                )

        final_task = self.state_manager.get_task(session, project_id, task_id)
        rolled_back: list[str] = []
        if snapshot is not None and final_task.status != TaskStatus.VERIFIED.value:
            rolled_back = snapshot.rollback()
            if rolled_back:
                self.state_manager.record_audit_log(
                    session,
                    project_id=project_id,
                    actor=act,
                    action="execution.rollback_completed",
                    target=f"task:{final_task.id}",
                    details={"restored_files": rolled_back},
                )

        final_status = (
            "blocked"
            if final_task.status == TaskStatus.BLOCKED.value
            else ("rework" if final_task.status == TaskStatus.REWORK.value else "failed")
        )
        return AutonomousExecutionResult(
            project_id=project_id,
            task_id=final_task.id,
            status=final_status,
            task_status=TaskStatus(final_task.status),
            attempts_used=attempts_used,
            routing=routing,
            evaluation=evaluation,
            rolled_back_files=rolled_back,
            reason=evaluation.reason if evaluation else (final_task.blocked_reason or "Execution failed"),
        )
