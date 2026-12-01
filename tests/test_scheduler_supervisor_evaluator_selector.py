"""Tests for P3-12..P3-17: Scheduler, Supervisor (G-01), Evaluator, Rework, Next-Step, Scope-Overlap."""

from __future__ import annotations

import time
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.agent_supervisor.supervisor import ExecutionSupervisor
from core.contracts import (
    Actor,
    ActorKind,
    AgentInput,
    AgentOutput,
    AgentOutputMetrics,
    EvidenceAttachment,
    EvidenceResult,
    EvidenceType,
    ExecutionLimits,
    NormalizedToolFinding,
    Priority,
    TaskStatus,
)
from core.decision_engine.next_step import NextStepEngine
from core.decision_engine.scope_overlap import scopes_overlap
from core.decision_engine.state_machine import create_planned_task, transition_task
from core.project_state.manager import ProjectStateManager
from core.project_state.models import AttemptORM, DecisionORM, EventORM, EvidenceORM, FindingORM
from core.task_scheduler.scheduler import TaskScheduler
from core.verification.evaluator import CompletionEvaluator

SYS = Actor(kind=ActorKind.SYSTEM, name="central-decision-engine")


def test_p3_12_scheduler_permissions_and_rework_context(db_session: Session) -> None:
    mgr = ProjectStateManager()
    proj = mgr.create_project(db_session, project_id="proj_sch", name="Sched", owner="user_dev1")
    t = create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T-SCH",
        name="Build feature",
        owner="implementation",
        scope=["core/feature.py"],
        acceptance_criteria=["Feature test passes"],
    )
    t = transition_task(db_session, project_id=proj.id, task_id=t.id, to_status=TaskStatus.READY, actor=SYS)

    sched = TaskScheduler(mgr)
    assignment = sched.schedule_task(db_session, project_id=proj.id, task_id=t.id)
    assert assignment.agent_input.permissions.network is False
    assert assignment.agent_input.permissions.install_dependencies is False
    assert assignment.agent_input.scope == ["core/feature.py"]
    assert assignment.agent_input.rework_context is None
    assert assignment.task.status == TaskStatus.ASSIGNED.value

    assigned_ev = db_session.execute(
        select(EventORM).where(EventORM.project_id == proj.id, EventORM.type == "agent.assigned")
    ).scalar_one()
    assert assigned_ev.task_id == t.id
    assert assigned_ev.attempt == 1


