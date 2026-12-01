"""Local runtime bootstrap, readiness, and one-time dashboard authentication tests."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from apps.api.main import create_app


def test_local_runtime_bootstrap_status_and_single_use_dashboard_ticket(
    session_factory: sessionmaker[Session], monkeypatch
) -> None:
    monkeypatch.setenv("QAG_LOCAL_RUNTIME", "1")
    monkeypatch.setenv("QAG_LOCAL_BOOTSTRAP_KEY", "local-runtime-test-key-32-bytes-long")
    monkeypatch.setenv("QAG_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "local-runtime-test-jwt-secret-at-least-32-bytes")
    app = create_app(session_factory=session_factory)

    with TestClient(app) as client:
        status = client.get(
            "/api/v1/local/status",
            headers={"X-QAG-Runtime-Key": "local-runtime-test-key-32-bytes-long"},
        )
        assert status.status_code == 200
        assert status.json()["database"] == "ready"
        assert status.json()["orchestrator"] == "ready"
        assert "implementation" in status.json()["agents"]

        credentials = {
            "email": "local-profile@qag.invalid",
            "password": "generated-local-profile-password",
            "display_name": "Local QAG Profile",
        }
        headers = {"X-QAG-Runtime-Key": "local-runtime-test-key-32-bytes-long"}
        bootstrapped = client.post(
            "/api/v1/local/bootstrap",
            headers=headers,
            json=credentials,
        )
        assert bootstrapped.status_code == 200, bootstrapped.text
        assert bootstrapped.json()["access_token"]

        repeated_bootstrap = client.post(
            "/api/v1/local/bootstrap",
            headers=headers,
            json=credentials,
        )
        assert repeated_bootstrap.status_code == 200

        auth = {"Authorization": f"Bearer {bootstrapped.json()['access_token']}"}
        ticket_response = client.post(
            "/api/v1/local/dashboard/ticket",
            headers=auth,
            json={},
        )
        assert ticket_response.status_code == 200

        ticket = ticket_response.json()["code"]
        exchange = client.post(
            "/api/v1/local/dashboard/exchange",
            json={"code": ticket},
        )
        assert exchange.status_code == 200
        assert exchange.json()["access_token"]

        replay = client.post(
            "/api/v1/local/dashboard/exchange",
            json={"code": ticket},
        )
        assert replay.status_code == 401


def test_local_runtime_endpoints_are_disabled_by_default(
    session_factory: sessionmaker[Session], monkeypatch
) -> None:
    monkeypatch.delenv("QAG_LOCAL_RUNTIME", raising=False)
    app = create_app(session_factory=session_factory)

    with TestClient(app) as client:
        response = client.get(
            "/api/v1/local/status",
            headers={"X-QAG-Runtime-Key": "irrelevant"},
        )

    assert response.status_code == 404
