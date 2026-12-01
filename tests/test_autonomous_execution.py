"""Tests for M7 Autonomous Execution, Retry, Rollback, and Independent Verification."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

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
    Priority,
    TaskStatus,
)
from core.decision_engine.state_machine import create_planned_task, transition_task
from core.orchestrator.engine import CentralDecisionEngine
from core.project_state.models import ApprovalORM, AuditLogORM, EventORM, ProjectORM
from tests.conftest import auth_headers

_OWNER = Actor(kind=ActorKind.USER, name="Developer One", id="user_dev1")
_VALID_SHA = hashlib.sha256(b"pytest-ok").hexdigest()


def test_m6_routing_to_m7_execution_and_independent_verification(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory() as session:
        proj = ProjectORM(id="proj_m7_1", name="M7 Project", owner="user_dev1", plan_status="active")
        session.add(proj)
        session.flush()

        t = create_planned_task(
            session,
            project_id="proj_m7_1",
            task_id="TASK-M7-PASS",
            name="Run unit test verification",
            owner="testing",
            scope=["tests/test_sample.py"],
            acceptance_criteria=["Unit tests pass"],
            actor=_OWNER,
        )
        transition_task(
            session,
            project_id="proj_m7_1",
            task_id=t.id,
            to_status=TaskStatus.READY,
            expected_version=t.version,
            actor=_OWNER,
        )
        session.commit()

    def _passing_executor(agent_input: AgentInput) -> AgentOutput:
        return AgentOutput(
            schema_version=1,
            project_id="proj_m7_1",
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=agent_input.attempt_id,
            agent=agent_input.agent,
            status="completed_unverified",
            summary="Pytest passed",
            changes=[],
            findings=[],
            evidence=[
                EvidenceAttachment(
                    type=EvidenceType.TEST_RUN,
                    ref="artifact://pytest/m7-pass",
                    result=EvidenceResult.PASS,
                    tool="test.pytest",
                    summary="10 passed",
                )
            ],
            claims=["Unit tests pass"],
            metrics=AgentOutputMetrics(tool_calls_used=1, duration_ms=15),
        )

    with session_factory() as session:
        engine = CentralDecisionEngine()
        res = engine.execute_task_autonomously(
            session,
            project_id="proj_m7_1",
            task_id="TASK-M7-PASS",
            actor=_OWNER,
            executor=_passing_executor,
        )
        session.commit()

        assert res.status == "verified"
        assert res.task_status == TaskStatus.VERIFIED
        assert res.attempts_used == 1
        assert res.evaluation is not None and res.evaluation.passed is True
        assert res.routing.primary.agent_id == "testing"


def test_independent_verification_rejects_unbacked_agent_claim_and_rolls_back(
    session_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    target_file = ws / "src" / "app.py"
    target_file.write_text("ORIGINAL = True\n", encoding="utf-8")

    with session_factory() as session:
        proj = ProjectORM(
            id="proj_m7_rb",
            name="M7 Rollback Project",
            owner="user_dev1",
            plan_status="active",
            settings_json={"allow_auto_apply_patches": True},
        )
        session.add(proj)
        session.flush()

        t = create_planned_task(
            session,
            project_id="proj_m7_rb",
            task_id="TASK-M7-RB",
            name="Modify app safely",
            owner="implementation",
            priority=Priority.MEDIUM,
            scope=["src/**"],
            acceptance_criteria=["Tests pass after edit"],
            actor=_OWNER,
        )
        transition_task(
            session,
            project_id="proj_m7_rb",
            task_id=t.id,
            to_status=TaskStatus.READY,
            expected_version=t.version,
            actor=_OWNER,
        )
        session.commit()

    def _unbacked_mutating_executor(agent_input: AgentInput) -> AgentOutput:
        # Mutate existing file and create a new file, then claim completion WITHOUT evidence
        target_file.write_text("CORRUPTED = True\n", encoding="utf-8")
        (ws / "src" / "extra.py").write_text("NEW = 1\n", encoding="utf-8")
        return AgentOutput(
            schema_version=1,
            project_id="proj_m7_rb",
            task_id=agent_input.task_id,
            attempt=agent_input.attempt,
            attempt_id=agent_input.attempt_id,
            agent=agent_input.agent,
            status="completed_unverified",
            summary="I edited the file and declare it done",
            changes=[],
            findings=[],
            evidence=[],  # No immutable evidence!
            claims=["Tests pass after edit"],
            metrics=AgentOutputMetrics(tool_calls_used=1, duration_ms=10),
        )

    with session_factory() as session:
        engine = CentralDecisionEngine()
        res = engine.execute_task_autonomously(
            session,
            project_id="proj_m7_rb",
            task_id="TASK-M7-RB",
            actor=_OWNER,
            workspace_dir=ws,
            executor=_unbacked_mutating_executor,
            max_attempts=2,
            rollback_on_failure=True,
        )
        session.commit()

        assert res.status == "failed"
        assert res.task_status != TaskStatus.VERIFIED
        assert res.evaluation is not None and res.evaluation.passed is False
        assert res.attempts_used == 2
        assert "src/app.py" in res.rolled_back_files
        assert "src/extra.py" in res.rolled_back_files
        assert target_file.read_text(encoding="utf-8") == "ORIGINAL = True\n"
        assert not (ws / "src" / "extra.py").exists()

        audits = list(
            session.query(AuditLogORM)
            .filter(
                AuditLogORM.project_id == "proj_m7_rb",
                AuditLogORM.action == "execution.rollback_completed",
            )
            .all()
        )
        assert len(audits) == 1


def test_timeout_retry_and_approval_gate_via_api(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    headers1 = auth_headers(api_client, "dev1@example.com")
    headers2 = auth_headers(api_client, "dev2@example.com")

    proj_resp = api_client.post(
        "/api/v1/projects",
        headers={**headers1, "Idempotency-Key": "idem_m7_api_001"},
        json={"name": "M7 API Project"},
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["project"]["id"]

    with session_factory() as session:
        proj = session.get(ProjectORM, project_id)
        assert proj is not None
        proj.plan_status = "active"
        t_high = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-M7-HIGH",
            name="High risk security migration",
            owner="security",
            priority=Priority.CRITICAL,
            scope=["core/project_state/**"],
            acceptance_criteria=["Migration verified"],
            actor=_OWNER,
        )
        transition_task(
            session,
            project_id=project_id,
            task_id=t_high.id,
            to_status=TaskStatus.READY,
            expected_version=t_high.version,
            actor=_OWNER,
        )
        session.commit()

    # Non-member rejected
    assert (
        api_client.post(
            f"/api/v1/projects/{project_id}/tasks/TASK-M7-HIGH/execute",
            headers={**headers2, "Idempotency-Key": "idem_m7_forbid_1"},
        ).status_code
        == 403
    )

    # High-risk task requires explicit human approval first
    req_appr = api_client.post(
        f"/api/v1/projects/{project_id}/tasks/TASK-M7-HIGH/execute",
        headers={**headers1, "Idempotency-Key": "idem_m7_exec_1"},
    )
    assert req_appr.status_code == 200, req_appr.text
    assert req_appr.json()["status"] == "approval_required"

    # Timeout test on supervisor via ExecutionLimits(timeout_s=1)
    with session_factory() as session:
        t_to = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-M7-TO",
            name="Timeout task",
            owner="architecture",
            scope=["core/**"],
            acceptance_criteria=["Architecture checked"],
            actor=_OWNER,
        )
        transition_task(
            session,
            project_id=project_id,
            task_id=t_to.id,
            to_status=TaskStatus.READY,
            expected_version=t_to.version,
            actor=_OWNER,
        )
        session.add(
            ApprovalORM(
                id="appr_m7_ok",
                project_id=project_id,
                subject_ref="task:TASK-M7-TO",
                action_type="run_command",
                decision="approve",
                actor_json=_OWNER.model_dump(mode="json"),
            )
        )
        session.commit()

    def _slow_executor(_agent_input: AgentInput) -> AgentOutput:
        time.sleep(1.5)
        raise AssertionError("Should have timed out")

    with session_factory() as session:
        engine = CentralDecisionEngine()
        to_res = engine.execution.execute_task(
            session,
            project_id=project_id,
            task_id="TASK-M7-TO",
            actor=_OWNER,
            executor=_slow_executor,
            limits=ExecutionLimits(timeout_s=1, max_tool_calls=5),
            max_attempts=1,
        )
        session.commit()
        assert to_res.attempts_used == 1
        assert to_res.task_status in (TaskStatus.REWORK, TaskStatus.BLOCKED)
        events = list(session.query(EventORM).filter(EventORM.project_id == project_id).all())
        assert any(e.type == "approval.requested" for e in events)
