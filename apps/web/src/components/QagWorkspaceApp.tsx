'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import type {
  AgentSessionListResponse,
  QagApiClient,
  ReassessmentListResponse,
  RoutingObservabilityResponse,
} from '@qag/api-contracts/client';
import type {
  ApprovalListResponse,
  FindingsListResponse,
  MasterPlanResponse,
  ProjectSummaryResponse,
  TaskDetailResponse,
  UpdateSettingsRequest,
} from '@qag/api-contracts';
import type {
  ApprovalDecision,
  ChangeRecord,
  FindingCategory,
  FindingStatus,
  Project,
  ProjectSettings,
  Severity,
} from '@qag/shared-types';
import {
  createWebApiClient,
  exchangeLocalDashboardTicket,
  getStoredToken,
  newIdempotencyKey,
  setStoredTokens,
} from '@/lib/api';
import { useProjectStream } from '@/lib/use-project-stream';
import { ActivityGraphView } from './ActivityGraphView';
import { AuthProjectBar } from './AuthProjectBar';
import { ChatView } from './ChatView';
import { DashboardView } from './DashboardView';
import { OperationsView } from './OperationsView';
import { QualityCenterView } from './QualityCenterView';
import { ReassessmentView } from './ReassessmentView';
import { SettingsView } from './SettingsView';
import { EmptyState, ErrorState, LoadingState, StaleDisconnectedBanner } from './StateBanners';
import { TaskDetailView } from './TaskDetailView';
import { TimelineView } from './TimelineView';

type TabId =
  | 'dashboard'
  | 'operations'
  | 'reassessment'
  | 'tasks'
  | 'timeline'
  | 'quality'
  | 'graph'
  | 'chat'
  | 'settings';

const TABS: Array<{ id: TabId; label: string }> = [
  { id: 'dashboard', label: 'Dashboard' },
  { id: 'operations', label: 'Agent Ops & Routing' },
  { id: 'reassessment', label: 'Reassessment' },
  { id: 'tasks', label: 'Tasks' },
  { id: 'timeline', label: 'Timeline' },
  { id: 'quality', label: 'Quality Center' },
  { id: 'graph', label: 'Activity Graph' },
  { id: 'chat', label: 'Chat' },
  { id: 'settings', label: 'Settings' },
];

export interface QagWorkspaceAppProps {
  client?: QagApiClient;
  initialToken?: string | null;
  initialProjectId?: string | null;
  enableStream?: boolean;
}

