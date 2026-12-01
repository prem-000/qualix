// DO NOT EDIT BY HAND. Generated from packages/ JSON Schemas & OpenAPI via scripts/codegen.py.

import type {
  Actor,
  AgentIdentifier,
  ApprovalDecision,
  EntityId,
  ExecutionLimits,
  FileChangeType,
  Priority,
  RelativePath,
  SchemaVersion,
  ScopeGlob,
  TaskStatus,
  Timestamp,
  ToolName,
  TypedRef,
} from '@qag/shared-types';

export type EventType =
  | "agent.assigned"
  | "agent.started"
  | "tool.started"
  | "tool.finished"
  | "agent.handoff"
  | "agent.finished"
  | "verification.started"
  | "verification.passed"
  | "verification.failed"
  | "attempt.retry"
  | "task.status_changed"
  | "task.next_selected"
  | "change.detected"
  | "approval.requested"
  | "approval.recorded"
  | "plan.revised"
  | "evidence.submitted";

export interface EventEnvelope<TPayload = Record<string, unknown>> {
  id: EntityId;
  project_id: EntityId;
  sequence: number;
  type: EventType;
  occurred_at: Timestamp;
  task_id: string | null;
  attempt: number | null;
  actor: Actor;
  payload: TPayload;
  schema_version: SchemaVersion;
}

export interface AgentAssignedPayload {
  agent: AgentIdentifier;
  attempt_id?: EntityId;
  allowed_tools: ToolName[];
  limits?: ExecutionLimits;
  rationale?: string;
}

export interface AgentAssignedEvent extends EventEnvelope<AgentAssignedPayload> {
  type: "agent.assigned";
  task_id: EntityId;
  attempt: number;
  payload: AgentAssignedPayload;
}

export interface EvidenceSubmittedPayload {
  evidence_id: EntityId;
  artifact_ref: string;
  type: string;
  result: string;
  tool?: string | null;
}

export interface EvidenceSubmittedEvent extends EventEnvelope<EvidenceSubmittedPayload> {
  type: "evidence.submitted";
  task_id: EntityId;
  attempt: number;
  payload: EvidenceSubmittedPayload;
}

export interface AgentStartedPayload {
  agent: AgentIdentifier;
  attempt_id?: EntityId;
  objective?: string;
  scope?: ScopeGlob[];
}

export interface AgentStartedEvent extends EventEnvelope<AgentStartedPayload> {
  type: "agent.started";
  task_id: EntityId;
  attempt: number;
  payload: AgentStartedPayload;
}

export interface ToolStartedPayload {
  tool_name: ToolName;
  call_id: EntityId;
  adapter?: "library" | "cli" | "sdk" | "mcp" | "sandbox_service";
  requires_approval?: boolean;
}

export interface ToolStartedEvent extends EventEnvelope<ToolStartedPayload> {
  type: "tool.started";
  task_id: EntityId;
  attempt: number;
  payload: ToolStartedPayload;
}

export interface ToolFinishedPayload {
  tool_name: ToolName;
  call_id: EntityId;
  status: "success" | "error" | "timeout" | "denied";
  duration_ms?: number;
  exit_code?: number | null;
  evidence_ref?: TypedRef;
  error_code?: string;
}

export interface ToolFinishedEvent extends EventEnvelope<ToolFinishedPayload> {
  type: "tool.finished";
  task_id: EntityId;
  attempt: number;
  payload: ToolFinishedPayload;
}

export interface AgentHandoffPayload {
  from_agent: AgentIdentifier;
  to_agent: AgentIdentifier;
  reason: string;
  context_refs?: TypedRef[];
}

export interface AgentHandoffEvent extends EventEnvelope<AgentHandoffPayload> {
  type: "agent.handoff";
  task_id: EntityId;
  attempt: number;
  payload: AgentHandoffPayload;
}

export interface AgentFinishedPayload {
  agent: AgentIdentifier;
  attempt_id?: EntityId;
  status: "completed_unverified" | "failed" | "timed_out" | "blocked" | "cancelled" | "conflict_detected";
  summary: string;
  evidence_refs?: TypedRef[];
  finding_ids?: EntityId[];
  changes_count?: number;
  duration_ms?: number;
}

export interface AgentFinishedEvent extends EventEnvelope<AgentFinishedPayload> {
  type: "agent.finished";
  task_id: EntityId;
  attempt: number;
  payload: AgentFinishedPayload;
}

export interface VerificationStartedPayload {
  auditor?: string;
  criteria_count: number;
  evidence_refs?: TypedRef[];
}

export interface VerificationStartedEvent extends EventEnvelope<VerificationStartedPayload> {
  type: "verification.started";
  task_id: EntityId;
  attempt: number;
  payload: VerificationStartedPayload;
}

export interface CriterionResult {
  criterion: string;
  passed: true;
  evidence_ref?: TypedRef;
}

