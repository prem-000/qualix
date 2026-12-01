"""Tests for P3-18 API routes and P3-19 full Planned -> Verified lifecycle + failure/timeout/blocked."""

from __future__ import annotations

import time
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.contracts import (
    AgentError,
    AgentInput,
    AgentOutput,
    AgentOutputMetrics,
    EvidenceAttachment,
    EvidenceResult,
    EvidenceType,
    Priority,
    ProjectPhase,
    TaskStatus,
    validate_against_schema,
)
from core.orchestrator.engine import CentralDecisionEngine
from core.project_planner.master_planner import GeneratedPlanSpec, PlannedTaskSpec
from core.project_state.event_log import event_orm_to_dict
from core.project_state.models import EventORM
from tests.conftest import auth_headers


def test_p3_18_api_authz_idempotency_409_findings_and_sse(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    h1 = auth_headers(api_client, "dev1@example.com")
    h2 = auth_headers(api_client, "dev2@example.com")

    # 1. Register project idempotently
    reg_payload = {
        "id": "proj_api_1",
        "name": "API Demo",
        "requirement_texts": [{"text": "Build endpoint", "source": "README.md"}],
    }
    r1 = api_client.post(
        "/api/v1/projects",
        headers={**h1, "Idempotency-Key": "proj-create-key-001"},
        json=reg_payload,
    )
    assert r1.status_code == 201, r1.text
    r1_replay = api_client.post(
        "/api/v1/projects",
        headers={**h1, "Idempotency-Key": "proj-create-key-001"},
        json=reg_payload,
    )
    assert r1_replay.status_code == 200
    assert r1_replay.json()["project"]["id"] == "proj_api_1"

    # Cross-project authorization rejected with 403
    r_forbid = api_client.get("/api/v1/projects/proj_api_1/plan", headers=h2)
    assert r_forbid.status_code == 403
    validate_against_schema(r_forbid.json(), "api-contracts/schemas/error-response.schema.json")

    # 2. Generate plan requiring developer approval (P3-11)
    engine = CentralDecisionEngine()
    with session_factory() as s:
        ctx = engine.understanding.build_context(s, "proj_api_1")
        engine.planner.generate_plan(
            s,
            project_id="proj_api_1",
            context=ctx,
            authored_plan=GeneratedPlanSpec(
                summary="2-task API plan",
                tasks=[
                    PlannedTaskSpec(
                        id="TASK-001",
                        name="Implement route",
                        phase=ProjectPhase.DECISION_ENGINE,
                        priority=Priority.HIGH,
                        owner="implementation",
                        scope=["apps/api/routes/**"],
                        acceptance_criteria=["GET /plan returns HTTP 200"],
                        depends_on=[],
                    ),
                    PlannedTaskSpec(
                        id="TASK-002",
                        name="Verify route",
                        phase=ProjectPhase.DECISION_ENGINE,
                        priority=Priority.MEDIUM,
                        owner="testing",
                        scope=["tests/**"],
                        acceptance_criteria=["Pytest passes"],
                        depends_on=["TASK-001"],
                    ),
                ],
            ),
            require_developer_approval=True,
        )
        s.commit()

    # Plan is pending_approval -> no eligible tasks yet
    plan_before = api_client.get("/api/v1/projects/proj_api_1/plan", headers=h1)
    assert plan_before.status_code == 200
    validate_against_schema(plan_before.json(), "api-contracts/schemas/plan.schema.json")
    assert plan_before.json()["plan_status"] == "pending_approval"
    assert plan_before.json()["next_eligible_task_ids"] == []

    # 3. Approve plan via idempotent POST /approvals
    appr_req = {
        "subject_ref": "plan:proj_api_1-v1",
        "action_type": "plan_approval",
        "decision": "approve",
        "comment": "Approved plan",
    }
    a1 = api_client.post(
        "/api/v1/projects/proj_api_1/approvals",
        headers={**h1, "Idempotency-Key": "approve-plan-key-001"},
        json=appr_req,
    )
    assert a1.status_code == 201, a1.text
    assert a1.json()["idempotent_replay"] is False

    a1_replay = api_client.post(
        "/api/v1/projects/proj_api_1/approvals",
        headers={**h1, "Idempotency-Key": "approve-plan-key-001"},
        json=appr_req,
    )
    assert a1_replay.status_code == 200
    assert a1_replay.json()["idempotent_replay"] is True

    # Now TASK-001 is Ready and eligible; TASK-002 remains Planned until TASK-001 is Verified
    plan_after = api_client.get("/api/v1/projects/proj_api_1/plan", headers=h1)
    assert plan_after.status_code == 200
    assert plan_after.json()["plan_status"] == "active"
    assert plan_after.json()["next_eligible_task_ids"] == ["TASK-001"]

    # Stale expected_task_version on POST /approvals returns 409 Conflict
    stale_appr = api_client.post(
        "/api/v1/projects/proj_api_1/approvals",
        headers={**h1, "Idempotency-Key": "approve-stale-key-002"},
        json={
            "subject_ref": "task:TASK-001",
            "action_type": "apply_patch",
            "decision": "approve",
            "expected_task_version": 99,
        },
    )
    assert stale_appr.status_code == 409
    validate_against_schema(stale_appr.json(), "api-contracts/schemas/error-response.schema.json")

    # 4. Sync workspace changes
    sync_resp = api_client.post(
        "/api/v1/projects/proj_api_1/changes",
        headers={**h1, "Idempotency-Key": "sync-batch-key-001"},
        json={
            "batch_id": "batch_001",
            "source": "workspace_monitor",
            "changes": [
                {
                    "path": "apps/api/routes/decision_engine.py",
                    "change_type": "modified",
                    "suggested_task_id": "TASK-001",
                    "association_evidence": "task_scope",
                    "detected_at": "2026-01-15T10:00:00Z",
                }
            ],
        },
    )
    assert sync_resp.status_code == 200
    assert sync_resp.json()["records"][0]["task_id"] == "TASK-001"

    # 5. Task detail endpoint matches schema
    detail = api_client.get("/api/v1/projects/proj_api_1/tasks/TASK-001", headers=h1)
    assert detail.status_code == 200
    validate_against_schema(detail.json(), "api-contracts/schemas/task-detail.schema.json")
    assert len(detail.json()["linked_changes"]) == 1

    # 6. SSE stream gap-free replay with Last-Event-ID
    sse = api_client.get(
        "/api/v1/projects/proj_api_1/events/stream?replay_only=true",
        headers={**h1, "Last-Event-ID": "1"},
    )
    assert sse.status_code == 200
    assert "id: 2\n" in sse.text
    assert "id: 1\n" not in sse.text


def test_p3_19_full_lifecycle_planned_to_verified_rework_timeout_and_blocked(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    """Exit Criteria G3 end-to-end test using stored DB state, API, and fake agents."""
    h1 = auth_headers(api_client, "dev1@example.com")
    reg = api_client.post(
        "/api/v1/projects",
        headers={**h1, "Idempotency-Key": "lifecycle-proj-001"},
        json={
            "id": "proj_life",
            "name": "Lifecycle E2E",
            "requirement_texts": [{"text": "Complete lifecycle", "source": "SPEC.md"}],
        },
    )
    assert reg.status_code == 201

    engine = CentralDecisionEngine()
    with session_factory() as s:
        ctx = engine.understanding.build_context(s, "proj_life")
        engine.planner.generate_plan(
            s,
            project_id="proj_life",
            context=ctx,
            authored_plan=GeneratedPlanSpec(
                summary="Lifecycle plan",
                tasks=[
                    PlannedTaskSpec(
                        id="TASK-A",
                        name="Core implementation",
                        priority=Priority.HIGH,
                        owner="implementation",
                        scope=["core/a.py"],
                        acceptance_criteria=["Unit tests pass"],
                        depends_on=[],
                    ),
                    PlannedTaskSpec(
                        id="TASK-B",
                        name="Downstream verification",
                        priority=Priority.MEDIUM,
                        owner="testing",
                        scope=["tests/b.py"],
                        acceptance_criteria=["Integration check passes"],
                        depends_on=["TASK-A"],
                    ),
                    PlannedTaskSpec(
                        id="TASK-C",
                        name="Timeout test task",
                        priority=Priority.LOW,
                        owner="implementation",
                        scope=["core/c.py"],
                        acceptance_criteria=["Runs within timeout"],
                        depends_on=[],
                    ),
                    PlannedTaskSpec(
                        id="TASK-D",
                        name="Blocked path task",
                        priority=Priority.LOW,
                        owner="implementation",
                        scope=["core/d.py"],
                        acceptance_criteria=["No external blocker"],
                        depends_on=[],
                    ),
                ],
            ),
            require_developer_approval=True,
        )
        s.commit()

    # Approve plan
    appr = api_client.post(
        "/api/v1/projects/proj_life/approvals",
        headers={**h1, "Idempotency-Key": "lifecycle-appr-001"},
        json={
            "subject_ref": "plan:proj_life-v1",
            "action_type": "plan_approval",
            "decision": "approve",
        },
    )
    assert appr.status_code == 201

    # Cycle 1: TASK-A selected -> fake agent produces failing evidence -> Rework -> Ready
    def fail_then_pass_agent(inp: AgentInput) -> AgentOutput:
        if inp.task_id == "TASK-A" and inp.attempt == 1:
            return AgentOutput(
                task_id=inp.task_id,
                attempt=inp.attempt,
                status="completed_unverified",
                summary="Attempt 1 test failed",
                changes=[],
                findings=[],
                evidence=[
                    EvidenceAttachment(
                        type=EvidenceType.TEST_RUN,
                        ref="artifact:pytest-a-1",
                        result=EvidenceResult.FAIL,
                        tool="pytest",
                        summary="1 failed",
                    )
                ],
                claims=["Ran tests"],
                metrics=AgentOutputMetrics(tool_calls_used=2, duration_ms=50),
                completed_at=datetime.now(UTC),
            )
        return AgentOutput(
            task_id=inp.task_id,
            attempt=inp.attempt,
            status="completed_unverified",
            summary="Passed all checks",
            changes=[],
            findings=[],
            evidence=[
                EvidenceAttachment(
                    type=EvidenceType.TEST_RUN,
                    ref=f"artifact:pytest-{inp.task_id}-{inp.attempt}",
                    result=EvidenceResult.PASS,
                    tool="pytest",
                    summary="All passed",
                )
            ],
            claims=["Criteria satisfied"],
            metrics=AgentOutputMetrics(tool_calls_used=2, duration_ms=40),
            completed_at=datetime.now(UTC),
        )

    with session_factory() as s:
        c1 = engine.run_next_task_cycle(s, project_id="proj_life", executor=fail_then_pass_agent)
        s.commit()
    assert c1 is not None
    assert c1.selected_task_id == "TASK-A"
    assert c1.task_status == TaskStatus.READY
    assert c1.evaluation is not None and len(c1.evaluation.finding_ids) == 1

    # Verify GET /findings returns the rework finding with filters
    f_resp = api_client.get(
        "/api/v1/projects/proj_life/findings?severity=high&category=verification&task_id=TASK-A&limit=10",
        headers=h1,
    )
    assert f_resp.status_code == 200
    validate_against_schema(f_resp.json(), "api-contracts/schemas/findings-response.schema.json")
    assert f_resp.json()["total"] == 1
    assert f_resp.json()["findings"][0]["certainty"] == "verified_fact"

    # Cycle 2: TASK-A selected again (attempt 2 with rework_context) -> Verified -> unlocks TASK-B!
    with session_factory() as s:
        c2 = engine.run_next_task_cycle(s, project_id="proj_life", executor=fail_then_pass_agent)
        s.commit()
    assert c2 is not None
    assert c2.selected_task_id == "TASK-A"
    assert c2.attempt == 2
    assert c2.task_status == TaskStatus.VERIFIED

    # Cycle 3: TASK-B (was Planned, now Ready because TASK-A is Verified!) -> Verified!
    with session_factory() as s:
        c3 = engine.run_next_task_cycle(s, project_id="proj_life", executor=fail_then_pass_agent)
        s.commit()
    assert c3 is not None
    assert c3.selected_task_id == "TASK-B"
    assert c3.task_status == TaskStatus.VERIFIED

    # Cycle 4: TASK-C hits timeout twice (max_attempts=2) -> Blocked!
    def timeout_agent(_inp: AgentInput) -> AgentOutput:
        time.sleep(1.3)
        raise AssertionError("timeout expected")

    with session_factory() as s:
        sel_c = engine.next_step.select_next_task(s, "proj_life")
        assert sel_c is not None and sel_c.task.id == "TASK-C"
        sch_c1 = engine.scheduler.schedule_task(
            s,
            project_id="proj_life",
            task_id="TASK-C",
            limits={"timeout_s": 1, "max_tool_calls": 5},  # type: ignore[arg-type]
        )
        t_c1 = engine.supervisor.run_attempt(
            s, project_id="proj_life", agent_input=sch_c1.agent_input, executor=timeout_agent, max_attempts=2
        )
        assert t_c1.status == TaskStatus.READY.value
        sch_c2 = engine.scheduler.schedule_task(
            s,
            project_id="proj_life",
            task_id="TASK-C",
            limits={"timeout_s": 1, "max_tool_calls": 5},  # type: ignore[arg-type]
        )
        t_c2 = engine.supervisor.run_attempt(
            s, project_id="proj_life", agent_input=sch_c2.agent_input, executor=timeout_agent, max_attempts=2
        )
        assert t_c2.status == TaskStatus.BLOCKED.value
        s.commit()

    # Cycle 5: TASK-D returns blocked -> Blocked!
    with session_factory() as s:
        c5 = engine.run_next_task_cycle(
            s,
            project_id="proj_life",
            executor=lambda inp: AgentOutput(
                task_id=inp.task_id,
                attempt=inp.attempt,
                status="blocked",
                summary="Missing external dependency",
                changes=[],
                findings=[],
                evidence=[],
                claims=[],
                error=AgentError(code="missing_dep", message="DB missing", retryable=False),
            ),
        )
        s.commit()
    assert c5 is not None
    assert c5.selected_task_id == "TASK-D"
    assert c5.task_status == TaskStatus.BLOCKED

    # Check final plan via HTTP and verify event sequence has zero gaps & every event validates!
    final_plan = api_client.get("/api/v1/projects/proj_life/plan", headers=h1)
    assert final_plan.status_code == 200
    statuses = {t["id"]: t["status"] for t in final_plan.json()["tasks"]}
    assert statuses == {
        "TASK-A": "Verified",
        "TASK-B": "Verified",
        "TASK-C": "Blocked",
        "TASK-D": "Blocked",
    }

    with session_factory() as s:
        events = list(
            s.execute(
                select(EventORM)
                .where(EventORM.project_id == "proj_life")
                .order_by(EventORM.sequence.asc())
            ).scalars()
        )
        assert len(events) > 10
        assert [e.sequence for e in events] == list(range(1, len(events) + 1))
        for e in events:
            validate_against_schema(event_orm_to_dict(e), "event-schemas/schemas/event.schema.json")
        event_types = {e.type for e in events}
        assert {
            "agent.assigned",
            "agent.started",
            "agent.finished",
            "task.status_changed",
            "verification.started",
            "verification.passed",
            "verification.failed",
        }.issubset(event_types)
        assert any(
            e.type == "agent.finished"
            and e.payload_json.get("status") == "completed_unverified"
            for e in events
        )


def test_g02_extended_endpoints_plan_tasks_approvals_artifacts_settings_revoke(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    h1 = auth_headers(api_client, "dev1@example.com")

    reg = api_client.post(
        "/api/v1/projects",
        headers={**h1, "Idempotency-Key": "ext-proj-key-001"},
        json={
            "id": "proj_ext",
            "name": "Extended API Project",
            "requirement_texts": [{"text": "Expose plan generation API", "source": "SPEC.md"}],
        },
    )
    assert reg.status_code == 201

    # GET /projects lists accessible projects
    plist = api_client.get("/api/v1/projects", headers=h1)
    assert plist.status_code == 200
    validate_against_schema(
        plist.json(), "api-contracts/schemas/endpoints.schema.json", fragment="/$defs/ProjectListResponse"
    )
    assert any(p["id"] == "proj_ext" for p in plist.json()["projects"])

    # GET & PATCH /projects/{id}/settings
    s_get = api_client.get("/api/v1/projects/proj_ext/settings", headers=h1)
    assert s_get.status_code == 200
    assert s_get.json()["model_consent_granted"] is False

    s_patch = api_client.patch(
        "/api/v1/projects/proj_ext/settings",
        headers=h1,
        json={"model_consent_granted": True, "upload_diff_mode": "metadata_only"},
    )
    assert s_patch.status_code == 200
    assert s_patch.json()["model_consent_granted"] is True
    assert s_patch.json()["upload_diff_mode"] == "metadata_only"

    # POST /projects/{id}/plan (mode=generate -> pending_approval)
    gen_plan = api_client.post(
        "/api/v1/projects/proj_ext/plan",
        headers={**h1, "Idempotency-Key": "plan-gen-key-001"},
        json={"mode": "generate"},
    )
    assert gen_plan.status_code == 200, gen_plan.text
    validate_against_schema(gen_plan.json(), "api-contracts/schemas/plan.schema.json")
    assert gen_plan.json()["plan_status"] == "pending_approval"
    assert len(gen_plan.json()["tasks"]) == 1

    # GET /projects/{id}/approvals lists the pending plan approval
    appr_list = api_client.get("/api/v1/projects/proj_ext/approvals", headers=h1)
    assert appr_list.status_code == 200
    validate_against_schema(
        appr_list.json(),
        "api-contracts/schemas/endpoints.schema.json",
        fragment="/$defs/ApprovalListResponse",
    )
    assert len(appr_list.json()["pending"]) == 1
    assert appr_list.json()["pending"][0]["action_type"] == "plan_approval"

    # Approve generated plan via POST /approvals
    appr = api_client.post(
        "/api/v1/projects/proj_ext/approvals",
        headers={**h1, "Idempotency-Key": "plan-appr-key-002"},
        json={
            "subject_ref": appr_list.json()["pending"][0]["subject_ref"],
            "action_type": "plan_approval",
            "decision": "approve",
        },
    )
    assert appr.status_code == 201

    # Pending approvals is now empty, recorded has 1
    appr_list2 = api_client.get("/api/v1/projects/proj_ext/approvals", headers=h1)
    assert len(appr_list2.json()["pending"]) == 0
    assert len(appr_list2.json()["recorded"]) == 1

    # POST /projects/{id}/plan (mode=submit -> developer-authored task added)
    sub_plan = api_client.post(
        "/api/v1/projects/proj_ext/plan",
        headers={**h1, "Idempotency-Key": "plan-sub-key-003"},
        json={
            "mode": "submit",
            "summary": "Developer added verification task",
            "tasks": [
                {
                    "id": "TASK-SUB-1",
                    "project_id": "proj_ext",
                    "name": "Run verification",
                    "status": "Planned",
                    "priority": "high",
                    "owner": "testing",
                    "scope": ["tests/**"],
                    "acceptance_criteria": ["All tests pass"],
                    "version": 1,
                }
            ],
        },
    )
    assert sub_plan.status_code == 200, sub_plan.text
    assert any(t["id"] == "TASK-SUB-1" for t in sub_plan.json()["tasks"])

    # GET /projects/{id}/tasks with status filter
    tasks_resp = api_client.get("/api/v1/projects/proj_ext/tasks?status=Ready", headers=h1)
    assert tasks_resp.status_code == 200
    validate_against_schema(
        tasks_resp.json(),
        "api-contracts/schemas/endpoints.schema.json",
        fragment="/$defs/TaskListResponse",
    )
    assert tasks_resp.json()["total"] == 2

    # Sync change and verify GET /projects/{id}/changes
    sync_r = api_client.post(
        "/api/v1/projects/proj_ext/changes",
        headers={**h1, "Idempotency-Key": "ext-sync-key-004"},
        json={
            "batch_id": "batch_ext_1",
            "source": "workspace_monitor",
            "changes": [
                {
                    "path": "tests/test_smoke.py",
                    "change_type": "added",
                    "detected_at": "2026-01-15T10:00:00Z",
                }
            ],
        },
    )
    assert sync_r.status_code == 200
    chg_list = api_client.get("/api/v1/projects/proj_ext/changes", headers=h1)
    assert chg_list.status_code == 200
    validate_against_schema(
        chg_list.json(),
        "api-contracts/schemas/endpoints.schema.json",
        fragment="/$defs/ChangeListResponse",
    )
    assert chg_list.json()["total"] == 1

    # Run a task cycle to generate Evidence and test GET /projects/{id}/artifacts/{artifact_id}
    engine = CentralDecisionEngine()
    with session_factory() as s:
        res = engine.run_next_task_cycle(
            s,
            project_id="proj_ext",
            executor=lambda inp: AgentOutput(
                task_id=inp.task_id,
                attempt=inp.attempt,
                status="completed_unverified",
                summary="Checks passed",
                changes=[],
                findings=[],
                evidence=[
                    EvidenceAttachment(
                        type=EvidenceType.TEST_RUN,
                        ref="artifact:ext-run-1",
                        result=EvidenceResult.PASS,
                        tool="pytest",
                        summary="All passed",
                    )
                ],
                claims=["Passed"],
            ),
        )
        s.commit()
    assert res is not None and res.task_status == TaskStatus.VERIFIED

    art = api_client.get("/api/v1/projects/proj_ext/artifacts/ext-run-1", headers=h1)
    assert art.status_code == 200, art.text
    validate_against_schema(
        art.json(),
        "api-contracts/schemas/endpoints.schema.json",
        fragment="/$defs/ArtifactDetailResponse",
    )

    # GET /projects/{id}/events
    ev_list = api_client.get("/api/v1/projects/proj_ext/events?after_sequence=0", headers=h1)
    assert ev_list.status_code == 200
    validate_against_schema(
        ev_list.json(),
        "api-contracts/schemas/endpoints.schema.json",
        fragment="/$defs/EventListResponse",
    )
    assert len(ev_list.json()["events"]) > 0

    # POST /auth/revoke invalidates access token immediately
    token_str = h1["Authorization"].split(" ", 1)[1]
    rev = api_client.post(
        "/api/v1/auth/revoke",
        headers=h1,
        json={"token": token_str, "token_type_hint": "access_token"},
    )
    assert rev.status_code == 200
    assert rev.json() == {"revoked": True}
    after_rev = api_client.get("/api/v1/projects", headers=h1)
    assert after_rev.status_code == 401
