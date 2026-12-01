"""Initial QAG schema: 12 ER entities plus plan revisions, model usage, idempotency, and auth.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-11-28 00:00:00
"""

from __future__ import annotations

from alembic import op

from core.project_state.models import Base

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