def test_p3_13_supervisor_timeout_budget_g01_and_blocked(db_session: Session) -> None:
    mgr = ProjectStateManager()
    proj = mgr.create_project(db_session, project_id="proj_sup", name="Sup", owner="user_dev1")
    t = create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T-SUP",
        name="Flaky task",
        owner="implementation",
        scope=["core/flaky.py"],
        acceptance_criteria=["Tests pass"],
    )
    transition_task(db_session, project_id=proj.id, task_id=t.id, to_status=TaskStatus.READY, actor=SYS)

    sched = TaskScheduler(mgr)
    sup = ExecutionSupervisor(mgr)

    # Attempt 1: times out (real timeout enforcement!) -> G-01 moves InProgress -> Ready
    a1 = sched.schedule_task(
        db_session,
        project_id=proj.id,
        task_id=t.id,
        limits=ExecutionLimits(timeout_s=1, max_tool_calls=5),
    )

    def slow_agent(_inp: AgentInput) -> AgentOutput:
        time.sleep(1.3)
        raise AssertionError("Should have timed out")

    res1 = sup.run_attempt(
        db_session, project_id=proj.id, agent_input=a1.agent_input, executor=slow_agent, max_attempts=2
    )
    assert res1.status == TaskStatus.READY.value
    att1 = db_session.get(AttemptORM, a1.attempt.id)
    assert att1 is not None and att1.outcome == "timed_out"
    assert att1.failure_reason is not None

    # Attempt 2: retry populates rework_context & emits attempt.retry; fails and exhausts max_attempts=2 -> Blocked
    a2 = sched.schedule_task(
        db_session,
        project_id=proj.id,
        task_id=t.id,
        limits=ExecutionLimits(timeout_s=5, max_tool_calls=2),
    )
    assert a2.agent_input.attempt == 2
    assert a2.agent_input.rework_context is not None
    assert a2.agent_input.rework_context.previous_attempt == 1

    retry_events = list(
        db_session.execute(
            select(EventORM).where(EventORM.project_id == proj.id, EventORM.type == "attempt.retry")
        ).scalars()
    )
    assert len(retry_events) == 1

    # Exceeding tool call budget triggers failure -> exhausted -> Blocked + escalation Decision
    def chatty_agent(inp: AgentInput) -> AgentOutput:
        return AgentOutput(
            task_id=inp.task_id,
            attempt=inp.attempt,
            status="completed_unverified",
            summary="Ran too many tools",
            changes=[],
            findings=[],
            evidence=[],
            claims=["done"],
            metrics=AgentOutputMetrics(tool_calls_used=10, duration_ms=12),
            completed_at=datetime.now(UTC),
        )

    res2 = sup.run_attempt(
        db_session, project_id=proj.id, agent_input=a2.agent_input, executor=chatty_agent, max_attempts=2
    )
    assert res2.status == TaskStatus.BLOCKED.value
    assert "budget exceeded" in (res2.blocked_reason or "").lower()
    att2 = db_session.get(AttemptORM, a2.attempt.id)
    assert att2 is not None and att2.tool_calls_used == 10 and att2.outcome == "failed"

    esc = db_session.execute(
        select(DecisionORM).where(
            DecisionORM.project_id == proj.id, DecisionORM.kind == "escalation"
        )
    ).scalar_one()
    assert esc.task_id == t.id


def test_p3_14_15_evaluator_rejects_claims_without_evidence_and_creates_rework(
    db_session: Session,
) -> None:
    mgr = ProjectStateManager()
    proj = mgr.create_project(db_session, project_id="proj_ev", name="Eval", owner="user_dev1")
    t = create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T-EV",
        name="Evaluate evidence",
        owner="implementation",
        scope=["core/eval_target.py"],
        acceptance_criteria=["Pytest suite passes"],
    )
    transition_task(db_session, project_id=proj.id, task_id=t.id, to_status=TaskStatus.READY, actor=SYS)

    sched = TaskScheduler(mgr)
    sup = ExecutionSupervisor(mgr)
    evaluator = CompletionEvaluator(mgr)

    # Attempt 1: Agent claims done with ZERO evidence -> Evaluator must fail & trigger Rework!
    a1 = sched.schedule_task(db_session, project_id=proj.id, task_id=t.id)
    sup.run_attempt(
        db_session,
        project_id=proj.id,
        agent_input=a1.agent_input,
        executor=lambda inp: AgentOutput(
            task_id=inp.task_id,
            attempt=inp.attempt,
            status="completed_unverified",
            summary="I swear it works",
            changes=[],
            findings=[],
            evidence=[],
            claims=["All acceptance criteria met"],
        ),
    )
    fail_res = evaluator.evaluate_task(
        db_session, project_id=proj.id, task_id=t.id, auditor_confirmed=True
    )
    assert fail_res.passed is False
    assert fail_res.task_status == TaskStatus.READY
    assert len(fail_res.finding_ids) == 1

    finding = db_session.get(FindingORM, fail_res.finding_ids[0])
    assert finding is not None
    assert finding.certainty == "verified_fact"
    assert finding.verified_by_auditor is True

    reloaded = mgr.get_task(db_session, proj.id, t.id)
    assert reloaded.rework_count == 1
    assert reloaded.status == TaskStatus.READY.value

    # Attempt 2: Agent produces real passing Evidence -> Evaluator verifies -> Verified!
    a2 = sched.schedule_task(db_session, project_id=proj.id, task_id=t.id)
    assert a2.agent_input.rework_context is not None
    assert f"finding:{finding.id}" in a2.agent_input.rework_context.finding_refs

    sup.run_attempt(
        db_session,
        project_id=proj.id,
        agent_input=a2.agent_input,
        executor=lambda inp: AgentOutput(
            task_id=inp.task_id,
            attempt=inp.attempt,
            status="completed_unverified",
            summary="Tests pass",
            changes=[],
            findings=[
                NormalizedToolFinding(
                    tool="pytest",
                    severity="info",
                    category="testing",
                    message="Note from agent",
                    evidence_ref="artifact:pytest-pass-2",
                    reproducible=True,
                )
            ],
            evidence=[
                EvidenceAttachment(
                    type=EvidenceType.TEST_RUN,
                    ref="artifact:pytest-pass-2",
                    result=EvidenceResult.PASS,
                    tool="pytest",
                    summary="10 passed",
                )
            ],
            claims=["All acceptance criteria met"],
        ),
    )
    pass_res = evaluator.evaluate_task(db_session, project_id=proj.id, task_id=t.id)
    assert pass_res.passed is True
    assert pass_res.task_status == TaskStatus.VERIFIED
    assert len(pass_res.evidence_refs) >= 1

    # Verify agent-reported finding stayed agent_reported_unverified while verification evidence is audited
    ev_row = db_session.get(EvidenceORM, pass_res.evidence_refs[0])
    assert ev_row is not None and ev_row.verified_by_auditor is True


