# DO NOT EDIT BY HAND. Generated from packages/ JSON Schemas & OpenAPI via scripts/codegen.py.

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, TypeVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

_T = TypeVar("_T")


def _ensure_unique(values: list[_T]) -> list[_T]:
    if len(values) != len(set(values)):
        raise ValueError("Array items must be unique")
    return values


class QagBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid", regex_engine="python-re", populate_by_name=True)


SchemaVersion = Annotated[int, Field(ge=1)]
Timestamp = datetime
EntityId = Annotated[str, Field(min_length=1, max_length=128, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')]
TypedRef = Annotated[str, Field(min_length=3, max_length=512, pattern='^(req|file|task|finding|evidence|artifact|decision|plan|attempt|change|approval):[^\\x00]+$')]
RelativePath = Annotated[str, Field(min_length=1, max_length=1024, pattern='^(?![A-Za-z]:)(?![/\\\\])(?!.*(^|[/\\\\])\\.\\.($|[/\\\\]))[^\\x00]+$')]
ScopeGlob = Annotated[str, Field(min_length=1, max_length=512, pattern='^(?![A-Za-z]:)(?![/\\\\])(?!.*(^|[/\\\\])\\.\\.($|[/\\\\]))[^\\x00]+$')]
ToolName = Annotated[str, Field(min_length=1, max_length=128, pattern='^[a-z][a-z0-9_.-]*$')]
class ActorKind(StrEnum):
    AGENT = 'agent'
    SYSTEM = 'system'
    USER = 'user'
    TOOL = 'tool'
    EXTENSION = 'extension'


class AgentIdentifier(StrEnum):
    CHANGE_INTELLIGENCE = 'change_intelligence'
    REQUIREMENT_TRACEABILITY = 'requirement_traceability'
    IMPLEMENTATION = 'implementation'
    ARCHITECTURE = 'architecture'
    SECURITY = 'security'
    TESTING = 'testing'
    RUNTIME_BEHAVIOUR = 'runtime_behaviour'
    DESIGN_INTELLIGENCE_SUPERVISOR = 'design_intelligence_supervisor'
    EVIDENCE_AUDITOR = 'evidence_auditor'
    DESIGN_THINKING = 'design_thinking'
    LAYOUT_COMPOSITION = 'layout_composition'
    RESPONSIVE_DESIGN = 'responsive_design'
    COMPONENT_INTELLIGENCE = 'component_intelligence'
    TYPOGRAPHY_COLOUR = 'typography_colour'
    ACCESSIBILITY = 'accessibility'
    INTERACTION_UX = 'interaction_ux'
    VISUAL_CONSISTENCY = 'visual_consistency'
    VISUAL_REGRESSION = 'visual_regression'
    DESIGN_EVIDENCE_AUDITOR = 'design_evidence_auditor'


class ProjectPhase(StrEnum):
    RESEARCH_VALIDATION = 'research_validation'
    EXTENSION_BACKEND = 'extension_backend'
    DECISION_ENGINE = 'decision_engine'
    AGENTS_TOOLS = 'agents_tools'
    WEBSITE = 'website'
    LIVE_VISUALIZATION = 'live_visualization'
    END_TO_END_VALIDATION = 'end_to_end_validation'


class TaskStatus(StrEnum):
    PLANNED = 'Planned'
    READY = 'Ready'
    ASSIGNED = 'Assigned'
    IN_PROGRESS = 'InProgress'
    VERIFICATION = 'Verification'
    VERIFIED = 'Verified'
    REWORK = 'Rework'
    BLOCKED = 'Blocked'


class AttemptOutcome(StrEnum):
    IN_PROGRESS = 'in_progress'
    COMPLETED_UNVERIFIED = 'completed_unverified'
    VERIFIED = 'verified'
    FAILED = 'failed'
    TIMED_OUT = 'timed_out'
    CANCELLED = 'cancelled'
    CONFLICT_DETECTED = 'conflict_detected'


class Priority(StrEnum):
    CRITICAL = 'critical'
    HIGH = 'high'
    MEDIUM = 'medium'
    LOW = 'low'


class Severity(StrEnum):
    CRITICAL = 'critical'
    HIGH = 'high'
    MEDIUM = 'medium'
    LOW = 'low'
    INFO = 'info'


class FindingCategory(StrEnum):
    TESTING = 'testing'
    SECURITY = 'security'
    ACCESSIBILITY = 'accessibility'
    RUNTIME = 'runtime'
    ARCHITECTURE = 'architecture'
    VISUAL = 'visual'
    DESIGN = 'design'
    PERFORMANCE = 'performance'
    VERIFICATION = 'verification'
    CONFLICT = 'conflict'
    COMPLIANCE = 'compliance'


class FindingStatus(StrEnum):
    OPEN = 'open'
    CONFIRMED = 'confirmed'
    REWORK_REQUESTED = 'rework_requested'
    RESOLVED = 'resolved'
    DISMISSED = 'dismissed'
    FALSE_POSITIVE = 'false_positive'


class CertaintyLabel(StrEnum):
    VERIFIED_FACT = 'verified_fact'
    AGENT_REPORTED_UNVERIFIED = 'agent_reported_unverified'
    INFERENCE = 'inference'
    RECOMMENDATION = 'recommendation'


class FileChangeType(StrEnum):
    ADDED = 'added'
    MODIFIED = 'modified'
    DELETED = 'deleted'
    RENAMED = 'renamed'


class EvidenceType(StrEnum):
    TEST_RUN = 'test_run'
    LINT_RUN = 'lint_run'
    SECURITY_SCAN = 'security_scan'
    ACCESSIBILITY_AUDIT = 'accessibility_audit'
    BROWSER_TRACE = 'browser_trace'
    SCREENSHOT = 'screenshot'
    MEASUREMENT = 'measurement'
    DIFF = 'diff'
    LOG = 'log'
    COMMAND_OUTPUT = 'command_output'
    STATIC_ANALYSIS = 'static_analysis'
    AUDIT_REPORT = 'audit_report'


class EvidenceResult(StrEnum):
    PASS = 'pass'
    FAIL = 'fail'
    WARN = 'warn'
    ERROR = 'error'
    INFO = 'info'


class ApprovalDecision(StrEnum):
    APPROVE = 'approve'
    REJECT = 'reject'
    REWORK = 'rework'




class Actor(QagBaseModel):
    kind: ActorKind
    name: Annotated[str, Field(min_length=1, max_length=128)]
    id: EntityId | None = None


class FileRef(QagBaseModel):
    path: RelativePath
    line: Annotated[int, Field(ge=1)] | None = None
    end_line: Annotated[int, Field(ge=1)] | None = None
    column: Annotated[int, Field(ge=1)] | None = None
    end_column: Annotated[int, Field(ge=1)] | None = None
    snippet: Annotated[str, Field(max_length=2000)] | None = None


class Task(QagBaseModel):
    """Authoritative project plan task managed by the Central Decision Engine and Project State Manager."""

    schema_version: SchemaVersion = 1
    id: EntityId
    project_id: EntityId
    name: Annotated[str, Field(min_length=1, max_length=256)]
    description: Annotated[str, Field(max_length=8000)] | None = None
    phase: ProjectPhase | None = None
    status: TaskStatus
    priority: Priority
    owner: Annotated[str, Field(min_length=1, max_length=128)]
    scope: Annotated[list[ScopeGlob], AfterValidator(_ensure_unique), Field(min_length=1, json_schema_extra={"uniqueItems": True})]
    acceptance_criteria: Annotated[list[Annotated[str, Field(min_length=1, max_length=1000)]], Field(min_length=1)]
    depends_on: Annotated[list[EntityId], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})] = Field(default_factory=list)
    requirement_refs: Annotated[list[EntityId], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})] = Field(default_factory=list)
    current_attempt: Annotated[int, Field(ge=1)] | None = None
    rework_count: Annotated[int, Field(ge=0)] = 0
    rework_reason: Annotated[str, Field(max_length=2000)] | None = None
    blocked_reason: Annotated[str, Field(max_length=2000)] | None = None
    evidence_refs: Annotated[list[EntityId], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})] = Field(default_factory=list)
    version: Annotated[int, Field(ge=1)]
    created_at: Timestamp | None = None
    updated_at: Timestamp | None = None
    archived_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_verified_requires_evidence(self) -> Task:
        if self.status == TaskStatus.VERIFIED and not self.evidence_refs:
            raise ValueError("Task with status 'Verified' requires at least one evidence_ref")
        return self


