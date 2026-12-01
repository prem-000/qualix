"""Pytest fixtures for Phase 2 API tests."""

from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from apps.api.authentication.security import ensure_user
from apps.api.main import create_app
from core.project_state.database import create_session_factory
from core.project_state.models import Base


@pytest.fixture()
def db_engine() -> Generator[Engine, None, None]:
    """Fresh in-memory SQLite engine with StaticPool for cross-thread TestClient use."""
    from sqlalchemy import create_engine, event

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection: object, _connection_record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def session_factory(db_engine: Engine) -> sessionmaker[Session]:
    """Session factory with post-commit EventBroadcaster hooks."""
    return create_session_factory(db_engine)


@pytest.fixture()
def app(session_factory: sessionmaker[Session]) -> FastAPI:
    """FastAPI application configured with the test session factory."""
    return create_app(session_factory=session_factory)


@pytest.fixture()
def client(app: FastAPI) -> TestClient:
    """TestClient bound to the test FastAPI app."""
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture()
def auth_headers(client: TestClient, session_factory: sessionmaker[Session]) -> dict[str, str]:
    """Seed a primary test user, log in, and return Bearer auth headers."""
    with session_factory() as session:
        ensure_user(
            session,
            user_id="user_test_owner",
            email="owner@qag.dev",
            password="OwnerPassword123!",
            display_name="Test Owner",
        )
        session.commit()

    resp = client.post(
        "/api/v1/auth/login",
        json={
            "email": "owner@qag.dev",
            "password": "OwnerPassword123!",
            "client": "vscode_extension",
        },
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def other_user_headers(
    client: TestClient, session_factory: sessionmaker[Session]
) -> dict[str, str]:
    """Seed a second user with no project memberships and return Bearer auth headers."""
    with session_factory() as session:
        ensure_user(
            session,
            user_id="user_test_other",
            email="other@qag.dev",
            password="OtherPassword123!",
            display_name="Other User",
        )
        session.commit()

    resp = client.post(
        "/api/v1/auth/login",
        json={
            "email": "other@qag.dev",
            "password": "OtherPassword123!",
            "client": "vscode_extension",
        },
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def project_id(client: TestClient, auth_headers: dict[str, str]) -> str:
    """Create a test project and return its ID."""
    resp = client.post(
        "/api/v1/projects",
        json={
            "name": "Phase 2 Test Project",
            "repository_url": "https://github.com/qag/test-repo",
            "requirement_texts": [
                {"text": "Support offline sync", "source": "spec"},
            ],
        },
        headers={**auth_headers, "Idempotency-Key": f"idem-proj-{uuid.uuid4().hex[:12]}"},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["project"]["id"])
