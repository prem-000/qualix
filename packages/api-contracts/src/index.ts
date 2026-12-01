// DO NOT EDIT BY HAND. Generated from packages/ JSON Schemas & OpenAPI via scripts/codegen.py.

import type {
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
  FindingCategory,
  FindingStatus,
  PlanRevision,
  Priority,
  Project,
  ProjectPhase,
  ProjectSettings,
  RelativePath,
  SchemaVersion,
  Severity,
  Task,
  TaskDependency,
  TaskStatus,
  Timestamp,
  TypedRef,
} from '@qag/shared-types';
import type { ProjectEvent } from '@qag/event-schemas';

export type ErrorCode =
  | "validation_error"
  | "authentication_required"
  | "invalid_credentials"
  | "token_expired"
  | "forbidden"
  | "project_not_found"
  | "task_not_found"
  | "resource_not_found"
  | "conflict"
  | "invalid_state_transition"
  | "idempotency_mismatch"
  | "rate_limited"
  | "internal_error";

export interface ErrorDetail {
  field: string;
  reason: string;
}

export interface ErrorResponse {
  code: "validation_error" | "authentication_required" | "invalid_credentials" | "token_expired" | "forbidden" | "project_not_found" | "task_not_found" | "resource_not_found" | "conflict" | "invalid_state_transition" | "idempotency_mismatch" | "rate_limited" | "internal_error";
  message: string;
  details?: ErrorDetail[];
  request_id: string;
  timestamp: Timestamp;
}

export interface LoginRequest {
  email: string;
  password: string;
  client?: "vscode_extension" | "web" | "cli";
}

export interface RefreshRequest {
  refresh_token: string;
}

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: "Bearer";
  expires_in: number;
  scope?: string[];
}

export interface RequirementInput {
  text: string;
  source: string;
}

export interface RegisterProjectRequest {
  id?: EntityId;
  name: string;
  repository_url?: string | null;
  requirement_texts?: RequirementInput[];
  settings?: ProjectSettings;
}

export interface TaskCountsByStatus {
  Planned: number;
  Ready: number;
  Assigned: number;
  InProgress: number;
  Verification: number;
  Verified: number;
  Rework: number;
  Blocked: number;
}

export interface ProjectSummaryResponse {
  project: Project;
  task_counts: TaskCountsByStatus;
  open_findings_count: number;
  pending_approvals_count?: number;
  last_sequence: number;
  last_sync_at?: string | null;
}

export interface SyncChangeItem {
  path: RelativePath;
  previous_path?: string | null;
  change_type: FileChangeType;
  suggested_task_id?: string | null;
  association_evidence?: null | "task_scope" | "branch_name" | "developer_selected" | "unassigned" | null;
  diff_summary?: string;
  detected_at: Timestamp;
}

export interface SyncChangesRequest {
  batch_id: EntityId;
  source: "workspace_monitor" | "git_monitor";
  branch?: string;
  commit_sha?: string;
  detected_doc_paths?: RelativePath[];
  changes: SyncChangeItem[];
}

export interface ChangeConflict {
  path: RelativePath;
  conflicting_task_ids: EntityId[];
  reason: string;
}

export interface SyncChangesResponse {
  batch_id: EntityId;
  idempotent_replay: boolean;
  accepted_count: number;
  records: ChangeRecord[];
  conflicts: ChangeConflict[];
}

export interface MasterPlanResponse {
  schema_version?: SchemaVersion;
  project_id: EntityId;
  plan_version: number;
  plan_status?: "draft" | "pending_approval" | "active" | "rework_requested";
  current_phase: ProjectPhase;
  tasks: Task[];
  dependencies: TaskDependency[];
  next_eligible_task_ids: EntityId[];
  recent_decisions?: Decision[];
  revisions?: PlanRevision[];
  updated_at: Timestamp;
}

