// DO NOT EDIT BY HAND. Generated from packages/ JSON Schemas & OpenAPI via scripts/codegen.py.

export type SchemaVersion = number;
export type Timestamp = string;
export type EntityId = string;
export type TypedRef = string;
export type RelativePath = string;
export type ScopeGlob = string;
export type ToolName = string;
export type ActorKind = "agent" | "system" | "user" | "tool" | "extension";
export type AgentIdentifier = "change_intelligence" | "requirement_traceability" | "implementation" | "architecture" | "security" | "testing" | "runtime_behaviour" | "design_intelligence_supervisor" | "evidence_auditor" | "design_thinking" | "layout_composition" | "responsive_design" | "component_intelligence" | "typography_colour" | "accessibility" | "interaction_ux" | "visual_consistency" | "visual_regression" | "design_evidence_auditor";
export type ProjectPhase = "research_validation" | "extension_backend" | "decision_engine" | "agents_tools" | "website" | "live_visualization" | "end_to_end_validation";
export type TaskStatus = "Planned" | "Ready" | "Assigned" | "InProgress" | "Verification" | "Verified" | "Rework" | "Blocked";
export type AttemptOutcome = "in_progress" | "completed_unverified" | "verified" | "failed" | "timed_out" | "cancelled" | "conflict_detected";
export type Priority = "critical" | "high" | "medium" | "low";
export type Severity = "critical" | "high" | "medium" | "low" | "info";
export type FindingCategory = "testing" | "security" | "accessibility" | "runtime" | "architecture" | "visual" | "design" | "performance" | "verification" | "conflict" | "compliance";
export type FindingStatus = "open" | "confirmed" | "rework_requested" | "resolved" | "dismissed" | "false_positive";
export type CertaintyLabel = "verified_fact" | "agent_reported_unverified" | "inference" | "recommendation";
export type FileChangeType = "added" | "modified" | "deleted" | "renamed";
export type EvidenceType = "test_run" | "lint_run" | "security_scan" | "accessibility_audit" | "browser_trace" | "screenshot" | "measurement" | "diff" | "log" | "command_output" | "static_analysis" | "audit_report";
export type EvidenceResult = "pass" | "fail" | "warn" | "error" | "info";
export type ApprovalDecision = "approve" | "reject" | "rework";

export interface Actor {
  kind: ActorKind;
  name: string;
  id?: EntityId;
}

export interface FileRef {
  path: RelativePath;
  line?: number;
  end_line?: number;
  column?: number;
  end_column?: number;
  snippet?: string;
}

export interface Task {
  schema_version?: SchemaVersion;
  id: EntityId;
  project_id: EntityId;
  name: string;
  description?: string;
  phase?: ProjectPhase;
  status: TaskStatus;
  priority: Priority;
  owner: string;
  scope: ScopeGlob[];
  acceptance_criteria: string[];
  depends_on?: EntityId[];
  requirement_refs?: EntityId[];
  current_attempt?: number | null;
  rework_count?: number;
  rework_reason?: string | null;
  blocked_reason?: string | null;
  evidence_refs?: EntityId[];
  version: number;
  created_at?: Timestamp;
  updated_at?: Timestamp;
  archived_at?: string | null;
}

export interface TaskDependency {
  task_id: EntityId;
  depends_on_task_id: EntityId;
}

export interface TaskTransition {
  from_status: null | "Planned" | "Ready" | "Assigned" | "InProgress" | "Verification" | "Rework" | "Blocked" | null;
  to_status: TaskStatus;
}

export interface Attempt {
  schema_version?: SchemaVersion;
  id: EntityId;
  task_id: EntityId;
  attempt: number;
  agent: AgentIdentifier;
  started_at: Timestamp;
  ended_at?: string | null;
  outcome: AttemptOutcome;
  tool_calls_used?: number;
  evidence_refs?: EntityId[];
  failure_reason?: string | null;
}

export interface Evidence {
  schema_version?: SchemaVersion;
  id: EntityId;
  project_id: EntityId;
  task_id: EntityId;
  attempt_id: EntityId;
  attempt?: number;
  type: EvidenceType;
  artifact_ref: TypedRef;
  result: EvidenceResult;
  tool?: ToolName;
  summary?: string;
  verified_by_auditor?: boolean;
  checksum_sha256?: string;
  created_at?: Timestamp;
  metadata?: Record<string, unknown>;
}

export interface ChangeRecord {
  schema_version?: SchemaVersion;
  id: EntityId;
  project_id: EntityId;
  path: RelativePath;
  previous_path?: string | null;
  change_type: FileChangeType;
  task_id: string | null;
  association_evidence?: null | "task_scope" | "branch_name" | "developer_selected" | "agent_attempt" | "unassigned" | null;
  source?: "workspace_monitor" | "git_monitor" | "agent_sandbox";
  diff_summary?: string;
  branch?: string;
  commit_sha?: string;
  conflict_detected?: boolean;
  detected_at: Timestamp;
}

export interface NormalizedToolFinding {
  schema_version?: SchemaVersion;
  tool: ToolName;
  severity: Severity;
  category: FindingCategory;
  message: string;
  rule_id?: string;
  file?: RelativePath;
  line?: number;
  end_line?: number;
  column?: number;
  end_column?: number;
  file_refs?: FileRef[];
  evidence_ref: TypedRef;
  reproducible: boolean;
  reproduction_steps?: string[];
  proposed_fix?: string;
}

export interface ProposedFix {
  description: string;
  diff_ref?: TypedRef;
  requires_approval?: boolean;
}

