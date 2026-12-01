import * as vscode from 'vscode';
import { randomUUID } from 'node:crypto';
import {
  type AgentSessionSummary,
  QagApiClient,
  QagApiError,
  QagAuthenticationError,
} from '@qag/api-contracts/client';
import type { MasterPlanResponse, ProjectSummaryResponse } from '@qag/api-contracts';
import type { ProjectEvent } from '@qag/event-schemas';
import {
  type ActivityConnectionState,
  ActivityHelpWebviewController,
  ActivityTreeDataProvider,
  deriveActivitySnapshot,
} from './activity-help.js';
import { VsCodeLanguageModelAdapter } from './ai-capabilities.js';
import { CollectionGate } from './collection-gate.js';
import { ConsentSettingsManager } from './consent-settings.js';
import {
  FindingsDiagnosticsManager,
  ProposedFixCodeActionProvider,
} from './diagnostics.js';
import { GitMonitor } from './git-monitor.js';
import { AuthenticationManager } from './authentication.js';
import { LocalRuntimeError, LocalRuntimeManager } from './local-runtime.js';
import { signInWithGoogleInBrowser } from './google-oauth.js';
import { PatchReviewWebview, type PatchReviewRequest } from './patch-review.js';
import { PlanWebviewController, TaskTreeDataProvider } from './plan-treeview.js';
import { ReassessmentWebviewController } from './reassessment.js';
import { classifyConnectionFailure, ProjectSyncEngine } from './project-sync.js';
import { SyncStatusBar } from './status-bar.js';
import { WorkspaceMonitor } from './workspace-monitor.js';
import {
  inspectWorkspace,
  stableWorkspaceProjectId,
} from './workspace-discovery.js';

class QagCommandError extends Error {
  constructor(
    message: string,
    readonly severity: 'warning' | 'error' = 'error',
  ) {
    super(message);
    this.name = 'QagCommandError';
  }
}

let activeSyncEngine: ProjectSyncEngine | null = null;
let activeMonitor: WorkspaceMonitor | null = null;
let activeStatusBar: SyncStatusBar | null = null;
let activeDiagnostics: FindingsDiagnosticsManager | null = null;
let activeTreeProvider: TaskTreeDataProvider | null = null;
let activeActivityTree: ActivityTreeDataProvider | null = null;
let activeActivityWebview: ActivityHelpWebviewController | null = null;
let activePlanWebview: PlanWebviewController | null = null;
let activePatchReview: PatchReviewWebview | null = null;
let activeClient: QagApiClient | null = null;
let activeAuthenticationManager: AuthenticationManager | null = null;
let activeRuntimeManager: LocalRuntimeManager | null = null;
let activeProjectId: string | null = null;
let activeSummary: ProjectSummaryResponse | null = null;
let activePlan: MasterPlanResponse | null = null;
let activeSessions: AgentSessionSummary[] = [];
let activeEvents: ProjectEvent[] = [];
let activePendingApprovalsCount = 0;
let qagOutput: vscode.OutputChannel | null = null;

function publishActivitySnapshot(
  connectionState: ActivityConnectionState,
  errMsg: string | null = null,
): void {
  const snapshot = deriveActivitySnapshot({
    connectionState,
    summary: activeSummary,
    plan: activePlan,
    sessions: activeSessions,
    events: activeEvents,
    pendingApprovalsCount: activePendingApprovalsCount,
    errorMessage: errMsg,
  });
  activeActivityTree?.updateSnapshot(snapshot);
  activeActivityWebview?.updateSnapshot(snapshot);
}