class TaskDependency(QagBaseModel):
    """Directed dependency edge from a task to a prerequisite task."""

    task_id: EntityId
    depends_on_task_id: EntityId


LEGAL_TASK_TRANSITIONS: dict[TaskStatus | None, set[TaskStatus]] = {
    None: {TaskStatus.PLANNED},
    TaskStatus.PLANNED: {TaskStatus.READY},
    TaskStatus.READY: {TaskStatus.ASSIGNED},
    TaskStatus.ASSIGNED: {TaskStatus.IN_PROGRESS},
    TaskStatus.IN_PROGRESS: {TaskStatus.VERIFICATION, TaskStatus.BLOCKED, TaskStatus.READY},
    TaskStatus.VERIFICATION: {TaskStatus.VERIFIED, TaskStatus.REWORK},
    TaskStatus.REWORK: {TaskStatus.READY},
    TaskStatus.BLOCKED: {TaskStatus.READY},
}


class TaskTransition(QagBaseModel):
    """Legal state machine transitions enforced server-side."""

    from_status: Literal['Planned', 'Ready', 'Assigned', 'InProgress', 'Verification', 'Rework', 'Blocked'] | None
    to_status: TaskStatus

    @model_validator(mode="after")
    def _validate_legal_transition(self) -> TaskTransition:
        from_st = TaskStatus(self.from_status) if self.from_status is not None else None
        allowed = LEGAL_TASK_TRANSITIONS.get(from_st, set())
        if self.to_status not in allowed:
            raise ValueError(f"Illegal task transition: {self.from_status} -> {self.to_status}")
        return self


