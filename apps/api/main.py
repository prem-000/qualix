"""FastAPI application factory for QAG Backend API v1."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session, sessionmaker

from apps.api.authentication.routes import router as auth_router
from apps.api.local_runtime import router as local_runtime_router
from apps.api.bridge.mcp_http import router as mcp_http_router
from apps.api.bridge.routes import router as bridge_router
from apps.api.chat.routes import router as chat_router
from apps.api.errors import RequestContextMiddleware, register_exception_handlers
from apps.api.events.routes import router as events_router
from apps.api.projects.routes import router as projects_router
from apps.api.routes.decision_engine import router as decision_engine_router
from apps.api.routes.reassessment import router as reassessment_router
from apps.api.synchronization.routes import router as sync_router
from core.project_state.database import get_session_factory


def _load_root_dotenv() -> None:
    """Load local .env defaults without overriding explicit process env vars."""
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def create_app(session_factory: sessionmaker[Session] | None = None) -> FastAPI:
    """Create and configure the FastAPI application serving /api/v1."""
    _load_root_dotenv()
    app = FastAPI(
        title="Quality Assurance Guardian (QAG) Backend API",
        version="1.0.0",
    )
    app.state.session_factory = session_factory or get_session_factory()
    app.state.central_decision_engine = None
    app.state.registered_agent_ids = ()
    if os.environ.get("QAG_LOCAL_RUNTIME") == "1":
        from core.orchestrator.engine import CentralDecisionEngine
        from core.orchestrator.execution import builtin_agent_ids

        app.state.central_decision_engine = CentralDecisionEngine()
        app.state.registered_agent_ids = builtin_agent_ids()

    cors_origins = [
        origin.strip()
        for origin in os.environ.get(
            "CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"
        ).split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)

    v1 = APIRouter(prefix="/api/v1")
    v1.include_router(auth_router)
    v1.include_router(local_runtime_router)
    v1.include_router(projects_router)
    v1.include_router(sync_router)
    v1.include_router(decision_engine_router)
    v1.include_router(chat_router)
    v1.include_router(events_router)
    v1.include_router(bridge_router)
    v1.include_router(reassessment_router)
    v1.include_router(mcp_http_router)
    app.include_router(v1)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    dashboard_dir = os.environ.get("QAG_DASHBOARD_DIR")
    if dashboard_dir:
        app.mount(
            "/dashboard",
            StaticFiles(directory=dashboard_dir, html=True),
            name="qag-dashboard",
        )

    return app


app = create_app()
