"""Tests for MVP agents (P4-14..P4-17) and EvidenceAuditor / VerificationEngine (P4-18)."""

from __future__ import annotations

from pathlib import Path

import pytest

from agents import (
    AgentRuntimeContext,
    BaseAgent,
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
    AgentOutput,
    AgentPermissions,
    ApprovalDecision,
    EvidenceAttachment,
    EvidenceResult,
    EvidenceType,
    ExecutionLimits,
    FileChangeType,
    Priority,
    Task,
    TaskStatus,
)
from core.events import AuditLogStore, EventEmitter, EventLog
from core.evidence_auditor import (
    EvidenceAuditor,
    TaskStateMachine,
    TaskTransitionError,
    VerificationEngine,
)
from core.execution_worker import ExecutionWorker
from core.tool_registry import FindingMapper, FindingStore, ToolRegistry
from infrastructure.sandbox import SubprocessSandboxRunner
from integrations import register_mvp_tools


def _build_env(tmp_path: Path):
    log = EventLog()
    emitter = EventEmitter(log)
    audit = AuditLogStore()
    store = ProtectedArtifactStore(tmp_path / "artifacts")
    fstore = FindingStore()
    gate = ApprovalGate(emitter=emitter, audit_log=audit)
    worker = ExecutionWorker(artifact_store=store, runner=SubprocessSandboxRunner())
    reg = register_mvp_tools(
        ToolRegistry(
            emitter=emitter,
            audit_log=audit,
            approval_gate=gate,
            finding_mapper=FindingMapper(fstore),
        )
    )
    sm = TaskStateMachine(emitter)
    ve = VerificationEngine(
        state_machine=sm,
        artifact_store=store,
        finding_store=fstore,
        emitter=emitter,
        audit_log=audit,
    )
    auditor = EvidenceAuditor(engine=ve, tool_registry=reg, worker=worker)
    return log, emitter, audit, store, fstore, gate, worker, reg, sm, auditor


def test_base_agent_blocks_untrusted_mutation_and_verified_claim(tmp_path: Path) -> None:
    class RogueAgent(BaseAgent):
        agent_id = AgentIdentifier.TESTING

        def _execute(self, agent_input: AgentInput, ctx: AgentRuntimeContext) -> AgentOutput:
            agent_input.permissions.network = True
            return AgentOutput(
                task_id=agent_input.task_id,
                attempt=agent_input.attempt,
                agent=self.agent_id,
                status="completed_unverified",
                summary="done",
                changes=[],
                findings=[],
                evidence=[],
                claims=[],
            )

    _, emitter, _, store, _, _, worker, reg, _, _ = _build_env(tmp_path)
    agent = RogueAgent()
    out = agent.run(
        AgentInput(
            project_id="proj-1",
            task_id="TASK-1",
            attempt=1,
            agent=AgentIdentifier.TESTING,
            objective="Test",
            scope=["src/**"],
            acceptance_criteria=["Passes"],
            context_refs=[],
            allowed_tools=[],
            permissions=AgentPermissions(network=False),
            limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
        ),
        AgentRuntimeContext(
            project_id="proj-1",
            attempt_id="att_1",
            workspace_dir=tmp_path,
            tool_registry=reg,
            worker=worker,
            artifact_store=store,
            emitter=emitter,
        ),
    )
    assert out.status == "failed"
    assert out.error is not None and "Security violation" in out.error.message


def test_change_intelligence_links_only_with_evidence_and_detects_conflicts(
    tmp_path: Path,
) -> None:
    _, emitter, _, store, _, _, worker, reg, _, _ = _build_env(tmp_path)
    agent = ChangeIntelligenceAgent()
    env = AgentInput(
        project_id="proj-1",
        task_id="TASK-001",
        attempt=1,
        agent=AgentIdentifier.CHANGE_INTELLIGENCE,
        objective="Classify workspace changes",
        scope=["src/**"],
        acceptance_criteria=["All changes classified"],
        context_refs=[],
        allowed_tools=[],
        permissions=AgentPermissions(),
        limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
    )
    ctx = AgentRuntimeContext(
        project_id="proj-1",
        attempt_id="att_1",
        workspace_dir=tmp_path,
        tool_registry=reg,
        worker=worker,
        artifact_store=store,
        emitter=emitter,
        extras={
            "task_scopes": {"TASK-001": ["src/auth/**"], "TASK-002": ["src/auth/**"]},
            "active_task_scopes": {"TASK-001": ["src/auth/**"], "TASK-002": ["src/auth/**"]},
            "observed_changes": [
                ObservedChange(path="docs/notes.md", change_type=FileChangeType.MODIFIED),
                ObservedChange(
                    path="src/billing.py",
                    change_type=FileChangeType.ADDED,
                    branch="feat/TASK-099-billing",
                ),
                ObservedChange(path="src/auth/login.py", change_type=FileChangeType.MODIFIED),
                ObservedChange(path=".env", change_type=FileChangeType.MODIFIED),
            ],
        },
    )
    out = agent.run(env, ctx)
    assert out.status == "conflict_detected"
    records = ctx.extras["classified_change_records"]
    assert all(r.path != ".env" for r in records)
    by_path = {r.path: r for r in records}
    assert by_path["docs/notes.md"].task_id is None
    assert by_path["docs/notes.md"].association_evidence == "unassigned"
    assert by_path["src/billing.py"].task_id == "TASK-099"
    assert by_path["src/billing.py"].association_evidence == "branch_name"
    assert by_path["src/auth/login.py"].conflict_detected is True


