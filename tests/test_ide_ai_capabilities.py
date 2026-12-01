"""Tests for M5 IDE AI Capability Reporting & Orchestrator Assistance Ingestion."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from core.contracts import Actor, ActorKind, TaskStatus
from core.decision_engine.state_machine import create_planned_task, transition_task
from core.project_state.models import EvidenceORM, ModelUsageLogORM, ProjectORM
from tests.conftest import auth_headers

_OWNER = Actor(kind=ActorKind.USER, name="Developer One", id="user_dev1")


def test_ide_capabilities_and_assistance_submission(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    headers1 = auth_headers(api_client, "dev1@example.com")
    headers2 = auth_headers(api_client, "dev2@example.com")

    proj_resp = api_client.post(
        "/api/v1/projects",
        headers={**headers1, "Idempotency-Key": "idem_m5_proj_001"},
        json={"name": "M5 IDE AI Project"},
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["project"]["id"]

    with session_factory() as session:
        proj = session.get(ProjectORM, project_id)
        assert proj is not None
        proj.plan_status = "active"
        t = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-M5-1",
            name="Implement helper",
            owner="implementation",
            scope=["src/helper.ts"],
            acceptance_criteria=["Helper tested"],
            actor=_OWNER,
        )
        t = transition_task(
            session,
            project_id=project_id,
            task_id=t.id,
            to_status=TaskStatus.READY,
            expected_version=t.version,
            actor=_OWNER,
        )
        t = transition_task(
            session,
            project_id=project_id,
            task_id=t.id,
            to_status=TaskStatus.ASSIGNED,
            expected_version=t.version,
            actor=_OWNER,
        )
        transition_task(
            session,
            project_id=project_id,
            task_id=t.id,
            to_status=TaskStatus.IN_PROGRESS,
            expected_version=t.version,
            actor=_OWNER,
        )
        session.commit()

    # Non-member rejected
    forbid = api_client.post(
        f"/api/v1/projects/{project_id}/ide-capabilities",
        headers=headers2,
        json={
            "host_kind": "vscode_lm",
            "lm_api_available": True,
            "chat_api_present": True,
            "available": True,
            "reason": "Discovered 1 model",
            "models": [],
        },
    )
    assert forbid.status_code == 403

    # Report capabilities
    cap_resp = api_client.post(
        f"/api/v1/projects/{project_id}/ide-capabilities",
        headers=headers1,
        json={
            "host_kind": "vscode_lm",
            "lm_api_available": True,
            "chat_api_present": True,
            "available": True,
            "reason": "Discovered 1 model",
            "models": [
                {
                    "id": "copilot-gpt-4o",
                    "name": "GPT-4o",
                    "vendor": "copilot",
                    "family": "gpt-4o",
                    "version": "2026-01",
                    "max_input_tokens": 64000,
                    "requires_user_consent": True,
                }
            ],
        },
    )
    assert cap_resp.status_code == 200, cap_resp.text
    assert cap_resp.json()["model_count"] == 1

    # Submit structured IDE model assistance -> moves to Verification (never Verified!)
    ast_resp = api_client.post(
        f"/api/v1/projects/{project_id}/tasks/TASK-M5-1/ide-assistance",
        headers={**headers1, "Idempotency-Key": "idem_m5_ast_001"},
        json={
            "provider": "copilot",
            "model": "copilot-gpt-4o",
            "status": "completed",
            "summary": "Generated helper implementation proposal",
            "proposed_changes": [{"path": "src/helper.ts", "rationale": "Add helper"}],
            "verification_notes": ["Run vitest"],
            "duration_ms": 420,
            "submit_for_verification": True,
        },
    )
    assert ast_resp.status_code == 201, ast_resp.text
    ast_data = ast_resp.json()
    assert ast_data["task_status"] == "Verification"
    assert ast_data["evidence_id"] is not None

    with session_factory() as session:
        ev = session.get(EvidenceORM, ast_data["evidence_id"])
        assert ev is not None
        assert ev.verified_by_auditor is False
        assert ev.result == "info"
        logs = list(
            session.query(ModelUsageLogORM).filter(ModelUsageLogORM.project_id == project_id).all()
        )
        assert len(logs) == 1
        assert logs[0].provider == "copilot"
        assert logs[0].success is True
