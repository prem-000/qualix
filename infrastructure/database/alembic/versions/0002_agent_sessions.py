"""Add agent_sessions table for Universal Agent Bridge.

Revision ID: 0002_agent_sessions
Revises: 0001_initial_schema
Create Date: 2026-11-30 00:00:00
"""

from __future__ import annotations

from alembic import op

from core.project_state.models import AgentSessionORM

revision = "0002_agent_sessions"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    AgentSessionORM.__table__.create(bind=bind, checkfirst=True)  # type: ignore[attr-defined]


def downgrade() -> None:
    bind = op.get_bind()
    AgentSessionORM.__table__.drop(bind=bind, checkfirst=True)  # type: ignore[attr-defined]
