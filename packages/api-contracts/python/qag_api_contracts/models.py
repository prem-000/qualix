# DO NOT EDIT BY HAND. Generated from packages/ JSON Schemas & OpenAPI via scripts/codegen.py.

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import AfterValidator, EmailStr, Field, model_validator
from qag_shared_types.models import (
    Approval,
    ApprovalDecision,
    Attempt,
    CertaintyLabel,
    ChangeRecord,
    Decision,
    EntityId,
    Evidence,
    FileChangeType,
    Finding,
    PlanRevision,
    Project,
    ProjectPhase,
    ProjectSettings,
    QagBaseModel,
    RelativePath,
    SchemaVersion,
    Task,
    TaskDependency,
    TaskStatus,
    Timestamp,
    TypedRef,
    _ensure_unique,
)
from qag_event_schemas.models import ProjectEvent


class ErrorCode(StrEnum):
    VALIDATION_ERROR = 'validation_error'
    AUTHENTICATION_REQUIRED = 'authentication_required'
    INVALID_CREDENTIALS = 'invalid_credentials'
    TOKEN_EXPIRED = 'token_expired'
    FORBIDDEN = 'forbidden'
    PROJECT_NOT_FOUND = 'project_not_found'
    TASK_NOT_FOUND = 'task_not_found'
    RESOURCE_NOT_FOUND = 'resource_not_found'
    CONFLICT = 'conflict'
    INVALID_STATE_TRANSITION = 'invalid_state_transition'
    IDEMPOTENCY_MISMATCH = 'idempotency_mismatch'
    RATE_LIMITED = 'rate_limited'
    INTERNAL_ERROR = 'internal_error'


class ErrorDetail(QagBaseModel):
    field: Annotated[str, Field(min_length=1, max_length=256)]
    reason: Annotated[str, Field(min_length=1, max_length=1000)]

class ErrorResponse(QagBaseModel):
    """Standard typed error payload returned by all backend HTTP endpoints."""

    code: ErrorCode
    message: Annotated[str, Field(min_length=1, max_length=2000)]
    details: list[ErrorDetail] = Field(default_factory=list)
    request_id: Annotated[str, Field(min_length=1, max_length=128)]
    timestamp: Timestamp


class LoginRequest(QagBaseModel):
    email: Annotated[EmailStr, Field(max_length=254)]
    password: Annotated[str, Field(min_length=8, max_length=256)]
    client: Literal['vscode_extension', 'web', 'cli'] = 'vscode_extension'


class RefreshRequest(QagBaseModel):
    refresh_token: Annotated[str, Field(min_length=16, max_length=2048)]


class TokenResponse(QagBaseModel):
    access_token: Annotated[str, Field(min_length=16)]
    refresh_token: Annotated[str, Field(min_length=16)]
    token_type: Literal['Bearer']
    expires_in: Annotated[int, Field(ge=60)]
    scope: list[Annotated[str, Field(min_length=1)]] | None = None


class RequirementInput(QagBaseModel):
    text: Annotated[str, Field(min_length=1, max_length=4000)]
    source: Annotated[str, Field(min_length=1, max_length=512)]

class RegisterProjectRequest(QagBaseModel):
    id: EntityId | None = None
    name: Annotated[str, Field(min_length=1, max_length=200)]
    repository_url: Annotated[str, Field(max_length=512)] | None = None
    requirement_texts: list[RequirementInput] = Field(default_factory=list)
    settings: ProjectSettings | None = None


class TaskCountsByStatus(QagBaseModel):
    Planned: Annotated[int, Field(ge=0)]
    Ready: Annotated[int, Field(ge=0)]
    Assigned: Annotated[int, Field(ge=0)]
    InProgress: Annotated[int, Field(ge=0)]
    Verification: Annotated[int, Field(ge=0)]
    Verified: Annotated[int, Field(ge=0)]
    Rework: Annotated[int, Field(ge=0)]
    Blocked: Annotated[int, Field(ge=0)]