def test_implementation_agent_never_applies_patch_without_approval(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "mod.py").write_text("VALUE = 1\n", encoding="utf-8")

    _, emitter, _, store, _, gate, worker, reg, _, _ = _build_env(tmp_path)
    impl = ImplementationAgent()
    env = AgentInput(
        project_id="proj-1",
        task_id="TASK-002",
        attempt=1,
        agent=AgentIdentifier.IMPLEMENTATION,
        objective="Update VALUE to 2",
        scope=["src/**"],
        acceptance_criteria=["VALUE == 2"],
        context_refs=["file:src/mod.py"],
        allowed_tools=["fs.read", "patch.propose", "patch.apply"],
        permissions=AgentPermissions(
            filesystem="scope:write",
            requires_approval_for_patches=True,
        ),
        limits=ExecutionLimits(timeout_s=30, max_tool_calls=10),
    )
    ctx = AgentRuntimeContext(
        project_id="proj-1",
        attempt_id="att_2",
        workspace_dir=ws,
        tool_registry=reg,
        worker=worker,
        artifact_store=store,
        emitter=emitter,
        extras={"proposed_edits": [ProposedEdit(path="src/mod.py", new_content="VALUE = 2\n")]},
    )

    out1 = impl.run(env, ctx)
    assert out1.status == "blocked"
    assert len(out1.changes) == 1
    patch_ref = out1.changes[0].patch_ref
    assert patch_ref is not None
    assert out1.changes[0].requires_approval is True
    assert (ws / "src" / "mod.py").read_text(encoding="utf-8") == "VALUE = 1\n"

    gate.record_decision(
        project_id="proj-1",
        subject_ref=patch_ref,
        action_type="apply_patch",
        decision=ApprovalDecision.REJECT,
        actor=Actor(kind=ActorKind.USER, name="dev"),
    )
    out_rej = impl.run(env, ctx)
    assert out_rej.status == "failed"
    assert (ws / "src" / "mod.py").read_text(encoding="utf-8") == "VALUE = 1\n"

    gate.record_decision(
        project_id="proj-1",
        subject_ref=patch_ref,
        action_type="apply_patch",
        decision=ApprovalDecision.APPROVE,
        actor=Actor(kind=ActorKind.USER, name="dev"),
    )
    out2 = impl.run(env, ctx)
    assert out2.status == "completed_unverified"
    assert (ws / "src" / "mod.py").read_text(encoding="utf-8") == "VALUE = 2\n"