export interface VerificationPassedPayload {
  auditor: string;
  evidence_refs: TypedRef[];
  criteria_results?: CriterionResult[];
  summary?: string;
}

export interface VerificationPassedEvent extends EventEnvelope<VerificationPassedPayload> {
  type: "verification.passed";
  task_id: EntityId;
  attempt: number;
  payload: VerificationPassedPayload;
}

export interface VerificationFailedPayload {
  auditor: string;
  reason: string;
  finding_ids: EntityId[];
  evidence_refs?: TypedRef[];
  failed_criteria?: string[];
}

export interface VerificationFailedEvent extends EventEnvelope<VerificationFailedPayload> {
  type: "verification.failed";
  task_id: EntityId;
  attempt: number;
  payload: VerificationFailedPayload;
}

export interface AttemptRetryPayload {
  previous_attempt: number;
  new_attempt: number;
  agent: AgentIdentifier;
  reason: string;
  backoff_ms?: number;
}

export interface AttemptRetryEvent extends EventEnvelope<AttemptRetryPayload> {
  type: "attempt.retry";
  task_id: EntityId;
  attempt: number;
  payload: AttemptRetryPayload;
}

export interface TaskStatusChangedPayload {
  from_status: null | "Planned" | "Ready" | "Assigned" | "InProgress" | "Verification" | "Rework" | "Blocked" | null;
  to_status: TaskStatus;
  task_version?: number;
  reason?: string;
  decision_id?: EntityId;
  evidence_refs?: TypedRef[];
}

export interface TaskStatusChangedEvent extends EventEnvelope<TaskStatusChangedPayload> {
  type: "task.status_changed";
  task_id: EntityId;
  payload: TaskStatusChangedPayload;
}

export interface TaskNextSelectedPayload {
  selected_task_id: EntityId;
  rationale: string;
  decision_id?: EntityId;
  eligible_task_ids?: EntityId[];
  priority?: Priority;
  unblocks_count?: number;
}

export interface TaskNextSelectedEvent extends EventEnvelope<TaskNextSelectedPayload> {
  type: "task.next_selected";
  task_id: EntityId | null;
  payload: TaskNextSelectedPayload;
}

export interface DetectedChangeItem {
  change_id?: EntityId;
  path: RelativePath;
  change_type: FileChangeType;
  task_id: string | null;
  association_evidence?: null | "task_scope" | "branch_name" | "developer_selected" | "agent_attempt" | "unassigned" | null;
  conflict_detected?: boolean;
}

export interface ChangeDetectedPayload {
  source: "workspace_monitor" | "git_monitor" | "agent_sandbox";
  batch_id?: EntityId;
  branch?: string;
  commit_sha?: string;
  changes: DetectedChangeItem[];
}

export interface ChangeDetectedEvent extends EventEnvelope<ChangeDetectedPayload> {
  type: "change.detected";
  payload: ChangeDetectedPayload;
}

export interface ApprovalRequestedPayload {
  approval_id: EntityId;
  action_type: "apply_patch" | "run_command" | "install_dependencies" | "network_access" | "plan_approval" | "plan_rework" | "model_consent_granted" | "other";
  subject_ref: TypedRef;
  proposing_agent?: AgentIdentifier;
  summary: string;
  diff_ref?: TypedRef;
  evidence_refs?: TypedRef[];
}

export interface ApprovalRequestedEvent extends EventEnvelope<ApprovalRequestedPayload> {
  type: "approval.requested";
  payload: ApprovalRequestedPayload;
}

export interface ApprovalRecordedPayload {
  approval_id: EntityId;
  subject_ref: TypedRef;
  decision: ApprovalDecision;
  comment?: string | null;
}

export interface ApprovalRecordedEvent extends EventEnvelope<ApprovalRecordedPayload> {
  type: "approval.recorded";
  payload: ApprovalRecordedPayload;
}

export interface PlanRevisedPayload {
  plan_version: number;
  revision_kind: "initial" | "task_added" | "task_updated" | "dependency_updated" | "rework_added" | "reconciliation_added" | "reordered";
  summary: string;
  affected_task_ids: EntityId[];
  decision_id?: EntityId;
}

export interface PlanRevisedEvent extends EventEnvelope<PlanRevisedPayload> {
  type: "plan.revised";
  task_id: EntityId | null;
  attempt: number | null;
  payload: PlanRevisedPayload;
}

export type ProjectEvent =
  | AgentAssignedEvent
  | EvidenceSubmittedEvent
  | AgentStartedEvent
  | ToolStartedEvent
  | ToolFinishedEvent
  | AgentHandoffEvent
  | AgentFinishedEvent
  | VerificationStartedEvent
  | VerificationPassedEvent
  | VerificationFailedEvent
  | AttemptRetryEvent
  | TaskStatusChangedEvent
  | TaskNextSelectedEvent
  | ChangeDetectedEvent
  | ApprovalRequestedEvent
  | ApprovalRecordedEvent
  | PlanRevisedEvent;
