"""Tests for Phase 2A (Backend Bridge API) and Phase 2B (QAG MCP Server)."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from core.contracts import Actor, ActorKind, TaskStatus
from core.decision_engine.state_machine import create_planned_task, transition_task
from core.project_state.event_log import get_broadcaster
from core.project_state.models import EvidenceORM, ProjectORM, RequirementORM
from integrations.qag_mcp.server import QagMcpBridge
from tests.conftest import auth_headers

_OWNER_ACTOR = Actor(kind=ActorKind.USER, name="Developer One", id="user_dev1")


def _seed_project_with_tasks(
    api_client: TestClient,
    session_factory: sessionmaker[Session],
    headers: dict[str, str],
) -> tuple[str, str, str]:
    resp = api_client.post(
        "/api/v1/projects",
        headers={**headers, "Idempotency-Key": "idem_seed_proj_001"},
        json={"name": "Bridge Test Project", "repository_url": "https://example.com/repo.git"},
    )
    assert resp.status_code == 201, resp.text
    project_id = resp.json()["project"]["id"]

    with session_factory() as session:
        proj = session.get(ProjectORM, project_id)
        assert proj is not None
        proj.plan_status = "active"
        session.add(
            RequirementORM(
                id="REQ-1",
                project_id=project_id,
                text="Support Universal Agent Bridge",
                source="README.md",
                status="approved",
            )
        )
        t1 = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-1",
            name="Implement bridge auth",
            owner="implementation",
            scope=["apps/api/bridge/**"],
            acceptance_criteria=["Bridge routes enforce JWT"],
            actor=_OWNER_ACTOR,
        )
        t2 = create_planned_task(
            session,
            project_id=project_id,
            task_id="TASK-2",
            name="Implement MCP tools",
            owner="implementation",
            scope=["integrations/qag_mcp/**"],
            acceptance_criteria=["MCP tools work over stdio and HTTP"],
            actor=_OWNER_ACTOR,
        )
        transition_task(
            session,
            project_id=project_id,
            task_id=t1.id,
            to_status=TaskStatus.READY,
            expected_version=t1.version,
            actor=_OWNER_ACTOR,
        )
        transition_task(
            session,
            project_id=project_id,
            task_id=t2.id,
            to_status=TaskStatus.READY,
            expected_version=t2.version,
            actor=_OWNER_ACTOR,
        )
        session.commit()

    return project_id, "TASK-1", "TASK-2"


def test_agent_registration_isolation_and_scope_conflicts(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    headers1 = auth_headers(api_client, "dev1@example.com")
    headers2 = auth_headers(api_client, "dev2@example.com")
    project_id, task1_id, _ = _seed_project_with_tasks(api_client, session_factory, headers1)

    # Non-member cannot register agent session
    forbidden = api_client.post(
        f"/api/v1/projects/{project_id}/agents/register",
        headers={**headers2, "Idempotency-Key": "idem_forbid_001"},
        json={"agent_name": "rogue", "environment": "cli", "client_kind": "mcp"},
    )
    assert forbidden.status_code == 403

    # Sensitive path lease is rejected
    bad_scope = api_client.post(
        f"/api/v1/projects/{project_id}/agents/register",
        headers={**headers1, "Idempotency-Key": "idem_bad_scope_001"},
        json={
            "agent_name": "antigravity",
            "environment": "antigravity",
            "client_kind": "mcp",
            "leased_scope": [".env.local"],
        },
    )
    assert bad_scope.status_code == 403

    # Register Agent A and claim TASK-1
    reg_a = api_client.post(
        f"/api/v1/projects/{project_id}/agents/register",
        headers={**headers1, "Idempotency-Key": "idem_reg_a_001"},
        json={
            "agent_name": "antigravity-1",
            "environment": "antigravity",
            "client_kind": "mcp",
        },
    )
    assert reg_a.status_code == 201, reg_a.text
    sess_a = reg_a.json()["id"]

    # Idempotent replay returns cached session
    reg_a_replay = api_client.post(
        f"/api/v1/projects/{project_id}/agents/register",
        headers={**headers1, "Idempotency-Key": "idem_reg_a_001"},
        json={
            "agent_name": "antigravity-1",
            "environment": "antigravity",
            "client_kind": "mcp",
        },
    )
    assert reg_a_replay.status_code == 200
    assert reg_a_replay.json()["id"] == sess_a

    claim = api_client.post(
        f"/api/v1/projects/{project_id}/tasks/{task1_id}/claim",
        headers=headers1,
        json={"session_id": sess_a},
    )
    assert claim.status_code == 200, claim.text
    assert claim.json()["task_status"] == "InProgress"
    assert claim.json()["attempt"] == 1

    # Register Agent B and check overlapping scope
    reg_b = api_client.post(
        f"/api/v1/projects/{project_id}/agents/register",
        headers={**headers1, "Idempotency-Key": "idem_reg_b_001"},
        json={"agent_name": "vscode-copilot", "environment": "vscode", "client_kind": "extension"},
    )
    assert reg_b.status_code == 201
    sess_b = reg_b.json()["id"]

    conflict_check = api_client.post(
        f"/api/v1/projects/{project_id}/agents/scope-check",
        headers=headers1,
        json={"session_id": sess_b, "paths": ["apps/api/bridge/routes.py"]},
    )
    assert conflict_check.status_code == 200
    assert conflict_check.json()["allowed"] is False
    assert len(conflict_check.json()["conflicts"]) >= 1

    # Non-overlapping path is allowed
    ok_check = api_client.post(
        f"/api/v1/projects/{project_id}/agents/scope-check",
        headers=headers1,
        json={"session_id": sess_b, "paths": ["integrations/qag_mcp/server.py"]},
    )
    assert ok_check.status_code == 200
    assert ok_check.json()["allowed"] is True


def test_task_lifecycle_evidence_findings_and_verified_guard(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    headers = auth_headers(api_client, "dev1@example.com")
    project_id, task1_id, _ = _seed_project_with_tasks(api_client, session_factory, headers)

    reg = api_client.post(
        f"/api/v1/projects/{project_id}/agents/register",
        headers={**headers, "Idempotency-Key": "idem_reg_life_001"},
        json={"agent_name": "antigravity", "environment": "antigravity", "client_kind": "mcp"},
    )
    assert reg.status_code == 201, reg.text
    sess_id = reg.json()["id"]

    claim = api_client.post(
        f"/api/v1/projects/{project_id}/tasks/{task1_id}/claim",
        headers=headers,
        json={"session_id": sess_id},
    )
    assert claim.status_code == 200

    # Direct Verified transition is blocked for external agents
    direct_verified = api_client.patch(
        f"/api/v1/projects/{project_id}/tasks/{task1_id}/status",
        headers=headers,
        json={"session_id": sess_id, "status": "Verified"},
    )
    assert direct_verified.status_code == 403

    # Submit evidence, finding, decision, and move to Verification
    broadcaster = get_broadcaster()
    live_events = broadcaster.subscribe(project_id)
    try:
        ev = api_client.post(
            f"/api/v1/projects/{project_id}/evidence",
            headers={**headers, "Idempotency-Key": "idem_ev_001"},
            json={
                "session_id": sess_id,
                "task_id": task1_id,
                "type": "test_run",
                "artifact_ref": "artifact://pytest/bridge-1",
                "result": "pass",
                "tool": "pytest",
                "summary": "All bridge tests passed",
            },
        )
        assert ev.status_code == 201, ev.text
        ev_id = ev.json()["id"]
        live_event = live_events.get_nowait()
        assert live_event["type"] == "evidence.submitted"
        assert live_event["payload"]["evidence_id"] == ev_id
        with session_factory() as session:
            assert session.get(EvidenceORM, ev_id) is not None
    finally:
        broadcaster.unsubscribe(project_id, live_events)

    events = api_client.get(f"/api/v1/projects/{project_id}/events", headers=headers)
    assert events.status_code == 200
    evidence_events = [event for event in events.json()["events"] if event["type"] == "evidence.submitted"]
    assert len(evidence_events) == 1
    assert evidence_events[0]["payload"]["evidence_id"] == ev_id
    assert evidence_events[0]["payload"]["artifact_ref"] == "artifact://pytest/bridge-1"

    fnd = api_client.post(
        f"/api/v1/projects/{project_id}/findings",
        headers={**headers, "Idempotency-Key": "idem_fnd_001"},
        json={
            "session_id": sess_id,
            "task_id": task1_id,
            "category": "security",
            "severity": "low",
            "title": "Add rate limit",
            "message": "Consider rate limiting heartbeat endpoint",
            "evidence_id": ev_id,
        },
    )
    assert fnd.status_code == 201, fnd.text

    dec = api_client.post(
        f"/api/v1/projects/{project_id}/decisions",
        headers={**headers, "Idempotency-Key": "idem_dec_001"},
        json={
            "session_id": sess_id,
            "task_id": task1_id,
            "kind": "architecture",
            "rationale": "Use JSON-RPC 2.0 over stdio and Streamable HTTP for MCP.",
            "evidence_refs": ["artifact://pytest/bridge-1"],
        },
    )
    assert dec.status_code == 201, dec.text

    to_verif = api_client.patch(
        f"/api/v1/projects/{project_id}/tasks/{task1_id}/status",
        headers=headers,
        json={"session_id": sess_id, "status": "Verification"},
    )
    assert to_verif.status_code == 200
    assert to_verif.json()["status"] == "Verification"

    # Context bundle reflects all persisted state
    ctx = api_client.get(f"/api/v1/projects/{project_id}/context", headers=headers)
    assert ctx.status_code == 200
    bundle = ctx.json()
    assert bundle["project_id"] == project_id
    assert len(bundle["open_findings"]) == 1
    assert len(bundle["recent_decisions"]) == 1
    assert len(bundle["recent_evidence"]) == 1
    assert len(bundle["active_agent_sessions"]) == 1


def test_mcp_bridge_tools_resources_and_streamable_http(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    headers = auth_headers(api_client, "dev1@example.com")
    token = headers["Authorization"].split(" ", 1)[1]
    project_id, _, task2_id = _seed_project_with_tasks(api_client, session_factory, headers)

    bridge = QagMcpBridge(
        access_token=token,
        default_project_id=project_id,
        http_client=api_client,
    )

    init_resp = bridge.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    )
    assert init_resp is not None
    assert init_resp["result"]["serverInfo"]["name"] == "qag-universal-bridge"

    tools_resp = bridge.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert tools_resp is not None
    tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
    assert {"qag_register_agent", "qag_get_context", "qag_claim_task", "qag_check_scope"}.issubset(
        tool_names
    )

    # Call register & claim via MCP
    reg_call = bridge.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "qag_register_agent",
                "arguments": {"agent_name": "antigravity-mcp", "environment": "antigravity"},
            },
        }
    )
    assert reg_call is not None and not reg_call["result"]["isError"]
    sess_id = reg_call["result"]["structuredContent"]["id"]

    claim_call = bridge.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "qag_claim_task",
                "arguments": {"task_id": task2_id, "session_id": sess_id},
            },
        }
    )
    assert claim_call is not None and not claim_call["result"]["isError"]
    assert claim_call["result"]["structuredContent"]["task_status"] == "InProgress"

    # Read MCP resource
    res_resp = bridge.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "resources/read",
            "params": {"uri": f"qag://project/{project_id}/context"},
        }
    )
    assert res_resp is not None
    assert project_id in res_resp["result"]["contents"][0]["text"]

    # Streamable HTTP endpoint POST /api/v1/mcp
    http_mcp = api_client.post(
        "/api/v1/mcp",
        headers={**headers, "X-QAG-Project-Id": project_id},
        json={"jsonrpc": "2.0", "id": 10, "method": "tools/list"},
    )
    assert http_mcp.status_code == 200, http_mcp.text
    assert len(http_mcp.json()["result"]["tools"]) >= 10


def test_antigravity_hook_lifecycle_and_disconnect_recovery(
    api_client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    from integrations.qag_mcp.hook_handler import handle_hook_event

    headers = auth_headers(api_client, "dev1@example.com")
    token = headers["Authorization"].split(" ", 1)[1]
    project_id, task1_id, _ = _seed_project_with_tasks(api_client, session_factory, headers)

    # SessionStart registers Antigravity hook session
    start_res = handle_hook_event(
        {"hookEventName": "SessionStart", "conversationId": "conv-m2-test", "cwd": "."},
        base_url="http://test/api/v1",
        access_token=token,
        project_id=project_id,
        http_client=api_client,
    )
    assert start_res == {}

    # PreToolUse allows safe non-conflicting path
    allow_res = handle_hook_event(
        {
            "hookEventName": "PreToolUse",
            "conversationId": "conv-m2-test",
            "cwd": ".",
            "toolCall": {"name": "write_to_file", "args": {"TargetFile": "README.md"}},
        },
        base_url="http://test/api/v1",
        access_token=token,
        project_id=project_id,
        http_client=api_client,
    )
    assert allow_res["decision"] == "allow"

    # PreToolUse denies sensitive .env path
    deny_res = handle_hook_event(
        {
            "hookEventName": "PreToolUse",
            "conversationId": "conv-m2-test",
            "cwd": ".",
            "toolCall": {"name": "write_to_file", "args": {"TargetFile": ".env"}},
        },
        base_url="http://test/api/v1",
        access_token=token,
        project_id=project_id,
        http_client=api_client,
    )
    assert deny_res["decision"] == "deny"

    # PostToolUse syncs workspace change into QAG events
    post_res = handle_hook_event(
        {
            "hookEventName": "PostToolUse",
            "conversationId": "conv-m2-test",
            "cwd": ".",
            "toolCall": {"name": "write_to_file", "args": {"TargetFile": "README.md"}},
        },
        base_url="http://test/api/v1",
        access_token=token,
        project_id=project_id,
        http_client=api_client,
    )
    assert post_res == {}

    events_resp = api_client.get(f"/api/v1/projects/{project_id}/events", headers=headers)
    assert events_resp.status_code == 200
    event_types = [e["type"] for e in events_resp.json()["events"]]
    assert "change.detected" in event_types

    # Stop closes session cleanly
    stop_res = handle_hook_event(
        {"hookEventName": "Stop", "conversationId": "conv-m2-test", "cwd": "."},
        base_url="http://test/api/v1",
        access_token=token,
        project_id=project_id,
        http_client=api_client,
    )
    assert stop_res == {}

    # Disconnect / unreachable backend fails open on PreToolUse and returns isError on MCP
    offline_bridge = QagMcpBridge(
        base_url="http://127.0.0.1:59999/api/v1",
        access_token=token,
        default_project_id=project_id,
    )
    err_call = offline_bridge.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": "qag_get_context", "arguments": {}},
        }
    )
    assert err_call is not None
    assert err_call["result"]["isError"] is True
    assert task1_id  # keep lint clean