class Attempt(QagBaseModel):
    """Immutable record of a single specialist agent execution attempt on a task."""

    schema_version: SchemaVersion = 1
    id: EntityId
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    agent: AgentIdentifier
    started_at: Timestamp
    ended_at: datetime | None = None
    outcome: AttemptOutcome
    tool_calls_used: Annotated[int, Field(ge=0)] = 0
    evidence_refs: Annotated[list[EntityId], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})] = Field(default_factory=list)
    failure_reason: Annotated[str, Field(max_length=2000)] | None = None


class Evidence(QagBaseModel):
    """Immutable verification or tool execution evidence linking a task attempt to a stored artifact."""

    schema_version: SchemaVersion = 1
    id: EntityId
    project_id: EntityId
    task_id: EntityId
    attempt_id: EntityId
    attempt: Annotated[int, Field(ge=1)] | None = None
    type: EvidenceType
    artifact_ref: TypedRef
    result: EvidenceResult
    tool: ToolName | None = None
    summary: Annotated[str, Field(max_length=2000)] | None = None
    verified_by_auditor: bool = False
    checksum_sha256: Annotated[str, Field(pattern='^[a-f0-9]{64}$')] | None = None
    created_at: Timestamp | None = None
    metadata: dict[str, Any] | None = None


class ChangeRecord(QagBaseModel):
    """Observed workspace or Git file change reported by the IDE extension or agent execution."""

    schema_version: SchemaVersion = 1
    id: EntityId
    project_id: EntityId
    path: RelativePath
    previous_path: Annotated[str, Field(pattern='^(?![A-Za-z]:)(?![/\\\\])(?!.*(^|[/\\\\])\\.\\.($|[/\\\\]))[^\\x00]+$')] | None = None
    change_type: FileChangeType
    task_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None
    association_evidence: Literal['task_scope', 'branch_name', 'developer_selected', 'agent_attempt', 'unassigned'] | None = 'unassigned'
    source: Literal['workspace_monitor', 'git_monitor', 'agent_sandbox'] = 'workspace_monitor'
    diff_summary: Annotated[str, Field(max_length=4000)] | None = None
    branch: Annotated[str, Field(max_length=256)] | None = None
    commit_sha: Annotated[str, Field(pattern='^[a-f0-9]{7,40}$')] | None = None
    conflict_detected: bool = False
    detected_at: Timestamp


class NormalizedToolFinding(QagBaseModel):
    """Common normalized output shape emitted by Unified Tool Registry adapters and specialist agents before authoritative persistence."""

    schema_version: SchemaVersion = 1
    tool: ToolName
    severity: Severity
    category: FindingCategory
    message: Annotated[str, Field(min_length=1, max_length=4000)]
    rule_id: Annotated[str, Field(min_length=1, max_length=256)] | None = None
    file: RelativePath | None = None
    line: Annotated[int, Field(ge=1)] | None = None
    end_line: Annotated[int, Field(ge=1)] | None = None
    column: Annotated[int, Field(ge=1)] | None = None
    end_column: Annotated[int, Field(ge=1)] | None = None
    file_refs: list[FileRef] | None = None
    evidence_ref: TypedRef
    reproducible: bool
    reproduction_steps: list[Annotated[str, Field(min_length=1, max_length=1000)]] | None = None
    proposed_fix: Annotated[str, Field(max_length=4000)] | None = None


