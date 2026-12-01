"""Add phase_reassessments table for M4 Intelligent Project Phase Reassessment.

Revision ID: 0003_phase_reassessments
Revises: 0002_agent_sessions
Create Date: 2026-12-01 00:00:00
"""

from __future__ import annotations

from alembic import op

from core.project_state.models import PhaseReassessmentORM

revision = "0003_phase_reassessments"
down_revision = "0002_agent_sessions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    PhaseReassessmentORM.__table__.create(bind=bind, checkfirst=True)  # type: ignore[attr-defined]


def downgrade() -> None:
    bind = op.get_bind()
    PhaseReassessmentORM.__table__.drop(bind=bind, checkfirst=True)  # type: ignore[attr-defined]
