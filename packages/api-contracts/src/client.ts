// DO NOT EDIT BY HAND. Generated from packages/ JSON Schemas & OpenAPI via scripts/codegen.py.
import type {
  ApprovalListResponse,
  ApprovalResponse,
  ArtifactDetailResponse,
  ChangeListResponse,
  ChatRequest,
  ChatResponse,
  ErrorResponse,
  EventListResponse,
  FindingsListResponse,
  ListFindingsQuery,
  ListTasksQuery,
  LoginRequest,
  MasterPlanResponse,
  PlanActionRequest,
  ProjectListResponse,
  ProjectSummaryResponse,
  RecordApprovalRequest,
  RefreshRequest,
  RegisterProjectRequest,
  RevokeTokenRequest,
  RevokeTokenResponse,
  SyncChangesRequest,
  SyncChangesResponse,
  TaskDetailResponse,
  TaskListResponse,
  TokenResponse,
  UpdateSettingsRequest,
} from './index.js';
import type { EntityId, ProjectSettings } from '@qag/shared-types';

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export class QagApiError extends Error {
  public readonly status: number;
  public readonly payload: ErrorResponse | null;

  constructor(status: number, payload: ErrorResponse | null, fallbackMessage: string) {
    super(payload?.message ?? fallbackMessage);
    this.name = 'QagApiError';
    this.status = status;
    this.payload = payload;
  }
}

export class QagAuthenticationError extends QagApiError {
  constructor(payload: ErrorResponse | null, fallbackMessage: string) {
    super(401, payload, fallbackMessage);
    this.name = 'QagAuthenticationError';
  }
}

export interface AgentSessionSummary {
  id: string;
  project_id: string;
  user_id: string;
  agent_name: string;
  environment: string;
  client_kind: string;
  status: 'active' | 'idle' | 'closed' | 'expired';
  current_task_id?: string | null;
  leased_scope: string[];
  started_at: string;
  last_heartbeat_at: string;
  ended_at?: string | null;
}

export interface AgentSessionListResponse {
  project_id: string;
  sessions: AgentSessionSummary[];
  total: number;
}

export interface ReassessmentItem {
  id: string;
  project_id: string;
  base_plan_version: number;
  applied_plan_version?: number | null;
  status: string;
  responsible_agent: string;
  confidence: number;
  uncertainties: string[];
  summary: string;
  observed_state: Record<string, unknown>;
  inconsistencies: Array<Record<string, unknown>>;
  proposed_changes: Array<Record<string, unknown>>;
  original_plan: Record<string, unknown>;
  proposed_plan: Record<string, unknown>;
  decision_comment?: string | null;
  created_at: string;
  decided_at?: string | null;
}

export interface ReassessmentListResponse {
  project_id: string;
  reassessments: ReassessmentItem[];
  total: number;
}

export interface RoutingObservabilityResponse {
  project_id: string;
  models: Array<{
    provider: string;
    model_id: string;
    host_compatibility: string;
    available: boolean;
    unavailable_reason?: string | null;
    requires_consent: boolean;
    consent_granted: boolean;
    historical_success_rate?: number | null;
    sample_count: number;
  }>;
  agents: Array<{
    agent_id: string;
    kind: string;
    environment: string;
    available: boolean;
    supported_tools: string[];
    read_only: boolean;
  }>;
  recent_routing_decisions: Array<{
    id: string;
    task_id: string | null;
    rationale: string;
    created_at: string;
  }>;
}

export interface RoutingDecisionResponse {
  decision_id: string;
  project_id: string;
  task_id: string;
  primary: {
    agent_id: string;
    agent_kind: string;
    provider?: string | null;
    model_id?: string | null;
    tools: string[];
    score: number;
    reasons: string[];
  };
  fallback?: {
    agent_id: string;
    provider?: string | null;
    model_id?: string | null;
  } | null;
  rejected: Array<{ candidate: string; reason: string }>;
  requires_human_approval: boolean;
  rationale: string;
}

