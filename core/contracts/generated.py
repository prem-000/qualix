"""AUTO-GENERATED from packages/*/schemas/*.json via scripts/codegen_models.py.

Do not edit manually; re-run `python scripts/codegen_models.py` after contract edits.
"""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum, StrEnum
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def _regex_validator(pattern: str):
    compiled = re.compile(pattern)
    def _check(value: str) -> str:
        if not compiled.search(value):
            raise ValueError(f"String does not match pattern {pattern!r}")
        return value
    return AfterValidator(_check)



def _serialize_contract_value(val: Any) -> Any:
    if isinstance(val, ContractModel):
        return val.model_dump_contract()
    if isinstance(val, list):
        return [_serialize_contract_value(item) for item in val]
    if isinstance(val, dict):
        return {k: _serialize_contract_value(v) for k, v in val.items()}
    if isinstance(val, Enum):
        return val.value
    if isinstance(val, datetime):
        dt = val if val.tzinfo else val.replace(tzinfo=None)
        return val.isoformat().replace("+00:00", "Z") if val.tzinfo else dt.isoformat() + "Z"
    return val


class ContractModel(BaseModel):
    """Strict base model disallowing unknown properties."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True, regex_engine="python-re")

    def model_dump_contract(self) -> dict[str, Any]:
        """Serialize model preserving JSON-Schema nullable fields and omitting unset optional fields."""
        out: dict[str, Any] = {}
        for name, field_info in type(self).model_fields.items():
            val = getattr(self, name)
            if val is None:
                extra = field_info.json_schema_extra or {}
                if isinstance(extra, dict) and extra.get("nullable"):
                    out[name] = None
                continue
            out[name] = _serialize_contract_value(val)
        return out

SchemaVersion = Annotated[int, Field(ge=1)]

Timestamp = datetime

EntityId = Annotated[str, Field(min_length=1, max_length=128, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')]

TypedRef = Annotated[str, Field(min_length=3, max_length=512, pattern='^(req|file|task|finding|evidence|artifact|decision|plan|attempt|change|approval):[^\\x00]+$')]

RelativePath = Annotated[str, Field(min_length=1, max_length=1024), _regex_validator('^(?![A-Za-z]:)(?![/\\\\])(?!.*(^|[/\\\\])\\.\\.($|[/\\\\]))[^\\x00]+$')]

ScopeGlob = Annotated[str, Field(min_length=1, max_length=512), _regex_validator('^(?![A-Za-z]:)(?![/\\\\])(?!.*(^|[/\\\\])\\.\\.($|[/\\\\]))[^\\x00]+$')]

ToolName = Annotated[str, Field(min_length=1, max_length=128, pattern='^[a-z][a-z0-9_.-]*$')]

class ActorKind(StrEnum):
    """Category of actor that initiated an action or emitted an event."""

    AGENT = "agent"
    SYSTEM = "system"
    USER = "user"
    TOOL = "tool"
    EXTENSION = "extension"

class Actor(ContractModel):
    kind: ActorKind = Field(default=...)
    name: str = Field(default=..., min_length=1, max_length=128)
    id: EntityId | None = Field(default=None)

class AgentIdentifier(StrEnum):
    """Canonical specialist agent identifier from the QAG Agent Roster and Design Intelligence Team."""

    CHANGE_INTELLIGENCE = "change_intelligence"
    REQUIREMENT_TRACEABILITY = "requirement_traceability"
    IMPLEMENTATION = "implementation"
    ARCHITECTURE = "architecture"
    SECURITY = "security"
    TESTING = "testing"
    RUNTIME_BEHAVIOUR = "runtime_behaviour"
    DESIGN_INTELLIGENCE_SUPERVISOR = "design_intelligence_supervisor"
    EVIDENCE_AUDITOR = "evidence_auditor"
    DESIGN_THINKING = "design_thinking"
    LAYOUT_COMPOSITION = "layout_composition"
    RESPONSIVE_DESIGN = "responsive_design"
    COMPONENT_INTELLIGENCE = "component_intelligence"
    TYPOGRAPHY_COLOUR = "typography_colour"
    ACCESSIBILITY = "accessibility"
    INTERACTION_UX = "interaction_ux"
    VISUAL_CONSISTENCY = "visual_consistency"
    VISUAL_REGRESSION = "visual_regression"
    DESIGN_EVIDENCE_AUDITOR = "design_evidence_auditor"

class ProjectPhase(StrEnum):
    """QAG roadmap phase identifier."""

    RESEARCH_VALIDATION = "research_validation"
    EXTENSION_BACKEND = "extension_backend"
    DECISION_ENGINE = "decision_engine"
    AGENTS_TOOLS = "agents_tools"
    WEBSITE = "website"
    LIVE_VISUALIZATION = "live_visualization"
    END_TO_END_VALIDATION = "end_to_end_validation"

class TaskStatus(StrEnum):
    """Server-authoritative task lifecycle state."""

    PLANNED = "Planned"
    READY = "Ready"
    ASSIGNED = "Assigned"
    IN_PROGRESS = "InProgress"
    VERIFICATION = "Verification"
    VERIFIED = "Verified"
    REWORK = "Rework"
    BLOCKED = "Blocked"

class AttemptOutcome(StrEnum):
    """Outcome of a task execution attempt."""

    IN_PROGRESS = "in_progress"
    COMPLETED_UNVERIFIED = "completed_unverified"
    VERIFIED = "verified"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    CANCELLED = "cancelled"
    CONFLICT_DETECTED = "conflict_detected"

class Priority(StrEnum):
    """Relative scheduling priority."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