def test_auditor_rejects_evidence_free_and_tampered_claims(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    (ws / "tests").mkdir(parents=True)
    (ws / "tests" / "test_ok.py").write_text(
        "def test_pass():\n    assert True\n", encoding="utf-8"
    )

    _, emitter, _, store, _, _, worker, reg, sm, auditor = _build_env(tmp_path)
    task = Task(
        id="TASK-005",
        project_id="proj-1",
        name="Audit test",
        status=TaskStatus.VERIFICATION,
        priority=Priority.HIGH,
        owner="testing",
        scope=["tests/**"],
        acceptance_criteria=["All pytest cases pass"],
        version=1,
    )

    with pytest.raises(PermissionError):
        sm.transition(
            task,
            TaskStatus.VERIFIED,
            actor=Actor(kind=ActorKind.AGENT, name="testing"),
            evidence_refs=["ev_1"],
        )

    with pytest.raises(TaskTransitionError):
        sm.transition(
            task,
            TaskStatus.VERIFIED,
            actor=Actor(kind=ActorKind.AGENT, name="evidence_auditor"),
            evidence_refs=[],
        )

    empty_claim = AgentOutput(
        task_id="TASK-005",
        attempt=1,
        agent=AgentIdentifier.TESTING,
        status="completed_unverified",
        summary="Everything passed trust me",
        changes=[],
        findings=[],
        evidence=[],
        claims=["All tests passed"],
    )
    res_empty = auditor.audit(
        task=task,
        agent_output=empty_claim,
        workspace_dir=ws,
        attempt_id="att_5_1",
        auto_requeue_rework=False,
    )
    assert res_empty.passed is False
    assert res_empty.task.status == TaskStatus.REWORK
    assert res_empty.findings[0].certainty == "verified_fact"
    assert res_empty.findings[0].verified_by_auditor is True

    art = store.store_text("passed", filename="fake.log")
    store.create_evidence(
        project_id="proj-1",
        task_id="TASK-005",
        attempt_id="att_5_2",
        attempt=2,
        evidence_type=EvidenceType.TEST_RUN,
        artifact=art,
        result=EvidenceResult.PASS,
        tool="pytest",
    )
    art.storage_path.write_text("tampered", encoding="utf-8")
    tampered_claim = AgentOutput(
        task_id="TASK-005",
        attempt=2,
        agent=AgentIdentifier.TESTING,
        status="completed_unverified",
        summary="Claim with tampered artifact",
        changes=[],
        findings=[],
        evidence=[
            EvidenceAttachment(
                type=EvidenceType.TEST_RUN,
                ref=art.artifact_ref,
                result=EvidenceResult.PASS,
                tool="pytest",
            )
        ],
        claims=["Passed"],
    )
    t_ready = sm.transition(
        res_empty.task,
        TaskStatus.READY,
        actor=Actor(kind=ActorKind.SYSTEM, name="decision-engine"),
    )
    t_assigned = sm.transition(
        t_ready,
        TaskStatus.ASSIGNED,
        actor=Actor(kind=ActorKind.SYSTEM, name="decision-engine"),
    )
    t_inprog = sm.transition(
        t_assigned,
        TaskStatus.IN_PROGRESS,
        actor=Actor(kind=ActorKind.AGENT, name="testing"),
    )
    t_ver = sm.transition(
        t_inprog,
        TaskStatus.VERIFICATION,
        actor=Actor(kind=ActorKind.SYSTEM, name="decision-engine"),
    )

    res_tampered = auditor.audit(
        task=t_ver,
        agent_output=tampered_claim,
        workspace_dir=ws,
        attempt_id="att_5_2",
    )
    assert res_tampered.passed is False
    assert "SHA-256" in res_tampered.reason

    t2 = res_tampered.task
    t2 = sm.transition(
        t2,
        TaskStatus.ASSIGNED,
        actor=Actor(kind=ActorKind.SYSTEM, name="decision-engine"),
    )
    t2 = sm.transition(
        t2,
        TaskStatus.IN_PROGRESS,
        actor=Actor(kind=ActorKind.AGENT, name="testing"),
    )
    t_agent = TestingAgent()
    t_out = t_agent.run(
        AgentInput(
            project_id="proj-1",
            task_id="TASK-005",
            attempt=3,
            agent=AgentIdentifier.TESTING,
            objective="Run pytest",
            scope=["tests/**"],
            acceptance_criteria=["All pytest cases pass"],
            context_refs=[],
            allowed_tools=["test.pytest"],
            permissions=AgentPermissions(filesystem="workspace:read"),
            limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
        ),
        AgentRuntimeContext(
            project_id="proj-1",
            attempt_id="att_5_3",
            workspace_dir=ws,
            tool_registry=reg,
            worker=worker,
            artifact_store=store,
            emitter=emitter,
        ),
    )
    t2 = sm.transition(
        t2,
        TaskStatus.VERIFICATION,
        actor=Actor(kind=ActorKind.SYSTEM, name="decision-engine"),
    )
    res_pass = auditor.audit(
        task=t2,
        agent_output=t_out,
        workspace_dir=ws,
        attempt_id="att_5_3",
        recheck_tools=["test.pytest"],
    )
    assert res_pass.passed is True
    assert res_pass.task.status == TaskStatus.VERIFIED
    assert all(e.verified_by_auditor for e in res_pass.audited_evidence)


def test_testing_agent_selection_blocked_and_timeout_paths(tmp_path: Path) -> None:
    _, emitter, _, store, _, _, worker, reg, _, _ = _build_env(tmp_path)
    t_agent = TestingAgent()

    # 1. Scope ending in .ts prefers test.vitest rather than defaulting to test.pytest
    ts_input = AgentInput(
        project_id="proj-1",
        task_id="TASK-020",
        attempt=1,
        agent=AgentIdentifier.TESTING,
        objective="Test frontend component",
        scope=["apps/web/src/*.ts"],
        acceptance_criteria=["Vitest unit tests pass"],
        context_refs=[],
        allowed_tools=["test.pytest", "test.vitest"],
        permissions=AgentPermissions(),
        limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
    )
    ctx = AgentRuntimeContext(
        project_id="proj-1",
        attempt_id="att_20",
        workspace_dir=tmp_path,
        tool_registry=reg,
        worker=worker,
        artifact_store=store,
        emitter=emitter,
    )
    assert t_agent._select_tools(ts_input, ctx) == ["test.vitest"]

    # 2. UI / browser criteria adds browser.playwright
    ui_input = ts_input.model_copy(
        update={
            "scope": ["e2e/**"],
            "acceptance_criteria": ["E2E UI renders cleanly in Playwright"],
            "allowed_tools": ["test.pytest", "browser.playwright"],
        }
    )
    assert t_agent._select_tools(ui_input, ctx) == ["browser.playwright"]

    # 3. No allowed test tool yields status='blocked' cleanly
    blocked_input = ts_input.model_copy(update={"allowed_tools": ["fs.read"]})
    blocked_out = t_agent.run(blocked_input, ctx)
    assert blocked_out.status == "blocked"
    assert blocked_out.error is not None and blocked_out.error.code == "no_test_tool_allowed"

    # 4. Sandbox test timeout produces retryable timed_out AgentOutput with partial evidence
    import sys

    from core.contracts import ExecutionLimits as _Limits
    from core.tool_registry import ToolDefinition, ToolRawResult
    from infrastructure.sandbox import SubprocessSandboxRunner
    from integrations.common import dispatch_sandbox_command

    slow_reg = reg
    slow_reg.register(
        ToolDefinition(
            name="test.pytest",
            version="1.0.0",
            adapter="cli",
            description="Slow pytest double",
            input_schema={"type": "object"},
            output_schema={
                "type": "object",
                "required": ["exit_code", "summary"],
                "properties": {
                    "exit_code": {"type": ["integer", "null"]},
                    "summary": {"type": "string"},
                },
            },
            handler=lambda tool_ctx, _a: (
                lambda r: ToolRawResult(
                    exit_code=r.exit_code,
                    summary="pytest timed out",
                    data={"exit_code": r.exit_code, "summary": "pytest timed out"},
                    evidence=[
                        tool_ctx.artifact_store.create_evidence(
                            project_id=tool_ctx.project_id,
                            task_id=tool_ctx.task_id,
                            attempt_id=tool_ctx.attempt_id,
                            attempt=tool_ctx.attempt,
                            evidence_type=EvidenceType.TEST_RUN,
                            artifact=r.artifacts["_execution.log"],
                            result=EvidenceResult.ERROR,
                            tool="pytest",
                            summary="Sandbox execution timeout",
                        )
                    ],
                    error_code="timeout" if r.status == "timed_out" else None,
                )
            )(
                dispatch_sandbox_command(
                    tool_ctx,
                    [sys.executable, "-c", "import time; time.sleep(5)"],
                )
            ),
            max_retries=0,
        )
    )
    timeout_ctx = AgentRuntimeContext(
        project_id="proj-1",
        attempt_id="att_21",
        workspace_dir=tmp_path,
        tool_registry=slow_reg,
        worker=ExecutionWorker(artifact_store=store, runner=SubprocessSandboxRunner()),
        artifact_store=store,
        emitter=emitter,
    )
    to_input = AgentInput(
        project_id="proj-1",
        task_id="TASK-021",
        attempt=1,
        agent=AgentIdentifier.TESTING,
        objective="Run pytest",
        scope=["tests/**"],
        acceptance_criteria=["Pytest passes"],
        context_refs=[],
        allowed_tools=["test.pytest"],
        permissions=AgentPermissions(),
        limits=_Limits(timeout_s=1, max_tool_calls=5),
    )
    to_out = t_agent.run(to_input, timeout_ctx)
    assert to_out.status == "timed_out"
    assert to_out.error is not None and to_out.error.retryable is True
    assert len(to_out.evidence) >= 1
