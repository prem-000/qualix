"""SQLAlchemy ORM models for the 12 QAG ER entities and governance tables."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    column,
    or_,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql.functions import FunctionElement


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


JSONType = JSON().with_variant(JSONB(), "postgresql")


class json_array_len(FunctionElement):  # noqa: N801
    """Cross-dialect JSON array length SQL function (SQLite + PostgreSQL)."""

    type = Integer()
    inherit_cache = True


@compiles(json_array_len, "sqlite")
def _compile_json_array_len_sqlite(element: json_array_len, compiler: Any, **kw: Any) -> str:
    return f"json_array_length({compiler.process(element.clauses, **kw)})"


@compiles(json_array_len, "postgresql")
def _compile_json_array_len_pg(element: json_array_len, compiler: Any, **kw: Any) -> str:
    return f"jsonb_array_length({compiler.process(element.clauses, **kw)})"


class Base(DeclarativeBase):
    """Declarative base for QAG database models."""


class UserORM(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProjectORM(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    owner: Mapped[str] = mapped_column(String(128), nullable=False)
    settings_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    current_phase: Mapped[str] = mapped_column(String(64), nullable=False, default="decision_engine")
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    plan_status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    repository_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        CheckConstraint("plan_version >= 1", name="ck_project_plan_version_ge_1"),
    )


class ProjectMembershipORM(Base):
    __tablename__ = "project_memberships"

    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="owner")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RevokedTokenORM(Base):
    __tablename__ = "revoked_tokens"

    jti: Mapped[str] = mapped_column(String(128), primary_key=True)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RequirementORM(Base):
    __tablename__ = "requirements"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="draft")


class TaskORM(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    phase: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Planned", index=True)
    priority: Mapped[str] = mapped_column(String(32), nullable=False, default="medium")
    owner: Mapped[str] = mapped_column(String(128), nullable=False)
    scope_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    acceptance_criteria_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    requirement_refs_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    evidence_refs_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    evidence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_transition_actor: Mapped[str | None] = mapped_column(String(128), nullable=True)
    current_attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rework_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rework_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    blocked_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_task_version_ge_1"),
        CheckConstraint("rework_count >= 0", name="ck_task_rework_ge_0"),
        CheckConstraint(
            "status != 'Verified' OR evidence_count >= 1",
            name="ck_task_verified_requires_evidence_count",
        ),
        CheckConstraint(
            "status != 'Verified' OR last_transition_actor = 'verification-engine'",
            name="ck_task_verified_requires_verifier",
        ),
        CheckConstraint(
            or_(
                column("status") != "Verified",
                json_array_len(column("evidence_refs_json")) >= 1,
            ),
            name="ck_task_verified_requires_evidence_json",
        ),
    )


class TaskDependencyORM(Base):
    __tablename__ = "task_dependencies"

    task_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    depends_on_task_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )

    __table_args__ = (
        CheckConstraint("task_id != depends_on_task_id", name="ck_no_self_dependency"),
    )


class AttemptORM(Base):
    __tablename__ = "attempts"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt: Mapped[int] = mapped_column(Integer, nullable=False)
    agent: Mapped[str] = mapped_column(String(64), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, default="in_progress")
    tool_calls_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    evidence_refs_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        UniqueConstraint("task_id", "attempt", name="uq_attempt_task_num"),
        CheckConstraint("attempt >= 1", name="ck_attempt_ge_1"),
        CheckConstraint("tool_calls_used >= 0", name="ck_attempt_tool_calls_ge_0"),
    )


class EvidenceORM(Base):
    __tablename__ = "evidence"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("attempts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    result: Mapped[str] = mapped_column(String(32), nullable=False)
    tool: Mapped[str | None] = mapped_column(String(128), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_by_auditor: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    metadata_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class FindingORM(Base):
    __tablename__ = "findings"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    title: Mapped[str | None] = mapped_column(String(256), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    tool: Mapped[str | None] = mapped_column(String(128), nullable=True)
    agent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    rule_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    evidence_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("evidence.id", ondelete="RESTRICT"), nullable=False
    )
    evidence_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    file_refs_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    reproducible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    reproduction_steps_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    proposed_fix_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    certainty: Mapped[str] = mapped_column(String(64), nullable=False)
    verified_by_auditor: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ChangeRecordORM(Base):
    __tablename__ = "change_records"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    previous_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    change_type: Mapped[str] = mapped_column(String(32), nullable=False)
    association_evidence: Mapped[str | None] = mapped_column(String(64), nullable=True, default="unassigned")
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="workspace_monitor")
    diff_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    branch: Mapped[str | None] = mapped_column(String(256), nullable=True)
    commit_sha: Mapped[str | None] = mapped_column(String(40), nullable=True)
    conflict_detected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DecisionORM(Base):
    __tablename__ = "decisions"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_refs_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApprovalORM(Base):
    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    subject_ref: Mapped[str] = mapped_column(String(512), nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False, default="apply_patch")
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EventORM(Base):
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    task_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sequence: Mapped[int] = mapped_column(BigInteger, nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        UniqueConstraint("project_id", "sequence", name="uq_events_project_sequence"),
        CheckConstraint("sequence >= 1", name="ck_event_sequence_ge_1"),
    )


class AuditLogORM(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    actor_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    target: Mapped[str] = mapped_column(String(512), nullable=False)
    details_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PlanRevisionORM(Base):
    __tablename__ = "plan_revisions"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    revision_kind: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    affected_task_ids_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    decision_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        UniqueConstraint("project_id", "plan_version", name="uq_plan_revision_version"),
        CheckConstraint("plan_version >= 1", name="ck_plan_revision_version_ge_1"),
    )


class ModelUsageLogORM(Base):
    __tablename__ = "model_usage_logs"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    task_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    purpose: Mapped[str] = mapped_column(String(128), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    success: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IdempotencyRecordORM(Base):
    __tablename__ = "idempotency_records"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    path: Mapped[str] = mapped_column(String(512), nullable=False)
    project_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (
        UniqueConstraint("idempotency_key", "method", "path", name="uq_idempotency_key_route"),
    )


class AgentSessionORM(Base):
    """Persistent session and scope lease for an external coding agent."""

    __tablename__ = "agent_sessions"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    agent_name: Mapped[str] = mapped_column(String(128), nullable=False)
    environment: Mapped[str] = mapped_column(String(64), nullable=False)
    client_kind: Mapped[str] = mapped_column(String(64), nullable=False, default="mcp")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active", index=True)
    current_task_id: Mapped[str | None] = mapped_column(
        String(128), ForeignKey("tasks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    leased_scope_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PhaseReassessmentORM(Base):
    """Auditable project phase & plan reassessment proposal with approval state."""

    __tablename__ = "phase_reassessments"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    base_plan_version: Mapped[int] = mapped_column(Integer, nullable=False)
    applied_plan_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending_approval", index=True
    )
    responsible_agent: Mapped[str] = mapped_column(
        String(128), nullable=False, default="phase-assessment-engine"
    )
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    uncertainties_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    observed_state_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    inconsistencies_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    proposed_changes_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, nullable=False, default=list
    )
    original_plan_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    proposed_plan_json: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False)
    decision_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
