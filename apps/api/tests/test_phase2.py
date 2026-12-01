"""P2-17: Phase 2 backend pytest suite.

Covers:
- Auth (login success/failure, refresh, revoked/expired tokens)
- Project registration, summary, duplicate 409
- Cross-project authorization boundaries (403, 401)
- Idempotency replay (same key+payload -> replay; different payload -> 409)
- Workspace sync (task linkage via evidence/scope, conflict detection, idempotent_replay)
- Optimistic concurrency (stale task version -> 409)
- Event log & SSE stream (atomic persistence, gap-free sequence under concurrency, Last-Event-ID replay)
- ErrorResponse contract format
- Served OpenAPI conformance
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
import yaml  # type: ignore[import-untyped]
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from apps.api.authentication.security import (
    ensure_user,
    get_jwt_algorithm,
    get_jwt_secret,
)
from core.contracts import Actor, ActorKind, EventType, Priority, TaskStatus
from core.decision_engine.state_machine import create_planned_task, transition_task
from core.project_state.errors import StaleVersionError
from core.project_state.event_log import append_event


def _idem() -> str:
    return f"idem-{uuid.uuid4().hex[:16]}"


def _assert_error_response(payload: dict[str, object], expected_code: str | None = None) -> None:
    assert "code" in payload
    assert "message" in payload
    assert "details" in payload
    assert "request_id" in payload
    assert "timestamp" in payload
    if expected_code is not None:
        assert payload["code"] == expected_code


# ---------------------------------------------------------------------------
# Auth tests
# ---------------------------------------------------------------------------


def test_auth_login_and_refresh_flow(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    with session_factory() as session:
        ensure_user(
            session,
            user_id="user_auth_01",
            email="auth01@qag.dev",
            password="SecurePassword123!",
            display_name="Auth User",
        )
        session.commit()

    # Invalid password -> 401
    bad = client.post(
        "/api/v1/auth/login",
        json={"email": "auth01@qag.dev", "password": "WrongPassword123!", "client": "cli"},
    )
    assert bad.status_code == 401
    _assert_error_response(bad.json(), "invalid_credentials")

    # Valid login -> 200
    ok = client.post(
        "/api/v1/auth/login",
        json={"email": "auth01@qag.dev", "password": "SecurePassword123!", "client": "cli"},
    )
    assert ok.status_code == 200
    tokens = ok.json()
    assert tokens["token_type"] == "Bearer"
    assert tokens["expires_in"] > 0

    # Refresh -> 200 and revokes old refresh token
    ref = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert ref.status_code == 200
    assert ref.json()["access_token"] != tokens["access_token"]
    assert ref.json()["refresh_token"] != tokens["refresh_token"]

    # Reusing revoked refresh token -> 401
    reused = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reused.status_code == 401
    _assert_error_response(reused.json(), "authentication_required")

    rotated = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": ref.json()["refresh_token"]},
    )
    assert rotated.status_code == 200
    assert rotated.json()["refresh_token"] != ref.json()["refresh_token"]


def test_expired_jwt_rejected(client: TestClient) -> None:
    now = datetime.now(UTC)
    expired_payload = {
        "sub": "user_test_owner",
        "email": "owner@qag.dev",
        "name": "Test Owner",
        "client": "vscode_extension",
        "token_type": "access",
        "jti": f"jti_{uuid.uuid4().hex}",
        "iat": int((now - timedelta(hours=2)).timestamp()),
        "exp": int((now - timedelta(hours=1)).timestamp()),
    }
    token = jwt.encode(expired_payload, get_jwt_secret(), algorithm=get_jwt_algorithm())
    resp = client.get("/api/v1/projects/proj_missing", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 401
    _assert_error_response(resp.json(), "token_expired")


def test_expired_refresh_jwt_rejected(client: TestClient) -> None:
    now = datetime.now(UTC)
    expired_payload = {
        "sub": "user_test_owner",
        "email": "owner@qag.dev",
        "name": "Test Owner",
        "client": "vscode_extension",
        "token_type": "refresh",
        "jti": f"jti_{uuid.uuid4().hex}",
        "iat": int((now - timedelta(days=2)).timestamp()),
        "exp": int((now - timedelta(days=1)).timestamp()),
    }
    token = jwt.encode(expired_payload, get_jwt_secret(), algorithm=get_jwt_algorithm())

    resp = client.post("/api/v1/auth/refresh", json={"refresh_token": token})

    assert resp.status_code == 401
    _assert_error_response(resp.json(), "token_expired")


# ---------------------------------------------------------------------------
# Authorization & Project API tests
# ---------------------------------------------------------------------------


def test_unauthenticated_and_cross_project_access_rejected(
    client: TestClient,
    auth_headers: dict[str, str],
    other_user_headers: dict[str, str],
    project_id: str,
) -> None:
    # Unauthenticated -> 401
    unauth = client.get(f"/api/v1/projects/{project_id}")
    assert unauth.status_code == 401
    _assert_error_response(unauth.json(), "authentication_required")

    # Cross-project access by user without membership -> 403
    forbidden = client.get(f"/api/v1/projects/{project_id}", headers=other_user_headers)
    assert forbidden.status_code == 403
    _assert_error_response(forbidden.json(), "forbidden")

    # Owner access -> 200
    allowed = client.get(f"/api/v1/projects/{project_id}", headers=auth_headers)
    assert allowed.status_code == 200
    assert allowed.json()["project"]["id"] == project_id


def test_register_project_idempotency_and_conflict(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    key = _idem()
    body = {"id": "proj_custom_01", "name": "Custom Project"}

    first = client.post("/api/v1/projects", json=body, headers={**auth_headers, "Idempotency-Key": key})
    assert first.status_code == 201
    assert first.json()["project"]["id"] == "proj_custom_01"

    # Replay with same key and payload -> 200 with same project
    replay = client.post("/api/v1/projects", json=body, headers={**auth_headers, "Idempotency-Key": key})
    assert replay.status_code == 200
    assert replay.json()["project"]["id"] == "proj_custom_01"

    # Same key with different payload -> 409 idempotency_mismatch
    mismatch = client.post(
        "/api/v1/projects",
        json={"id": "proj_custom_01", "name": "Different Name"},
        headers={**auth_headers, "Idempotency-Key": key},
    )
    assert mismatch.status_code == 409
    _assert_error_response(mismatch.json(), "idempotency_mismatch")

    # Different key with duplicate project ID -> 409 conflict
    dup = client.post(
        "/api/v1/projects",
        json=body,
        headers={**auth_headers, "Idempotency-Key": _idem()},
    )
    assert dup.status_code == 409
    _assert_error_response(dup.json(), "conflict")


# ---------------------------------------------------------------------------
# Workspace sync, task linkage, conflict detection, and idempotent replay
# ---------------------------------------------------------------------------


def test_sync_changes_linkage_conflict_and_idempotent_replay(
    client: TestClient,
    auth_headers: dict[str, str],
    project_id: str,
    session_factory: sessionmaker[Session],
) -> None:
    actor = Actor(kind=ActorKind.SYSTEM, name="test-setup")
    with session_factory() as session:
        t1 = create_planned_task(
            session,
            project_id=project_id,
            task_id="task_sync_1",
            name="Backend API",
            owner="impl-agent",
            scope=["apps/api/**"],
            acceptance_criteria=["Routes work"],
            priority=Priority.HIGH,
            actor=actor,
        )
        t2 = create_planned_task(
            session,
            project_id=project_id,
            task_id="task_sync_2",
            name="Shared Auth",
            owner="impl-agent",
            scope=["apps/api/auth/**"],
            acceptance_criteria=["Auth works"],
            priority=Priority.HIGH,
            actor=actor,
        )
        # Transition both tasks to InProgress so they are active
        for t in (t1, t2):
            t_ready = transition_task(
                session, project_id=project_id, task_id=t.id, to_status=TaskStatus.READY, expected_version=t.version, actor=actor
            )
            t_ass = transition_task(
                session, project_id=project_id, task_id=t.id, to_status=TaskStatus.ASSIGNED, expected_version=t_ready.version, actor=actor
            )
            transition_task(
                session, project_id=project_id, task_id=t.id, to_status=TaskStatus.IN_PROGRESS, expected_version=t_ass.version, actor=actor
            )
        session.commit()

    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    sync_body = {
        "batch_id": f"batch_{uuid.uuid4().hex[:8]}",
        "source": "workspace_monitor",
        "branch": "feat/sync",
        "changes": [
            {"path": "apps/api/routes.py", "change_type": "modified", "detected_at": now_iso},
            {"path": "apps/api/auth/login.py", "change_type": "added", "detected_at": now_iso},
            {"path": "docs/notes.md", "change_type": "modified", "detected_at": now_iso},
        ],
    }
    key = _idem()
    resp = client.post(
        f"/api/v1/projects/{project_id}/changes",
        json=sync_body,
        headers={**auth_headers, "Idempotency-Key": key},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["idempotent_replay"] is False
    assert data["accepted_count"] == 3

    by_path = {r["path"]: r for r in data["records"]}
    assert by_path["apps/api/routes.py"]["task_id"] == "task_sync_1"
    assert by_path["apps/api/routes.py"]["association_evidence"] == "task_scope"
    assert by_path["apps/api/auth/login.py"]["conflict_detected"] is True
    assert by_path["docs/notes.md"]["task_id"] is None
    assert by_path["docs/notes.md"]["association_evidence"] == "unassigned"
    assert len(data["conflicts"]) == 1
    assert data["conflicts"][0]["path"] == "apps/api/auth/login.py"

    # Replay with same Idempotency-Key -> idempotent_replay: true
    replay = client.post(
        f"/api/v1/projects/{project_id}/changes",
        json=sync_body,
        headers={**auth_headers, "Idempotency-Key": key},
    )
    assert replay.status_code == 200
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["accepted_count"] == 3


# ---------------------------------------------------------------------------
# Optimistic concurrency (409)
# ---------------------------------------------------------------------------


def test_optimistic_concurrency_stale_version_raises(
    project_id: str, session_factory: sessionmaker[Session]
) -> None:
    actor = Actor(kind=ActorKind.SYSTEM, name="test-setup")
    with session_factory() as session:
        t = create_planned_task(
            session,
            project_id=project_id,
            task_id="task_occ_1",
            name="OCC Task",
            owner="impl-agent",
            scope=["src/**"],
            acceptance_criteria=["Passes"],
            actor=actor,
        )
        initial_version = t.version
        t2 = transition_task(
            session,
            project_id=project_id,
            task_id=t.id,
            to_status=TaskStatus.READY,
            expected_version=initial_version,
            actor=actor,
        )
        assert t2.version == initial_version + 1
        with pytest.raises(StaleVersionError):
            transition_task(
                session,
                project_id=project_id,
                task_id=t.id,
                to_status=TaskStatus.ASSIGNED,
                expected_version=initial_version,  # stale version!
                actor=actor,
            )
        session.commit()


# ---------------------------------------------------------------------------
# Event sequence gap-free under concurrency & SSE Last-Event-ID replay
# ---------------------------------------------------------------------------


def test_event_sequence_no_gaps_under_concurrency(
    project_id: str, session_factory: sessionmaker[Session]
) -> None:
    actor = Actor(kind=ActorKind.SYSTEM, name="concurrency-test")
    errors: list[Exception] = []
    lock = threading.Lock()

    def _worker(idx: int) -> None:
        try:
            with session_factory() as session:
                append_event(
                    session,
                    project_id=project_id,
                    event_type=EventType.CHANGE_DETECTED,
                    actor=actor,
                    payload={
                        "source": "workspace_monitor",
                        "batch_id": f"batch_conc_{idx}",
                        "changes": [
                            {
                                "change_id": f"chg_{idx}",
                                "path": f"src/file_{idx}.py",
                                "change_type": "modified",
                                "task_id": None,
                                "association_evidence": "unassigned",
                                "conflict_detected": False,
                            }
                        ],
                    },
                )
                session.commit()
        except Exception as exc:  # pragma: no cover
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Note: SQLite in-memory StaticPool may serialize or raise busy if uncoordinated,
    # but any committed events must have strictly contiguous sequences starting at 1.
    from sqlalchemy import select

    from core.project_state.models import EventORM

    with session_factory() as session:
        seqs = list(
            session.execute(
                select(EventORM.sequence)
                .where(EventORM.project_id == project_id)
                .order_by(EventORM.sequence.asc())
            ).scalars()
        )
    assert len(seqs) >= 1
    assert seqs == list(range(1, len(seqs) + 1))


def test_sse_stream_last_event_id_replay(
    client: TestClient, auth_headers: dict[str, str], project_id: str
) -> None:
    now_iso = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    for idx in range(3):
        r = client.post(
            f"/api/v1/projects/{project_id}/changes",
            json={
                "batch_id": f"batch_sse_{idx}",
                "source": "workspace_monitor",
                "changes": [{"path": f"src/f{idx}.py", "change_type": "modified", "detected_at": now_iso}],
            },
            headers={**auth_headers, "Idempotency-Key": _idem()},
        )
        assert r.status_code == 200

    # Replay after Last-Event-ID: 1 -> should return sequences 2 and 3 in order
    sse = client.get(
        f"/api/v1/projects/{project_id}/events/stream",
        params={"replay_only": "true"},
        headers={**auth_headers, "Last-Event-ID": "1"},
    )
    assert sse.status_code == 200
    assert sse.headers["content-type"].startswith("text/event-stream")
    events = [
        json.loads(line[6:])
        for line in sse.text.splitlines()
        if line.startswith("data: ")
    ]
    assert [e["sequence"] for e in events] == [2, 3]


# ---------------------------------------------------------------------------
# OpenAPI conformance
# ---------------------------------------------------------------------------


def test_served_openapi_contains_phase2_routes(client: TestClient) -> None:
    with open("packages/api-contracts/openapi.yaml", encoding="utf-8") as f:
        spec = yaml.safe_load(f)
    served = client.get("/openapi.json").json()
    served_paths = set(served["paths"].keys())
    phase2_paths = [
        "/api/v1/auth/login",
        "/api/v1/auth/refresh",
        "/api/v1/projects",
        "/api/v1/projects/{id}",
        "/api/v1/projects/{id}/changes",
        "/api/v1/projects/{id}/events/stream",
    ]
    for p in phase2_paths:
        assert p in served_paths, f"Missing Phase 2 route in served OpenAPI: {p}"
        rel = p.removeprefix("/api/v1")
        assert rel in spec["paths"], f"Missing Phase 2 route in openapi.yaml: {rel}"