class ProjectSummaryResponse(QagBaseModel):
    project: Project
    task_counts: TaskCountsByStatus
    open_findings_count: Annotated[int, Field(ge=0)]
    pending_approvals_count: Annotated[int, Field(ge=0)] = 0
    last_sequence: Annotated[int, Field(ge=0)]
    last_sync_at: datetime | None = None


class SyncChangeItem(QagBaseModel):
    path: RelativePath
    previous_path: Annotated[str, Field(pattern='^(?![A-Za-z]:)(?![/\\\\])(?!.*(^|[/\\\\])\\.\\.($|[/\\\\]))[^\\x00]+$')] | None = None
    change_type: FileChangeType
    suggested_task_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None = None
    association_evidence: Literal['task_scope', 'branch_name', 'developer_selected', 'unassigned'] | None = 'unassigned'
    diff_summary: Annotated[str, Field(max_length=4000)] | None = None
    detected_at: Timestamp


class SyncChangesRequest(QagBaseModel):
    batch_id: EntityId
    source: Literal['workspace_monitor', 'git_monitor']
    branch: Annotated[str, Field(max_length=256)] | None = None
    commit_sha: Annotated[str, Field(pattern='^[a-f0-9]{7,40}$')] | None = None
    detected_doc_paths: list[RelativePath] = Field(default_factory=list)
    changes: Annotated[list[SyncChangeItem], Field(min_length=1, max_length=500)]


class ChangeConflict(QagBaseModel):
    path: RelativePath
    conflicting_task_ids: list[EntityId]
    reason: Annotated[str, Field(max_length=1000)]

class SyncChangesResponse(QagBaseModel):
    batch_id: EntityId
    idempotent_replay: bool
    accepted_count: Annotated[int, Field(ge=0)]
    records: list[ChangeRecord]
    conflicts: list[ChangeConflict]


class MasterPlanResponse(QagBaseModel):
    """Authoritative project master plan and dependency graph returned by GET /projects/{id}/plan."""

    schema_version: SchemaVersion = 1
    project_id: EntityId
    plan_version: Annotated[int, Field(ge=1)]
    plan_status: Literal['draft', 'pending_approval', 'active', 'rework_requested'] = 'active'
    current_phase: ProjectPhase
    tasks: list[Task]
    dependencies: list[TaskDependency]
    next_eligible_task_ids: Annotated[list[EntityId], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})]
    recent_decisions: list[Decision] = Field(default_factory=list)
    revisions: list[PlanRevision] = Field(default_factory=list)
    updated_at: Timestamp


class TaskDetailResponse(QagBaseModel):
    """Task detail payload returned by GET /projects/{id}/tasks/{task_id}, including attempts, evidence, findings, and approvals."""

    schema_version: SchemaVersion = 1
    task: Task
    dependencies: list[EntityId]
    dependents: list[EntityId]
    attempts: list[Attempt]
    evidence: list[Evidence]
    findings: list[Finding]
    linked_changes: list[ChangeRecord]
    approvals: list[Approval]
    decisions: list[Decision] = Field(default_factory=list)


class FindingsListResponse(QagBaseModel):
    """Paginated quality, security, accessibility, runtime, architecture, and visual findings for GET /projects/{id}/findings."""

    schema_version: SchemaVersion = 1
    project_id: EntityId
    findings: list[Finding]
    total: Annotated[int, Field(ge=0)]
    next_cursor: str | None = None


class RecordApprovalRequest(QagBaseModel):
    subject_ref: TypedRef
    action_type: Literal['apply_patch', 'run_command', 'install_dependencies', 'network_access', 'plan_approval', 'plan_rework', 'model_consent_granted', 'other'] = 'apply_patch'
    decision: ApprovalDecision
    comment: Annotated[str, Field(max_length=2000)] | None = None
    expected_task_version: Annotated[int, Field(ge=1)] | None = None


class ApprovalResponse(QagBaseModel):
    approval: Approval
    idempotent_replay: bool
    resulting_task_status: TaskStatus | None


