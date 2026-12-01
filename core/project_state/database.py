"""SQLAlchemy engine and session management supporting PostgreSQL and SQLite."""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_DATABASE_URL = "sqlite+pysqlite:///./qag_dev.db"


def get_database_url() -> str:
    """Read DATABASE_URL from environment with SQLite local default."""
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create a configured SQLAlchemy Engine for SQLite or PostgreSQL."""
    url = database_url or get_database_url()
    connect_args: dict[str, object] = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    engine = create_engine(url, future=True, pool_pre_ping=True, connect_args=connect_args)

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection: object, _connection_record: object) -> None:
            cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a sessionmaker bound to `engine` with post-commit event fan-out."""
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    @event.listens_for(factory, "after_commit")
    def _publish_committed_events(session: Session) -> None:
        pending = session.info.pop("_pending_events", [])
        if pending:
            from core.project_state.event_log import get_broadcaster

            broadcaster = get_broadcaster()
            for project_id, envelope in pending:
                broadcaster.publish(project_id, envelope)

    @event.listens_for(factory, "after_rollback")
    def _clear_rolled_back_events(session: Session) -> None:
        session.info.pop("_pending_events", None)

    return factory


_ENGINE: Engine | None = None
_SESSION_FACTORY: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """Return lazily initialized process-wide SQLAlchemy engine."""
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = create_db_engine()
    return _ENGINE


def get_session_factory() -> sessionmaker[Session]:
    """Return lazily initialized process-wide session factory."""
    global _SESSION_FACTORY
    if _SESSION_FACTORY is None:
        _SESSION_FACTORY = create_session_factory(get_engine())
    return _SESSION_FACTORY


def reset_database_globals(database_url: str | None = None) -> Engine:
    """Rebind global engine/session factory (useful in tests or configuration changes)."""
    global _ENGINE, _SESSION_FACTORY
    if _ENGINE is not None:
        _ENGINE.dispose()
    _ENGINE = create_db_engine(database_url)
    _SESSION_FACTORY = create_session_factory(_ENGINE)
    return _ENGINE


@contextmanager
def session_scope(factory: sessionmaker[Session] | None = None) -> Generator[Session, None, None]:
    """Provide a transactional scope around a series of operations."""
    sf = factory or get_session_factory()
    session = sf()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
