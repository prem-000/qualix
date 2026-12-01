"""Walking Skeleton orchestrating all 6 steps of full-task-flow.svg (P4-25)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from agents import (
    AgentRuntimeContext,
    ChangeIntelligenceAgent,
    ImplementationAgent,
    ObservedChange,
    ProposedEdit,
    TestingAgent,
)
from core.approvals import ApprovalGate
from core.artifact_store import ProtectedArtifactStore
from core.contracts import (
    Actor,
    ActorKind,
    AgentIdentifier,
    AgentInput,
    AgentInputReworkContext,
    AgentPermissions,
    ApprovalDecision,
    Attempt,
    AttemptOutcome,
    Decision,
    EventEnvelope,
    ExecutionLimits,
    FileChangeType,
    Finding,
    Priority,
    Project,
    ProjectPhase,
    ProjectSettings,
    Requirement,
    Task,
    TaskStatus,
)
from core.contracts.helpers import (
    ChangeSource,
    DecisionKind,
    RequirementStatus,
    new_entity_id,
    utc_now,
)
from core.events import AuditLogStore, EventEmitter, EventLog
from core.evidence_auditor import (
    AuditOutcome,
    EvidenceAuditor,
    TaskStateMachine,
    VerificationEngine,
)
from core.execution_worker import ExecutionWorker
from core.tool_registry import FindingMapper, FindingStore, ToolRegistry
from integrations import register_mvp_tools

_PRIORITY_RANK = {
    Priority.CRITICAL: 0,
    Priority.HIGH: 1,
    Priority.MEDIUM: 2,
    Priority.LOW: 3,
}


@dataclass
class WalkingSkeletonReport:
    project: Project
    requirements: list[Requirement]
    tasks: dict[str, Task]
    attempts: list[Attempt]
    decisions: list[Decision]
    findings: list[Finding]
    events: list[EventEnvelope]
    sse_frames: list[str]
    fail_audit: AuditOutcome
    pass_audit: AuditOutcome
    next_selected_task_id: str
    replay_log_path: Path | None = None


class WalkingSkeletonRuntime:
    """Self-contained Phase 4 composition wiring Store, Worker, Registry, Agents, and Auditor."""

    def __init__(self, artifact_root: Path) -> None:
        self.event_log = EventLog()
        self.emitter = EventEmitter(self.event_log)
        self.audit_log = AuditLogStore()
        self.artifact_store = ProtectedArtifactStore(artifact_root)
        self.finding_store = FindingStore()
        self.finding_mapper = FindingMapper(self.finding_store)
        self.approval_gate = ApprovalGate(emitter=self.emitter, audit_log=self.audit_log)
        self.worker = ExecutionWorker(artifact_store=self.artifact_store)
        self.tool_registry = register_mvp_tools(
            ToolRegistry(
                emitter=self.emitter,
                audit_log=self.audit_log,
                approval_gate=self.approval_gate,
                finding_mapper=self.finding_mapper,
            )
        )
        self.state_machine = TaskStateMachine(self.emitter)
        self.verification_engine = VerificationEngine(
            state_machine=self.state_machine,
            artifact_store=self.artifact_store,
            finding_store=self.finding_store,
            emitter=self.emitter,
            audit_log=self.audit_log,
        )
        self.auditor = EvidenceAuditor(
            engine=self.verification_engine,
            tool_registry=self.tool_registry,
            worker=self.worker,
        )
        self.impl_agent = ImplementationAgent()
        self.change_agent = ChangeIntelligenceAgent()
        self.testing_agent = TestingAgent()
        self.decisions: list[Decision] = []
        self.attempts: list[Attempt] = []

    def select_next_task(self, project_id: str, tasks: dict[str, Task]) -> Task | None:
        """Minimal Next-Step Selector (deps Verified, exclude Blocked/Active, rank priority)."""
        verified_ids = {t.id for t in tasks.values() if t.status == TaskStatus.VERIFIED}
        eligible = [
            t
            for t in tasks.values()
            if t.status == TaskStatus.READY
            and all(dep in verified_ids for dep in t.depends_on)
        ]
        if not eligible:
            return None
        eligible.sort(
            key=lambda t: (
                _PRIORITY_RANK.get(Priority(t.priority), 99),
                -t.rework_count,
                t.id,
            )
        )
        chosen = eligible[0]
        unblocks = sum(1 for t in tasks.values() if chosen.id in t.depends_on)
        dec = Decision(
            id=new_entity_id("dec"),
            project_id=project_id,
            kind=cast(Any, DecisionKind.NEXT_TASK_SELECTED.value),
            rationale=(
                f"Selected '{chosen.id}' (priority={chosen.priority.value}, "
                f"rework_count={chosen.rework_count}, dependencies satisfied)"
            ),
            task_id=chosen.id,
            created_at=utc_now(),
        )
        self.decisions.append(dec)
        self.emitter.emit_task_next_selected(
            project_id=project_id,
            actor=Actor(kind=ActorKind.SYSTEM, name="decision-engine"),
            selected_task_id=chosen.id,
            rationale=dec.rationale,
            decision_id=dec.id,
            eligible_task_ids=[t.id for t in eligible],
            priority=chosen.priority.value,
            unblocks_count=unblocks,
        )
        return chosen


def run_walking_skeleton(
    *,
    workspace_dir: Path,
    artifact_root: Path,
    replay_log_path: Path | None = None,
) -> WalkingSkeletonReport:
    """Execute all 6 full-task-flow steps end-to-end, including fail -> rework -> pass."""
    workspace_dir.mkdir(parents=True, exist_ok=True)
    (workspace_dir / "src").mkdir(exist_ok=True)
    (workspace_dir / "tests").mkdir(exist_ok=True)
    (workspace_dir / "src" / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n    return 0\n", encoding="utf-8"
    )
    (workspace_dir / "tests" / "test_calc.py").write_text(
        "from src.calc import add\n\n"
        "def test_add_positive():\n    assert add(2, 3) == 5\n\n"
        "def test_add_negative():\n    assert add(-1, 4) == 3\n",
        encoding="utf-8",
    )

    rt = WalkingSkeletonRuntime(artifact_root=artifact_root)
    system_actor = Actor(kind=ActorKind.SYSTEM, name="decision-engine")
    dev_actor = Actor(kind=ActorKind.USER, name="developer", id="usr_dev1")
    project_id = "proj-walking-skeleton"

    # STEP 1: Register project, requirements, and Master Plan
    project = Project(
        id=project_id,
        name="Walking Skeleton Demo Project",
        owner="usr_dev1",
        settings=ProjectSettings(require_patch_approval=True),
        current_phase=ProjectPhase.AGENTS_TOOLS,
        plan_version=1,
        created_at=utc_now(),
        updated_at=utc_now(),
    )
    req = Requirement(
        id="REQ-001",
        project_id=project_id,
        text="Implement integer addition helper and verify with unit tests",
        source="docs/PRD.md",
        status=cast(Any, RequirementStatus.PLANNED.value),
    )
    task1 = Task(
        id="TASK-001",
        project_id=project_id,
        name="Implement and test calc.add",
        description="Update src/calc.py and verify tests/test_calc.py passes",
        phase=ProjectPhase.AGENTS_TOOLS,
        status=TaskStatus.PLANNED,
        priority=Priority.HIGH,
        owner="implementation",
        scope=["src/**", "tests/**"],
        acceptance_criteria=["calc.add(2, 3) == 5 and pytest passes with zero failures"],
        depends_on=[],
        requirement_refs=["REQ-001"],
        version=1,
        created_at=utc_now(),
        updated_at=utc_now(),
    )
    task2 = Task(
        id="TASK-002",
        project_id=project_id,
        name="Verify downstream integration check",
        description="Follow-on task unlocked once TASK-001 is Verified",
        phase=ProjectPhase.AGENTS_TOOLS,
        status=TaskStatus.PLANNED,
        priority=Priority.MEDIUM,
        owner="testing",
        scope=["tests/**"],
        acceptance_criteria=["Dependent integration suite passes"],
        depends_on=["TASK-001"],
        requirement_refs=["REQ-001"],
        version=1,
        created_at=utc_now(),
        updated_at=utc_now(),
    )
    plan_dec = Decision(
        id=new_entity_id("dec"),
        project_id=project_id,
        kind=cast(Any, DecisionKind.PLAN_CREATED.value),
        rationale="Decomposed REQ-001 into TASK-001 and dependent TASK-002",
        created_at=utc_now(),
    )
    rt.decisions.append(plan_dec)
    rt.emitter.emit_plan_revised(
        project_id=project_id,
        actor=system_actor,
        plan_version=1,
        revision_kind="initial",
        summary="Registered master plan with TASK-001 -> TASK-002",
        affected_task_ids=["TASK-001", "TASK-002"],
        decision_id=plan_dec.id,
    )
    task1 = rt.state_machine.transition(
        task1,
        TaskStatus.READY,
        actor=system_actor,
        expected_version=task1.version,
        reason="No unmet dependencies",
        decision_id=plan_dec.id,
    )
    tasks = {task1.id: task1, task2.id: task2}

    # STEP 2: Assign eligible task (TASK-001; TASK-002 blocked on dep)
    selected = rt.select_next_task(project_id, tasks)
    assert selected is not None and selected.id == "TASK-001"

    att1_id = new_entity_id("att")
    att1 = Attempt(
        id=att1_id,
        task_id=task1.id,
        attempt=1,
        agent=AgentIdentifier.IMPLEMENTATION,
        started_at=utc_now(),
        outcome=AttemptOutcome.IN_PROGRESS,
    )
    rt.attempts.append(att1)
    task1 = task1.model_copy(update={"current_attempt": 1})
    task1 = rt.state_machine.transition(
        task1,
        TaskStatus.ASSIGNED,
        actor=system_actor,
        expected_version=task1.version,
        reason="Assigned TASK-001 attempt 1",
        attempt=1,
    )
    rt.emitter.emit_agent_assigned(
        project_id=project_id,
        task_id=task1.id,
        attempt=1,
        actor=system_actor,
        agent=AgentIdentifier.IMPLEMENTATION,
        attempt_id=att1_id,
        allowed_tools=["fs.read", "patch.propose", "patch.apply"],
        limits={"timeout_s": 120, "max_tool_calls": 20},
        rationale="Selected highest priority eligible task",
    )
    task1 = rt.state_machine.transition(
        task1,
        TaskStatus.IN_PROGRESS,
        actor=Actor(kind=ActorKind.AGENT, name="implementation"),
        expected_version=task1.version,
        reason="Agent execution started",
        attempt=1,
    )

    # STEP 3 (Attempt 1): Propose buggy patch -> blocked pending approval -> Approve -> Apply
    buggy_edit = ProposedEdit(
        path="src/calc.py",
        new_content="def add(a: int, b: int) -> int:\n    return a - b\n",
    )
    impl_env1 = AgentInput(
        project_id=project_id,
        task_id=task1.id,
        attempt=1,
        attempt_id=att1_id,
        agent=AgentIdentifier.IMPLEMENTATION,
        objective="Implement add() in src/calc.py",
        scope=task1.scope,
        acceptance_criteria=task1.acceptance_criteria,
        context_refs=["req:REQ-001", "file:src/calc.py"],
        allowed_tools=["fs.read", "patch.propose", "patch.apply"],
        permissions=AgentPermissions(
            network=False,
            install_dependencies=False,
            filesystem="scope:write",
            requires_approval_for_patches=True,
        ),
        limits=ExecutionLimits(timeout_s=120, max_tool_calls=20),
    )
    impl_ctx1 = AgentRuntimeContext(
        project_id=project_id,
        attempt_id=att1_id,
        workspace_dir=workspace_dir,
        tool_registry=rt.tool_registry,
        worker=rt.worker,
        artifact_store=rt.artifact_store,
        emitter=rt.emitter,
        project_settings=project.settings,
        extras={"proposed_edits": [buggy_edit]},
    )
    blocked_out = rt.impl_agent.run(impl_env1, impl_ctx1)
    assert blocked_out.status == "blocked"
    patch1_ref = impl_ctx1.extras["proposed_patch_refs"][0]
    assert "return 0" in (workspace_dir / "src" / "calc.py").read_text(encoding="utf-8")

    rt.approval_gate.record_decision(
        project_id=project_id,
        subject_ref=patch1_ref,
        action_type="apply_patch",
        decision=ApprovalDecision.APPROVE,
        actor=dev_actor,
        comment="Approved v1 patch for verification",
        task_id=task1.id,
        attempt=1,
    )
    applied_out1 = rt.impl_agent.run(impl_env1, impl_ctx1)
    assert applied_out1.status == "completed_unverified"
    assert "return a - b" in (workspace_dir / "src" / "calc.py").read_text(encoding="utf-8")

    ci_env1 = AgentInput(
        project_id=project_id,
        task_id=task1.id,
        attempt=1,
        attempt_id=att1_id,
        agent=AgentIdentifier.CHANGE_INTELLIGENCE,
        objective="Classify synced workspace changes",
        scope=task1.scope,
        acceptance_criteria=task1.acceptance_criteria,
        context_refs=[patch1_ref],
        allowed_tools=[],
        permissions=AgentPermissions(filesystem="workspace:read"),
        limits=ExecutionLimits(timeout_s=60, max_tool_calls=5),
    )
    ci_ctx1 = AgentRuntimeContext(
        project_id=project_id,
        attempt_id=att1_id,
        workspace_dir=workspace_dir,
        tool_registry=rt.tool_registry,
        worker=rt.worker,
        artifact_store=rt.artifact_store,
        emitter=rt.emitter,
        extras={
            "observed_changes": [
                ObservedChange(
                    path="src/calc.py",
                    change_type=FileChangeType.MODIFIED,
                    source=ChangeSource.AGENT_SANDBOX,
                    agent_attempt_task_id=task1.id,
                    diff_summary="- return 0\n+ return a - b",
                )
            ]
        },
    )
    rt.change_agent.run(ci_env1, ci_ctx1)

    # STEP 4 & 5 (Fail Branch): TestingAgent + EvidenceAuditor detect failure -> Rework -> Ready
    test_env1 = AgentInput(
        project_id=project_id,
        task_id=task1.id,
        attempt=1,
        attempt_id=att1_id,
        agent=AgentIdentifier.TESTING,
        objective="Run pytest for TASK-001 attempt 1",
        scope=task1.scope,
        acceptance_criteria=task1.acceptance_criteria,
        context_refs=["file:tests/test_calc.py"],
        allowed_tools=["test.pytest"],
        permissions=AgentPermissions(filesystem="workspace:read"),
        limits=ExecutionLimits(timeout_s=120, max_tool_calls=10),
    )
    test_ctx1 = AgentRuntimeContext(
        project_id=project_id,
        attempt_id=att1_id,
        workspace_dir=workspace_dir,
        tool_registry=rt.tool_registry,
        worker=rt.worker,
        artifact_store=rt.artifact_store,
        emitter=rt.emitter,
    )
    test_out1 = rt.testing_agent.run(test_env1, test_ctx1)
    assert test_out1.status == "completed_unverified"
    assert len(test_out1.findings) >= 1

    task1 = rt.state_machine.transition(
        task1,
        TaskStatus.VERIFICATION,
        actor=system_actor,
        expected_version=task1.version,
        reason="Attempt 1 submitted for independent verification",
        attempt=1,
    )
    fail_audit = rt.auditor.audit(
        task=task1,
        agent_output=test_out1,
        workspace_dir=workspace_dir,
        attempt_id=att1_id,
        recheck_tools=["test.pytest"],
        auto_requeue_rework=True,
    )
    assert not fail_audit.passed
    task1 = fail_audit.task
    assert task1.status == TaskStatus.READY
    assert task1.rework_count == 1
    rt.decisions.append(fail_audit.decision)
    rt.attempts[0] = att1.model_copy(
        update={
            "ended_at": utc_now(),
            "outcome": AttemptOutcome.FAILED,
            "evidence_refs": [e.id for e in fail_audit.audited_evidence],
            "failure_reason": fail_audit.reason[:2000],
        }
    )

    # STEP 3 & 4 (Pass Branch, Attempt 2): Retry -> Approve fix -> Audit Pass -> Verified
    att2_id = new_entity_id("att")
    att2 = Attempt(
        id=att2_id,
        task_id=task1.id,
        attempt=2,
        agent=AgentIdentifier.IMPLEMENTATION,
        started_at=utc_now(),
        outcome=AttemptOutcome.IN_PROGRESS,
    )
    rt.attempts.append(att2)
    task1 = task1.model_copy(update={"current_attempt": 2})
    rt.emitter.emit_attempt_retry(
        project_id=project_id,
        task_id=task1.id,
        previous_attempt=1,
        new_attempt=2,
        actor=system_actor,
        agent=AgentIdentifier.IMPLEMENTATION.value,
        reason=fail_audit.reason[:2000],
        backoff_ms=0,
    )
    task1 = rt.state_machine.transition(
        task1,
        TaskStatus.ASSIGNED,
        actor=system_actor,
        expected_version=task1.version,
        reason="Assigned rework attempt 2",
        attempt=2,
    )
    rt.emitter.emit_agent_assigned(
        project_id=project_id,
        task_id=task1.id,
        attempt=2,
        actor=system_actor,
        agent=AgentIdentifier.IMPLEMENTATION,
        attempt_id=att2_id,
        allowed_tools=["fs.read", "patch.propose", "patch.apply"],
        limits={"timeout_s": 120, "max_tool_calls": 20},
        rationale="Rework retry with verified failing findings attached",
    )
    task1 = rt.state_machine.transition(
        task1,
        TaskStatus.IN_PROGRESS,
        actor=Actor(kind=ActorKind.AGENT, name="implementation"),
        expected_version=task1.version,
        reason="Rework execution started",
        attempt=2,
    )

    fixed_edit = ProposedEdit(
        path="src/calc.py",
        new_content="def add(a: int, b: int) -> int:\n    return a + b\n",
    )
    impl_env2 = AgentInput(
        project_id=project_id,
        task_id=task1.id,
        attempt=2,
        attempt_id=att2_id,
        agent=AgentIdentifier.IMPLEMENTATION,
        objective="Fix calc.add to return a + b",
        scope=task1.scope,
        acceptance_criteria=task1.acceptance_criteria,
        context_refs=[
            "req:REQ-001",
            "file:src/calc.py",
            f"finding:{fail_audit.findings[0].id}",
        ],
        allowed_tools=["fs.read", "patch.propose", "patch.apply"],
        permissions=AgentPermissions(
            network=False,
            install_dependencies=False,
            filesystem="scope:write",
            requires_approval_for_patches=True,
        ),
        limits=ExecutionLimits(timeout_s=120, max_tool_calls=20),
        rework_context=AgentInputReworkContext(
            reason=fail_audit.reason[:2000],
            finding_refs=[f"finding:{f.id}" for f in fail_audit.findings],
            previous_attempt=1,
        ),
    )
    impl_ctx2 = AgentRuntimeContext(
        project_id=project_id,
        attempt_id=att2_id,
        workspace_dir=workspace_dir,
        tool_registry=rt.tool_registry,
        worker=rt.worker,
        artifact_store=rt.artifact_store,
        emitter=rt.emitter,
        project_settings=project.settings,
        extras={"proposed_edits": [fixed_edit]},
    )
    blocked_out2 = rt.impl_agent.run(impl_env2, impl_ctx2)
    assert blocked_out2.status == "blocked"
    patch2_ref = impl_ctx2.extras["proposed_patch_refs"][0]

    rt.approval_gate.record_decision(
        project_id=project_id,
        subject_ref=patch2_ref,
        action_type="apply_patch",
        decision=ApprovalDecision.APPROVE,
        actor=dev_actor,
        comment="Approved fix patch",
        task_id=task1.id,
        attempt=2,
    )
    applied_out2 = rt.impl_agent.run(impl_env2, impl_ctx2)
    assert applied_out2.status == "completed_unverified"

    test_env2 = AgentInput(
        project_id=project_id,
        task_id=task1.id,
        attempt=2,
        attempt_id=att2_id,
        agent=AgentIdentifier.TESTING,
        objective="Run pytest for TASK-001 rework attempt 2",
        scope=task1.scope,
        acceptance_criteria=task1.acceptance_criteria,
        context_refs=["file:tests/test_calc.py"],
        allowed_tools=["test.pytest"],
        permissions=AgentPermissions(filesystem="workspace:read"),
        limits=ExecutionLimits(timeout_s=120, max_tool_calls=10),
    )
    test_ctx2 = AgentRuntimeContext(
        project_id=project_id,
        attempt_id=att2_id,
        workspace_dir=workspace_dir,
        tool_registry=rt.tool_registry,
        worker=rt.worker,
        artifact_store=rt.artifact_store,
        emitter=rt.emitter,
    )
    test_out2 = rt.testing_agent.run(test_env2, test_ctx2)
    assert test_out2.status == "completed_unverified"
    assert not test_out2.findings

    task1 = rt.state_machine.transition(
        task1,
        TaskStatus.VERIFICATION,
        actor=system_actor,
        expected_version=task1.version,
        reason="Attempt 2 submitted for independent verification",
        attempt=2,
    )
    pass_audit = rt.auditor.audit(
        task=task1,
        agent_output=test_out2,
        workspace_dir=workspace_dir,
        attempt_id=att2_id,
        recheck_tools=["test.pytest"],
    )
    assert pass_audit.passed
    task1 = pass_audit.task
    assert task1.status == TaskStatus.VERIFIED
    rt.decisions.append(pass_audit.decision)
    rt.attempts[1] = att2.model_copy(
        update={
            "ended_at": utc_now(),
            "outcome": AttemptOutcome.VERIFIED,
            "evidence_refs": [e.id for e in pass_audit.audited_evidence],
        }
    )
    tasks[task1.id] = task1

    # STEP 6: Dependency satisfied -> Ready TASK-002 -> Next-Task Select -> Replayable Event Log
    task2 = rt.state_machine.transition(
        task2,
        TaskStatus.READY,
        actor=system_actor,
        expected_version=task2.version,
        reason="All depends_on tasks (TASK-001) are Verified",
    )
    tasks[task2.id] = task2
    next_task = rt.select_next_task(project_id, tasks)
    assert next_task is not None and next_task.id == "TASK-002"

    events = rt.event_log.list_events(project_id)
    sse_frames = [rt.event_log.format_sse(e) for e in events]
    saved_path: Path | None = None
    if replay_log_path is not None:
        saved_path = rt.event_log.save_jsonl(project_id, replay_log_path)

    return WalkingSkeletonReport(
        project=project,
        requirements=[req],
        tasks=tasks,
        attempts=rt.attempts,
        decisions=rt.decisions,
        findings=rt.finding_store.list_findings(project_id=project_id),
        events=events,
        sse_frames=sse_frames,
        fail_audit=fail_audit,
        pass_audit=pass_audit,
        next_selected_task_id=next_task.id,
        replay_log_path=saved_path,
    )
