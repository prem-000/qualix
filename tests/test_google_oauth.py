"""Tests for backend Google OAuth flow, CSRF state, user provisioning, and JWT issuance."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from apps.api.authentication.google_oauth import create_oauth_state, verify_oauth_state
from apps.api.authentication.security import decode_and_verify_token, ensure_user
from core.project_state.models import UserORM


def test_google_oauth_state_roundtrip_and_invalid_state(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", "test-secret-with-at-least-32-characters-001")
    state = create_oauth_state(client="web", redirect_to="http://localhost:3000")
    decoded = verify_oauth_state(state)
    assert decoded["client"] == "web"
    assert decoded["redirect_to"] == "http://localhost:3000"

    from apps.api.errors import ApiHttpError

    with pytest.raises(ApiHttpError) as exc_info:
        verify_oauth_state("tampered.invalid.state")
    assert exc_info.value.status_code == 400
    assert exc_info.value.code == "validation_error"


def test_google_oauth_start_and_open_redirect_protection(
    api_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "super-secret-never-exposed")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/v1/auth/google/callback")

    # Open redirect must be rejected
    bad = api_client.get(
        "/api/v1/auth/google/start",
        params={"client": "web", "redirect_to": "https://evil.example.com/steal"},
        follow_redirects=False,
    )
    assert bad.status_code == 400
    assert bad.json()["code"] == "validation_error"

    # Valid start redirects to Google without leaking client_secret
    resp = api_client.get(
        "/api/v1/auth/google/start",
        params={"client": "web", "redirect_to": "http://localhost:3000"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    location = resp.headers["location"]
    assert location.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert "super-secret-never-exposed" not in location
    qs = parse_qs(urlparse(location).query)
    assert qs["scope"] == ["openid email profile"]
    assert qs["client_id"] == ["test-google-client-id"]
    assert "state" in qs


def test_google_oauth_callback_creates_user_and_exchanges_single_use_code(
    api_client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "super-secret-never-exposed")
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", "http://localhost:8000/api/v1/auth/google/callback")

    monkeypatch.setattr(
        "apps.api.authentication.routes.exchange_code_and_verify_google_identity",
        lambda _code: {
            "email": "new.google.user@example.com",
            "display_name": "Google Tester",
            "sub": "sub_123",
        },
    )

    state = create_oauth_state(client="web", redirect_to="http://localhost:3000")
    cb = api_client.get(
        "/api/v1/auth/google/callback",
        params={"code": "auth_code_1", "state": state},
        follow_redirects=False,
    )
    assert cb.status_code == 302
    redirect_qs = parse_qs(urlparse(cb.headers["location"]).query)
    assert "oauth_code" in redirect_qs
    handoff_code = redirect_qs["oauth_code"][0]

    # Exchange once -> returns QUALIX tokens
    ex = api_client.post("/api/v1/auth/google/exchange", json={"code": handoff_code})
    assert ex.status_code == 200, ex.text
    ex_data = ex.json()
    assert ex_data["token_type"] == "Bearer"
    assert ex_data["user"]["email"] == "new.google.user@example.com"

    # Single-use: second exchange must fail
    ex2 = api_client.post("/api/v1/auth/google/exchange", json={"code": handoff_code})
    assert ex2.status_code == 401

    # Issued token authenticates API requests; unauthenticated still 401
    assert api_client.get("/api/v1/projects").status_code == 401
    authed = api_client.get(
        "/api/v1/projects",
        headers={"Authorization": f"Bearer {ex_data['access_token']}"},
    )
    assert authed.status_code == 200

    with session_factory() as session:
        user = session.execute(
            select(UserORM).where(UserORM.email == "new.google.user@example.com")
        ).scalar_one_or_none()
        assert user is not None
        assert user.display_name == "Google Tester"


def test_google_oauth_existing_user_and_error_paths(
    api_client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-google-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "super-secret-never-exposed")

    with session_factory() as session:
        existing = ensure_user(
            session,
            user_id="user_existing_1",
            email="existing@example.com",
            password="LocalPassword123!",
            display_name="Existing User",
        )
        session.commit()
        existing_id = existing.id

    monkeypatch.setattr(
        "apps.api.authentication.routes.exchange_code_and_verify_google_identity",
        lambda _code: {
            "email": "existing@example.com",
            "display_name": "Existing User",
            "sub": "sub_existing",
        },
    )

    state = create_oauth_state(client="vscode_extension", redirect_to="http://127.0.0.1:43210/callback")
    cb = api_client.get(
        "/api/v1/auth/google/callback",
        params={"code": "auth_code_existing", "state": state},
        follow_redirects=False,
    )
    assert cb.status_code == 302
    handoff = parse_qs(urlparse(cb.headers["location"]).query)["oauth_code"][0]
    ex = api_client.post("/api/v1/auth/google/exchange", json={"code": handoff})
    assert ex.status_code == 200
    assert ex.json()["user"]["id"] == existing_id

    # Denied consent
    denied = api_client.get(
        "/api/v1/auth/google/callback",
        params={"error": "access_denied", "state": state},
        follow_redirects=False,
    )
    assert denied.status_code == 302
    assert parse_qs(urlparse(denied.headers["location"]).query)["oauth_error"] == ["access_denied"]

    # Failed Google token verification
    from apps.api.errors import ApiHttpError

    def _fail_verify(_code: str) -> dict[str, object]:
        raise ApiHttpError(status_code=401, code="authentication_required", message="Bad token")

    monkeypatch.setattr(
        "apps.api.authentication.routes.exchange_code_and_verify_google_identity",
        _fail_verify,
    )
    failed = api_client.get(
        "/api/v1/auth/google/callback",
        params={"code": "bad_code", "state": state},
        follow_redirects=False,
    )
    assert failed.status_code == 302
    assert parse_qs(urlparse(failed.headers["location"]).query)["oauth_error"] == ["authentication_required"]


def test_web_and_extension_google_oauth_share_user_and_project_access(
    api_client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("JWT_SECRET", "test-secret-with-at-least-32-characters-002")
    current_identity = {
        "email": "shared.google.user@example.com",
        "display_name": "Shared Google User",
        "sub": "google-sub-shared",
    }
    monkeypatch.setattr(
        "apps.api.authentication.routes.exchange_code_and_verify_google_identity",
        lambda _code: current_identity,
    )

    def sign_in(client_kind: str, port: int) -> dict[str, object]:
        state = create_oauth_state(
            client=client_kind,
            redirect_to=f"http://127.0.0.1:{port}/callback",
        )
        callback = api_client.get(
            "/api/v1/auth/google/callback",
            params={"code": f"google-code-{client_kind}", "state": state},
            follow_redirects=False,
        )
        assert callback.status_code == 302
        handoff_code = parse_qs(urlparse(callback.headers["location"]).query)["oauth_code"][0]
        exchange = api_client.post(
            "/api/v1/auth/google/exchange",
            json={"code": handoff_code},
        )
        assert exchange.status_code == 200
        return exchange.json()

    web_session = sign_in("web", 3000)
    extension_session = sign_in("vscode_extension", 43210)

    # Compare canonical QUALIX IDs and JWT subjects, not just Google email addresses.
    assert web_session["user"]["id"] == extension_session["user"]["id"]
    with session_factory() as session:
        web_claims = decode_and_verify_token(session, web_session["access_token"])
        extension_claims = decode_and_verify_token(session, extension_session["access_token"])
    assert web_claims["sub"] == extension_claims["sub"] == web_session["user"]["id"]

    project = api_client.post(
        "/api/v1/projects",
        headers={
            "Authorization": f"Bearer {web_session['access_token']}",
            "Idempotency-Key": "shared-google-project-create",
        },
        json={"name": "Shared Google Project"},
    )
    assert project.status_code == 201
    project_id = project.json()["project"]["id"]

    submitted_plan = api_client.post(
        f"/api/v1/projects/{project_id}/plan",
        headers={
            "Authorization": f"Bearer {web_session['access_token']}",
            "Idempotency-Key": "shared-google-task-create",
        },
        json={
            "mode": "submit",
            "summary": "Task shared across clients",
            "tasks": [
                {
                    "id": "TASK-SHARED",
                    "project_id": project_id,
                    "name": "Shared task",
                    "status": "Planned",
                    "priority": "medium",
                    "owner": "implementation",
                    "scope": ["src/**"],
                    "acceptance_criteria": ["Task is visible to both clients"],
                    "depends_on": [],
                    "version": 1,
                }
            ],
        },
    )
    assert submitted_plan.status_code == 200, submitted_plan.text

    extension_headers = {"Authorization": f"Bearer {extension_session['access_token']}"}
    visible_projects = api_client.get("/api/v1/projects", headers=extension_headers)
    assert project_id in {p["id"] for p in visible_projects.json()["projects"]}
    extension_tasks = api_client.get(
        f"/api/v1/projects/{project_id}/tasks",
        headers=extension_headers,
    )
    assert extension_tasks.status_code == 200
    assert "TASK-SHARED" in {task["id"] for task in extension_tasks.json()["tasks"]}
    extension_events = api_client.get(
        f"/api/v1/projects/{project_id}/events",
        headers=extension_headers,
    )
    assert extension_events.status_code == 200
    assert any(
        event["task_id"] == "TASK-SHARED" and event["type"] == "task.status_changed"
        for event in extension_events.json()["events"]
    )

    current_identity = {
        "email": "dev2@example.com",
        "display_name": "Other User",
        "sub": "google-sub-other",
    }
    other_session = sign_in("web", 3001)
    other_headers = {"Authorization": f"Bearer {other_session['access_token']}"}
    assert api_client.get(
        f"/api/v1/projects/{project_id}/tasks",
        headers=other_headers,
    ).status_code == 403
    assert api_client.get(
        f"/api/v1/projects/{project_id}/events",
        headers=other_headers,
    ).status_code == 403
