# DO NOT EDIT BY HAND. Generated from packages/ JSON Schemas & OpenAPI via scripts/codegen.py.

import json
import pathlib
from enum import StrEnum
from typing import Annotated, Any, Literal, Union

from jsonschema import Draft202012Validator
from pydantic import AfterValidator, Field, TypeAdapter, model_validator
from qag_shared_types.models import (
    LEGAL_TASK_TRANSITIONS,
    Actor,
    AgentIdentifier,
    ApprovalDecision,
    EntityId,
    ExecutionLimits,
    FileChangeType,
    Priority,
    QagBaseModel,
    RelativePath,
    SchemaVersion,
    ScopeGlob,
    TaskStatus,
    Timestamp,
    ToolName,
    TypedRef,
    _ensure_unique,
)
from referencing import Registry, Resource


class EventType(StrEnum):
    AGENT_ASSIGNED = 'agent.assigned'
    AGENT_STARTED = 'agent.started'
    TOOL_STARTED = 'tool.started'
    TOOL_FINISHED = 'tool.finished'
    AGENT_HANDOFF = 'agent.handoff'
    AGENT_FINISHED = 'agent.finished'
    VERIFICATION_STARTED = 'verification.started'
    VERIFICATION_PASSED = 'verification.passed'
    VERIFICATION_FAILED = 'verification.failed'
    ATTEMPT_RETRY = 'attempt.retry'
    TASK_STATUS_CHANGED = 'task.status_changed'
    TASK_NEXT_SELECTED = 'task.next_selected'
    CHANGE_DETECTED = 'change.detected'
    APPROVAL_REQUESTED = 'approval.requested'
    APPROVAL_RECORDED = 'approval.recorded'
    PLAN_REVISED = 'plan.revised'
    EVIDENCE_SUBMITTED = 'evidence.submitted'


class EventEnvelope(QagBaseModel):
    """Immutable per-project event envelope shared across backend event persistence, SSE delivery, IDE extension, and Live Agent Activity Graph."""

    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: EventType
    occurred_at: Timestamp
    task_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None
    attempt: Annotated[int, Field(ge=1)] | None
    actor: Actor
    payload: dict[str, Any]
    schema_version: SchemaVersion = 1


class AgentAssignedPayload(QagBaseModel):
    """Emitted when the Task Scheduler assigns a specialist agent to an eligible task."""

    agent: AgentIdentifier
    attempt_id: EntityId | None = None
    allowed_tools: Annotated[list[ToolName], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})]
    limits: ExecutionLimits | None = None
    rationale: Annotated[str, Field(max_length=1000)] | None = None


class AgentAssignedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['agent.assigned'] = 'agent.assigned'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: AgentAssignedPayload
    schema_version: SchemaVersion = 1


class EvidenceSubmittedPayload(QagBaseModel):
    """Evidence and its artifact reference reported by an agent attempt."""

    evidence_id: EntityId
    artifact_ref: Annotated[str, Field(min_length=1)]
    type: Annotated[str, Field(min_length=1)]
    result: Annotated[str, Field(min_length=1)]
    tool: str | None = None


class EvidenceSubmittedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['evidence.submitted'] = 'evidence.submitted'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: EvidenceSubmittedPayload
    schema_version: SchemaVersion = 1


class AgentStartedPayload(QagBaseModel):
    """Emitted when a specialist agent begins executing an assigned task attempt."""

    agent: AgentIdentifier
    attempt_id: EntityId | None = None
    objective: Annotated[str, Field(max_length=4000)] | None = None
    scope: list[ScopeGlob] | None = None


class AgentStartedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['agent.started'] = 'agent.started'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: AgentStartedPayload
    schema_version: SchemaVersion = 1


class ToolStartedPayload(QagBaseModel):
    """Emitted when the Unified Tool Registry starts executing a validated tool call."""

    tool_name: ToolName
    call_id: EntityId
    adapter: Literal['library', 'cli', 'sdk', 'mcp', 'sandbox_service'] | None = None
    requires_approval: bool = False


class ToolStartedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['tool.started'] = 'tool.started'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: ToolStartedPayload
    schema_version: SchemaVersion = 1


class ToolFinishedPayload(QagBaseModel):
    """Emitted when a Unified Tool Registry call finishes, times out, or is denied."""

    tool_name: ToolName
    call_id: EntityId
    status: Literal['success', 'error', 'timeout', 'denied']
    duration_ms: Annotated[int, Field(ge=0)] | None = None
    exit_code: int | None = None
    evidence_ref: TypedRef | None = None
    error_code: Annotated[str, Field(max_length=128)] | None = None


class ToolFinishedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['tool.finished'] = 'tool.finished'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: ToolFinishedPayload
    schema_version: SchemaVersion = 1


class AgentHandoffPayload(QagBaseModel):
    """Emitted when work or verification context is explicitly handed from one agent to another."""

    from_agent: AgentIdentifier
    to_agent: AgentIdentifier
    reason: Annotated[str, Field(min_length=1, max_length=1000)]
    context_refs: list[TypedRef] = Field(default_factory=list)


class AgentHandoffEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['agent.handoff'] = 'agent.handoff'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: AgentHandoffPayload
    schema_version: SchemaVersion = 1


class AgentFinishedPayload(QagBaseModel):
    """Emitted when a specialist agent finishes execution (reporting completed_unverified or a terminal failure state, never verified)."""

    agent: AgentIdentifier
    attempt_id: EntityId | None = None
    status: Literal['completed_unverified', 'failed', 'timed_out', 'blocked', 'cancelled', 'conflict_detected']
    summary: Annotated[str, Field(min_length=1, max_length=4000)]
    evidence_refs: list[TypedRef] = Field(default_factory=list)
    finding_ids: list[EntityId] = Field(default_factory=list)
    changes_count: Annotated[int, Field(ge=0)] | None = None
    duration_ms: Annotated[int, Field(ge=0)] | None = None


class AgentFinishedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['agent.finished'] = 'agent.finished'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: AgentFinishedPayload
    schema_version: SchemaVersion = 1


class VerificationStartedPayload(QagBaseModel):
    """Emitted when the Verification Engine / Evidence Auditor begins checking acceptance criteria."""

    auditor: Annotated[str, Field(min_length=1, max_length=128)] = 'verification-engine'
    criteria_count: Annotated[int, Field(ge=1)]
    evidence_refs: list[TypedRef] = Field(default_factory=list)


class VerificationStartedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['verification.started'] = 'verification.started'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: VerificationStartedPayload
    schema_version: SchemaVersion = 1


class CriterionResult(QagBaseModel):
    criterion: Annotated[str, Field(min_length=1, max_length=1000)]
    passed: Literal[True]
    evidence_ref: TypedRef | None = None

class VerificationPassedPayload(QagBaseModel):
    """Emitted when the Verification Engine validates all acceptance criteria with attached evidence."""

    auditor: Annotated[str, Field(min_length=1, max_length=128)]
    evidence_refs: Annotated[list[TypedRef], Field(min_length=1)]
    criteria_results: list[CriterionResult] | None = None
    summary: Annotated[str, Field(max_length=2000)] | None = None


class VerificationPassedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['verification.passed'] = 'verification.passed'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: VerificationPassedPayload
    schema_version: SchemaVersion = 1


class VerificationFailedPayload(QagBaseModel):
    """Emitted when acceptance criteria or evidence validation fails, producing findings and triggering Rework."""

    auditor: Annotated[str, Field(min_length=1, max_length=128)]
    reason: Annotated[str, Field(min_length=1, max_length=2000)]
    finding_ids: Annotated[list[EntityId], Field(min_length=1)]
    evidence_refs: list[TypedRef] = Field(default_factory=list)
    failed_criteria: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(default_factory=list)


class VerificationFailedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['verification.failed'] = 'verification.failed'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    actor: Actor
    payload: VerificationFailedPayload
    schema_version: SchemaVersion = 1


