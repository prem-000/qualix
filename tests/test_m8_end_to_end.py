"""M8 End-to-End System Validation Tests (M1-M7 Integrated Workflows + Failure Paths)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from core.contracts import Actor, ActorKind, TaskStatus
from core.decision_engine.state_machine import create_planned_task, transition_task
from core.project_state.models import ProjectORM
from infrastructure.sandbox import DockerSandboxRunner
from tests.conftest import auth_headers

_OWNER = Actor(kind=ActorKind.USER, name="Developer One", id="user_dev1")


def test_m8_full_workflow_and_dashboard_apis(
    api_client: TestClient,
    session_factory: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    headers = auth_headers(api_client, "dev1@example.com")

    # 1. Create project & master plan
    proj_resp = api_client.post(
        "/api/v1/projects",
        json={"name": "M8 E2E Workspace"},
        headers={**headers, "Idempotency-Key": "idem_m8_proj"},
    )
    assert proj_resp.status_code == 201, proj_resp.text
    project_id = proj_resp.json()["project"]["id"]

    plan_resp = api_client.post(
        f"/api/v1/projects/{project_id}/plan",
        json={"mode": "generate"},
        headers={**headers, "Idempotency-Key": "idem_m8_plan"},
    )
    assert plan_resp.status_code in (200, 201), plan_resp.text
    plan_data = plan_resp.json()
    assert len(plan_data["tasks"]) >= 1

    # Add a deterministic ready task for routing + execution
    with session_factory() as session:
        proj = session.get(ProjectORM, project_id)
        assert proj is not None
        proj.plan_status = "active"
        t = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-M8-E2E",
            name="Verify billing module",
            owner="testing",
            scope=["tests/test_billing.py"],
            acceptance_criteria=["Tests pass with evidence"],
            actor=_OWNER,
        )
        transition_task(
            session,
            project_id=project_id,
            task_id=t.id,
            to_status=TaskStatus.READY,
            expected_version=t.version,
            actor=_OWNER,
        )
        session.commit()

    # 2. Register agent session (M3 / Universal Bridge)
    reg_resp = api_client.post(
        f"/api/v1/projects/{project_id}/agents/register",
        json={
            "agent_name": "antigravity-e2e",
            "environment": "antigravity",
            "client_kind": "mcp",
        },
        headers={**headers, "Idempotency-Key": "idem_m8_reg_1"},
    )
    assert reg_resp.status_code == 201, reg_resp.text
    session_id = reg_resp.json()["id"]

    sessions_resp = api_client.get(
        f"/api/v1/projects/{project_id}/agents",
        headers=headers,
    )
    assert sessions_resp.status_code == 200, sessions_resp.text
    assert any(s["id"] == session_id for s in sessions_resp.json()["sessions"])

    # 3. Trigger M4 Phase Reassessment & list reassessments
    (tmp_path / "README.md").write_text("# M8 E2E Project\n", encoding="utf-8")
    reass_resp = api_client.post(
        f"/api/v1/projects/{project_id}/reassessments",
        json={"workspace_path": str(tmp_path)},
        headers={**headers, "Idempotency-Key": "idem_m8_reass"},
    )
    assert reass_resp.status_code == 201, reass_resp.text
    reass_list = api_client.get(
        f"/api/v1/projects/{project_id}/reassessments",
        headers={**headers, "Idempotency-Key": "idem_m8_reg_1"},
    )
    assert reass_list.status_code == 200, reass_list.text
    assert reass_list.json()["total"] >= 1

    # 4. M6 Routing Observability & Task Routing Decision
    obs_resp = api_client.get(f"/api/v1/projects/{project_id}/routing", headers=headers)
    assert obs_resp.status_code == 200, obs_resp.text
    obs_data = obs_resp.json()
    assert "models" in obs_data and "agents" in obs_data

    route_resp = api_client.post(
        f"/api/v1/projects/{project_id}/tasks/TASK-M8-E2E/route",
        headers={**headers, "Idempotency-Key": "idem_m8_reg_1"},
    )
    assert route_resp.status_code == 200, route_resp.text
    assert route_resp.json()["task_id"] == "TASK-M8-E2E"
    assert route_resp.json()["primary"]["agent_id"]

    # 5. M7 Autonomous Execution -> approval_required or blocked when no live executor/approval
    exec_resp = api_client.post(
        f"/api/v1/projects/{project_id}/tasks/TASK-M8-E2E/execute",
        headers={**headers, "Idempotency-Key": "idem_m8_exec_1"},
    )
    assert exec_resp.status_code == 200, exec_resp.text
    assert exec_resp.json()["status"] in ("approval_required", "blocked")
    assert exec_resp.json()["reason"]

    # 6. Dashboard summary & events reflect genuine backend state
    summary_resp = api_client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert summary_resp.status_code == 200, summary_resp.text
    assert summary_resp.json()["project"]["id"] == project_id

    events_resp = api_client.get(f"/api/v1/projects/{project_id}/events", headers=headers)
    assert events_resp.status_code == 200, events_resp.text
    assert len(events_resp.json()["events"]) >= 1

    # 7. Close agent session cleanly
    close_resp = api_client.post(
        f"/api/v1/projects/{project_id}/agents/{session_id}/close",
        json={},
        headers={**headers, "Idempotency-Key": "idem_m8_close_1"},
    )
    assert close_resp.status_code == 200, close_resp.text
    assert close_resp.json()["status"] == "closed"


def test_m8_auth_isolation_and_docker_unavailable_paths(
    api_client: TestClient,
) -> None:
    headers_owner = auth_headers(api_client, "dev1@example.com")
    headers_other = auth_headers(api_client, "dev2@example.com")

    proj_resp = api_client.post(
        "/api/v1/projects",
        json={"name": "Isolated Project"},
        headers={**headers_owner, "Idempotency-Key": "idem_m8_iso"},
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["project"]["id"]

    # Unauthenticated request must fail with 401
    unauth = api_client.get(f"/api/v1/projects/{project_id}/routing")
    assert unauth.status_code == 401

    # Cross-user access must fail with 403
    cross_obs = api_client.get(
        f"/api/v1/projects/{project_id}/routing",
        headers=headers_other,
    )
    assert cross_obs.status_code == 403

    cross_reass = api_client.get(
        f"/api/v1/projects/{project_id}/reassessments",
        headers=headers_other,
    )
    assert cross_reass.status_code == 403

    # Docker unavailable is cleanly reported without crashing
    with patch("subprocess.run", side_effect=OSError("docker not installed")):
        assert DockerSandboxRunner.is_daemon_available() is False


def test_production_jwt_secret_guard(monkeypatch: object) -> None:
    import pytest

    from apps.api.authentication.security import _DEFAULT_DEV_SECRET, get_jwt_secret

    mp = pytest.MonkeyPatch()
    try:
        mp.setenv("QAG_ENV", "production")
        mp.delenv("JWT_SECRET", raising=False)
        with pytest.raises(RuntimeError):
            get_jwt_secret()

        mp.setenv("JWT_SECRET", _DEFAULT_DEV_SECRET)
        with pytest.raises(RuntimeError):
            get_jwt_secret()

        mp.setenv("JWT_SECRET", "short")
        with pytest.raises(RuntimeError):
            get_jwt_secret()

        mp.setenv("JWT_SECRET", "prod-secret-key-with-at-least-32-characters-12345")
        assert get_jwt_secret().startswith("prod-secret-key")
    finally:
        mp.undo()
