"""Tests for P3-01..P3-05: state machine, dependency graph, planning fields, Verified guard, plan versioning."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.contracts import (
    Actor,
    ActorKind,
    AttemptOutcome,
    EvidenceResult,
    EvidenceType,
    Priority,
    TaskStatus,
)
from core.decision_engine.dependency_graph import (
    are_dependencies_verified,
    compute_unblock_counts,
    promote_unblocked_planned_tasks,
    validate_dependency_graph,
)
from core.decision_engine.state_machine import create_planned_task, transition_task
from core.decision_engine.validators import find_uncheckable_criteria, validate_planning_fields
from core.decision_engine.verified_guard import VerificationAuthority, issue_verification_authority
from core.project_planner.versioning import record_plan_revision
from core.project_state.errors import (
    DependencyCycleError,
    InvalidTransitionError,
    PlanningValidationError,
    StaleVersionError,
    UnauthorizedVerificationError,
)
from core.project_state.manager import ProjectStateManager
from core.project_state.models import AttemptORM, EventORM, EvidenceORM, PlanRevisionORM

SYS = Actor(kind=ActorKind.SYSTEM, name="central-decision-engine")


def test_p3_01_legal_and_illegal_transitions(db_session: Session) -> None:
    mgr = ProjectStateManager()
    proj = mgr.create_project(db_session, project_id="proj_sm", name="SM Test", owner="user_dev1")
    task = create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="TASK-1",
        name="Implement auth",
        owner="implementation",
        scope=["apps/api/**"],
        acceptance_criteria=["Login returns 200"],
        actor=SYS,
    )
    assert task.status == TaskStatus.PLANNED.value
    assert task.version == 1

    # Illegal: Planned -> Verification directly
    with pytest.raises(InvalidTransitionError):
        transition_task(
            db_session,
            project_id=proj.id,
            task_id=task.id,
            to_status=TaskStatus.VERIFICATION,
            actor=SYS,
            expected_version=1,
        )

    # Legal: Planned -> Ready -> Assigned -> InProgress -> Ready (G-01) -> Assigned -> InProgress -> Blocked -> Ready
    t = transition_task(
        db_session, project_id=proj.id, task_id=task.id, to_status=TaskStatus.READY, actor=SYS, expected_version=1
    )
    t = transition_task(
        db_session, project_id=proj.id, task_id=task.id, to_status=TaskStatus.ASSIGNED, actor=SYS, expected_version=t.version
    )
    t = transition_task(
        db_session, project_id=proj.id, task_id=task.id, to_status=TaskStatus.IN_PROGRESS, actor=SYS, expected_version=t.version
    )
    # G-01: InProgress -> Ready on retryable failure
    t = transition_task(
        db_session, project_id=proj.id, task_id=task.id, to_status=TaskStatus.READY, actor=SYS, expected_version=t.version
    )
    assert t.status == TaskStatus.READY.value

    # Stale version returns StaleVersionError (409)
    with pytest.raises(StaleVersionError):
        transition_task(
            db_session, project_id=proj.id, task_id=task.id, to_status=TaskStatus.ASSIGNED, actor=SYS, expected_version=1
        )


def test_p3_02_dependency_graph_cycle_and_readiness(db_session: Session) -> None:
    with pytest.raises(DependencyCycleError):
        validate_dependency_graph({"A", "B", "C"}, {"A": ["B"], "B": ["C"], "C": ["A"]})

    with pytest.raises(DependencyCycleError):
        validate_dependency_graph({"A"}, {"A": ["A"]})

    order = validate_dependency_graph({"A", "B", "C"}, {"A": [], "B": ["A"], "C": ["B"]})
    assert order == ["A", "B", "C"]

    mgr = ProjectStateManager()
    proj = mgr.create_project(db_session, project_id="proj_dep", name="Deps", owner="user_dev1")
    t1 = create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T1",
        name="Task 1",
        owner="implementation",
        scope=["a.py"],
        acceptance_criteria=["Test A passes"],
    )
    t2 = create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T2",
        name="Task 2",
        owner="testing",
        scope=["b.py"],
        acceptance_criteria=["Test B passes"],
        depends_on=["T1"],
    )
    db_session.flush()

    tasks_by_id = {"T1": t1, "T2": t2}
    deps_map = {"T1": [], "T2": ["T1"]}
    assert are_dependencies_verified("T1", tasks_by_id, deps_map) is True
    assert are_dependencies_verified("T2", tasks_by_id, deps_map) is False
    assert compute_unblock_counts(tasks_by_id, deps_map)["T1"] == 1

    # Cannot transition T2 from Planned -> Ready while T1 is not Verified
    with pytest.raises(InvalidTransitionError):
        transition_task(
            db_session, project_id=proj.id, task_id="T2", to_status=TaskStatus.READY, actor=SYS
        )

    promoted = promote_unblocked_planned_tasks(db_session, proj.id)
    assert [t.id for t in promoted] == ["T1"]


def test_p3_03_planning_field_validation() -> None:
    with pytest.raises(PlanningValidationError):
        validate_planning_fields(owner="  ", scope=["a.py"], acceptance_criteria=["Check"])
    with pytest.raises(PlanningValidationError):
        validate_planning_fields(owner="impl", scope=[], acceptance_criteria=["Check"])
    with pytest.raises(PlanningValidationError):
        validate_planning_fields(owner="impl", scope=["../secret.txt"], acceptance_criteria=["Check"])
    with pytest.raises(PlanningValidationError):
        validate_planning_fields(owner="impl", scope=["a.py"], acceptance_criteria=[])

    assert find_uncheckable_criteria(["looks good", "GET /plan returns HTTP 200 with tasks"]) == [
        "looks good"
    ]


def test_p3_04_verified_guard_server_and_db_constraints(db_session: Session) -> None:
    mgr = ProjectStateManager()
    proj = mgr.create_project(db_session, project_id="proj_vg", name="VG", owner="user_dev1")
    t = create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T-VG",
        name="Verify guard",
        owner="implementation",
        scope=["x.py"],
        acceptance_criteria=["Unit test passes"],
    )
    t = transition_task(db_session, project_id=proj.id, task_id=t.id, to_status=TaskStatus.READY, actor=SYS)
    t = transition_task(db_session, project_id=proj.id, task_id=t.id, to_status=TaskStatus.ASSIGNED, actor=SYS)
    t = transition_task(db_session, project_id=proj.id, task_id=t.id, to_status=TaskStatus.IN_PROGRESS, actor=SYS)
    t = transition_task(db_session, project_id=proj.id, task_id=t.id, to_status=TaskStatus.VERIFICATION, actor=SYS)
    db_session.commit()

    # 1. Agent actor / missing authority cannot mark Verified
    agent_actor = Actor(kind=ActorKind.AGENT, name="implementation")
    with pytest.raises(UnauthorizedVerificationError):
        transition_task(
            db_session,
            project_id=proj.id,
            task_id=t.id,
            to_status=TaskStatus.VERIFIED,
            actor=agent_actor,
            evidence_refs=["ev_fake"],
        )

    with pytest.raises(UnauthorizedVerificationError):
        VerificationAuthority(seal=object())

    # 2. Even VerificationAuthority fails if evidence_refs is empty
    auth = issue_verification_authority()
    with pytest.raises(InvalidTransitionError):
        transition_task(
            db_session,
            project_id=proj.id,
            task_id=t.id,
            to_status=TaskStatus.VERIFIED,
            actor=auth.actor,
            verification_authority=auth,
            evidence_refs=[],
        )

    # 3. Raw SQL bypass without evidence or verifier actor is rejected by DB CHECK constraint
    with pytest.raises(IntegrityError):
        db_session.execute(
            text("UPDATE tasks SET status = 'Verified' WHERE id = :tid"),
            {"tid": t.id},
        )
    db_session.rollback()

    with pytest.raises(IntegrityError):
        db_session.execute(
            text(
                "UPDATE tasks SET status = 'Verified', last_transition_actor = 'implementation', "
                "evidence_count = 1, evidence_refs_json = '[\"ev_1\"]' WHERE id = :tid"
            ),
            {"tid": t.id},
        )
    db_session.rollback()

    # 4. Valid audited passing evidence succeeds via VerificationAuthority
    att = AttemptORM(
        id="att_vg_1",
        task_id=t.id,
        attempt=1,
        agent="implementation",
        outcome=AttemptOutcome.COMPLETED_UNVERIFIED.value,
        started_at=datetime.now(UTC),
    )
    db_session.add(att)
    ev = EvidenceORM(
        id="ev_vg_1",
        project_id=proj.id,
        task_id=t.id,
        attempt_id=att.id,
        attempt=1,
        type=EvidenceType.TEST_RUN.value,
        artifact_ref="artifact:pytest-1",
        result=EvidenceResult.PASS.value,
        verified_by_auditor=True,
        created_at=datetime.now(UTC),
    )
    db_session.add(ev)
    db_session.commit()

    verified = transition_task(
        db_session,
        project_id=proj.id,
        task_id=t.id,
        to_status=TaskStatus.VERIFIED,
        actor=auth.actor,
        verification_authority=auth,
        evidence_refs=[ev.id],
    )
    assert verified.status == TaskStatus.VERIFIED.value
    assert verified.evidence_refs_json == [ev.id]


def test_p3_05_plan_versioning_and_revisions(db_session: Session) -> None:
    mgr = ProjectStateManager()
    proj = mgr.create_project(db_session, project_id="proj_pv", name="PV", owner="user_dev1")
    t1 = create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T1",
        name="Task 1",
        owner="implementation",
        scope=["src/**"],
        acceptance_criteria=["Works cleanly with unit tests"],
        priority=Priority.HIGH,
    )
    rev1 = record_plan_revision(
        db_session,
        project=proj,
        revision_kind="initial",
        summary="Initial plan",
        affected_task_ids=[t1.id],
        actor=SYS,
        set_initial_version=True,
    )
    assert rev1.plan_version == 1

    t2 = create_planned_task(
        db_session,
        project_id=proj.id,
        task_id="T2",
        name="Task 2",
        owner="testing",
        scope=["tests/**"],
        acceptance_criteria=["Tests pass"],
    )
    rev2 = record_plan_revision(
        db_session,
        project=proj,
        revision_kind="task_added",
        summary="Added T2",
        affected_task_ids=[t2.id],
        actor=SYS,
    )
    assert rev2.plan_version == 2
    assert proj.plan_version == 2

    revs = list(
        db_session.execute(
            select(PlanRevisionORM).where(PlanRevisionORM.project_id == proj.id)
        ).scalars()
    )
    assert len(revs) == 2

    plan_events = list(
        db_session.execute(
            select(EventORM).where(
                EventORM.project_id == proj.id, EventORM.type == "plan.revised"
            )
        ).scalars()
    )
    assert len(plan_events) == 2
