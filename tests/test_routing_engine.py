"""Tests for M6 Intelligent Model & Agent Routing."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from core.contracts import Actor, ActorKind, Priority, TaskStatus
from core.decision_engine.state_machine import create_planned_task, transition_task
from core.orchestrator.engine import CentralDecisionEngine
from core.project_state.models import DecisionORM, ModelUsageLogORM, ProjectORM
from tests.conftest import auth_headers

_OWNER = Actor(kind=ActorKind.USER, name="Developer One", id="user_dev1")


def test_capability_routing_fallback_policy_and_parallel_scheduling(
    api_client: TestClient, session_factory: sessionmaker[Session], monkeypatch
) -> None:
    headers1 = auth_headers(api_client, "dev1@example.com")
    headers2 = auth_headers(api_client, "dev2@example.com")

    proj_resp = api_client.post(
        "/api/v1/projects",
        headers={**headers1, "Idempotency-Key": "idem_m6_proj_001"},
        json={"name": "M6 Routing Project"},
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["project"]["id"]

    with session_factory() as session:
        proj = session.get(ProjectORM, project_id)
        assert proj is not None
        proj.plan_status = "active"
        # Consent is False by default -> Gemini must be filtered out as unavailable!
        t_sec = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-SEC-1",
            name="Run security auth audit",
            owner="security",
            priority=Priority.HIGH,
            scope=["apps/api/authentication/**"],
            acceptance_criteria=["Zero high vulnerabilities"],
            actor=_OWNER,
        )
        t_impl = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-IMPL-1",
            name="Implement feature module",
            owner="implementation",
            priority=Priority.MEDIUM,
            scope=["core/feature/**"],
            acceptance_criteria=["Feature works"],
            actor=_OWNER,
        )
        t_overlap = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-IMPL-2",
            name="Refactor auth module",
            owner="implementation",
            priority=Priority.MEDIUM,
            scope=["apps/api/authentication/security.py"],
            acceptance_criteria=["Refactored"],
            actor=_OWNER,
        )
        t_dep = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-DEP-1",
            name="Dependent task",
            owner="testing",
            scope=["tests/e2e/**"],
            acceptance_criteria=["Tested"],
            depends_on=["TASK-IMPL-1"],
            actor=_OWNER,
        )
        for t in (t_sec, t_impl, t_overlap):
            transition_task(
                session,
                project_id=project_id,
                task_id=t.id,
                to_status=TaskStatus.READY,
                expected_version=t.version,
                actor=_OWNER,
            )
        session.commit()

    # Non-member rejected
    assert (
        api_client.post(f"/api/v1/projects/{project_id}/tasks/TASK-SEC-1/route", headers=headers2)
        .status_code
        == 403
    )

    # 1. Unavailable-provider fallback: consent=False -> routes deterministically without LLM
    r1 = api_client.post(
        f"/api/v1/projects/{project_id}/tasks/TASK-SEC-1/route", headers=headers1
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["primary"]["agent_id"] == "security"
    assert d1["primary"]["model_id"] is None
    assert d1["requires_human_approval"] is True
    assert len(d1["rejected"]) >= 1
    assert any("model_consent_granted" in r["reason"] for r in d1["rejected"])

    # 2. Enable consent + mocked API key + historical ModelUsageLogORM + IDE model
    monkeypatch.setenv("GEMINI_API_KEY", "test-mock-key-only")
    with session_factory() as session:
        proj = session.get(ProjectORM, project_id)
        assert proj is not None
        proj.settings_json = {
            **dict(proj.settings_json or {}),
            "model_consent_granted": True,
            "allow_auto_apply_patches": False,
        }
        session.add(
            ModelUsageLogORM(
                id="mlog_hist_1",
                project_id=project_id,
                provider="gemini",
                model="gemini-2.5-flash",
                purpose="test",
                latency_ms=120,
                success=True,
            )
        )
        session.commit()

    r2 = api_client.post(
        f"/api/v1/projects/{project_id}/tasks/TASK-IMPL-1/route", headers=headers1
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["primary"]["agent_id"] == "implementation"
    assert d2["primary"]["provider"] == "gemini"
    assert d2["primary"]["model_id"] == "gemini-2.5-flash"
    assert d2["fallback"] is not None
    assert d2["requires_human_approval"] is True

    # 3. Observability endpoint shows routing decisions & capability registry
    obs = api_client.get(f"/api/v1/projects/{project_id}/routing", headers=headers1)
    assert obs.status_code == 200
    obs_data = obs.json()
    assert len(obs_data["recent_routing_decisions"]) == 2
    assert len(obs_data["models"]) >= 3

    # 4. Parallel scheduling picks disjoint Ready tasks and excludes overlapping/unmet tasks
    with session_factory() as session:
        engine = CentralDecisionEngine()
        parallel = engine.select_parallel_tasks(session, project_id)
        parallel_ids = {t.id for t in parallel}
        assert "TASK-IMPL-1" in parallel_ids
        assert not ({"TASK-SEC-1", "TASK-IMPL-2"} <= parallel_ids)  # overlapping tasks cannot both run
        assert "TASK-DEP-1" not in parallel_ids  # dependency unmet + Planned
        decs = list(
            session.query(DecisionORM)
            .filter(DecisionORM.project_id == project_id, DecisionORM.kind == "provider_selected")
            .all()
        )
        assert len(decs) == 2