function redactSensitiveText(value: string): string {
  return value
    .replace(/\bBearer\s+[A-Za-z0-9._~+/-]+=*/gi, 'Bearer [REDACTED]')
    .replace(/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b/g, '[REDACTED JWT]')
    .replace(
      /(["']?(?:(?:access|refresh)[_-]?)?token|secret|authorization|password)["']?\s*[:=]\s*["']?[^"'&,\s}]+/gi,
      '$1=[REDACTED]',
    )
    .replace(/([?&](?:access_token|refresh_token|token|password)=)[^&\s]+/gi, '$1[REDACTED]');
}

function logDiagnostic(event: string, details: Record<string, unknown> = {}): void {
  const record = JSON.stringify({
      timestamp: new Date().toISOString(),
      extension: 'qag',
      event,
      ...details,
    });
  qagOutput?.appendLine(redactSensitiveText(record));
}

function errorDetails(error: unknown): Record<string, unknown> {
  if (error instanceof Error) {
    return {
      name: error.name,
      message: redactSensitiveText(error.message),
      stack: error.stack ? redactSensitiveText(error.stack) : undefined,
      ...(error instanceof QagApiError ? { status: error.status } : {}),
    };
  }
  return { message: redactSensitiveText(String(error)) };
}

function errorMessage(error: unknown): string {
  return error instanceof Error
    ? redactSensitiveText(error.message)
    : redactSensitiveText(String(error));
}

function reportBackgroundError(operation: string, error: unknown): void {
  logDiagnostic('operation.failed', { operation, error: errorDetails(error) });
  qagOutput?.show(true);
}

function getLocalRuntimeManager(
  context: vscode.ExtensionContext,
  config: vscode.WorkspaceConfiguration,
): LocalRuntimeManager {
  if (activeRuntimeManager) {
    return activeRuntimeManager;
  }
  activeRuntimeManager = new LocalRuntimeManager({
    extensionPath: context.extensionPath,
    storagePath: context.globalStorageUri.fsPath,
    preferredPort: config.get<number>('runtime.port', 8765),
    pythonPath: config.get<string>('pythonPath', ''),
    secrets: context.secrets,
    confirmDependencyInstall: async () => {
      const choice = await vscode.window.showWarningMessage(
        'QAG needs Python 3.11+ dependencies from the pinned PyPI lockfile. They will be installed only in QAG’s extension-managed environment, not in this project. Allow the one-time download and setup?',
        { modal: true },
        'Install and Start',
        'Cancel',
      );
      return choice === 'Install and Start';
    },
    onDiagnostic: (event, details) => logDiagnostic(event, details),
    onUnexpectedExit: () => {
      setTimeout(() => {
        if (activeRuntimeManager !== null) {
          void activeRuntimeManager.start().catch((error: unknown) => {
            reportBackgroundError('Recovering the local runtime', error);
          });
        }
      }, 1_000);
    },
  });
  return activeRuntimeManager;
}

async function ensureLocalProject(
  context: vscode.ExtensionContext,
  client: QagApiClient,
  workspaceRoot: string,
): Promise<string> {
  const defaultProjectId = stableWorkspaceProjectId(workspaceRoot);
  const stateKey = `qag.localProject.${defaultProjectId}`;
  const storedProjectId = context.workspaceState.get<string>(stateKey);
  const projectId = storedProjectId ?? defaultProjectId;

  try {
    await client.getProjectSummary(projectId);
    return projectId;
  } catch (error) {
    if (!(error instanceof QagApiError) || error.status !== 404) {
      throw error;
    }
  }

  const profile = await inspectWorkspace(workspaceRoot);
  logDiagnostic('workspace.project_types.detected', {
    projectId,
    projectTypes: profile.projectTypes,
  });
  const summary = await client.registerProject(
    {
      id: projectId,
      name: profile.displayName,
      requirement_texts: [],
    },
    `qag-local-project-${projectId}`,
  );
  await context.workspaceState.update(stateKey, summary.project.id);
  return summary.project.id;
}

function registerQagCommand<TArgs extends unknown[]>(
  command: string,
  handler: (...args: TArgs) => Promise<void>,
): vscode.Disposable {
  logDiagnostic('command.registered', { command });
  return vscode.commands.registerCommand(command, async (...args: TArgs) => {
    logDiagnostic('command.invoked', { command });
    try {
      await handler(...args);
      logDiagnostic('command.completed', { command });
    } catch (error) {
      logDiagnostic('command.failed', { command, error: errorDetails(error) });
      qagOutput?.show(true);
      const message =
        error instanceof QagCommandError
          ? redactSensitiveText(error.message)
          : `QAG command "${command}" failed: ${errorMessage(error)}`;
      if (error instanceof QagCommandError && error.severity === 'warning') {
        await vscode.window.showWarningMessage(message);
      } else {
        await vscode.window.showErrorMessage(message);
      }
    }
  });
}

function validateServerUrl(value: unknown): URL {
  if (typeof value !== 'string' || value.trim().length === 0) {
    throw new QagCommandError('QAG server URL is not configured. Set qag.serverUrl to an API v1 URL.', 'warning');
  }

  let url: URL;
  try {
    url = new URL(value.trim());
  } catch {
    throw new QagCommandError('QAG server URL is invalid. Set qag.serverUrl to a valid HTTP(S) API v1 URL.', 'warning');
  }

  if (
    (url.protocol !== 'http:' && url.protocol !== 'https:') ||
    url.username.length > 0 ||
    url.password.length > 0 ||
    url.search.length > 0 ||
    url.hash.length > 0 ||
    !url.pathname.replace(/\/+$/, '').endsWith('/api/v1')
  ) {
    throw new QagCommandError(
      'QAG server URL must be an HTTP(S) API v1 URL without credentials, query parameters, or a fragment.',
      'warning',
    );
  }

  url.pathname = url.pathname.replace(/\/+$/, '');
  return url;
}

function configuredProjectId(config: vscode.WorkspaceConfiguration): string {
  const projectId = config.get<unknown>('projectId', '');
  if (typeof projectId !== 'string') {
    throw new QagCommandError('QAG project ID configuration must be a string.', 'warning');
  }
  return projectId.trim();
}

function isPatchReviewRequest(value: unknown): value is PatchReviewRequest {
  if (typeof value !== 'object' || value === null) {
    return false;
  }
  const request = value as Record<string, unknown>;
  return (
    typeof request.projectId === 'string' &&
    request.projectId.length > 0 &&
    typeof request.subjectRef === 'string' &&
    request.subjectRef.length > 0 &&
    typeof request.summary === 'string' &&
    Array.isArray(request.evidenceRefs) &&
    request.evidenceRefs.every((ref) => typeof ref === 'string')
  );
}

async function syncInitialWorkspace(
  engine: ProjectSyncEngine,
  workspaceRoot: string,
): Promise<number> {
  if (typeof vscode.workspace.findFiles !== 'function') {
    return 0;
  }

  const uris = await vscode.workspace.findFiles(
    '**/*',
    '{**/.git/**,**/.venv/**,**/node_modules/**,**/__pycache__/**,**/.env,**/.env.*,**/*.pem,**/*.key}',
    500,
  );
  const changes = uris
    .map((uri) => {
      const relative = vscode.workspace.asRelativePath(uri).replace(/\\/g, '/').replace(/^\.\/+/, '');
      return {
        path: relative,
        changeType: 'added' as const,
        detectedAt: new Date().toISOString(),
      };
    })
    .filter((change) => change.path.length > 0);

  if (changes.length === 0) {
    return 0;
  }
  const gitMonitor = new GitMonitor(workspaceRoot);
  const gitMeta = await gitMonitor.collectMetadata();
  await engine.enqueueAndSync(changes, gitMeta);
  return changes.length;
}

function requireConnected(): { client: QagApiClient; projectId: string } {
  if (!activeClient || !activeProjectId) {
    throw new QagCommandError('QAG is disconnected. Run “QAG: Connect Workspace” first.', 'warning');
  }
  return { client: activeClient, projectId: activeProjectId };
}

async function refreshPlanAndFindings(summary?: ProjectSummaryResponse | null): Promise<void> {
  const { client, projectId } = requireConnected();
  logDiagnostic('plan.fetch.started', { projectId });
  publishActivitySnapshot('loading');
  try {
    if (summary !== undefined) {
      activeSummary = summary;
    } else if (!activeSummary) {
      activeSummary = await client.getProjectSummary(projectId);
    }
    const plan = await client.getProjectPlan(projectId);
    if (
      !Array.isArray(plan.tasks) ||
      !Array.isArray(plan.dependencies) ||
      !Array.isArray(plan.next_eligible_task_ids)
    ) {
      throw new Error('The QAG backend returned an incomplete Master Plan response.');
    }
    activePlan = plan;
    logDiagnostic('plan.refreshed', {
      projectId,
      planVersion: plan.plan_version,
      planStatus: plan.plan_status ?? 'active',
      taskCount: plan.tasks.length,
      dependencyCount: plan.dependencies.length,
    });
    activeTreeProvider?.updatePlan(plan, activeSummary);
    activePlanWebview?.updatePlan(plan);

    const [findingsResp, eventsResp, approvalsResp, sessionsResp] = await Promise.all([
      client.listProjectFindings(projectId, { status: 'open', limit: 100 }),
      client.listProjectEvents(projectId).catch(() => ({ events: activeEvents })),
      client.listProjectApprovals(projectId).catch(() => ({ pending: [] })),
      client.listAgentSessions(projectId).catch(() => ({ sessions: activeSessions })),
    ]);
    activeDiagnostics?.updateFindings(findingsResp.findings);
    activeEvents = eventsResp.events;
    activePendingApprovalsCount = approvalsResp.pending.length;
    activeSessions = sessionsResp.sessions;
    publishActivitySnapshot('ready');
  } catch (error) {
    const status = classifyConnectionFailure(error);
    logDiagnostic('plan.fetch.failed', {
      projectId,
      status,
      error: errorDetails(error),
    });
    activeStatusBar?.setStatus(status, errorMessage(error));
    publishActivitySnapshot(status === 'Offline' ? 'offline' : 'error', errorMessage(error));
    throw error;
  }
}

function initializeExtension(context: vscode.ExtensionContext): void {
  const statusBarItem = vscode.window.createStatusBarItem(
    vscode.StatusBarAlignment.Left,
    100,
  );
  activeStatusBar = new SyncStatusBar(statusBarItem);
  context.subscriptions.push(statusBarItem);

  const consentManager = new ConsentSettingsManager(context.globalState);
  const gate = new CollectionGate();

  const workspaceRoot = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd();
  const treeProvider = new TaskTreeDataProvider();
  treeProvider.setRefreshHandler(async () => {
    await refreshPlanAndFindings();
  });
  activeTreeProvider = treeProvider;

  const activityTree = new ActivityTreeDataProvider();
  activeActivityTree = activityTree;
  const activityWebview = new ActivityHelpWebviewController(
    async () => {
      await refreshPlanAndFindings();
    },
    async (command) => {
      await vscode.commands.executeCommand(command);
    },
  );
  activeActivityWebview = activityWebview;

  const reassessmentWebview = new ReassessmentWebviewController(
    () => activeClient,
    () => activeProjectId,
    async () => {
      await refreshPlanAndFindings();
    },
  );

  const planWebview = new PlanWebviewController(
    () => activeClient,
    async (error) => {
      reportBackgroundError('Master plan webview refresh', error);
      activeStatusBar?.setStatus(
        classifyConnectionFailure(error),
        errorMessage(error),
      );
      await vscode.window.showWarningMessage(`QAG plan refresh failed: ${errorMessage(error)}`);
    },
  );
  activePlanWebview = planWebview;

  const diagnosticsManager = new FindingsDiagnosticsManager(workspaceRoot);
  activeDiagnostics = diagnosticsManager;

  if (typeof vscode.window.createTreeView === 'function') {
    const treeView = vscode.window.createTreeView('qag.taskTree', {
      treeDataProvider: treeProvider,
    });
    const activityView = vscode.window.createTreeView('qag.activityView', {
      treeDataProvider: activityTree,
    });
    context.subscriptions.push(treeView, activityView);
  }

  const languagesNs = Object.prototype.hasOwnProperty.call(vscode, 'languages')
    ? vscode.languages
    : undefined;
  if (typeof languagesNs?.registerCodeActionsProvider === 'function') {
    const codeActionSub = languagesNs.registerCodeActionsProvider(
      { scheme: 'file' },
      new ProposedFixCodeActionProvider(diagnosticsManager),
    );
    context.subscriptions.push(codeActionSub);
  }

  context.subscriptions.push(
    treeProvider,
    activityTree,
    activityWebview,
    reassessmentWebview,
    planWebview,
    diagnosticsManager,
  );

  const signInWithGoogleCommand = registerQagCommand('qag.signInWithGoogle', async () => {
    const config = vscode.workspace.getConfiguration('qag');
    if (config.get<'local' | 'remote'>('runtime.mode', 'local') === 'local') {
      throw new QagCommandError(
        'The local runtime uses an extension-managed local profile. Switch qag.runtime.mode to remote to use Google sign-in.',
        'warning',
      );
    }
    const serverUrl = validateServerUrl(
      config.get<unknown>('serverUrl', 'http://127.0.0.1:8000/api/v1'),
    ).toString();
    const authClient = new QagApiClient({
      baseUrl: serverUrl,
      onDiagnostic: (event, details) => logDiagnostic(event, details),
    });
    const authentication = new AuthenticationManager(
      context.secrets,
      (refreshToken) => authClient.authRefresh({ refresh_token: refreshToken }),
      async () => {
        const action = await vscode.window.showWarningMessage(
          'QAG sign-in is required. Sign in again to continue.',
          'Sign in with Google',
        );
        if (action === 'Sign in with Google') {
          await vscode.commands.executeCommand('qag.signInWithGoogle');
        }
      },
      (event, details) => logDiagnostic(event, details),
    );
    activeAuthenticationManager = authentication;

    const result = await signInWithGoogleInBrowser({
      authClient,
      authentication,
      openExternal: (url) => vscode.env.openExternal(vscode.Uri.parse(url)),
    });
    const who = result.user?.email ?? 'Google user';
    logDiagnostic('auth.google.completed', { email: who });
    await vscode.window.showInformationMessage(`QUALIX: Signed in as ${who}.`);
    if (configuredProjectId(config)) {
      await vscode.commands.executeCommand('qag.connect');
    }
  });

  const startRuntimeCommand = registerQagCommand('qag.startRuntime', async () => {
    const config = vscode.workspace.getConfiguration('qag');
    const manager = getLocalRuntimeManager(context, config);
    const port = await manager.start();
    await vscode.window.showInformationMessage(`QAG local runtime is ready on 127.0.0.1:${port}.`);
  });

  const stopRuntimeCommand = registerQagCommand('qag.stopRuntime', async () => {
    if (activeRuntimeManager) {
      await activeRuntimeManager.stop();
    }
    activeSyncEngine?.dispose();
    activeMonitor?.dispose();
    activeSyncEngine = null;
    activeMonitor = null;
    activeStatusBar?.setStatus('Offline', 'QAG local runtime stopped.');
    await vscode.window.showInformationMessage('QAG local runtime stopped.');
  });

  const restartRuntimeCommand = registerQagCommand('qag.restartRuntime', async () => {
    const config = vscode.workspace.getConfiguration('qag');
    const manager = getLocalRuntimeManager(context, config);
    await manager.stop();
    await manager.start();
    if (
      config.get<'local' | 'remote'>('runtime.mode', 'local') === 'local' &&
      vscode.workspace.workspaceFolders?.length
    ) {
      await vscode.commands.executeCommand('qag.connect');
    }
    await vscode.window.showInformationMessage('QAG local runtime restarted.');
  });

  const runtimeStatusCommand = registerQagCommand('qag.runtimeStatus', async () => {
    const config = vscode.workspace.getConfiguration('qag');
    const manager = getLocalRuntimeManager(context, config);
    const health = await manager.status();
    if (!health || !manager.baseUrl) {
      await vscode.window.showInformationMessage('QAG local runtime is stopped.');
      return;
    }
    const port = new URL(manager.baseUrl).port;
    await vscode.window.showInformationMessage(
      `QAG runtime is ready on 127.0.0.1:${port}; database, orchestrator, and ${health.agents.length} specialist agents are available.`,
    );
  });

  const configureGeminiApiKeyCommand = registerQagCommand(
    'qag.configureGeminiApiKey',
    async () => {
      const config = vscode.workspace.getConfiguration('qag');
      if (config.get<'local' | 'remote'>('runtime.mode', 'local') !== 'local') {
        throw new QagCommandError(
          'Gemini credentials for a remote backend must be configured on that backend.',
          'warning',
        );
      }
      const apiKey = await vscode.window.showInputBox({
        prompt: 'Enter the Gemini API key for local QAG model-assisted planning',
        password: true,
        ignoreFocusOut: true,
      });
      if (apiKey === undefined) {
        return;
      }
      const manager = getLocalRuntimeManager(context, config);
      await manager.stop();
      await manager.setGeminiApiKey(apiKey);
      await manager.start();
      if (vscode.workspace.workspaceFolders?.length) {
        await vscode.commands.executeCommand('qag.connect');
      }
      await vscode.window.showInformationMessage(
        'Gemini API key stored in VS Code SecretStorage and the local runtime restarted.',
      );
    },
  );

  const connectCommand = registerQagCommand('qag.connect', async () => {
    logDiagnostic('connect.handler.entered');
    const config = vscode.workspace.getConfiguration('qag');
    const runtimeMode = config.get<'local' | 'remote'>('runtime.mode', 'local');
    const localRuntime = runtimeMode === 'local';
    const workspaceFolder = vscode.workspace.workspaceFolders?.[0];
    if (localRuntime && !workspaceFolder) {
      throw new QagCommandError('Open a local project folder before connecting QAG.', 'warning');
    }
    if (localRuntime && workspaceFolder.uri.scheme !== 'file') {
      throw new QagCommandError(
        'The extension-managed runtime requires a local file workspace. Select remote mode for remote or virtual workspaces.',
        'warning',
      );
    }
    const currentRoot = workspaceFolder?.uri.fsPath ?? process.cwd();
    const runtimeManager = localRuntime ? getLocalRuntimeManager(context, config) : null;
    let serverUrl = validateServerUrl(
      config.get<unknown>('serverUrl', 'http://127.0.0.1:8000/api/v1'),
    ).toString();
    if (runtimeManager) {
      await runtimeManager.start();
      if (!runtimeManager.baseUrl) {
        throw new LocalRuntimeError('The local QAG runtime did not provide an API URL.');
      }
      serverUrl = runtimeManager.baseUrl;
    }

    const authClient = new QagApiClient({
      baseUrl: serverUrl,
      onDiagnostic: (event, details) => logDiagnostic(event, details),
    });
    const authentication = new AuthenticationManager(
      context.secrets,
      (refreshToken) => authClient.authRefresh({ refresh_token: refreshToken }),
      async () => {
        const action = await vscode.window.showWarningMessage(
          'QAG sign-in is required. Reconnect your workspace to continue.',
          'Sign in',
        );
        if (action === 'Sign in') {
          await vscode.commands.executeCommand('qag.connect');
        }
      },
      (event, details) => logDiagnostic(event, details),
    );
    let projectId = localRuntime ? null : configuredProjectId(config);

    if (localRuntime && runtimeManager) {
      const tokens = await runtimeManager.ensureLocalProfile(serverUrl);
      await authentication.storeTokenPair(tokens);
      projectId = await ensureLocalProject(context, authClient, currentRoot);
    } else if (!projectId) {
      logDiagnostic('connect.project_id_prompt.before');
      const enteredProjectId = await vscode.window.showInputBox({
        prompt: 'Enter QAG Project ID',
        placeHolder: 'proj_...',
      });
      logDiagnostic('connect.project_id_prompt.after', {
        cancelled: enteredProjectId === undefined,
        supplied: typeof enteredProjectId === 'string' && enteredProjectId.trim().length > 0,
      });
      if (enteredProjectId === undefined) {
        await vscode.window.showInformationMessage('QAG connection cancelled.');
        return;
      }
      projectId = enteredProjectId.trim();
      if (!projectId) {
        throw new QagCommandError('A QAG project ID is required to connect.', 'warning');
      }
      await config.update('projectId', projectId, false);
    }
    if (!localRuntime) {
      const hasTokenPair = await authentication.hasTokenPair();
      logDiagnostic('auth.stored_credentials.checked', {
        tokenPairPresent: hasTokenPair,
      });
      if (!hasTokenPair) {
        await authentication.clearCredentials();
        logDiagnostic('connect.email_prompt.before');
        const email = await vscode.window.showInputBox({
          prompt: 'Enter your QAG account email',
          placeHolder: 'name@example.com',
        });
        logDiagnostic('connect.email_prompt.after', {
          cancelled: email === undefined,
          supplied: typeof email === 'string' && email.trim().length > 0,
        });
        if (email === undefined) {
          await vscode.window.showInformationMessage('QAG connection cancelled.');
          return;
        }
        if (!email.trim()) {
          throw new QagCommandError('A QAG account email is required to sign in.', 'warning');
        }
        logDiagnostic('connect.password_prompt.before');
        const password = await vscode.window.showInputBox({
          prompt: 'Enter your QAG account password',
          password: true,
        });
        logDiagnostic('connect.password_prompt.after', {
          cancelled: password === undefined,
          supplied: typeof password === 'string' && password.length > 0,
        });
        if (password === undefined) {
          await vscode.window.showInformationMessage('QAG connection cancelled.');
          return;
        }
        if (!password) {
          throw new QagCommandError('A QAG account password is required to sign in.', 'warning');
        }
        logDiagnostic('auth.login.started');
        const tokens = await authClient.authLogin({
          email: email.trim(),
          password,
          client: 'vscode_extension',
        });
        logDiagnostic('auth.login.completed');
        await authentication.storeTokenPair(tokens);
      }
    }
    if (!projectId) {
      throw new QagCommandError('QAG could not resolve a project for this workspace.', 'error');
    }

    const client = new QagApiClient({
      baseUrl: serverUrl,
      getAccessToken: () => authentication.getAccessToken(),
      refreshAccessToken: (rejectedAccessToken) =>
        authentication.refreshAccessToken(rejectedAccessToken),
      onAuthenticationFailure: () => authentication.handleAuthenticationFailure(),
      onDiagnostic: (event, details) => logDiagnostic(event, details),
    });
    activeAuthenticationManager = authentication;

    activeSyncEngine?.dispose();
    activeMonitor?.dispose();
    activePatchReview?.dispose();

    diagnosticsManager.setWorkspaceRoot(currentRoot);

    activeClient = client;
    activeProjectId = projectId;
    activePatchReview = new PatchReviewWebview(client, {
      onDecisionRecorded: async () => {
        await refreshPlanAndFindings();
      },
      onError: (operation, error) => reportBackgroundError(operation, error),
    });

    const gitMonitor = new GitMonitor(currentRoot);
    const monitor = new WorkspaceMonitor(500);
    let connectionFailureDetail: string | null = null;
    const engine = new ProjectSyncEngine({
      projectId,
      client,
      gate,
      consentManager,
      store: context.globalState,
      onStatusChange: (status, detail) => {
        activeStatusBar?.setStatus(status, detail);
        logDiagnostic('connection.status', {
          status,
          detail: detail ? redactSensitiveText(detail) : undefined,
        });
        if (
          status === 'Offline' ||
          status === 'Stale' ||
          status === 'Backend Error' ||
          status === 'Authentication Required'
        ) {
          connectionFailureDetail = detail ?? status;
        }
      },
      onEvent: (event) => {
        if (!activeEvents.some((e) => e.id === event.id)) {
          activeEvents = [event, ...activeEvents].slice(0, 50);
          publishActivitySnapshot('ready');
        }
        void treeProvider.applyEvent(event).catch((error: unknown) => {
          reportBackgroundError('Applying project event', error);
        });
        if (
          event.type.startsWith('finding.') ||
          event.type.startsWith('verification.') ||
          event.type === 'approval.recorded'
        ) {
          void refreshPlanAndFindings().catch((error: unknown) => {
            reportBackgroundError('Refreshing plan after project event', error);
          });
        }
      },
    });

    monitor.onBatch(async (changes) => {
      try {
        const gitMeta = await gitMonitor.collectMetadata();
        await engine.enqueueAndSync(changes, gitMeta);
      } catch (error) {
        reportBackgroundError('Synchronizing workspace changes', error);
      }
    });

    const watcher = vscode.workspace.createFileSystemWatcher('**/*');
    context.subscriptions.push(
      watcher,
      watcher.onDidCreate((uri) =>
        monitor.recordChange(vscode.workspace.asRelativePath(uri), 'added'),
      ),
      watcher.onDidChange((uri) =>
        monitor.recordChange(vscode.workspace.asRelativePath(uri), 'modified'),
      ),
      watcher.onDidDelete((uri) =>
        monitor.recordChange(vscode.workspace.asRelativePath(uri), 'deleted'),
      ),
      vscode.workspace.onDidRenameFiles((event) => {
        for (const file of event.files) {
          monitor.recordChange(vscode.workspace.asRelativePath(file.newUri), 'renamed', {
            previousPath: vscode.workspace.asRelativePath(file.oldUri),
          });
        }
      }),
    );

    activeSyncEngine = engine;

    logDiagnostic('connect.workspace_sync.before');
    const initialWorkspaceCount = await syncInitialWorkspace(engine, currentRoot);
    logDiagnostic('connect.workspace_sync.after');
    logDiagnostic('connect.workspace_discovered', {
      projectId,
      discoveredFileCount: initialWorkspaceCount,
    });
    activeMonitor = monitor;

    logDiagnostic('connect.summary.before');
    const summary = await engine.connect();
    logDiagnostic('connect.summary.after');
    if (summary) {
      await refreshPlanAndFindings(summary);
      const lmAdapter = new VsCodeLanguageModelAdapter();
      void lmAdapter
        .discoverCapabilities()
        .then((caps) =>
          client.reportIdeCapabilities(projectId, {
            host_kind: caps.hostKind,
            lm_api_available: caps.lmApiAvailable,
            chat_api_present: caps.chatApiPresent,
            available: caps.available,
            reason: caps.reason,
            models: caps.models.map((m) => ({
              id: m.id,
              name: m.name,
              vendor: m.vendor,
              family: m.family,
              version: m.version,
              max_input_tokens: m.maxInputTokens,
              requires_user_consent: m.requiresUserConsent,
            })),
          }),
        )
        .catch((error: unknown) => {
          reportBackgroundError('Reporting IDE AI capabilities', error);
        });
      void engine.startEventStream().catch((error: unknown) => {
        reportBackgroundError('Starting project event stream', error);
      });
      await vscode.window.showInformationMessage(`QAG connected to ${summary.project.name}`);
    } else {
      if (engine.getStatus() === 'Authentication Required') {
        throw new QagCommandError(
          'QAG sign-in is required. Reconnect your workspace with valid credentials.',
          'warning',
        );
      }
      if (engine.getStatus() === 'Offline' || engine.getStatus() === 'Stale') {
        logDiagnostic('connection.offline_fallback', {
          status: engine.getStatus(),
          detail: connectionFailureDetail,
        });
        throw new QagCommandError(
          `QAG is configured for offline operation, but the backend connection failed: ${connectionFailureDetail ?? engine.getStatus()}.`,
          'warning',
        );
      }
      throw new QagCommandError(
        `QAG backend connection failed: ${connectionFailureDetail ?? engine.getStatus()}.`,
        'warning',
      );
    }
  });

  const disconnectCommand = registerQagCommand('qag.disconnect', async () => {
    if (activeAuthenticationManager) {
      await activeAuthenticationManager.clearCredentials();
    } else {
      await Promise.all([
        context.secrets.delete('qag.accessToken'),
        context.secrets.delete('qag.refreshToken'),
      ]);
    }
    activeSyncEngine?.dispose();
    activeMonitor?.dispose();
    activePatchReview?.dispose();
    activeSyncEngine = null;
    activeMonitor = null;
    activePatchReview = null;
    activeClient = null;
    activeAuthenticationManager = null;
    activeProjectId = null;
    activeSummary = null;
    activePlan = null;
    activeSessions = [];
    activeEvents = [];
    activePendingApprovalsCount = 0;
    activeTreeProvider?.updatePlan(null, null);
    activePlanWebview?.updatePlan(null);
    activeDiagnostics?.clear();
    activeStatusBar?.setStatus('Disconnected');
    publishActivitySnapshot('disconnected');
    await vscode.window.showInformationMessage('QAG disconnected.');
  });

  const openDashboardCommand = registerQagCommand('qag.openDashboard', async () => {
    const config = vscode.workspace.getConfiguration('qag');
    let target: string;
    if (config.get<'local' | 'remote'>('runtime.mode', 'local') === 'local') {
      if (!activeClient || !activeAuthenticationManager || !activeProjectId) {
        await vscode.commands.executeCommand('qag.connect');
      }
      if (!activeAuthenticationManager || !activeProjectId) {
        throw new QagCommandError('Connect a workspace before opening the local dashboard.', 'warning');
      }
      const manager = getLocalRuntimeManager(context, config);
      const port = await manager.start();
      const serverUrl = manager.baseUrl;
      if (!serverUrl) {
        throw new LocalRuntimeError('The local QAG runtime did not provide an API URL.');
      }
      const accessToken = await activeAuthenticationManager.getAccessToken();
      if (!accessToken) {
        throw new QagCommandError('The local QAG session has expired. Reconnect the workspace.', 'warning');
      }
      const ticket = await manager.createDashboardTicket(
        serverUrl,
        accessToken,
        () => activeAuthenticationManager!.refreshAccessToken(accessToken),
      );
      target = `http://127.0.0.1:${port}/dashboard/?projectId=${encodeURIComponent(activeProjectId)}#qag_ticket=${encodeURIComponent(ticket)}`;
    } else {
      const serverUrl = validateServerUrl(
        config.get<unknown>('serverUrl', 'http://127.0.0.1:8000/api/v1'),
      );
      const projectId = configuredProjectId(config);
      const base = serverUrl.toString().replace(/\/api\/v1\/?$/, '');
      target = projectId ? `${base}/projects/${encodeURIComponent(projectId)}` : base;
    }
    if (!(await vscode.env.openExternal(vscode.Uri.parse(target)))) {
      throw new Error('VS Code could not open the QAG dashboard URL.');
    }
    await vscode.window.showInformationMessage('Opened the QAG dashboard in your browser.');
  });

  const generatePlanCommand = registerQagCommand('qag.generatePlan', async () => {
    const { client, projectId } = requireConnected();
    const workspaceRoot = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd();

    if (activeSyncEngine) {
      const discoveredFileCount = await syncInitialWorkspace(activeSyncEngine, workspaceRoot);
      logDiagnostic('plan_generation.workspace_discovered', {
        projectId,
        discoveredFileCount,
      });
    }

    const plan = await client.createOrSubmitPlan(
      projectId,
      { mode: 'generate' },
      `plan_${randomUUID().replace(/-/g, '')}`,
    );
    if (!plan.tasks || plan.tasks.length === 0) {
      throw new QagCommandError(
        'QAG generated an empty Master Plan. No tasks were added.',
        'warning',
      );
    }

    await refreshPlanAndFindings();
    await vscode.window.showInformationMessage(
      `QAG generated Master Plan v${plan.plan_version} with ${plan.tasks.length} task(s).`,
    );
  });

  const showPlanCommand = registerQagCommand('qag.showPlan', async () => {
    const { projectId } = requireConnected();
    await refreshPlanAndFindings();
    const panel = planWebview.show(projectId, treeProvider.getPlan());
    if (!panel) {
      throw new Error('VS Code could not create the QAG Master Plan webview.');
    }
    await vscode.window.showInformationMessage('QAG Master Plan opened.');
  });

  const refreshPlanCommand = registerQagCommand('qag.refreshPlan', async () => {
    await refreshPlanAndFindings();
    await vscode.window.showInformationMessage('QAG plan and findings refreshed.');
  });

  const reviewPatchCommand = registerQagCommand(
    'qag.reviewPatch',
    async (value?: unknown) => {
      if (!activeClient || !activeProjectId || !activePatchReview) {
        throw new QagCommandError('QAG is disconnected. Connect a workspace before reviewing a patch.', 'warning');
      }
      if (value === undefined) {
        throw new QagCommandError(
          'No patch review request was supplied. Open review from a proposed QAG patch.',
          'warning',
        );
      }
      if (!isPatchReviewRequest(value)) {
        throw new QagCommandError('The QAG patch review request is incomplete or invalid.', 'warning');
      }
      const req = value;
      if (req.projectId !== activeProjectId) {
        throw new QagCommandError('The patch request belongs to a different QAG project.', 'warning');
      }
      if (!(await activePatchReview.open(req))) {
        throw new Error('VS Code could not create the QAG patch review webview.');
      }
      await vscode.window.showInformationMessage('QAG patch review opened.');
    },
  );

  const showActivityCommand = registerQagCommand('qag.showActivity', async () => {
    if (activeClient && activeProjectId) {
      await refreshPlanAndFindings();
    } else {
      publishActivitySnapshot('disconnected');
    }
    const panel = activityWebview.show();
    if (!panel) {
      throw new Error('VS Code could not create the QUALIX Activity & Help webview.');
    }
  });

  const reassessPhaseCommand = registerQagCommand('qag.reassessPhase', async () => {
    const { client, projectId } = requireConnected();
    const currentRoot = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath ?? process.cwd();
    const item = await client.triggerReassessment(
      projectId,
      { workspace_path: currentRoot },
      `reas_${randomUUID().replace(/-/g, '')}`,
    );
    const listResp = await client.listReassessments(projectId);
    const panel = reassessmentWebview.show(item, listResp.reassessments);
    if (!panel) {
      throw new Error('VS Code could not create the QUALIX Phase Reassessment webview.');
    }
  });

  const requestModelAssistanceCommand = registerQagCommand(
    'qag.requestModelAssistance',
    async (taskIdArg?: unknown) => {
      const { client, projectId } = requireConnected();
      const plan = activePlan ?? (await client.getProjectPlan(projectId));
      const targetTaskId =
        typeof taskIdArg === 'string' && taskIdArg.trim()
          ? taskIdArg.trim()
          : (plan.tasks.find((t) => t.status === 'InProgress' || t.status === 'Ready')?.id ??
            plan.tasks[0]?.id);
      if (!targetTaskId) {
        throw new QagCommandError('No task available for IDE model assistance.', 'warning');
      }
      const task = plan.tasks.find((t) => t.id === targetTaskId);
      if (!task) {
        throw new QagCommandError(`Task "${targetTaskId}" was not found.`, 'warning');
      }

      const adapter = new VsCodeLanguageModelAdapter();
      const result = await adapter.invokeTaskAssistance({
        projectId,
        taskId: task.id,
        taskName: task.name,
        objective: task.description ?? task.name,
        scope: task.scope,
        acceptanceCriteria: task.acceptance_criteria,
      });

      if (result.status !== 'completed' || !result.output) {
        throw new QagCommandError(
          `IDE model assistance ${result.status}: ${result.errorMessage ?? 'No compatible model available.'}`,
          'warning',
        );
      }

      await client.submitIdeAssistance(
        projectId,
        task.id,
        {
          provider: result.provider ?? 'vscode_lm',
          model: result.model ?? 'unknown',
          status: result.status,
          summary: result.output.summary,
          proposed_changes: result.output.proposedChanges,
          verification_notes: result.output.verificationNotes,
          duration_ms: result.durationMs,
          submit_for_verification: task.status === 'InProgress',
        },
        `ide_ast_${randomUUID().replace(/-/g, '')}`,
      );
      await refreshPlanAndFindings();
      await vscode.window.showInformationMessage(
        `QAG recorded IDE model assistance for ${task.id} (${result.model ?? 'model'}).`,
      );
    },
  );

  context.subscriptions.push(
    signInWithGoogleCommand,
    startRuntimeCommand,
    stopRuntimeCommand,
    restartRuntimeCommand,
    runtimeStatusCommand,
    configureGeminiApiKeyCommand,
    connectCommand,
    disconnectCommand,
    openDashboardCommand,
    generatePlanCommand,
    showPlanCommand,
    refreshPlanCommand,
    reviewPatchCommand,
    showActivityCommand,
    reassessPhaseCommand,
    requestModelAssistanceCommand,
  );

  const workspaceChangeSubscription = vscode.workspace.onDidChangeWorkspaceFolders(() => {
    const config = vscode.workspace.getConfiguration('qag');
    if (
      config.get<'local' | 'remote'>('runtime.mode', 'local') === 'local' &&
      config.get<boolean>('runtime.autoStart', true) &&
      vscode.workspace.workspaceFolders?.length
    ) {
      void vscode.commands.executeCommand('qag.connect').catch((error: unknown) => {
        reportBackgroundError('Connecting the changed workspace', error);
      });
    }
  });
  context.subscriptions.push(workspaceChangeSubscription);

  const runtimeConfig = vscode.workspace.getConfiguration('qag');
  if (
    runtimeConfig.get<'local' | 'remote'>('runtime.mode', 'local') === 'local' &&
    runtimeConfig.get<boolean>('runtime.autoStart', true) &&
    vscode.workspace.workspaceFolders?.length
  ) {
    void vscode.commands.executeCommand('qag.connect').catch((error: unknown) => {
      reportBackgroundError('Starting the local runtime for the workspace', error);
    });
  }
}

export function activate(context: vscode.ExtensionContext): void {
  qagOutput = vscode.window.createOutputChannel('QAG');
  context.subscriptions.push(qagOutput);
  logDiagnostic('activation.started');
  try {
    initializeExtension(context);
    logDiagnostic('activation.completed');
  } catch (error) {
    logDiagnostic('activation.failed', { error: errorDetails(error) });
    qagOutput?.show(true);
    throw error;
  }
}

export function deactivate(): void {
  logDiagnostic('activation.deactivating');
  activeSyncEngine?.dispose();
  activeMonitor?.dispose();
  activeStatusBar?.dispose();
  activeDiagnostics?.dispose();
  activeTreeProvider?.dispose();
  activeActivityTree?.dispose();
  activeActivityWebview?.dispose();
  activePlanWebview?.dispose();
  activePatchReview?.dispose();
  activeSyncEngine = null;
  activeMonitor = null;
  activeStatusBar = null;
  activeDiagnostics = null;
  activeTreeProvider = null;
  activeActivityTree = null;
  activeActivityWebview = null;
  activePlanWebview = null;
  activePatchReview = null;
  activeClient = null;
  activeAuthenticationManager = null;
  activeProjectId = null;
  activeSummary = null;
  activePlan = null;
  activeSessions = [];
  activeEvents = [];
  activePendingApprovalsCount = 0;
  qagOutput = null;
}