class Severity(StrEnum):
    """Normalized finding severity."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

class FindingCategory(StrEnum):
    """Domain category for a finding."""

    TESTING = "testing"
    SECURITY = "security"
    ACCESSIBILITY = "accessibility"
    RUNTIME = "runtime"
    ARCHITECTURE = "architecture"
    VISUAL = "visual"
    DESIGN = "design"
    PERFORMANCE = "performance"
    VERIFICATION = "verification"
    CONFLICT = "conflict"
    COMPLIANCE = "compliance"

class FindingStatus(StrEnum):
    """Workflow state of a finding."""

    OPEN = "open"
    CONFIRMED = "confirmed"
    REWORK_REQUESTED = "rework_requested"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"
    FALSE_POSITIVE = "false_positive"

class CertaintyLabel(StrEnum):
    """Epistemic status of a claim, finding, or chat statement."""

    VERIFIED_FACT = "verified_fact"
    AGENT_REPORTED_UNVERIFIED = "agent_reported_unverified"
    INFERENCE = "inference"
    RECOMMENDATION = "recommendation"

class FileChangeType(StrEnum):
    """Normalized workspace or agent file change kind."""

    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"
    RENAMED = "renamed"

class EvidenceType(StrEnum):
    """Category of verification or execution evidence."""

    TEST_RUN = "test_run"
    LINT_RUN = "lint_run"
    SECURITY_SCAN = "security_scan"
    ACCESSIBILITY_AUDIT = "accessibility_audit"
    BROWSER_TRACE = "browser_trace"
    SCREENSHOT = "screenshot"
    MEASUREMENT = "measurement"
    DIFF = "diff"
    LOG = "log"
    COMMAND_OUTPUT = "command_output"
    STATIC_ANALYSIS = "static_analysis"
    AUDIT_REPORT = "audit_report"

class EvidenceResult(StrEnum):
    """Outcome recorded by an evidence artifact."""

    PASS = "pass"
    FAIL = "fail"
    WARN = "warn"
    ERROR = "error"
    INFO = "info"

class ApprovalDecision(StrEnum):
    """Developer decision on a consequential action or proposed change."""

    APPROVE = "approve"
    REJECT = "reject"
    REWORK = "rework"

class FileRef(ContractModel):
    path: RelativePath = Field(default=...)
    line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    column: int | None = Field(default=None, ge=1)
    end_column: int | None = Field(default=None, ge=1)
    snippet: str | None = Field(default=None, max_length=2000)

class TaskDependency(ContractModel):
    """Directed dependency edge from a task to a prerequisite task."""
    task_id: EntityId = Field(default=...)
    depends_on_task_id: EntityId = Field(default=...)

class TaskTransition(ContractModel):
    """Legal state machine transitions enforced server-side."""
    from_status: Literal['Planned', 'Ready', 'Assigned', 'InProgress', 'Verification', 'Rework', 'Blocked'] | None = Field(default=..., json_schema_extra={"nullable": True})
    to_status: TaskStatus = Field(default=...)

    @model_validator(mode="after")
    def _enforce_legal_transition(self) -> TaskTransition:
        allowed = {
            None: {"Planned"},
            "Planned": {"Ready"},
            "Ready": {"Assigned"},
            "Assigned": {"InProgress"},
            "InProgress": {"Verification", "Blocked", "Ready"},
            "Verification": {"Verified", "Rework"},
            "Rework": {"Ready"},
            "Blocked": {"Ready"},
        }
        if self.to_status.value not in allowed.get(self.from_status, set()):
            raise ValueError(f"Illegal transition: {self.from_status} -> {self.to_status.value}")
        return self

class Task(ContractModel):
    """Authoritative project plan task managed by the Central Decision Engine and Project State Manager."""
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    name: str = Field(default=..., min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=8000)
    phase: ProjectPhase | None = Field(default=None)
    status: TaskStatus = Field(default=...)
    priority: Priority = Field(default=...)
    owner: str = Field(default=..., min_length=1, max_length=128)
    scope: list[ScopeGlob] = Field(default=..., min_length=1)
    acceptance_criteria: list[str] = Field(default=..., min_length=1)
    depends_on: list[EntityId] = Field(default_factory=list)
    requirement_refs: list[EntityId] = Field(default_factory=list)
    current_attempt: int | None = Field(default=None, ge=1, json_schema_extra={"nullable": True})
    rework_count: int = Field(default=0, ge=0)
    rework_reason: str | None = Field(default=None, max_length=2000, json_schema_extra={"nullable": True})
    blocked_reason: str | None = Field(default=None, max_length=2000, json_schema_extra={"nullable": True})
    evidence_refs: list[EntityId] = Field(default_factory=list)
    version: int = Field(default=..., ge=1)
    created_at: Timestamp | None = Field(default=None)
    updated_at: Timestamp | None = Field(default=None)
    archived_at: datetime | None = Field(default=None, json_schema_extra={"nullable": True})

    @model_validator(mode="after")
    def _enforce_verified_requires_evidence(self) -> Task:
        if self.status == TaskStatus.VERIFIED and len(self.evidence_refs) < 1:
            raise ValueError("Task with status Verified must have >= 1 evidence_refs")
        return self

class Attempt(ContractModel):
    """Immutable record of a single specialist agent execution attempt on a task."""
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    task_id: EntityId = Field(default=...)
    attempt: int = Field(default=..., ge=1)
    agent: AgentIdentifier = Field(default=...)
    started_at: Timestamp = Field(default=...)
    ended_at: datetime | None = Field(default=None, json_schema_extra={"nullable": True})
    outcome: AttemptOutcome = Field(default=...)
    tool_calls_used: int = Field(default=0, ge=0)
    evidence_refs: list[EntityId] = Field(default_factory=list)
    failure_reason: str | None = Field(default=None, max_length=2000, json_schema_extra={"nullable": True})

class Evidence(ContractModel):
    """Immutable verification or tool execution evidence linking a task attempt to a stored artifact."""
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    task_id: EntityId = Field(default=...)
    attempt_id: EntityId = Field(default=...)
    attempt: int | None = Field(default=None, ge=1)
    type: EvidenceType = Field(default=...)
    artifact_ref: TypedRef = Field(default=...)
    result: EvidenceResult = Field(default=...)
    tool: ToolName | None = Field(default=None)
    summary: str | None = Field(default=None, max_length=2000)
    verified_by_auditor: bool = Field(default=False)
    checksum_sha256: str | None = Field(default=None, pattern='^[a-f0-9]{64}$')
    created_at: Timestamp | None = Field(default=None)
    metadata: dict[str, Any] | None = Field(default=None)

class ChangeRecord(ContractModel):
    """Observed workspace or Git file change reported by the IDE extension or agent execution."""
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    path: RelativePath = Field(default=...)
    previous_path: Annotated[str, _regex_validator('^(?![A-Za-z]:)(?![/\\\\])(?!.*(^|[/\\\\])\\.\\.($|[/\\\\]))[^\\x00]+$')] | None = Field(default=None, json_schema_extra={"nullable": True})
    change_type: FileChangeType = Field(default=...)
    task_id: str | None = Field(default=..., pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    association_evidence: Literal['task_scope', 'branch_name', 'developer_selected', 'agent_attempt', 'unassigned'] | None = Field(default='unassigned', json_schema_extra={"nullable": True})
    source: Literal['workspace_monitor', 'git_monitor', 'agent_sandbox'] = Field(default='workspace_monitor')
    diff_summary: str | None = Field(default=None, max_length=4000)
    branch: str | None = Field(default=None, max_length=256)
    commit_sha: str | None = Field(default=None, pattern='^[a-f0-9]{7,40}$')
    conflict_detected: bool = Field(default=False)
    detected_at: Timestamp = Field(default=...)

class NormalizedToolFinding(ContractModel):
    """Common normalized output shape emitted by Unified Tool Registry adapters and specialist agents before authoritative persistence."""
    schema_version: SchemaVersion | None = Field(default=None)
    tool: ToolName = Field(default=...)
    severity: Severity = Field(default=...)
    category: FindingCategory = Field(default=...)
    message: str = Field(default=..., min_length=1, max_length=4000)
    rule_id: str | None = Field(default=None, min_length=1, max_length=256)
    file: RelativePath | None = Field(default=None)
    line: int | None = Field(default=None, ge=1)
    end_line: int | None = Field(default=None, ge=1)
    column: int | None = Field(default=None, ge=1)
    end_column: int | None = Field(default=None, ge=1)
    file_refs: list[FileRef] | None = Field(default=None)
    evidence_ref: TypedRef = Field(default=...)
    reproducible: bool = Field(default=...)
    reproduction_steps: list[str] | None = Field(default=None)
    proposed_fix: str | None = Field(default=None, max_length=4000)

class FindingProposedFix(ContractModel):
    description: str = Field(default=..., min_length=1, max_length=4000)
    diff_ref: TypedRef | None = Field(default=None)
    requires_approval: bool = Field(default=True)

class Finding(ContractModel):
    """Persisted, traceable quality, security, accessibility, runtime, architecture, visual, or verification finding."""
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    task_id: str | None = Field(default=None, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    attempt: int | None = Field(default=None, ge=1, json_schema_extra={"nullable": True})
    category: FindingCategory = Field(default=...)
    severity: Severity = Field(default=...)
    status: FindingStatus = Field(default=...)
    title: str | None = Field(default=None, min_length=1, max_length=256)
    message: str = Field(default=..., min_length=1, max_length=4000)
    tool: ToolName | None = Field(default=None)
    agent: AgentIdentifier | None = Field(default=None)
    rule_id: str | None = Field(default=None, min_length=1, max_length=256)
    evidence_id: EntityId = Field(default=...)
    evidence_ref: TypedRef | None = Field(default=None)
    file_refs: list[FileRef] = Field(default=...)
    reproducible: bool = Field(default=False)
    reproduction_steps: list[str] = Field(default_factory=list)
    proposed_fix: FindingProposedFix | None = Field(default=None, json_schema_extra={"nullable": True})
    certainty: Literal['verified_fact', 'agent_reported_unverified'] = Field(default=...)
    verified_by_auditor: bool = Field(default=False)
    created_at: Timestamp | None = Field(default=None)
    updated_at: Timestamp | None = Field(default=None)

class AgentPermissions(ContractModel):
    network: bool = Field(default=False)
    network_allowlist: list[str] = Field(default_factory=list)
    install_dependencies: bool = Field(default=False)
    filesystem: Literal['none', 'workspace:read', 'scope:write', 'workspace:write'] = Field(default='workspace:read')
    requires_approval_for_patches: bool = Field(default=True)
    sensitive_commands: bool = Field(default=False)

class ExecutionLimits(ContractModel):
    timeout_s: int = Field(default=..., ge=1, le=7200)
    max_tool_calls: int = Field(default=..., ge=1, le=1000)
    memory_mb: int | None = Field(default=None, ge=64, le=65536)
    cpu_cores: float | None = Field(default=None, gt=0, le=64)
    max_pids: int | None = Field(default=None, ge=1, le=4096)

class AgentInputReworkContext(ContractModel):
    """Attached when the task re-enters execution after failed verification or rework approval."""
    reason: str = Field(default=..., min_length=1, max_length=2000)
    finding_refs: list[TypedRef] = Field(default=...)
    previous_attempt: int | None = Field(default=None, ge=1)

class AgentInput(ContractModel):
    """Uniform task-scoped input envelope issued by the Task Scheduler to any QAG specialist agent."""
    schema_version: SchemaVersion | None = Field(default=None)
    project_id: EntityId | None = Field(default=None)
    task_id: EntityId = Field(default=...)
    attempt: int = Field(default=..., ge=1)
    attempt_id: EntityId | None = Field(default=None)
    agent: AgentIdentifier | None = Field(default=None)
    objective: str = Field(default=..., min_length=1, max_length=4000)
    scope: list[ScopeGlob] = Field(default=..., min_length=1)
    acceptance_criteria: list[str] = Field(default=..., min_length=1)
    context_refs: list[TypedRef] = Field(default=...)
    allowed_tools: list[ToolName] = Field(default=...)
    permissions: AgentPermissions = Field(default=...)
    limits: ExecutionLimits = Field(default=...)
    rework_context: AgentInputReworkContext | None = Field(default=None, json_schema_extra={"nullable": True})
    issued_at: Timestamp | None = Field(default=None)

class ReportedChange(ContractModel):
    path: RelativePath = Field(default=...)
    type: FileChangeType = Field(default=...)
    previous_path: RelativePath | None = Field(default=None)
    patch_ref: TypedRef | None = Field(default=None)
    requires_approval: bool = Field(default=True)

class EvidenceAttachment(ContractModel):
    type: EvidenceType = Field(default=...)
    ref: TypedRef = Field(default=...)
    result: EvidenceResult = Field(default=...)
    tool: ToolName | None = Field(default=None)
    summary: str | None = Field(default=None, max_length=1000)

class HandoffRequest(ContractModel):
    target_agent: AgentIdentifier = Field(default=...)
    reason: str = Field(default=..., min_length=1, max_length=1000)
    context_refs: list[TypedRef] = Field(default_factory=list)

class AgentError(ContractModel):
    code: str = Field(default=..., min_length=1, max_length=128)
    message: str = Field(default=..., min_length=1, max_length=4000)
    retryable: bool = Field(default=...)

class AgentOutputMetrics(ContractModel):
    tool_calls_used: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, ge=0)

class AgentOutput(ContractModel):
    """Uniform output contract returned by specialist agents. Agents report 'completed_unverified' or terminal failure states, never 'verified'."""
    schema_version: SchemaVersion | None = Field(default=None)
    project_id: EntityId | None = Field(default=None)
    task_id: EntityId = Field(default=...)
    attempt: int = Field(default=..., ge=1)
    attempt_id: EntityId | None = Field(default=None)
    agent: AgentIdentifier | None = Field(default=None)
    status: Literal['completed_unverified', 'failed', 'timed_out', 'blocked', 'cancelled', 'conflict_detected'] = Field(default=...)
    summary: str = Field(default=..., min_length=1, max_length=8000)
    changes: list[ReportedChange] = Field(default=...)
    findings: list[NormalizedToolFinding] = Field(default=...)
    evidence: list[EvidenceAttachment] = Field(default=...)
    claims: list[str] = Field(default=...)
    handoff_requests: list[HandoffRequest] = Field(default_factory=list)
    error: None | AgentError = Field(default=None, json_schema_extra={"nullable": True})
    metrics: AgentOutputMetrics | None = Field(default=None)
    completed_at: Timestamp | None = Field(default=None)

class ProjectSettings(ContractModel):
    require_patch_approval: bool = Field(default=True)
    require_command_approval: bool = Field(default=True)
    allow_network_in_sandbox: bool = Field(default=False)
    model_provider: Literal['gemini', 'claude', 'openai', 'local'] = Field(default='gemini')
    model_consent_granted: bool = Field(default=False)
    upload_diff_mode: Literal['metadata_only', 'diff_summary', 'approved_content'] = Field(default='diff_summary')

class Project(ContractModel):
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    name: str = Field(default=..., min_length=1, max_length=200)
    owner: str = Field(default=..., min_length=1, max_length=128)
    repository_url: str | None = Field(default=None, max_length=512, json_schema_extra={"nullable": True})
    settings: ProjectSettings = Field(default=...)
    current_phase: ProjectPhase = Field(default=...)
    plan_version: int = Field(default=1, ge=1)
    plan_status: Literal['draft', 'pending_approval', 'active', 'rework_requested'] = Field(default='active')
    created_at: Timestamp | None = Field(default=None)
    updated_at: Timestamp | None = Field(default=None)

class Requirement(ContractModel):
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    text: str = Field(default=..., min_length=1, max_length=4000)
    source: str = Field(default=..., min_length=1, max_length=512)
    status: Literal['draft', 'planned', 'in_progress', 'verified', 'deferred'] = Field(default=...)

class Decision(ContractModel):
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    kind: Literal['plan_created', 'plan_revised', 'plan_approved', 'next_task_selected', 'task_assigned', 'verification_passed', 'rework_triggered', 'attempt_retry', 'provider_selected', 'conflict_reconciliation', 'escalation'] = Field(default=...)
    rationale: str = Field(default=..., min_length=1, max_length=4000)
    task_id: str | None = Field(default=None, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    evidence_refs: list[TypedRef] = Field(default_factory=list)
    created_at: Timestamp = Field(default=...)

class Approval(ContractModel):
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    subject_ref: TypedRef = Field(default=...)
    action_type: Literal['apply_patch', 'run_command', 'install_dependencies', 'network_access', 'plan_approval', 'plan_rework', 'model_consent_granted', 'other'] | None = Field(default=None)
    decision: ApprovalDecision = Field(default=...)
    actor: Actor = Field(default=...)
    comment: str | None = Field(default=None, max_length=2000, json_schema_extra={"nullable": True})
    created_at: Timestamp = Field(default=...)

class AuditLog(ContractModel):
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    project_id: EntityId | None = Field(default=None)
    actor: Actor = Field(default=...)
    action: str = Field(default=..., min_length=1, max_length=128)
    target: TypedRef = Field(default=...)
    created_at: Timestamp = Field(default=...)
    details: dict[str, Any] | None = Field(default=None)

class PlanRevision(ContractModel):
    schema_version: SchemaVersion | None = Field(default=None)
    id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    plan_version: int = Field(default=..., ge=1)
    revision_kind: Literal['initial', 'task_added', 'task_updated', 'dependency_updated', 'rework_added', 'reconciliation_added', 'reordered'] = Field(default=...)
    summary: str = Field(default=..., min_length=1, max_length=2000)
    affected_task_ids: list[EntityId] = Field(default=..., min_length=1)
    decision_id: str | None = Field(default=None, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    actor: Actor = Field(default=...)
    created_at: Timestamp = Field(default=...)

class EventType(StrEnum):
    """Canonical QAG event types documented in docs/EVENTS.md."""

    AGENT_ASSIGNED = "agent.assigned"
    AGENT_STARTED = "agent.started"
    TOOL_STARTED = "tool.started"
    TOOL_FINISHED = "tool.finished"
    AGENT_HANDOFF = "agent.handoff"
    AGENT_FINISHED = "agent.finished"
    VERIFICATION_STARTED = "verification.started"
    VERIFICATION_PASSED = "verification.passed"
    VERIFICATION_FAILED = "verification.failed"
    ATTEMPT_RETRY = "attempt.retry"
    TASK_STATUS_CHANGED = "task.status_changed"
    TASK_NEXT_SELECTED = "task.next_selected"
    CHANGE_DETECTED = "change.detected"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_RECORDED = "approval.recorded"
    PLAN_REVISED = "plan.revised"
    EVIDENCE_SUBMITTED = "evidence.submitted"

class EventEnvelope(ContractModel):
    """Immutable per-project event envelope shared across backend event persistence, SSE delivery, IDE extension, and Live Agent Activity Graph."""
    id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    sequence: int = Field(default=..., ge=1)
    type: EventType = Field(default=...)
    occurred_at: Timestamp = Field(default=...)
    task_id: str | None = Field(default=..., pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    attempt: int | None = Field(default=..., ge=1, json_schema_extra={"nullable": True})
    actor: Actor = Field(default=...)
    payload: dict[str, Any] = Field(default=...)
    schema_version: SchemaVersion = Field(default=...)

class AgentAssignedPayload(ContractModel):
    """Emitted when the Task Scheduler assigns a specialist agent to an eligible task."""
    agent: AgentIdentifier = Field(default=...)
    attempt_id: EntityId | None = Field(default=None)
    allowed_tools: list[ToolName] = Field(default=...)
    limits: ExecutionLimits | None = Field(default=None)
    rationale: str | None = Field(default=None, max_length=1000)

class AgentStartedPayload(ContractModel):
    """Emitted when a specialist agent begins executing an assigned task attempt."""
    agent: AgentIdentifier = Field(default=...)
    attempt_id: EntityId | None = Field(default=None)
    objective: str | None = Field(default=None, max_length=4000)
    scope: list[ScopeGlob] | None = Field(default=None)

class ToolStartedPayload(ContractModel):
    """Emitted when the Unified Tool Registry starts executing a validated tool call."""
    tool_name: ToolName = Field(default=...)
    call_id: EntityId = Field(default=...)
    adapter: Literal['library', 'cli', 'sdk', 'mcp', 'sandbox_service'] | None = Field(default=None)
    requires_approval: bool = Field(default=False)

class ToolFinishedPayload(ContractModel):
    """Emitted when a Unified Tool Registry call finishes, times out, or is denied."""
    tool_name: ToolName = Field(default=...)
    call_id: EntityId = Field(default=...)
    status: Literal['success', 'error', 'timeout', 'denied'] = Field(default=...)
    duration_ms: int | None = Field(default=None, ge=0)
    exit_code: int | None = Field(default=None, json_schema_extra={"nullable": True})
    evidence_ref: TypedRef | None = Field(default=None)
    error_code: str | None = Field(default=None, max_length=128)

class AgentHandoffPayload(ContractModel):
    """Emitted when work or verification context is explicitly handed from one agent to another."""
    from_agent: AgentIdentifier = Field(default=...)
    to_agent: AgentIdentifier = Field(default=...)
    reason: str = Field(default=..., min_length=1, max_length=1000)
    context_refs: list[TypedRef] = Field(default_factory=list)

class AgentFinishedPayload(ContractModel):
    """Emitted when a specialist agent finishes execution (reporting completed_unverified or a terminal failure state, never verified)."""
    agent: AgentIdentifier = Field(default=...)
    attempt_id: EntityId | None = Field(default=None)
    status: Literal['completed_unverified', 'failed', 'timed_out', 'blocked', 'cancelled', 'conflict_detected'] = Field(default=...)
    summary: str = Field(default=..., min_length=1, max_length=4000)
    evidence_refs: list[TypedRef] = Field(default_factory=list)
    finding_ids: list[EntityId] = Field(default_factory=list)
    changes_count: int | None = Field(default=None, ge=0)
    duration_ms: int | None = Field(default=None, ge=0)

class VerificationStartedPayload(ContractModel):
    """Emitted when the Verification Engine / Evidence Auditor begins checking acceptance criteria."""
    auditor: str = Field(default='verification-engine', min_length=1, max_length=128)
    criteria_count: int = Field(default=..., ge=1)
    evidence_refs: list[TypedRef] = Field(default_factory=list)

class VerificationPassedPayloadCriteriaResultsItem(ContractModel):
    criterion: str = Field(default=..., min_length=1, max_length=1000)
    passed: Literal[True] = Field(default=...)
    evidence_ref: TypedRef | None = Field(default=None)

class VerificationPassedPayload(ContractModel):
    """Emitted when the Verification Engine validates all acceptance criteria with attached evidence."""
    auditor: str = Field(default=..., min_length=1, max_length=128)
    evidence_refs: list[TypedRef] = Field(default=..., min_length=1)
    criteria_results: list[VerificationPassedPayloadCriteriaResultsItem] | None = Field(default=None)
    summary: str | None = Field(default=None, max_length=2000)

class VerificationFailedPayload(ContractModel):
    """Emitted when acceptance criteria or evidence validation fails, producing findings and triggering Rework."""
    auditor: str = Field(default=..., min_length=1, max_length=128)
    reason: str = Field(default=..., min_length=1, max_length=2000)
    finding_ids: list[EntityId] = Field(default=..., min_length=1)
    evidence_refs: list[TypedRef] = Field(default_factory=list)
    failed_criteria: list[str] = Field(default_factory=list)

class AttemptRetryPayload(ContractModel):
    """Emitted when a new execution attempt is scheduled after a failure, timeout, or rework decision."""
    previous_attempt: int = Field(default=..., ge=1)
    new_attempt: int = Field(default=..., ge=2)
    agent: AgentIdentifier = Field(default=...)
    reason: str = Field(default=..., min_length=1, max_length=2000)
    backoff_ms: int | None = Field(default=None, ge=0)

class TaskStatusChangedPayload(ContractModel):
    """Emitted on every server-enforced transition in the Task State Machine."""
    from_status: Literal['Planned', 'Ready', 'Assigned', 'InProgress', 'Verification', 'Rework', 'Blocked'] | None = Field(default=..., json_schema_extra={"nullable": True})
    to_status: TaskStatus = Field(default=...)
    task_version: int | None = Field(default=None, ge=1)
    reason: str | None = Field(default=None, max_length=2000)
    decision_id: EntityId | None = Field(default=None)
    evidence_refs: list[TypedRef] = Field(default_factory=list)

class TaskNextSelectedPayload(ContractModel):
    """Emitted when the Next-Step Decision Engine selects the next eligible task after dependency and readiness checks."""
    selected_task_id: EntityId = Field(default=...)
    rationale: str = Field(default=..., min_length=1, max_length=2000)
    decision_id: EntityId | None = Field(default=None)
    eligible_task_ids: list[EntityId] | None = Field(default=None)
    priority: Priority | None = Field(default=None)
    unblocks_count: int | None = Field(default=None, ge=0)

class ChangeDetectedPayloadChangesItem(ContractModel):
    change_id: EntityId | None = Field(default=None)
    path: RelativePath = Field(default=...)
    change_type: FileChangeType = Field(default=...)
    task_id: str | None = Field(default=..., pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    association_evidence: Literal['task_scope', 'branch_name', 'developer_selected', 'agent_attempt', 'unassigned'] | None = Field(default=None, json_schema_extra={"nullable": True})
    conflict_detected: bool = Field(default=False)

class ChangeDetectedPayload(ContractModel):
    """Emitted when workspace or Git changes are observed and synchronized to the project record."""
    source: Literal['workspace_monitor', 'git_monitor', 'agent_sandbox'] = Field(default=...)
    batch_id: EntityId | None = Field(default=None)
    branch: str | None = Field(default=None, max_length=256)
    commit_sha: str | None = Field(default=None, pattern='^[a-f0-9]{7,40}$')
    changes: list[ChangeDetectedPayloadChangesItem] = Field(default=..., min_length=1)

class ApprovalRequestedPayload(ContractModel):
    """Emitted when a consequential action (patch, command, dependency install, network access) requires explicit developer approval."""
    approval_id: EntityId = Field(default=...)
    action_type: Literal['apply_patch', 'run_command', 'install_dependencies', 'network_access', 'plan_approval', 'plan_rework', 'model_consent_granted', 'other'] = Field(default=...)
    subject_ref: TypedRef = Field(default=...)
    proposing_agent: AgentIdentifier | None = Field(default=None)
    summary: str = Field(default=..., min_length=1, max_length=2000)
    diff_ref: TypedRef | None = Field(default=None)
    evidence_refs: list[TypedRef] = Field(default_factory=list)

class ApprovalRecordedPayload(ContractModel):
    """Emitted when a developer records an approve, reject, or rework decision."""
    approval_id: EntityId = Field(default=...)
    subject_ref: TypedRef = Field(default=...)
    decision: ApprovalDecision = Field(default=...)
    comment: str | None = Field(default=None, max_length=2000, json_schema_extra={"nullable": True})

class PlanRevisedPayload(ContractModel):
    """Emitted when the Master Planner creates or updates the authoritative project plan."""
    plan_version: int = Field(default=..., ge=1)
    revision_kind: Literal['initial', 'task_added', 'task_updated', 'dependency_updated', 'rework_added', 'reconciliation_added', 'reordered'] = Field(default=...)
    summary: str = Field(default=..., min_length=1, max_length=2000)
    affected_task_ids: list[EntityId] = Field(default=..., min_length=1)
    decision_id: EntityId | None = Field(default=None)

class ErrorResponseDetailsItem(ContractModel):
    field: str = Field(default=..., min_length=1, max_length=256)
    reason: str = Field(default=..., min_length=1, max_length=1000)

class ErrorResponse(ContractModel):
    """Standard typed error payload returned by all backend HTTP endpoints."""
    code: Literal['validation_error', 'authentication_required', 'invalid_credentials', 'token_expired', 'forbidden', 'project_not_found', 'task_not_found', 'resource_not_found', 'conflict', 'invalid_state_transition', 'idempotency_mismatch', 'rate_limited', 'internal_error'] = Field(default=...)
    message: str = Field(default=..., min_length=1, max_length=2000)
    details: list[ErrorResponseDetailsItem] = Field(default_factory=list)
    request_id: str = Field(default=..., min_length=1, max_length=128)
    timestamp: Timestamp = Field(default=...)

class LoginRequest(ContractModel):
    email: str = Field(default=..., max_length=254)
    password: str = Field(default=..., min_length=8, max_length=256)
    client: Literal['vscode_extension', 'web', 'cli'] = Field(default='vscode_extension')

class RefreshRequest(ContractModel):
    refresh_token: str = Field(default=..., min_length=16, max_length=2048)

class TokenResponse(ContractModel):
    access_token: str = Field(default=..., min_length=16)
    refresh_token: str = Field(default=..., min_length=16)
    token_type: Literal['Bearer'] = Field(default=...)
    expires_in: int = Field(default=..., ge=60)
    scope: list[str] | None = Field(default=None)

class RegisterProjectRequestRequirementTextsItem(ContractModel):
    text: str = Field(default=..., min_length=1, max_length=4000)
    source: str = Field(default=..., min_length=1, max_length=512)

class RegisterProjectRequest(ContractModel):
    id: EntityId | None = Field(default=None)
    name: str = Field(default=..., min_length=1, max_length=200)
    repository_url: str | None = Field(default=None, max_length=512, json_schema_extra={"nullable": True})
    requirement_texts: list[RegisterProjectRequestRequirementTextsItem] = Field(default_factory=list)
    settings: ProjectSettings | None = Field(default=None)

class TaskCountsByStatus(ContractModel):
    Planned: int = Field(default=..., ge=0)
    Ready: int = Field(default=..., ge=0)
    Assigned: int = Field(default=..., ge=0)
    InProgress: int = Field(default=..., ge=0)
    Verification: int = Field(default=..., ge=0)
    Verified: int = Field(default=..., ge=0)
    Rework: int = Field(default=..., ge=0)
    Blocked: int = Field(default=..., ge=0)

class ProjectSummaryResponse(ContractModel):
    project: Project = Field(default=...)
    task_counts: TaskCountsByStatus = Field(default=...)
    open_findings_count: int = Field(default=..., ge=0)
    pending_approvals_count: int = Field(default=0, ge=0)
    last_sequence: int = Field(default=..., ge=0)
    last_sync_at: datetime | None = Field(default=None, json_schema_extra={"nullable": True})

class SyncChangeItem(ContractModel):
    path: RelativePath = Field(default=...)
    previous_path: Annotated[str, _regex_validator('^(?![A-Za-z]:)(?![/\\\\])(?!.*(^|[/\\\\])\\.\\.($|[/\\\\]))[^\\x00]+$')] | None = Field(default=None, json_schema_extra={"nullable": True})
    change_type: FileChangeType = Field(default=...)
    suggested_task_id: str | None = Field(default=None, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    association_evidence: Literal['task_scope', 'branch_name', 'developer_selected', 'unassigned'] | None = Field(default='unassigned', json_schema_extra={"nullable": True})
    diff_summary: str | None = Field(default=None, max_length=4000)
    detected_at: Timestamp = Field(default=...)

class SyncChangesRequest(ContractModel):
    batch_id: EntityId = Field(default=...)
    source: Literal['workspace_monitor', 'git_monitor'] = Field(default=...)
    branch: str | None = Field(default=None, max_length=256)
    commit_sha: str | None = Field(default=None, pattern='^[a-f0-9]{7,40}$')
    detected_doc_paths: list[RelativePath] = Field(default_factory=list)
    changes: list[SyncChangeItem] = Field(default=..., min_length=1, max_length=500)

class SyncChangesResponseConflictsItem(ContractModel):
    path: RelativePath = Field(default=...)
    conflicting_task_ids: list[EntityId] = Field(default=...)
    reason: str = Field(default=..., max_length=1000)

class SyncChangesResponse(ContractModel):
    batch_id: EntityId = Field(default=...)
    idempotent_replay: bool = Field(default=...)
    accepted_count: int = Field(default=..., ge=0)
    records: list[ChangeRecord] = Field(default=...)
    conflicts: list[SyncChangesResponseConflictsItem] = Field(default=...)

class MasterPlanResponse(ContractModel):
    """Authoritative project master plan and dependency graph returned by GET /projects/{id}/plan."""
    schema_version: SchemaVersion | None = Field(default=None)
    project_id: EntityId = Field(default=...)
    plan_version: int = Field(default=..., ge=1)
    plan_status: Literal['draft', 'pending_approval', 'active', 'rework_requested'] = Field(default='active')
    current_phase: ProjectPhase = Field(default=...)
    tasks: list[Task] = Field(default=...)
    dependencies: list[TaskDependency] = Field(default=...)
    next_eligible_task_ids: list[EntityId] = Field(default=...)
    recent_decisions: list[Decision] = Field(default_factory=list)
    revisions: list[PlanRevision] = Field(default_factory=list)
    updated_at: Timestamp = Field(default=...)

class TaskDetailResponse(ContractModel):
    """Task detail payload returned by GET /projects/{id}/tasks/{task_id}, including attempts, evidence, findings, and approvals."""
    schema_version: SchemaVersion | None = Field(default=None)
    task: Task = Field(default=...)
    dependencies: list[EntityId] = Field(default=...)
    dependents: list[EntityId] = Field(default=...)
    attempts: list[Attempt] = Field(default=...)
    evidence: list[Evidence] = Field(default=...)
    findings: list[Finding] = Field(default=...)
    linked_changes: list[ChangeRecord] = Field(default=...)
    approvals: list[Approval] = Field(default=...)
    decisions: list[Decision] = Field(default_factory=list)

class RecordApprovalRequest(ContractModel):
    subject_ref: TypedRef = Field(default=...)
    action_type: Literal['apply_patch', 'run_command', 'install_dependencies', 'network_access', 'plan_approval', 'plan_rework', 'model_consent_granted', 'other'] = Field(default='apply_patch')
    decision: ApprovalDecision = Field(default=...)
    comment: str | None = Field(default=None, max_length=2000, json_schema_extra={"nullable": True})
    expected_task_version: int | None = Field(default=None, ge=1, json_schema_extra={"nullable": True})

class ApprovalResponse(ContractModel):
    approval: Approval = Field(default=...)
    idempotent_replay: bool = Field(default=...)
    resulting_task_status: None | TaskStatus = Field(default=..., json_schema_extra={"nullable": True})

class FindingsListResponse(ContractModel):
    """Paginated quality, security, accessibility, runtime, architecture, and visual findings for GET /projects/{id}/findings."""
    schema_version: SchemaVersion | None = Field(default=None)
    project_id: EntityId = Field(default=...)
    findings: list[Finding] = Field(default=...)
    total: int = Field(default=..., ge=0)
    next_cursor: str | None = Field(default=None, json_schema_extra={"nullable": True})

class ChatRequest(ContractModel):
    question: str = Field(default=..., min_length=1, max_length=4000)
    conversation_id: str | None = Field(default=None, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    focus_task_id: str | None = Field(default=None, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})

class ChatCitation(ContractModel):
    record_ref: TypedRef = Field(default=...)
    record_type: Literal['task', 'change', 'finding', 'evidence', 'decision', 'requirement', 'plan', 'approval'] = Field(default=...)
    summary: str = Field(default=..., min_length=1, max_length=500)

class GroundedSegment(ContractModel):
    text: str = Field(default=..., min_length=1, max_length=4000)
    certainty: CertaintyLabel = Field(default=...)
    record_refs: list[TypedRef] = Field(default=...)

    @model_validator(mode="after")
    def _enforce_verified_fact_refs(self) -> GroundedSegment:
        if self.certainty == CertaintyLabel.VERIFIED_FACT and len(self.record_refs) < 1:
            raise ValueError("verified_fact segment requires >= 1 record_refs")
        return self

class ChatResponse(ContractModel):
    schema_version: SchemaVersion | None = Field(default=None)
    answer_id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    conversation_id: str | None = Field(default=None, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    answer: str = Field(default=..., min_length=1, max_length=16000)
    segments: list[GroundedSegment] = Field(default=..., min_length=1)
    citations: list[ChatCitation] = Field(default=...)
    grounded_at: Timestamp = Field(default=...)
    context_sequence: int = Field(default=0, ge=0)
    idempotent_replay: bool = Field(default=False)
    data_stale: bool = Field(default=False)
    private_ide_chat_accessed: Literal[False] = Field(default=...)

class RevokeTokenRequest(ContractModel):
    token: str = Field(default=..., min_length=16, max_length=2048)
    token_type_hint: Literal['access_token', 'refresh_token'] = Field(default='refresh_token')

class RevokeTokenResponse(ContractModel):
    revoked: bool = Field(default=...)

class ProjectListResponse(ContractModel):
    projects: list[Project] = Field(default=...)
    total: int = Field(default=..., ge=0)

class PlanActionRequest(ContractModel):
    mode: Literal['generate', 'submit'] = Field(default=...)
    tasks: list[Task] = Field(default_factory=list)
    dependencies: list[TaskDependency] = Field(default_factory=list)
    summary: str | None = Field(default=None, max_length=2000)

class TaskListResponse(ContractModel):
    project_id: EntityId = Field(default=...)
    tasks: list[Task] = Field(default=...)
    total: int = Field(default=..., ge=0)

class PendingApprovalItem(ContractModel):
    approval_id: EntityId = Field(default=...)
    action_type: Literal['apply_patch', 'run_command', 'install_dependencies', 'network_access', 'plan_approval', 'plan_rework', 'model_consent_granted', 'other'] = Field(default=...)
    subject_ref: TypedRef = Field(default=...)
    task_id: str | None = Field(default=None, pattern='^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$', json_schema_extra={"nullable": True})
    summary: str = Field(default=..., min_length=1, max_length=2000)
    diff_ref: TypedRef | None = Field(default=None)
    evidence_refs: list[TypedRef] = Field(default_factory=list)
    requested_at: Timestamp = Field(default=...)

class ApprovalListResponse(ContractModel):
    project_id: EntityId = Field(default=...)
    pending: list[PendingApprovalItem] = Field(default=...)
    recorded: list[Approval] = Field(default=...)

class ArtifactDetailResponse(ContractModel):
    artifact_id: EntityId = Field(default=...)
    project_id: EntityId = Field(default=...)
    content_type: str = Field(default=..., min_length=1, max_length=128)
    checksum_sha256: str = Field(default=..., pattern='^[a-f0-9]{64}$')
    content: str = Field(default=..., max_length=200000)
    created_at: Timestamp | None = Field(default=None)

class EventListResponse(ContractModel):
    project_id: EntityId = Field(default=...)
    events: list[EventEnvelope] = Field(default=...)
    next_sequence: int | None = Field(default=None, ge=1, json_schema_extra={"nullable": True})

class ChangeListResponse(ContractModel):
    project_id: EntityId = Field(default=...)
    changes: list[ChangeRecord] = Field(default=...)
    total: int = Field(default=..., ge=0)

class UpdateSettingsRequest(ContractModel):
    require_patch_approval: bool | None = Field(default=None)
    require_command_approval: bool | None = Field(default=None)
    allow_network_in_sandbox: bool | None = Field(default=None)
    model_provider: Literal['gemini', 'claude', 'openai', 'local'] | None = Field(default=None)
    model_consent_granted: bool | None = Field(default=None)
    upload_diff_mode: Literal['metadata_only', 'diff_summary', 'approved_content'] | None = Field(default=None)