export function QagWorkspaceApp({
  client: providedClient,
  initialToken,
  initialProjectId,
  enableStream = true,
}: QagWorkspaceAppProps) {
  const [token, setToken] = useState<string | null>(() =>
    initialToken !== undefined ? initialToken : getStoredToken(),
  );
  const clearExpiredSession = useCallback(() => {
    setStoredTokens(null);
    setToken(null);
    setAuthError('Your session expired. Please sign in again.');
  }, []);
  const client = useMemo(
    () =>
      providedClient ??
      createWebApiClient({
        getToken: () => token,
        onTokenRefresh: ({ accessToken }) => setToken(accessToken),
        onAuthenticationFailure: clearExpiredSession,
      }),
    [providedClient, token, clearExpiredSession],
  );

  const [authError, setAuthError] = useState<string | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(
    initialProjectId ?? null,
  );
  const [activeTab, setActiveTab] = useState<TabId>('dashboard');

  const [loading, setLoading] = useState<boolean>(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [summary, setSummary] = useState<ProjectSummaryResponse | null>(null);
  const [plan, setPlan] = useState<MasterPlanResponse | null>(null);
  const [approvals, setApprovals] = useState<ApprovalListResponse | null>(null);
  const [changes, setChanges] = useState<ChangeRecord[]>([]);
  const [settings, setSettings] = useState<ProjectSettings | null>(null);
  const [sessionsResp, setSessionsResp] = useState<AgentSessionListResponse | null>(null);
  const [routingObs, setRoutingObs] = useState<RoutingObservabilityResponse | null>(null);
  const [reassessmentsResp, setReassessmentsResp] = useState<ReassessmentListResponse | null>(null);

  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [taskDetail, setTaskDetail] = useState<TaskDetailResponse | null>(null);
  const [loadingTaskDetail, setLoadingTaskDetail] = useState(false);

  const [findingsResp, setFindingsResp] = useState<FindingsListResponse | null>(null);
  const [loadingFindings, setLoadingFindings] = useState(false);
  const [severityFilter, setSeverityFilter] = useState<Severity | ''>('');
  const [categoryFilter, setCategoryFilter] = useState<FindingCategory | ''>('');
  const [statusFilter, setStatusFilter] = useState<FindingStatus | ''>('');

  const loadProjects = useCallback(async () => {
    if (!token) {
      setProjects([]);
      return;
    }
    const res = await client.listProjects();
    setProjects(res.projects);
    setSelectedProjectId((prev) => {
      if (prev && res.projects.some((p) => p.id === prev)) {
        return prev;
      }
      return res.projects[0]?.id ?? null;
    });
  }, [client, token]);

  const loadProjectState = useCallback(
    async (pid: string) => {
      setLoading(true);
      setLoadError(null);
      try {
        const [sumRes, planRes, apprRes, chgRes, setRes, fndRes, sessRes, routRes, reassRes] =
          await Promise.all([
            client.getProjectSummary(pid),
            client.getProjectPlan(pid),
            client.listProjectApprovals(pid),
            client.listWorkspaceChanges(pid),
            client.getProjectSettings(pid),
            client.listProjectFindings(pid, { limit: 50 }),
            typeof client.listAgentSessions === 'function'
              ? client.listAgentSessions(pid).catch(() => null)
              : Promise.resolve(null),
            typeof client.getRoutingObservability === 'function'
              ? client.getRoutingObservability(pid).catch(() => null)
              : Promise.resolve(null),
            typeof client.listReassessments === 'function'
              ? client.listReassessments(pid).catch(() => null)
              : Promise.resolve(null),
          ]);
        setSummary(sumRes);
        setPlan(planRes);
        setApprovals(apprRes);
        setChanges(chgRes.changes);
        setSettings(setRes);
        setFindingsResp(fndRes);
        setSessionsResp(sessRes);
        setRoutingObs(routRes);
        setReassessmentsResp(reassRes);
        setSelectedTaskId((prev) => prev ?? planRes.tasks[0]?.id ?? null);
      } catch (err) {
        setLoadError(err instanceof Error ? err.message : String(err));
      } finally {
        setLoading(false);
      }
    },
    [client],
  );

  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    if (!initialProjectId) {
      const requestedProject = new URLSearchParams(window.location.search).get('projectId');
      if (requestedProject) {
        setSelectedProjectId(requestedProject);
      }
    }
  }, [initialProjectId]);

  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    const params = new URLSearchParams(window.location.search);
    const oauthError = params.get('oauth_error');
    const oauthCode = params.get('oauth_code');
    const dashboardTicket = new URLSearchParams(window.location.hash.slice(1)).get('qag_ticket');
    if (!oauthError && !oauthCode && !dashboardTicket) {
      return;
    }
    const cleanUrl = `${window.location.pathname}${window.location.search}`;
    window.history.replaceState({}, '', cleanUrl);
    if (dashboardTicket) {
      void exchangeLocalDashboardTicket(dashboardTicket)
        .then((tok) => {
          setStoredTokens({ accessToken: tok.access_token, refreshToken: tok.refresh_token });
          setToken(tok.access_token);
          setAuthError(null);
        })
        .catch((err) => {
          setAuthError(err instanceof Error ? err.message : String(err));
        });
      return;
    }
    if (oauthError) {
      setAuthError(`Google sign-in failed: ${oauthError}`);
      return;
    }
    if (oauthCode && typeof client.authGoogleExchange === 'function') {
      void client
        .authGoogleExchange({ code: oauthCode })
        .then((tok) => {
          setStoredTokens({ accessToken: tok.access_token, refreshToken: tok.refresh_token });
          setToken(tok.access_token);
          setAuthError(null);
        })
        .catch((err) => {
          setAuthError(err instanceof Error ? err.message : String(err));
        });
    }
  }, [client]);

  useEffect(() => {
    void loadProjects().catch((err) => {
      setLoadError(err instanceof Error ? err.message : String(err));
    });
  }, [loadProjects]);

  useEffect(() => {
    if (token && selectedProjectId) {
      void loadProjectState(selectedProjectId);
    }
  }, [token, selectedProjectId, loadProjectState]);

  useEffect(() => {
    if (!token || !selectedProjectId || !selectedTaskId) {
      setTaskDetail(null);
      return;
    }
    setLoadingTaskDetail(true);
    void client
      .getTaskDetail(selectedProjectId, selectedTaskId)
      .then((detail) => setTaskDetail(detail))
      .catch(() => setTaskDetail(null))
      .finally(() => setLoadingTaskDetail(false));
  }, [client, token, selectedProjectId, selectedTaskId]);

  const stream = useProjectStream({
    projectId: selectedProjectId,
    client,
    enabled: Boolean(enableStream && token && selectedProjectId),
    onEventReceived: () => {
      if (selectedProjectId) {
        void loadProjectState(selectedProjectId);
      }
    },
    onAuthoritativeRecovery: () => {
      if (selectedProjectId) {
        void loadProjectState(selectedProjectId);
      }
    },
  });

  const handleLogin = async (email: string, password: string) => {
    setAuthError(null);
    try {
      const tok = await client.authLogin({ email, password, client: 'web' });
      setStoredTokens({ accessToken: tok.access_token, refreshToken: tok.refresh_token });
      setToken(tok.access_token);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleLogout = async () => {
    if (token) {
      try {
        await client.revokeToken({ token, token_type_hint: 'access_token' });
      } catch {
        // Best effort revocation on logout
      }
    }
    setStoredTokens(null);
    setToken(null);
    setSummary(null);
    setPlan(null);
    setApprovals(null);
    setSessionsResp(null);
    setRoutingObs(null);
    setReassessmentsResp(null);
    setProjects([]);
  };

  const handleFilterFindings = async (next: {
    severity: Severity | '';
    category: FindingCategory | '';
    status: FindingStatus | '';
    cursor?: string;
  }) => {
    if (!selectedProjectId) {
      return;
    }
    setSeverityFilter(next.severity);
    setCategoryFilter(next.category);
    setStatusFilter(next.status);
    setLoadingFindings(true);
    try {
      const res = await client.listProjectFindings(selectedProjectId, {
        severity: next.severity || undefined,
        category: next.category || undefined,
        status: next.status || undefined,
        cursor: next.cursor,
        limit: 50,
      });
      setFindingsResp(res);
    } finally {
      setLoadingFindings(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <AuthProjectBar
        authenticated={Boolean(token)}
        projects={projects}
        selectedProjectId={selectedProjectId}
        streamStatus={stream.status}
        onSelectProject={(pid) => setSelectedProjectId(pid)}
        onLogin={handleLogin}
        onGoogleSignIn={
          typeof client.getGoogleOAuthStartUrl === 'function'
            ? () => {
                window.location.assign(
                  client.getGoogleOAuthStartUrl('web', window.location.origin),
                );
              }
            : undefined
        }
        onLogout={handleLogout}
        onRefresh={() => {
          if (selectedProjectId) {
            void loadProjectState(selectedProjectId);
            void stream.refreshNow();
          }
        }}
        authError={authError}
      />

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-6">
        {!token ? (
          <EmptyState
            title="Sign in to inspect QAG project state"
            description="Authenticate with your backend credentials. No model provider API keys are exposed to the browser."
          />
        ) : !selectedProjectId ? (
          <EmptyState
            title="No project selected"
            description="Register a project from the IDE extension or API, then select it above."
          />
        ) : (
          <>
            <StaleDisconnectedBanner
              status={stream.status}
              detail={stream.statusDetail}
              pollingFallbackActive={stream.pollingFallbackActive}
            />

            <nav aria-label="Workspace views" role="tablist" className="flex flex-wrap gap-2 border-b border-slate-800 pb-3">
              {TABS.map((tab) => {
                const selected = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    onClick={() => setActiveTab(tab.id)}
                    className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                      selected
                        ? 'bg-indigo-600 text-white'
                        : 'border border-slate-800 bg-slate-900 text-slate-300 hover:bg-slate-800'
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </nav>

            {loadError && (
              <ErrorState
                message={loadError}
                onRetry={() => void loadProjectState(selectedProjectId)}
              />
            )}

            {loading && !plan ? (
              <LoadingState label="Loading master plan and project records..." />
            ) : (
              <>
                {activeTab === 'dashboard' && summary && plan && approvals && (
                  <DashboardView
                    summary={summary}
                    plan={plan}
                    approvals={approvals}
                    changes={changes}
                    onGeneratePlan={async () => {
                      const nextPlan = await client.createOrSubmitPlan(
                        selectedProjectId,
                        { mode: 'generate' },
                        newIdempotencyKey('web-plan'),
                      );
                      setPlan(nextPlan);
                      await loadProjectState(selectedProjectId);
                    }}
                    onRecordApproval={async ({
                      subjectRef,
                      actionType,
                      decision,
                      comment,
                      expectedTaskVersion,
                    }) => {
                      await client.recordApproval(
                        selectedProjectId,
                        {
                          subject_ref: subjectRef as `${string}:${string}`,
                          action_type: actionType,
                          decision: decision as ApprovalDecision,
                          comment: comment ?? null,
                          expected_task_version: expectedTaskVersion ?? null,
                        },
                        newIdempotencyKey('web-appr'),
                      );
                      await loadProjectState(selectedProjectId);
                    }}
                    onSelectTask={(tid) => {
                      setSelectedTaskId(tid);
                      setActiveTab('tasks');
                    }}
                  />
                )}

                {activeTab === 'operations' && plan && (
                  <OperationsView
                    plan={plan}
                    sessionsResp={sessionsResp}
                    routingObs={routingObs}
                    onRouteTask={(taskId) => client.routeTask(selectedProjectId, taskId)}
                    onExecuteTask={async (taskId) => {
                      const res = await client.executeTask(
                        selectedProjectId,
                        taskId,
                        newIdempotencyKey('web-exec'),
                      );
                      await loadProjectState(selectedProjectId);
                      return res;
                    }}
                    onSelectTask={(tid) => {
                      setSelectedTaskId(tid);
                      setActiveTab('tasks');
                    }}
                  />
                )}

                {activeTab === 'reassessment' && (
                  <ReassessmentView
                    reassessmentsResp={reassessmentsResp}
                    onTriggerReassessment={async () => {
                      const res = await client.triggerReassessment(
                        selectedProjectId,
                        {},
                        newIdempotencyKey('web-reassess'),
                      );
                      await loadProjectState(selectedProjectId);
                      return res;
                    }}
                    onDecideReassessment={async (
                      reassessmentId,
                      decision,
                      approvedChangeIds,
                      comment,
                    ) => {
                      const res = await client.decideReassessment(
                        selectedProjectId,
                        reassessmentId,
                        {
                          decision,
                          approved_change_ids: approvedChangeIds,
                          comment: comment ?? null,
                        },
                        newIdempotencyKey('web-reassess-decide'),
                      );
                      await loadProjectState(selectedProjectId);
                      return res;
                    }}
                  />
                )}

                {activeTab === 'tasks' && plan && (
                  <TaskDetailView
                    tasks={plan.tasks}
                    selectedTaskId={selectedTaskId}
                    taskDetail={taskDetail}
                    loadingDetail={loadingTaskDetail}
                    onSelectTask={(tid) => setSelectedTaskId(tid)}
                    onInspectArtifact={(artifactId) =>
                      client.getArtifactDetail(selectedProjectId, artifactId)
                    }
                  />
                )}

                {activeTab === 'timeline' && <TimelineView entries={stream.timeline} />}

                {activeTab === 'quality' && (
                  <QualityCenterView
                    findingsResp={findingsResp}
                    loading={loadingFindings}
                    severityFilter={severityFilter}
                    categoryFilter={categoryFilter}
                    statusFilter={statusFilter}
                    onFilterChange={(next) => void handleFilterFindings(next)}
                    onInspectArtifact={(artifactId) =>
                      client.getArtifactDetail(selectedProjectId, artifactId)
                    }
                  />
                )}

                {activeTab === 'graph' && <ActivityGraphView graphView={stream.graphView} />}

                {activeTab === 'chat' && plan && (
                  <ChatView
                    tasks={plan.tasks}
                    onAsk={(question, focusTaskId) =>
                      client.queryProjectChat(
                        selectedProjectId,
                        { question, focus_task_id: focusTaskId },
                        newIdempotencyKey('web-chat'),
                      )
                    }
                    onSelectTask={(tid) => {
                      setSelectedTaskId(tid);
                      setActiveTab('tasks');
                    }}
                  />
                )}

                {activeTab === 'settings' && settings && (
                  <SettingsView
                    settings={settings}
                    onSave={async (updates: UpdateSettingsRequest) => {
                      const next = await client.updateProjectSettings(selectedProjectId, updates);
                      setSettings(next);
                    }}
                  />
                )}
              </>
            )}
          </>
        )}
      </main>
    </div>
  );
}
