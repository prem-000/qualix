"""Tests for M4 Intelligent Project Phase Reassessment."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from core.contracts import Actor, ActorKind, TaskStatus
from core.decision_engine.state_machine import create_planned_task, transition_task
from core.project_state.models import PlanRevisionORM, ProjectORM, TaskORM
from tests.conftest import auth_headers

_OWNER = Actor(kind=ActorKind.USER, name="Developer One", id="user_dev1")


def test_real_workspace_reassessment_approval_and_rejection(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    headers1 = auth_headers(api_client, "dev1@example.com")
    headers2 = auth_headers(api_client, "dev2@example.com")

    proj_resp = api_client.post(
        "/api/v1/projects",
        headers={**headers1, "Idempotency-Key": "idem_reas_proj_001"},
        json={"name": "QUALIX Real Reassess", "repository_url": "https://example.com/qag.git"},
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["project"]["id"]

    # Seed: TASK-1 Verified (must be preserved), TASK-2 InProgress with no evidence,
    # TASK-3 InProgress depending on TASK-2 (dependency violation!)
    with session_factory() as session:
        proj = session.get(ProjectORM, project_id)
        assert proj is not None
        proj.plan_status = "active"

        t1 = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-1",
            name="Core models",
            owner="implementation",
            scope=["core/project_state/models.py"],
            acceptance_criteria=["Models persisted"],
            actor=_OWNER,
        )
        t1.status = TaskStatus.VERIFIED.value
        t1.evidence_refs_json = ["ev_1"]
        t1.evidence_count = 1
        t1.last_transition_actor = "verification-engine"

        t2 = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-2",
            name="Bridge routes",
            owner="implementation",
            scope=["apps/api/bridge/**"],
            acceptance_criteria=["Bridge routes work"],
            actor=_OWNER,
        )
        t2.status = TaskStatus.IN_PROGRESS.value

        t3 = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-3",
            name="Dashboard UI",
            owner="implementation",
            scope=["apps/web/src/**"],
            acceptance_criteria=["UI works"],
            depends_on=["TASK-2"],
            actor=_OWNER,
        )
        t3.status = TaskStatus.IN_PROGRESS.value
        session.commit()

    # Non-member forbidden
    forbid = api_client.post(
        f"/api/v1/projects/{project_id}/reassessments",
        headers={**headers2, "Idempotency-Key": "idem_reas_forbid_01"},
        json={"workspace_path": str(Path(".").resolve())},
    )
    assert forbid.status_code == 403

    # Trigger reassessment against the real QUALIX repository!
    reas = api_client.post(
        f"/api/v1/projects/{project_id}/reassessments",
        headers={**headers1, "Idempotency-Key": "idem_reas_run_001"},
        json={"workspace_path": str(Path(".").resolve())},
    )
    assert reas.status_code == 201, reas.text
    data = reas.json()
    assert data["status"] == "pending_approval"
    assert data["base_plan_version"] == 1
    assert data["observed_state"]["workspace_file_count"] > 10
    assert len(data["observed_state"]["test_files"]) > 0
    assert len(data["observed_state"]["ui_files"]) > 0

    task_mat = {t["task_id"]: t["maturity"] for t in data["observed_state"]["task_maturity"]}
    assert task_mat["TASK-1"] == "Completed"
    assert task_mat["TASK-2"] == "Partially Completed"

    inc_kinds = {i["kind"] for i in data["inconsistencies"]}
    assert "missing_verification_evidence" in inc_kinds
    assert "dependency_violation" in inc_kinds
    assert "premature_ui_without_requirements" in inc_kinds

    # Plan must NOT be silently modified while pending_approval
    plan_before = api_client.get(f"/api/v1/projects/{project_id}/plan", headers=headers1).json()
    assert plan_before["plan_version"] == 1
    assert len(plan_before["tasks"]) == 3

    # Approve reassessment -> bumps plan_version, adds corrective task, preserves TASK-1 Verified
    dec = api_client.post(
        f"/api/v1/projects/{project_id}/reassessments/{data['id']}/decision",
        headers={**headers1, "Idempotency-Key": "idem_reas_dec_001"},
        json={"decision": "approve", "comment": "Approved corrective requirements task"},
    )
    assert dec.status_code == 200, dec.text
    dec_data = dec.json()
    assert dec_data["status"] == "approved"
    assert dec_data["applied_plan_version"] == 2

    plan_after = api_client.get(f"/api/v1/projects/{project_id}/plan", headers=headers1).json()
    assert plan_after["plan_version"] == 2
    after_by_id = {t["id"]: t for t in plan_after["tasks"]}
    assert after_by_id["TASK-1"]["status"] == "Verified"
    assert "TASK-REQ-BACKFILL" in after_by_id

    # Verify PlanRevisionORM history recorded
    with session_factory() as session:
        revs = list(
            session.query(PlanRevisionORM).filter(PlanRevisionORM.project_id == project_id).all()
        )
        assert len(revs) >= 1
        assert revs[-1].revision_kind == "reconciliation_added"

    # Trigger second reassessment and REJECT it -> plan_version must stay 2
    reas2 = api_client.post(
        f"/api/v1/projects/{project_id}/reassessments",
        headers={**headers1, "Idempotency-Key": "idem_reas_run_002"},
        json={},
    )
    assert reas2.status_code == 201
    rej = api_client.post(
        f"/api/v1/projects/{project_id}/reassessments/{reas2.json()['id']}/decision",
        headers={**headers1, "Idempotency-Key": "idem_reas_rej_002"},
        json={"decision": "reject", "comment": "Keep current plan"},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected"
    assert rej.json()["applied_plan_version"] is None

    plan_final = api_client.get(f"/api/v1/projects/{project_id}/plan", headers=headers1).json()
    assert plan_final["plan_version"] == 2