export interface TaskDetailResponse {
  schema_version?: SchemaVersion;
  task: Task;
  dependencies: EntityId[];
  dependents: EntityId[];
  attempts: Attempt[];
  evidence: Evidence[];
  findings: Finding[];
  linked_changes: ChangeRecord[];
  approvals: Approval[];
  decisions?: Decision[];
}

export interface FindingsListResponse {
  schema_version?: SchemaVersion;
  project_id: EntityId;
  findings: Finding[];
  total: number;
  next_cursor: string | null;
}

export interface RecordApprovalRequest {
  subject_ref: TypedRef;
  action_type?: "apply_patch" | "run_command" | "install_dependencies" | "network_access" | "plan_approval" | "plan_rework" | "model_consent_granted" | "other";
  decision: ApprovalDecision;
  comment?: string | null;
  expected_task_version?: number | null;
}

export interface ApprovalResponse {
  approval: Approval;
  idempotent_replay: boolean;
  resulting_task_status: null | TaskStatus;
}

export interface ChatRequest {
  question: string;
  conversation_id?: string | null;
  focus_task_id?: string | null;
}

export interface ChatCitation {
  record_ref: TypedRef;
  record_type: "task" | "change" | "finding" | "evidence" | "decision" | "requirement" | "plan" | "approval";
  summary: string;
}

export interface GroundedSegment {
  text: string;
  certainty: CertaintyLabel;
  record_refs: TypedRef[];
}

export interface ChatResponse {
  schema_version?: SchemaVersion;
  answer_id: EntityId;
  project_id: EntityId;
  conversation_id?: string | null;
  answer: string;
  segments: GroundedSegment[];
  citations: ChatCitation[];
  grounded_at: Timestamp;
  context_sequence?: number;
  idempotent_replay?: boolean;
  data_stale?: boolean;
  private_ide_chat_accessed: false;
}

export interface RevokeTokenRequest {
  token: string;
  token_type_hint?: "access_token" | "refresh_token";
}

export interface RevokeTokenResponse {
  revoked: boolean;
}

export interface ProjectListResponse {
  projects: Project[];
  total: number;
}

export interface PlanActionRequest {
  mode: "generate" | "submit";
  tasks?: Task[];
  dependencies?: TaskDependency[];
  summary?: string;
}

export interface TaskListResponse {
  project_id: EntityId;
  tasks: Task[];
  total: number;
}

export interface PendingApprovalItem {
  approval_id: EntityId;
  action_type: "apply_patch" | "run_command" | "install_dependencies" | "network_access" | "plan_approval" | "plan_rework" | "model_consent_granted" | "other";
  subject_ref: TypedRef;
  task_id?: string | null;
  summary: string;
  diff_ref?: TypedRef;
  evidence_refs?: TypedRef[];
  requested_at: Timestamp;
}

export interface ApprovalListResponse {
  project_id: EntityId;
  pending: PendingApprovalItem[];
  recorded: Approval[];
}

export interface ArtifactDetailResponse {
  artifact_id: EntityId;
  project_id: EntityId;
  content_type: string;
  checksum_sha256: string;
  content: string;
  created_at?: Timestamp;
}

export interface EventListResponse {
  project_id: EntityId;
  events: ProjectEvent[];
  next_sequence: number | null;
}

export interface ChangeListResponse {
  project_id: EntityId;
  changes: ChangeRecord[];
  total: number;
}

export interface UpdateSettingsRequest {
  require_patch_approval?: boolean;
  require_command_approval?: boolean;
  allow_network_in_sandbox?: boolean;
  model_provider?: "gemini" | "claude" | "openai" | "local";
  model_consent_granted?: boolean;
  upload_diff_mode?: "metadata_only" | "diff_summary" | "approved_content";
}

export interface ListFindingsQuery {
  severity?: Severity;
  category?: FindingCategory;
  status?: FindingStatus;
  task_id?: EntityId;
  limit?: number;
  cursor?: string;
}

export interface ListTasksQuery {
  status?: TaskStatus;
  priority?: Priority;
}