export interface Finding {
  schema_version?: SchemaVersion;
  id: EntityId;
  project_id: EntityId;
  task_id?: string | null;
  attempt?: number | null;
  category: FindingCategory;
  severity: Severity;
  status: FindingStatus;
  title?: string;
  message: string;
  tool?: ToolName;
  agent?: AgentIdentifier;
  rule_id?: string;
  evidence_id: EntityId;
  evidence_ref?: TypedRef;
  file_refs: FileRef[];
  reproducible?: boolean;
  reproduction_steps?: string[];
  proposed_fix?: ProposedFix | null;
  certainty: "verified_fact" | "agent_reported_unverified";
  verified_by_auditor?: boolean;
  created_at?: Timestamp;
  updated_at?: Timestamp;
}

export interface AgentPermissions {
  network: boolean;
  network_allowlist?: string[];
  install_dependencies: boolean;
  filesystem?: "none" | "workspace:read" | "scope:write" | "workspace:write";
  requires_approval_for_patches?: boolean;
  sensitive_commands?: boolean;
}

export interface ExecutionLimits {
  timeout_s: number;
  max_tool_calls: number;
  memory_mb?: number;
  cpu_cores?: number;
  max_pids?: number;
}

export interface ReworkContext {
  reason: string;
  finding_refs: TypedRef[];
  previous_attempt?: number;
}

export interface AgentInput {
  schema_version?: SchemaVersion;
  project_id?: EntityId;
  task_id: EntityId;
  attempt: number;
  attempt_id?: EntityId;
  agent?: AgentIdentifier;
  objective: string;
  scope: ScopeGlob[];
  acceptance_criteria: string[];
  context_refs: TypedRef[];
  allowed_tools: ToolName[];
  permissions: AgentPermissions;
  limits: ExecutionLimits;
  rework_context?: ReworkContext | null;
  issued_at?: Timestamp;
}

export interface ReportedChange {
  path: RelativePath;
  type: FileChangeType;
  previous_path?: RelativePath;
  patch_ref?: TypedRef;
  requires_approval?: boolean;
}

export interface EvidenceAttachment {
  type: EvidenceType;
  ref: TypedRef;
  result: EvidenceResult;
  tool?: ToolName;
  summary?: string;
}

export interface HandoffRequest {
  target_agent: AgentIdentifier;
  reason: string;
  context_refs?: TypedRef[];
}

export interface AgentError {
  code: string;
  message: string;
  retryable: boolean;
}

export interface AgentMetrics {
  tool_calls_used?: number;
  duration_ms?: number;
}

export interface AgentOutput {
  schema_version?: SchemaVersion;
  project_id?: EntityId;
  task_id: EntityId;
  attempt: number;
  attempt_id?: EntityId;
  agent?: AgentIdentifier;
  status: "completed_unverified" | "failed" | "timed_out" | "blocked" | "cancelled" | "conflict_detected";
  summary: string;
  changes: ReportedChange[];
  findings: NormalizedToolFinding[];
  evidence: EvidenceAttachment[];
  claims: string[];
  handoff_requests?: HandoffRequest[];
  error?: null | AgentError;
  metrics?: AgentMetrics;
  completed_at?: Timestamp;
}

export interface ProjectSettings {
  require_patch_approval?: boolean;
  require_command_approval?: boolean;
  allow_network_in_sandbox?: boolean;
  model_provider?: "gemini" | "claude" | "openai" | "local";
  model_consent_granted?: boolean;
  upload_diff_mode?: "metadata_only" | "diff_summary" | "approved_content";
}

export interface Project {
  schema_version?: SchemaVersion;
  id: EntityId;
  name: string;
  owner: string;
  repository_url?: string | null;
  settings: ProjectSettings;
  current_phase: ProjectPhase;
  plan_version?: number;
  plan_status?: "draft" | "pending_approval" | "active" | "rework_requested";
  created_at?: Timestamp;
  updated_at?: Timestamp;
}

export interface Requirement {
  schema_version?: SchemaVersion;
  id: EntityId;
  project_id: EntityId;
  text: string;
  source: string;
  status: "draft" | "planned" | "in_progress" | "verified" | "deferred";
}

export interface Decision {
  schema_version?: SchemaVersion;
  id: EntityId;
  project_id: EntityId;
  kind: "plan_created" | "plan_revised" | "plan_approved" | "next_task_selected" | "task_assigned" | "verification_passed" | "rework_triggered" | "attempt_retry" | "provider_selected" | "conflict_reconciliation" | "escalation";
  rationale: string;
  task_id?: string | null;
  evidence_refs?: TypedRef[];
  created_at: Timestamp;
}

export interface Approval {
  schema_version?: SchemaVersion;
  id: EntityId;
  project_id: EntityId;
  subject_ref: TypedRef;
  action_type?: "apply_patch" | "run_command" | "install_dependencies" | "network_access" | "plan_approval" | "plan_rework" | "model_consent_granted" | "other";
  decision: ApprovalDecision;
  actor: Actor;
  comment?: string | null;
  created_at: Timestamp;
}

export interface AuditLog {
  schema_version?: SchemaVersion;
  id: EntityId;
  project_id?: EntityId;
  actor: Actor;
  action: string;
  target: TypedRef;
  created_at: Timestamp;
  details?: Record<string, unknown>;
}

export interface PlanRevision {
  schema_version?: SchemaVersion;
  id: EntityId;
  project_id: EntityId;
  plan_version: number;
  revision_kind: "initial" | "task_added" | "task_updated" | "dependency_updated" | "rework_added" | "reconciliation_added" | "reordered";
  summary: string;
  affected_task_ids: EntityId[];
  decision_id?: string | null;
  actor: Actor;
  created_at: Timestamp;
}