export interface AutonomousExecutionResponse {
  project_id: string;
  task_id: string;
  status: string;
  task_status: string;
  attempts_used: number;
  rolled_back_files: string[];
  approval_id?: string | null;
  reason: string;
}

export interface QagApiClientOptions {
  baseUrl: string;
  getAccessToken?: () => Promise<string | null> | string | null;
  refreshAccessToken?: (rejectedAccessToken: string | null) => Promise<string>;
  onAuthenticationFailure?: () => Promise<void> | void;
  onDiagnostic?: (event: string, details: Record<string, unknown>) => void;
  fetchImpl?: FetchLike;
}

export const OPENAPI_SERVER_BASE = "/api/v1";

export class QagApiClient {
  private readonly baseUrl: string;
  private readonly getAccessToken?: () => Promise<string | null> | string | null;
  private readonly refreshAccessToken?: (rejectedAccessToken: string | null) => Promise<string>;
  private readonly onAuthenticationFailure?: () => Promise<void> | void;
  private readonly onDiagnostic?: (event: string, details: Record<string, unknown>) => void;
  private readonly fetchImpl: FetchLike;

  constructor(options: QagApiClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, '');
    this.getAccessToken = options.getAccessToken;
    this.refreshAccessToken = options.refreshAccessToken;
    this.onAuthenticationFailure = options.onAuthenticationFailure;
    this.onDiagnostic = options.onDiagnostic;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));
  }

  private async request<T>(
    method: string,
    path: string,
    opts?: {
      body?: unknown;
      idempotencyKey?: string;
      requiresAuth?: boolean;
      query?: Record<string, string | number | undefined>;
      signal?: AbortSignal;
    },
  ): Promise<T> {
    const url = new URL(`${this.baseUrl}${path}`);
    if (opts?.query) {
      for (const [k, v] of Object.entries(opts.query)) {
        if (v !== undefined) {
          url.searchParams.set(k, String(v));
        }
      }
    }

    const execute = async (overrideToken?: string): Promise<{ response: Response; usedToken: string | null }> => {
      const headers: Record<string, string> = {
        Accept: 'application/json',
      };
      if (opts?.body !== undefined) {
        headers['Content-Type'] = 'application/json';
      }
      if (opts?.idempotencyKey) {
        headers['Idempotency-Key'] = opts.idempotencyKey;
      }
      let usedToken: string | null = null;
      if (opts?.requiresAuth !== false) {
        usedToken = overrideToken ?? (this.getAccessToken ? await this.getAccessToken() : null);
        if (usedToken) {
          headers['Authorization'] = `Bearer ${usedToken}`;
        }
      }
      const response = await this.fetchImpl(url.toString(), {
        method,
        headers,
        body: opts?.body !== undefined ? JSON.stringify(opts.body) : undefined,
        signal: opts?.signal,
      });
      return { response, usedToken };
    };

    let { response, usedToken } = await execute();
    if (response.status === 401 && opts?.requiresAuth !== false) {
      if (this.refreshAccessToken) {
        this.onDiagnostic?.('api.auth_refresh.required', { method, path });
        const freshToken = await this.refreshAccessToken(usedToken);
        this.onDiagnostic?.('api.request.retrying', { method, path });
        ({ response, usedToken } = await execute(freshToken));
      }
    }

    if (!response.ok) {
      let parsed: ErrorResponse | null = null;
      try {
        parsed = (await response.json()) as ErrorResponse;
      } catch {
        parsed = null;
      }
      if (response.status === 401) {
        await this.onAuthenticationFailure?.();
        throw new QagAuthenticationError(parsed, `HTTP 401 on ${method} ${path}`);
      }
      throw new QagApiError(response.status, parsed, `HTTP ${response.status} on ${method} ${path}`);
    }

    return (await response.json()) as T;
  }

  /** POST /auth/login */
  authLogin(body: LoginRequest, signal?: AbortSignal): Promise<TokenResponse> {
    return this.request<TokenResponse>('POST', '/auth/login', {
      body,
      requiresAuth: false,
      signal,
    });
  }

  /** Build GET /auth/google/start URL for browser-based Google OAuth */
  getGoogleOAuthStartUrl(client: 'web' | 'vscode_extension', redirectTo: string): string {
    const params = new URLSearchParams({ client, redirect_to: redirectTo });
    return `${this.baseUrl}/auth/google/start?${params.toString()}`;
  }

  /** POST /auth/google/exchange */
  authGoogleExchange(
    body: { code: string },
    signal?: AbortSignal,
  ): Promise<TokenResponse & { user?: { id: string; email: string; display_name: string } }> {
    return this.request<TokenResponse & { user?: { id: string; email: string; display_name: string } }>(
      'POST',
      '/auth/google/exchange',
      {
        body,
        requiresAuth: false,
        signal,
      },
    );
  }

  /** POST /auth/refresh */
  authRefresh(body: RefreshRequest, signal?: AbortSignal): Promise<TokenResponse> {
    return this.request<TokenResponse>('POST', '/auth/refresh', {
      body,
      requiresAuth: false,
      signal,
    });
  }

  /** POST /projects */
  registerProject(
    body: RegisterProjectRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ProjectSummaryResponse> {
    return this.request<ProjectSummaryResponse>('POST', '/projects', {
      body,
      idempotencyKey,
      signal,
    });
  }

  /** GET /projects/{id} */
  getProjectSummary(projectId: EntityId, signal?: AbortSignal): Promise<ProjectSummaryResponse> {
    return this.request<ProjectSummaryResponse>('GET', `/projects/${encodeURIComponent(projectId)}`, {
      signal,
    });
  }

  /** POST /projects/{id}/changes */
  syncWorkspaceChanges(
    projectId: EntityId,
    body: SyncChangesRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<SyncChangesResponse> {
    return this.request<SyncChangesResponse>(
      'POST',
      `/projects/${encodeURIComponent(projectId)}/changes`,
      {
        body,
        idempotencyKey,
        signal,
      },
    );
  }

  /** GET /projects/{id}/plan */
  getProjectPlan(projectId: EntityId, signal?: AbortSignal): Promise<MasterPlanResponse> {
    return this.request<MasterPlanResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/plan`,
      { signal },
    );
  }

  /** GET /projects/{id}/tasks/{task_id} */
  getTaskDetail(
    projectId: EntityId,
    taskId: EntityId,
    signal?: AbortSignal,
  ): Promise<TaskDetailResponse> {
    return this.request<TaskDetailResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/tasks/${encodeURIComponent(taskId)}`,
      { signal },
    );
  }

  /** POST /projects/{id}/approvals */
  recordApproval(
    projectId: EntityId,
    body: RecordApprovalRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ApprovalResponse> {
    return this.request<ApprovalResponse>(
      'POST',
      `/projects/${encodeURIComponent(projectId)}/approvals`,
      {
        body,
        idempotencyKey,
        signal,
      },
    );
  }

  /** GET /projects/{id}/findings */
  listProjectFindings(
    projectId: EntityId,
    query?: ListFindingsQuery,
    signal?: AbortSignal,
  ): Promise<FindingsListResponse> {
    return this.request<FindingsListResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/findings`,
      {
        query: query ? { ...query } : undefined,
        signal,
      },
    );
  }

  /** POST /projects/{id}/chat */
  queryProjectChat(
    projectId: EntityId,
    body: ChatRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ChatResponse> {
    return this.request<ChatResponse>('POST', `/projects/${encodeURIComponent(projectId)}/chat`, {
      body,
      idempotencyKey,
      signal,
    });
  }

  /** POST /auth/revoke */
  revokeToken(body: RevokeTokenRequest, signal?: AbortSignal): Promise<RevokeTokenResponse> {
    return this.request<RevokeTokenResponse>('POST', '/auth/revoke', { body, signal });
  }

  /** GET /projects */
  listProjects(signal?: AbortSignal): Promise<ProjectListResponse> {
    return this.request<ProjectListResponse>('GET', '/projects', { signal });
  }

  /** GET /projects/{id}/changes */
  listWorkspaceChanges(projectId: EntityId, signal?: AbortSignal): Promise<ChangeListResponse> {
    return this.request<ChangeListResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/changes`,
      { signal },
    );
  }

  /** POST /projects/{id}/plan */
  createOrSubmitPlan(
    projectId: EntityId,
    body: PlanActionRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<MasterPlanResponse> {
    return this.request<MasterPlanResponse>(
      'POST',
      `/projects/${encodeURIComponent(projectId)}/plan`,
      { body, idempotencyKey, signal },
    );
  }

  /** GET /projects/{id}/tasks */
  listProjectTasks(
    projectId: EntityId,
    query?: ListTasksQuery,
    signal?: AbortSignal,
  ): Promise<TaskListResponse> {
    return this.request<TaskListResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/tasks`,
      { query: query ? { ...query } : undefined, signal },
    );
  }

  /** GET /projects/{id}/approvals */
  listProjectApprovals(projectId: EntityId, signal?: AbortSignal): Promise<ApprovalListResponse> {
    return this.request<ApprovalListResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/approvals`,
      { signal },
    );
  }

  /** GET /projects/{id}/events */
  listProjectEvents(
    projectId: EntityId,
    afterSequence?: number,
    signal?: AbortSignal,
  ): Promise<EventListResponse> {
    return this.request<EventListResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/events`,
      { query: afterSequence !== undefined ? { after_sequence: afterSequence } : undefined, signal },
    );
  }

  /** GET /projects/{id}/artifacts/{artifact_id} */
  getArtifactDetail(
    projectId: EntityId,
    artifactId: EntityId,
    signal?: AbortSignal,
  ): Promise<ArtifactDetailResponse> {
    return this.request<ArtifactDetailResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/artifacts/${encodeURIComponent(artifactId)}`,
      { signal },
    );
  }

  /** GET /projects/{id}/settings */
  getProjectSettings(projectId: EntityId, signal?: AbortSignal): Promise<ProjectSettings> {
    return this.request<ProjectSettings>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/settings`,
      { signal },
    );
  }

  /** PATCH /projects/{id}/settings */
  updateProjectSettings(
    projectId: EntityId,
    body: UpdateSettingsRequest,
    signal?: AbortSignal,
  ): Promise<ProjectSettings> {
    return this.request<ProjectSettings>(
      'PATCH',
      `/projects/${encodeURIComponent(projectId)}/settings`,
      { body, signal },
    );
  }

  /** GET /projects/{id}/agents */
  listAgentSessions(projectId: EntityId, signal?: AbortSignal): Promise<AgentSessionListResponse> {
    return this.request<AgentSessionListResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/agents`,
      { signal },
    );
  }

  /** POST /projects/{id}/reassessments */
  triggerReassessment(
    projectId: EntityId,
    body: { workspace_path?: string | null },
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ReassessmentItem> {
    return this.request<ReassessmentItem>(
      'POST',
      `/projects/${encodeURIComponent(projectId)}/reassessments`,
      { body, idempotencyKey, signal },
    );
  }

  /** GET /projects/{id}/reassessments */
  listReassessments(projectId: EntityId, signal?: AbortSignal): Promise<ReassessmentListResponse> {
    return this.request<ReassessmentListResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/reassessments`,
      { signal },
    );
  }

  /** POST /projects/{id}/reassessments/{reassessment_id}/decision */
  decideReassessment(
    projectId: EntityId,
    reassessmentId: string,
    body: { decision: 'approve' | 'reject' | 'partial'; approved_change_ids?: string[]; comment?: string | null },
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ReassessmentItem> {
    return this.request<ReassessmentItem>(
      'POST',
      `/projects/${encodeURIComponent(projectId)}/reassessments/${encodeURIComponent(reassessmentId)}/decision`,
      { body, idempotencyKey, signal },
    );
  }

  /** POST /projects/{id}/ide-capabilities */
  reportIdeCapabilities(
    projectId: EntityId,
    body: {
      session_id?: string | null;
      host_kind: 'vscode_lm' | 'antigravity' | 'unsupported';
      lm_api_available: boolean;
      chat_api_present: boolean;
      available: boolean;
      reason: string;
      models: Array<{
        id: string;
        name: string;
        vendor: string;
        family: string;
        version: string;
        max_input_tokens: number;
        requires_user_consent: boolean;
      }>;
    },
    signal?: AbortSignal,
  ): Promise<{ project_id: string; host_kind: string; available: boolean; model_count: number }> {
    return this.request(
      'POST',
      `/projects/${encodeURIComponent(projectId)}/ide-capabilities`,
      { body, signal },
    );
  }

  /** POST /projects/{id}/tasks/{task_id}/ide-assistance */
  submitIdeAssistance(
    projectId: EntityId,
    taskId: string,
    body: {
      session_id?: string | null;
      provider: string;
      model: string;
      status: string;
      summary: string;
      proposed_changes: Array<{ path: string; rationale: string }>;
      verification_notes: string[];
      duration_ms: number;
      submit_for_verification?: boolean;
    },
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<{ project_id: string; task_id: string; evidence_id: string | null; task_status: string }> {
    return this.request(
      'POST',
      `/projects/${encodeURIComponent(projectId)}/tasks/${encodeURIComponent(taskId)}/ide-assistance`,
      { body, idempotencyKey, signal },
    );
  }

  /** GET /projects/{id}/routing */
  getRoutingObservability(
    projectId: EntityId,
    signal?: AbortSignal,
  ): Promise<RoutingObservabilityResponse> {
    return this.request<RoutingObservabilityResponse>(
      'GET',
      `/projects/${encodeURIComponent(projectId)}/routing`,
      { signal },
    );
  }

  /** POST /projects/{id}/tasks/{task_id}/route */
  routeTask(
    projectId: EntityId,
    taskId: string,
    signal?: AbortSignal,
  ): Promise<RoutingDecisionResponse> {
    return this.request<RoutingDecisionResponse>(
      'POST',
      `/projects/${encodeURIComponent(projectId)}/tasks/${encodeURIComponent(taskId)}/route`,
      { signal },
    );
  }

  /** POST /projects/{id}/tasks/{task_id}/execute */
  executeTask(
    projectId: EntityId,
    taskId: string,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<AutonomousExecutionResponse> {
    return this.request<AutonomousExecutionResponse>(
      'POST',
      `/projects/${encodeURIComponent(projectId)}/tasks/${encodeURIComponent(taskId)}/execute`,
      { idempotencyKey, signal },
    );
  }

  /** GET /projects/{id}/events/stream (SSE endpoint URL & raw Response opener) */
  buildEventStreamUrl(projectId: EntityId, lastEventId?: string | number | null): string {
    const url = new URL(`${this.baseUrl}/projects/${encodeURIComponent(projectId)}/events/stream`);
    if (lastEventId !== undefined && lastEventId !== null && String(lastEventId) !== '') {
      url.searchParams.set('last_event_id', String(lastEventId));
    }
    return url.toString();
  }

  async openEventStream(
    projectId: EntityId,
    opts?: { lastEventId?: string | number | null; signal?: AbortSignal },
  ): Promise<Response> {
    const headers: Record<string, string> = {
      Accept: 'text/event-stream',
      'Cache-Control': 'no-cache',
    };
    let usedToken: string | null = null;
    if (this.getAccessToken) {
      usedToken = await this.getAccessToken();
      if (usedToken) headers['Authorization'] = `Bearer ${usedToken}`;
    }
    if (
      opts?.lastEventId !== undefined &&
      opts.lastEventId !== null &&
      String(opts.lastEventId) !== ''
    ) {
      headers['Last-Event-ID'] = String(opts.lastEventId);
    }
    const open = () => this.fetchImpl(this.buildEventStreamUrl(projectId, opts?.lastEventId), {
      method: 'GET',
      headers,
      signal: opts?.signal,
    });
    let response = await open();
    if (response.status === 401 && this.refreshAccessToken) {
      const freshToken = await this.refreshAccessToken(usedToken);
      headers['Authorization'] = `Bearer ${freshToken}`;
      response = await open();
    }
    if (response.status === 401) {
      await this.onAuthenticationFailure?.();
    }
    return response;
  }
}
