"""Shared pytest fixtures using isolated temporary SQLite databases."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from apps.api.authentication.security import ensure_user
from apps.api.main import create_app
from core.project_state.database import create_db_engine, create_session_factory
from core.project_state.models import Base


@pytest.fixture()
def session_factory(tmp_path: Path) -> Generator[sessionmaker[Session], None, None]:
    db_file = tmp_path / "test_qag.db"
    engine = create_db_engine(f"sqlite+pysqlite:///{db_file}")
    Base.metadata.create_all(bind=engine)
    factory = create_session_factory(engine)
    try:
        yield factory
    finally:
        engine.dispose()


@pytest.fixture()
def db_session(session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@pytest.fixture()
def api_client(session_factory: sessionmaker[Session]) -> Generator[TestClient, None, None]:
    with session_factory() as s:
        ensure_user(
            s,
            user_id="user_dev1",
            email="dev1@example.com",
            password="password1234",
            display_name="Developer One",
        )
        ensure_user(
            s,
            user_id="user_dev2",
            email="dev2@example.com",
            password="password1234",
            display_name="Developer Two",
        )
        s.commit()

    app = create_app(session_factory=session_factory)
    with TestClient(app) as client:
        yield client


def auth_headers(client: TestClient, email: str = "dev1@example.com") -> dict[str, str]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "password1234", "client": "vscode_extension"},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