class ChatRequest(QagBaseModel):
    question: Annotated[str, Field(min_length=1, max_length=4000)]
    conversation_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None = None
    focus_task_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None = None


class ChatCitation(QagBaseModel):
    record_ref: TypedRef
    record_type: Literal['task', 'change', 'finding', 'evidence', 'decision', 'requirement', 'plan', 'approval']
    summary: Annotated[str, Field(min_length=1, max_length=500)]


class GroundedSegment(QagBaseModel):
    text: Annotated[str, Field(min_length=1, max_length=4000)]
    certainty: CertaintyLabel
    record_refs: list[TypedRef]

    @model_validator(mode="after")
    def _validate_verified_fact_has_refs(self) -> GroundedSegment:
        if self.certainty == CertaintyLabel.VERIFIED_FACT and not self.record_refs:
            raise ValueError("verified_fact segment requires at least one record_ref")
        return self


class ChatResponse(QagBaseModel):
    schema_version: SchemaVersion = 1
    answer_id: EntityId
    project_id: EntityId
    conversation_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None = None
    answer: Annotated[str, Field(min_length=1, max_length=16000)]
    segments: Annotated[list[GroundedSegment], Field(min_length=1)]
    citations: list[ChatCitation]
    grounded_at: Timestamp
    context_sequence: Annotated[int, Field(ge=0)] = 0
    idempotent_replay: bool = False
    data_stale: bool = False
    private_ide_chat_accessed: Literal[False]


class RevokeTokenRequest(QagBaseModel):
    token: Annotated[str, Field(min_length=16, max_length=2048)]
    token_type_hint: Literal['access_token', 'refresh_token'] = 'refresh_token'


class RevokeTokenResponse(QagBaseModel):
    revoked: bool


class ProjectListResponse(QagBaseModel):
    projects: list[Project]
    total: Annotated[int, Field(ge=0)]


class PlanActionRequest(QagBaseModel):
    mode: Literal['generate', 'submit']
    tasks: list[Task] = Field(default_factory=list)
    dependencies: list[TaskDependency] = Field(default_factory=list)
    summary: Annotated[str, Field(max_length=2000)] | None = None


class TaskListResponse(QagBaseModel):
    project_id: EntityId
    tasks: list[Task]
    total: Annotated[int, Field(ge=0)]


class PendingApprovalItem(QagBaseModel):
    approval_id: EntityId
    action_type: Literal['apply_patch', 'run_command', 'install_dependencies', 'network_access', 'plan_approval', 'plan_rework', 'model_consent_granted', 'other']
    subject_ref: TypedRef
    task_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None = None
    summary: Annotated[str, Field(min_length=1, max_length=2000)]
    diff_ref: TypedRef | None = None
    evidence_refs: list[TypedRef] = Field(default_factory=list)
    requested_at: Timestamp


class ApprovalListResponse(QagBaseModel):
    project_id: EntityId
    pending: list[PendingApprovalItem]
    recorded: list[Approval]


class ArtifactDetailResponse(QagBaseModel):
    artifact_id: EntityId
    project_id: EntityId
    content_type: Annotated[str, Field(min_length=1, max_length=128)]
    checksum_sha256: Annotated[str, Field(pattern='^[a-f0-9]{64}$')]
    content: Annotated[str, Field(max_length=200000)]
    created_at: Timestamp | None = None


class EventListResponse(QagBaseModel):
    project_id: EntityId
    events: list[ProjectEvent]
    next_sequence: Annotated[int, Field(ge=1)] | None = None


class ChangeListResponse(QagBaseModel):
    project_id: EntityId
    changes: list[ChangeRecord]
    total: Annotated[int, Field(ge=0)]


class UpdateSettingsRequest(QagBaseModel):
    require_patch_approval: bool | None = None
    require_command_approval: bool | None = None
    allow_network_in_sandbox: bool | None = None
    model_provider: Literal['gemini', 'claude', 'openai', 'local'] | None = None
    model_consent_granted: bool | None = None
    upload_diff_mode: Literal['metadata_only', 'diff_summary', 'approved_content'] | None = None