class AttemptRetryPayload(QagBaseModel):
    """Emitted when a new execution attempt is scheduled after a failure, timeout, or rework decision."""

    previous_attempt: Annotated[int, Field(ge=1)]
    new_attempt: Annotated[int, Field(ge=2)]
    agent: AgentIdentifier
    reason: Annotated[str, Field(min_length=1, max_length=2000)]
    backoff_ms: Annotated[int, Field(ge=0)] | None = None


class AttemptRetryEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['attempt.retry'] = 'attempt.retry'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=2)]
    actor: Actor
    payload: AttemptRetryPayload
    schema_version: SchemaVersion = 1


class TaskStatusChangedPayload(QagBaseModel):
    """Emitted on every server-enforced transition in the Task State Machine."""

    from_status: Literal['Planned', 'Ready', 'Assigned', 'InProgress', 'Verification', 'Rework', 'Blocked'] | None
    to_status: TaskStatus
    task_version: Annotated[int, Field(ge=1)] | None = None
    reason: Annotated[str, Field(max_length=2000)] | None = None
    decision_id: EntityId | None = None
    evidence_refs: list[TypedRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_transition_and_evidence(self) -> "TaskStatusChangedPayload":
        from_st = TaskStatus(self.from_status) if self.from_status is not None else None
        allowed = LEGAL_TASK_TRANSITIONS.get(from_st, set())
        if self.to_status not in allowed:
            raise ValueError(f"Illegal task transition: {self.from_status} -> {self.to_status}")
        if self.to_status == TaskStatus.VERIFIED and not self.evidence_refs:
            raise ValueError("Transition to 'Verified' requires evidence_refs")
        return self


class TaskStatusChangedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['task.status_changed'] = 'task.status_changed'
    occurred_at: Timestamp
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)] | None = None
    actor: Actor
    payload: TaskStatusChangedPayload
    schema_version: SchemaVersion = 1


class TaskNextSelectedPayload(QagBaseModel):
    """Emitted when the Next-Step Decision Engine selects the next eligible task after dependency and readiness checks."""

    selected_task_id: EntityId
    rationale: Annotated[str, Field(min_length=1, max_length=2000)]
    decision_id: EntityId | None = None
    eligible_task_ids: Annotated[list[EntityId], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})] | None = None
    priority: Priority | None = None
    unblocks_count: Annotated[int, Field(ge=0)] | None = None


class TaskNextSelectedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['task.next_selected'] = 'task.next_selected'
    occurred_at: Timestamp
    task_id: EntityId | None = None
    attempt: Annotated[int, Field(ge=1)] | None = None
    actor: Actor
    payload: TaskNextSelectedPayload
    schema_version: SchemaVersion = 1


class DetectedChangeItem(QagBaseModel):
    change_id: EntityId | None = None
    path: RelativePath
    change_type: FileChangeType
    task_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None
    association_evidence: Literal['task_scope', 'branch_name', 'developer_selected', 'agent_attempt', 'unassigned'] | None = None
    conflict_detected: bool = False

class ChangeDetectedPayload(QagBaseModel):
    """Emitted when workspace or Git changes are observed and synchronized to the project record."""

    source: Literal['workspace_monitor', 'git_monitor', 'agent_sandbox']
    batch_id: EntityId | None = None
    branch: Annotated[str, Field(max_length=256)] | None = None
    commit_sha: Annotated[str, Field(pattern='^[a-f0-9]{7,40}$')] | None = None
    changes: Annotated[list[DetectedChangeItem], Field(min_length=1)]


class ChangeDetectedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['change.detected'] = 'change.detected'
    occurred_at: Timestamp
    task_id: EntityId | None = None
    attempt: Annotated[int, Field(ge=1)] | None = None
    actor: Actor
    payload: ChangeDetectedPayload
    schema_version: SchemaVersion = 1


class ApprovalRequestedPayload(QagBaseModel):
    """Emitted when a consequential action (patch, command, dependency install, network access) requires explicit developer approval."""

    approval_id: EntityId
    action_type: Literal['apply_patch', 'run_command', 'install_dependencies', 'network_access', 'plan_approval', 'plan_rework', 'model_consent_granted', 'other']
    subject_ref: TypedRef
    proposing_agent: AgentIdentifier | None = None
    summary: Annotated[str, Field(min_length=1, max_length=2000)]
    diff_ref: TypedRef | None = None
    evidence_refs: list[TypedRef] = Field(default_factory=list)


class ApprovalRequestedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['approval.requested'] = 'approval.requested'
    occurred_at: Timestamp
    task_id: EntityId | None = None
    attempt: Annotated[int, Field(ge=1)] | None = None
    actor: Actor
    payload: ApprovalRequestedPayload
    schema_version: SchemaVersion = 1


class ApprovalRecordedPayload(QagBaseModel):
    """Emitted when a developer records an approve, reject, or rework decision."""

    approval_id: EntityId
    subject_ref: TypedRef
    decision: ApprovalDecision
    comment: Annotated[str, Field(max_length=2000)] | None = None


class ApprovalRecordedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['approval.recorded'] = 'approval.recorded'
    occurred_at: Timestamp
    task_id: EntityId | None = None
    attempt: Annotated[int, Field(ge=1)] | None = None
    actor: Actor
    payload: ApprovalRecordedPayload
    schema_version: SchemaVersion = 1


class PlanRevisedPayload(QagBaseModel):
    """Emitted when the Master Planner creates or updates the authoritative project plan."""

    plan_version: Annotated[int, Field(ge=1)]
    revision_kind: Literal['initial', 'task_added', 'task_updated', 'dependency_updated', 'rework_added', 'reconciliation_added', 'reordered']
    summary: Annotated[str, Field(min_length=1, max_length=2000)]
    affected_task_ids: Annotated[list[EntityId], AfterValidator(_ensure_unique), Field(min_length=1, json_schema_extra={"uniqueItems": True})]
    decision_id: EntityId | None = None


class PlanRevisedEvent(QagBaseModel):
    id: EntityId
    project_id: EntityId
    sequence: Annotated[int, Field(ge=1)]
    type: Literal['plan.revised'] = 'plan.revised'
    occurred_at: Timestamp
    task_id: EntityId | None = None
    attempt: Annotated[int, Field(ge=1)] | None = None
    actor: Actor
    payload: PlanRevisedPayload
    schema_version: SchemaVersion = 1


ProjectEvent = Annotated[Union[AgentAssignedEvent, EvidenceSubmittedEvent, AgentStartedEvent, ToolStartedEvent, ToolFinishedEvent, AgentHandoffEvent, AgentFinishedEvent, VerificationStartedEvent, VerificationPassedEvent, VerificationFailedEvent, AttemptRetryEvent, TaskStatusChangedEvent, TaskNextSelectedEvent, ChangeDetectedEvent, ApprovalRequestedEvent, ApprovalRecordedEvent, PlanRevisedEvent], Field(discriminator="type")]
ProjectEventAdapter: TypeAdapter[ProjectEvent] = TypeAdapter(ProjectEvent)


_EVENT_VALIDATOR: Draft202012Validator | None = None


def _get_event_validator() -> Draft202012Validator:
    global _EVENT_VALIDATOR
    if _EVENT_VALIDATOR is not None:
        return _EVENT_VALIDATOR
    packages_dir = pathlib.Path(__file__).resolve().parents[3]
    registry: Registry[Any] = Registry()
    for schema_path in sorted(packages_dir.rglob("*.schema.json")):
        raw = json.loads(schema_path.read_text(encoding="utf-8"))
        resource = Resource.from_contents(raw)
        registry = registry.with_resource(schema_path.resolve().as_uri(), resource)
        if "$id" in raw:
            registry = registry.with_resource(raw["$id"], resource)
    event_schema = json.loads((packages_dir / "event-schemas/schemas/event.schema.json").read_text(encoding="utf-8"))
    _EVENT_VALIDATOR = Draft202012Validator(event_schema, registry=registry)
    return _EVENT_VALIDATOR


def validate_event_against_schema(event_data: dict[str, Any]) -> None:
    """Validate an event envelope + payload directly against event.schema.json (Draft 2020-12)."""
    _get_event_validator().validate(event_data)