class ProposedFix(QagBaseModel):
    description: Annotated[str, Field(min_length=1, max_length=4000)]
    diff_ref: TypedRef | None = None
    requires_approval: bool = True

class Finding(QagBaseModel):
    """Persisted, traceable quality, security, accessibility, runtime, architecture, visual, or verification finding."""

    schema_version: SchemaVersion = 1
    id: EntityId
    project_id: EntityId
    task_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None = None
    attempt: Annotated[int, Field(ge=1)] | None = None
    category: FindingCategory
    severity: Severity
    status: FindingStatus
    title: Annotated[str, Field(min_length=1, max_length=256)] | None = None
    message: Annotated[str, Field(min_length=1, max_length=4000)]
    tool: ToolName | None = None
    agent: AgentIdentifier | None = None
    rule_id: Annotated[str, Field(min_length=1, max_length=256)] | None = None
    evidence_id: EntityId
    evidence_ref: TypedRef | None = None
    file_refs: list[FileRef]
    reproducible: bool = False
    reproduction_steps: list[Annotated[str, Field(min_length=1, max_length=1000)]] = Field(default_factory=list)
    proposed_fix: ProposedFix | None = None
    certainty: Literal['verified_fact', 'agent_reported_unverified']
    verified_by_auditor: bool = False
    created_at: Timestamp | None = None
    updated_at: Timestamp | None = None


class AgentPermissions(QagBaseModel):
    network: bool = False
    network_allowlist: Annotated[list[Annotated[str, Field(min_length=1, max_length=255)]], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})] = Field(default_factory=list)
    install_dependencies: bool = False
    filesystem: Literal['none', 'workspace:read', 'scope:write', 'workspace:write'] = 'workspace:read'
    requires_approval_for_patches: bool = True
    sensitive_commands: bool = False


class ExecutionLimits(QagBaseModel):
    timeout_s: Annotated[int, Field(ge=1, le=7200)]
    max_tool_calls: Annotated[int, Field(ge=1, le=1000)]
    memory_mb: Annotated[int, Field(ge=64, le=65536)] | None = None
    cpu_cores: Annotated[float, Field(gt=0, le=64)] | None = None
    max_pids: Annotated[int, Field(ge=1, le=4096)] | None = None


class ReworkContext(QagBaseModel):
    """Attached when the task re-enters execution after failed verification or rework approval."""

    reason: Annotated[str, Field(min_length=1, max_length=2000)]
    finding_refs: list[TypedRef]
    previous_attempt: Annotated[int, Field(ge=1)] | None = None

class AgentInput(QagBaseModel):
    """Uniform task-scoped input envelope issued by the Task Scheduler to any QAG specialist agent."""

    schema_version: SchemaVersion = 1
    project_id: EntityId | None = None
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    attempt_id: EntityId | None = None
    agent: AgentIdentifier | None = None
    objective: Annotated[str, Field(min_length=1, max_length=4000)]
    scope: Annotated[list[ScopeGlob], AfterValidator(_ensure_unique), Field(min_length=1, json_schema_extra={"uniqueItems": True})]
    acceptance_criteria: Annotated[list[Annotated[str, Field(min_length=1, max_length=1000)]], Field(min_length=1)]
    context_refs: Annotated[list[TypedRef], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})]
    allowed_tools: Annotated[list[ToolName], AfterValidator(_ensure_unique), Field(json_schema_extra={"uniqueItems": True})]
    permissions: AgentPermissions
    limits: ExecutionLimits
    rework_context: ReworkContext | None = None
    issued_at: Timestamp | None = None


class ReportedChange(QagBaseModel):
    path: RelativePath
    type: FileChangeType
    previous_path: RelativePath | None = None
    patch_ref: TypedRef | None = None
    requires_approval: bool = True


class EvidenceAttachment(QagBaseModel):
    type: EvidenceType
    ref: TypedRef
    result: EvidenceResult
    tool: ToolName | None = None
    summary: Annotated[str, Field(max_length=1000)] | None = None


class HandoffRequest(QagBaseModel):
    target_agent: AgentIdentifier
    reason: Annotated[str, Field(min_length=1, max_length=1000)]
    context_refs: list[TypedRef] = Field(default_factory=list)


class AgentError(QagBaseModel):
    code: Annotated[str, Field(min_length=1, max_length=128)]
    message: Annotated[str, Field(min_length=1, max_length=4000)]
    retryable: bool


class AgentMetrics(QagBaseModel):
    tool_calls_used: Annotated[int, Field(ge=0)] | None = None
    duration_ms: Annotated[int, Field(ge=0)] | None = None