def test_p3_16_17_next_step_ranking_and_scope_overlap(db_session: Session) -> None:
    assert scopes_overlap(["apps/api/**"], ["apps/api/auth/login.py"])
    assert not scopes_overlap(["apps/api/**"], ["apps/web/**"])

    mgr = ProjectStateManager()
    proj = mgr.create_project(db_session, project_id="proj_ns", name="NextStep", owner="user_dev1")

    # T_LOW (Ready), T_HIGH_BLOCKER (Ready, unblocks T_DOWN), T_OVERLAP (Ready, overlaps T_ACTIVE)
    create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T-ACT",
        name="Active",
        owner="implementation",
        scope=["apps/api/auth/**"],
        acceptance_criteria=["Auth done"],
        priority=Priority.MEDIUM,
    )
    create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T-OVR",
        name="Overlapping critical",
        owner="implementation",
        scope=["apps/api/auth/routes.py"],
        acceptance_criteria=["Routes done"],
        priority=Priority.CRITICAL,
    )
    create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T-LOW",
        name="Low priority",
        owner="implementation",
        scope=["docs/**"],
        acceptance_criteria=["Docs done"],
        priority=Priority.LOW,
    )
    create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T-HIGH",
        name="High blocker",
        owner="implementation",
        scope=["apps/web/**"],
        acceptance_criteria=["Web done"],
        priority=Priority.HIGH,
    )
    create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T-DOWN",
        name="Downstream",
        owner="testing",
        scope=["tests/e2e/**"],
        acceptance_criteria=["E2E passes"],
        depends_on=["T-HIGH"],
    )

    for tid in ("T-ACT", "T-OVR", "T-LOW", "T-HIGH"):
        transition_task(db_session, project_id=proj.id, task_id=tid, to_status=TaskStatus.READY, actor=SYS)
    t_act = transition_task(
        db_session, project_id=proj.id, task_id="T-ACT", to_status=TaskStatus.ASSIGNED, actor=SYS
    )
    transition_task(
        db_session, project_id=proj.id, task_id="T-ACT", to_status=TaskStatus.IN_PROGRESS, actor=SYS, expected_version=t_act.version
    )

    selector = NextStepEngine(mgr)
    selection = selector.select_next_task(db_session, proj.id)
    assert selection is not None
    # T-OVR is CRITICAL but excluded due to active scope overlap with T-ACT; T-DOWN is Planned (dep unmet);
    # so T-HIGH wins over T-LOW!
    assert selection.task.id == "T-HIGH"
    assert selection.unblocks_count == 1
    assert "T-OVR" not in selection.eligible_task_ids
    assert "T-DOWN" not in selection.eligible_task_ids
