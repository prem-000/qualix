"""Shared Phase 4 contract helpers bridging generated Pydantic models and SchemaRegistry."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from core.contracts.schema_validator import SchemaValidationError, get_schema_registry

ENTITY_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"


class ApprovalActionType(StrEnum):
    APPLY_PATCH = "apply_patch"
    RUN_COMMAND = "run_command"
    INSTALL_DEPENDENCIES = "install_dependencies"
    NETWORK_ACCESS = "network_access"
    PLAN_APPROVAL = "plan_approval"
    PLAN_REWORK = "plan_rework"
    MODEL_CONSENT_GRANTED = "model_consent_granted"
    OTHER = "other"


class AgentStatus(StrEnum):
    COMPLETED_UNVERIFIED = "completed_unverified"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"
    CONFLICT_DETECTED = "conflict_detected"


class ChangeSource(StrEnum):
    WORKSPACE_MONITOR = "workspace_monitor"
    GIT_MONITOR = "git_monitor"
    AGENT_SANDBOX = "agent_sandbox"


class AssociationEvidence(StrEnum):
    TASK_SCOPE = "task_scope"
    BRANCH_NAME = "branch_name"
    DEVELOPER_SELECTED = "developer_selected"
    AGENT_ATTEMPT = "agent_attempt"
    UNASSIGNED = "unassigned"


class DecisionKind(StrEnum):
    PLAN_CREATED = "plan_created"
    PLAN_REVISED = "plan_revised"
    PLAN_APPROVED = "plan_approved"
    NEXT_TASK_SELECTED = "next_task_selected"
    TASK_ASSIGNED = "task_assigned"
    VERIFICATION_PASSED = "verification_passed"
    REWORK_TRIGGERED = "rework_triggered"
    ATTEMPT_RETRY = "attempt_retry"
    PROVIDER_SELECTED = "provider_selected"
    CONFLICT_RECONCILIATION = "conflict_reconciliation"
    ESCALATION = "escalation"


class RequirementStatus(StrEnum):
    DRAFT = "draft"
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    VERIFIED = "verified"
    DEFERRED = "deferred"


def utc_now() -> datetime:
    """Return timezone-aware UTC datetime."""
    return datetime.now(UTC)


def utc_now_iso() -> str:
    """Return an RFC 3339 UTC timestamp string."""
    return utc_now().isoformat().replace("+00:00", "Z")


def new_entity_id(prefix: str) -> str:
    """Generate a unique contract-valid EntityId with a readable prefix."""
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def dump_for_schema(
    model: BaseModel,
    *,
    preserve_null_keys: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Serialize a Pydantic contract model for Draft 2020-12 JSON Schema validation."""
    out = model.model_dump(mode="json", exclude_none=True)
    if preserve_null_keys:
        full = model.model_dump(mode="json")
        for key in preserve_null_keys:
            if key in full and full[key] is None:
                out[key] = None
    return out


def validate_inline_schema(schema: dict[str, Any], instance: Any) -> None:
    """Validate an instance against an inline JSON Schema dict via SchemaRegistry."""
    reg = get_schema_registry()
    errors = reg._validate_node(instance, schema, Path("inline.schema.json"), schema, "$")
    if errors:
        raise SchemaValidationError(
            f"Inline schema validation failed: {'; '.join(errors[:5])}",
            errors=errors,
        )