class AgentOutput(QagBaseModel):
    """Uniform output contract returned by specialist agents. Agents report 'completed_unverified' or terminal failure states, never 'verified'."""

    schema_version: SchemaVersion = 1
    project_id: EntityId | None = None
    task_id: EntityId
    attempt: Annotated[int, Field(ge=1)]
    attempt_id: EntityId | None = None
    agent: AgentIdentifier | None = None
    status: Literal['completed_unverified', 'failed', 'timed_out', 'blocked', 'cancelled', 'conflict_detected']
    summary: Annotated[str, Field(min_length=1, max_length=8000)]
    changes: list[ReportedChange]
    findings: list[NormalizedToolFinding]
    evidence: list[EvidenceAttachment]
    claims: list[Annotated[str, Field(min_length=1, max_length=1000)]]
    handoff_requests: list[HandoffRequest] = Field(default_factory=list)
    error: AgentError | None = None
    metrics: AgentMetrics | None = None
    completed_at: Timestamp | None = None


class ProjectSettings(QagBaseModel):
    require_patch_approval: bool = True
    require_command_approval: bool = True
    allow_network_in_sandbox: bool = False
    model_provider: Literal['gemini', 'claude', 'openai', 'local'] = 'gemini'
    model_consent_granted: bool = False
    upload_diff_mode: Literal['metadata_only', 'diff_summary', 'approved_content'] = 'diff_summary'


class Project(QagBaseModel):
    schema_version: SchemaVersion = 1
    id: EntityId
    name: Annotated[str, Field(min_length=1, max_length=200)]
    owner: Annotated[str, Field(min_length=1, max_length=128)]
    repository_url: Annotated[str, Field(max_length=512)] | None = None
    settings: ProjectSettings
    current_phase: ProjectPhase
    plan_version: Annotated[int, Field(ge=1)] = 1
    plan_status: Literal['draft', 'pending_approval', 'active', 'rework_requested'] = 'active'
    created_at: Timestamp | None = None
    updated_at: Timestamp | None = None


class Requirement(QagBaseModel):
    schema_version: SchemaVersion = 1
    id: EntityId
    project_id: EntityId
    text: Annotated[str, Field(min_length=1, max_length=4000)]
    source: Annotated[str, Field(min_length=1, max_length=512)]
    status: Literal['draft', 'planned', 'in_progress', 'verified', 'deferred']


class Decision(QagBaseModel):
    schema_version: SchemaVersion = 1
    id: EntityId
    project_id: EntityId
    kind: Literal['plan_created', 'plan_revised', 'plan_approved', 'next_task_selected', 'task_assigned', 'verification_passed', 'rework_triggered', 'attempt_retry', 'provider_selected', 'conflict_reconciliation', 'escalation']
    rationale: Annotated[str, Field(min_length=1, max_length=4000)]
    task_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None = None
    evidence_refs: list[TypedRef] = Field(default_factory=list)
    created_at: Timestamp


class Approval(QagBaseModel):
    schema_version: SchemaVersion = 1
    id: EntityId
    project_id: EntityId
    subject_ref: TypedRef
    action_type: Literal['apply_patch', 'run_command', 'install_dependencies', 'network_access', 'plan_approval', 'plan_rework', 'model_consent_granted', 'other'] | None = None
    decision: ApprovalDecision
    actor: Actor
    comment: Annotated[str, Field(max_length=2000)] | None = None
    created_at: Timestamp


class AuditLog(QagBaseModel):
    schema_version: SchemaVersion = 1
    id: EntityId
    project_id: EntityId | None = None
    actor: Actor
    action: Annotated[str, Field(min_length=1, max_length=128)]
    target: TypedRef
    created_at: Timestamp
    details: dict[str, Any] | None = None


class PlanRevision(QagBaseModel):
    schema_version: SchemaVersion = 1
    id: EntityId
    project_id: EntityId
    plan_version: Annotated[int, Field(ge=1)]
    revision_kind: Literal['initial', 'task_added', 'task_updated', 'dependency_updated', 'rework_added', 'reconciliation_added', 'reordered']
    summary: Annotated[str, Field(min_length=1, max_length=2000)]
    affected_task_ids: Annotated[list[EntityId], AfterValidator(_ensure_unique), Field(min_length=1, json_schema_extra={"uniqueItems": True})]
    decision_id: Annotated[str, Field(pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')] | None = None
    actor: Actor
    created_at: Timestamp
