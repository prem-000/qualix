"""Pydantic v2 request and response schemas for the QAG Universal Agent Bridge."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import (
    EvidenceResult,
    EvidenceType,
    FileRef,
    FindingCategory,
    Severity,
    TaskStatus,
)


class BridgeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterAgentRequest(BridgeModel):
    agent_name: str = Field(min_length=1, max_length=128)
    environment: Literal["vscode", "antigravity", "cli", "other"] = "other"
    client_kind: Literal["mcp", "extension", "hook", "sdk"] = "mcp"
    leased_scope: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentSessionResponse(BridgeModel):
    id: str
    project_id: str
    user_id: str
    agent_name: str
    environment: str
    client_kind: str
    status: Literal["active", "idle", "closed", "expired"]
    current_task_id: str | None = None
    leased_scope: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime
    last_heartbeat_at: datetime
    ended_at: datetime | None = None


class AgentListResponse(BridgeModel):
    project_id: str
    sessions: list[AgentSessionResponse]
    total: int


class AgentHeartbeatRequest(BridgeModel):
    status: Literal["active", "idle"] = "active"
    current_task_id: str | None = None
    leased_scope: list[str] | None = None


class ScopeCheckRequest(BridgeModel):
    session_id: str | None = None
    paths: list[str] = Field(min_length=1, max_length=200)


class ScopeConflictItem(BridgeModel):
    path: str
    conflict_source: Literal["active_task", "agent_session"]
    conflicting_id: str
    conflicting_label: str
    overlapping_patterns: list[str] = Field(default_factory=list)


class ScopeCheckResponse(BridgeModel):
    project_id: str
    allowed: bool
    conflicts: list[ScopeConflictItem] = Field(default_factory=list)


class ClaimTaskRequest(BridgeModel):
    session_id: str = Field(min_length=1, max_length=128)
    leased_scope: list[str] | None = None


class ClaimTaskResponse(BridgeModel):
    project_id: str
    task_id: str
    task_status: TaskStatus
    attempt_id: str
    attempt: int
    session: AgentSessionResponse


class UpdateTaskStatusRequest(BridgeModel):
    session_id: str = Field(min_length=1, max_length=128)
    status: TaskStatus
    summary: str | None = Field(default=None, max_length=4000)
    blocked_reason: str | None = Field(default=None, max_length=2000)
    rework_reason: str | None = Field(default=None, max_length=2000)


class UpdateTaskStatusResponse(BridgeModel):
    project_id: str
    task_id: str
    previous_status: TaskStatus
    status: TaskStatus
    version: int


class SubmitEvidenceRequest(BridgeModel):
    session_id: str = Field(min_length=1, max_length=128)
    task_id: str = Field(min_length=1, max_length=128)
    attempt_id: str | None = None
    type: EvidenceType
    artifact_ref: str = Field(min_length=1, max_length=512)
    result: EvidenceResult
    tool: str | None = Field(default=None, max_length=128)
    summary: str | None = Field(default=None, max_length=4000)
    metadata: dict[str, Any] | None = None


class SubmitEvidenceResponse(BridgeModel):
    id: str
    project_id: str
    task_id: str
    attempt_id: str
    type: EvidenceType
    artifact_ref: str
    result: EvidenceResult
    created_at: datetime


class SubmitFindingRequest(BridgeModel):
    session_id: str = Field(min_length=1, max_length=128)
    task_id: str | None = None
    category: FindingCategory
    severity: Severity
    title: str | None = Field(default=None, max_length=256)
    message: str = Field(min_length=1, max_length=8000)
    tool: str | None = Field(default=None, max_length=128)
    rule_id: str | None = Field(default=None, max_length=256)
    evidence_id: str = Field(min_length=1, max_length=128)
    file_refs: list[FileRef] = Field(default_factory=list)
    reproducible: bool = False
    reproduction_steps: list[str] = Field(default_factory=list)
    certainty: Literal["verified_fact", "agent_reported_unverified", "inference"] = (
        "agent_reported_unverified"
    )


class SubmitFindingResponse(BridgeModel):
    id: str
    project_id: str
    task_id: str | None
    category: FindingCategory
    severity: Severity
    status: str
    evidence_id: str
    created_at: datetime


class RecordDecisionRequest(BridgeModel):
    session_id: str = Field(min_length=1, max_length=128)
    task_id: str | None = None
    kind: str = Field(min_length=1, max_length=64)
    rationale: str = Field(min_length=1, max_length=8000)
    evidence_refs: list[str] = Field(default_factory=list)


class RecordDecisionResponse(BridgeModel):
    id: str
    project_id: str
    task_id: str | None
    kind: str
    rationale: str
    evidence_refs: list[str]
    created_at: datetime


class ProjectContextBundleResponse(BridgeModel):
    project_id: str
    project_name: str
    repository_url: str | None = None
    plan_version: int
    plan_status: str
    current_phase: str
    context_sequence: int
    data_stale: bool
    next_eligible_task_ids: list[str] = Field(default_factory=list)
    tasks: list[dict[str, Any]] = Field(default_factory=list)
    requirements: list[dict[str, Any]] = Field(default_factory=list)
    open_findings: list[dict[str, Any]] = Field(default_factory=list)
    recent_changes: list[dict[str, Any]] = Field(default_factory=list)
    recent_decisions: list[dict[str, Any]] = Field(default_factory=list)
    recent_evidence: list[dict[str, Any]] = Field(default_factory=list)
    active_agent_sessions: list[AgentSessionResponse] = Field(default_factory=list)


class IdeModelDescriptor(BridgeModel):
    id: str = Field(min_length=1, max_length=256)
    name: str = Field(min_length=1, max_length=256)
    vendor: str = Field(min_length=1, max_length=128)
    family: str = Field(min_length=1, max_length=128)
    version: str = Field(default="", max_length=64)
    max_input_tokens: int = Field(default=0, ge=0)
    requires_user_consent: bool = True


class ReportIdeCapabilitiesRequest(BridgeModel):
    session_id: str | None = None
    host_kind: Literal["vscode_lm", "antigravity", "unsupported"]
    lm_api_available: bool
    chat_api_present: bool = False
    available: bool
    reason: str = Field(min_length=1, max_length=1000)
    models: list[IdeModelDescriptor] = Field(default_factory=list)


class ReportIdeCapabilitiesResponse(BridgeModel):
    project_id: str
    host_kind: str
    available: bool
    model_count: int
    recorded_at: datetime


class IdeProposedChange(BridgeModel):
    path: str = Field(min_length=1, max_length=1024)
    rationale: str = Field(min_length=1, max_length=2000)


class SubmitIdeAssistanceRequest(BridgeModel):
    session_id: str | None = None
    provider: str = Field(min_length=1, max_length=128)
    model: str = Field(min_length=1, max_length=256)
    status: Literal[
        "completed",
        "permission_denied",
        "rate_limited",
        "unavailable",
        "cancelled",
        "timed_out",
        "invalid_response",
        "error",
    ]
    summary: str = Field(min_length=1, max_length=4000)
    proposed_changes: list[IdeProposedChange] = Field(default_factory=list)
    verification_notes: list[str] = Field(default_factory=list)
    duration_ms: int = Field(default=0, ge=0)
    submit_for_verification: bool = False


class SubmitIdeAssistanceResponse(BridgeModel):
    project_id: str
    task_id: str
    evidence_id: str | None = None
    task_status: TaskStatus
    provider: str
    model: str
    recorded_at: datetime
