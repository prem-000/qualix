import { beforeEach, describe, expect, it, vi } from 'vitest';

const registeredCommands = new Map<string, (...args: unknown[]) => unknown>();
const registeredCommandCalls: string[] = [];
const registeredViews: string[] = [];
const statusBarItems: Array<{
  text: string;
  tooltip?: string;
  command?: string;
  show: ReturnType<typeof vi.fn>;
  hide: ReturnType<typeof vi.fn>;
  dispose: ReturnType<typeof vi.fn>;
}> = [];
const infoMessages: string[] = [];
const warningMessages: string[] = [];
const errorMessages: string[] = [];
const outputLines: string[] = [];
const outputChannelShows: ReturnType<typeof vi.fn>[] = [];
const openedUrls: string[] = [];
const { inputBoxes } = vi.hoisted(() => ({
  inputBoxes: vi.fn(async () => 'jwt_secret_token_from_prompt'),
}));

const configValues = new Map<string, unknown>();

function resetConfig(): void {
  configValues.clear();
  configValues.set('serverUrl', 'http://127.0.0.1:8000/api/v1');
  configValues.set('projectId', 'proj_host_01');
  configValues.set('runtime.mode', 'remote');
}

vi.mock('vscode', () => {
  return {
    StatusBarAlignment: { Left: 1, Right: 2 },
    Uri: {
      parse: (v: string) => ({ toString: () => v, fsPath: v, path: v }),
    },
    window: {
      createStatusBarItem: () => {
        const item = {
          text: '',
          tooltip: '',
          command: '',
          show: vi.fn(),
          hide: vi.fn(),
          dispose: vi.fn(),
        };
        statusBarItems.push(item);
        return item;
      },
      createTreeView: (viewId: string) => {
        registeredViews.push(viewId);
        return { dispose: vi.fn() };
      },
      createOutputChannel: (name: string) => {
        const show = vi.fn();
        outputChannelShows.push(show);
        return {
          name,
          appendLine: (line: string) => outputLines.push(line),
          show,
          dispose: vi.fn(),
        };
      },
      createWebviewPanel: (_viewType: string, title: string) => ({
        title,
        webview: {
          html: '',
          onDidReceiveMessage: vi.fn(),
        },
        onDidDispose: vi.fn(),
        reveal: vi.fn(),
        dispose: vi.fn(),
      }),
      showInformationMessage: vi.fn(async (msg: string) => {
        infoMessages.push(msg);
        return undefined;
      }),
      showWarningMessage: vi.fn(async (msg: string) => {
        warningMessages.push(msg);
        return undefined;
      }),
      showErrorMessage: vi.fn(async (msg: string) => {
        errorMessages.push(msg);
        return undefined;
      }),
      showInputBox: inputBoxes,
    },
    workspace: {
      workspaceFolders: [{ uri: { fsPath: process.cwd() }, name: 'QUALIX' }],
      findFiles: vi.fn(async () => []),
      getConfiguration: () => ({
        get: <T>(k: string, def?: T): T =>
          (configValues.has(k) ? configValues.get(k) : def) as T,
        update: vi.fn(async (k: string, v: unknown) => {
          configValues.set(k, v);
        }),
      }),
      createFileSystemWatcher: () => ({
        onDidCreate: vi.fn(() => ({ dispose: vi.fn() })),
        onDidChange: vi.fn(() => ({ dispose: vi.fn() })),
        onDidDelete: vi.fn(() => ({ dispose: vi.fn() })),
        dispose: vi.fn(),
      }),
      onDidRenameFiles: vi.fn(() => ({ dispose: vi.fn() })),
      onDidChangeWorkspaceFolders: vi.fn(() => ({ dispose: vi.fn() })),
      asRelativePath: (u: { fsPath?: string } | string) =>
        typeof u === 'string' ? u : (u.fsPath ?? ''),
    },
    commands: {
      registerCommand: (cmd: string, cb: (...args: unknown[]) => unknown) => {
        registeredCommands.set(cmd, cb);
        registeredCommandCalls.push(cmd);
        return { dispose: vi.fn() };
      },
    },
    env: {
      openExternal: vi.fn(async (uri: { toString: () => string }) => {
        openedUrls.push(uri.toString());
        return true;
      }),
    },
  };
});

vi.mock('@qag/api-contracts/client', () => {
  class MockQagApiError extends Error {
    status = 500;
  }

  class MockQagAuthenticationError extends MockQagApiError {
    constructor() {
      super('QAG sign-in is required.');
      this.status = 401;
    }
  }

  class MockQagApiClient {
    async authLogin(): Promise<{
      access_token: string;
      refresh_token: string;
      token_type: 'Bearer';
      expires_in: number;
      scope: string[];
    }> {
      return {
        access_token: 'jwt_secret_token_from_prompt',
        refresh_token: 'refresh_secret_token_from_prompt',
        token_type: 'Bearer',
        expires_in: 900,
        scope: ['projects:read', 'projects:write'],
      };
    }

    async authRefresh(): Promise<{
      access_token: string;
      refresh_token: string;
      token_type: 'Bearer';
      expires_in: number;
      scope: string[];
    }> {
      return this.authLogin();
    }

    async getProjectSummary(): Promise<never> {
      throw new Error('ECONNREFUSED');
    }

    async syncWorkspaceChanges(): Promise<never> {
      throw new Error('ECONNREFUSED');
    }

    async openEventStream(): Promise<never> {
      throw new Error('ECONNREFUSED');
    }

    async getProjectPlan(): Promise<never> {
      throw new Error('ECONNREFUSED');
    }

    async listProjectTasks(): Promise<never> {
      throw new Error('ECONNREFUSED');
    }

    async listProjectFindings(): Promise<never> {
      throw new Error('ECONNREFUSED');
    }

    async createOrSubmitPlan(): Promise<never> {
      throw new Error('ECONNREFUSED');
    }

    async getArtifactDetail(): Promise<never> {
      throw new Error('ECONNREFUSED');
    }

    async recordApproval(): Promise<never> {
      throw new Error('ECONNREFUSED');
    }
  }

  return {
    QagApiClient: MockQagApiClient,
    QagApiError: MockQagApiError,
    QagAuthenticationError: MockQagAuthenticationError,
  };
});

import type * as vscode from 'vscode';
import { activate, deactivate } from '../extension.js';

describe('Extension Host lifecycle (SecretStorage + StatusBar UI)', () => {
  beforeEach(() => {
    resetConfig();
    registeredCommands.clear();
    registeredCommandCalls.length = 0;
    registeredViews.length = 0;
    statusBarItems.length = 0;
    infoMessages.length = 0;
    warningMessages.length = 0;
    errorMessages.length = 0;
    outputLines.length = 0;
    outputChannelShows.length = 0;
    openedUrls.length = 0;
    inputBoxes.mockClear();
  });

  it('stores the token pair in SecretStorage, updates status bar, opens dashboard, and disconnects', async () => {
    const secretsMap = new Map<string, string>();
    const globalMap = new Map<string, unknown>();

    const context = {
      subscriptions: [] as vscode.Disposable[],
      secrets: {
        get: vi.fn(async (k: string) => secretsMap.get(k)),
        store: vi.fn(async (k: string, v: string) => {
          secretsMap.set(k, v);
        }),
        delete: vi.fn(async (k: string) => {
          secretsMap.delete(k);
        }),
      },
      globalState: {
        get: <T>(k: string, def?: T): T =>
          (globalMap.has(k) ? globalMap.get(k) : def) as T,
        update: vi.fn(async (k: string, v: unknown) => {
          globalMap.set(k, v);
        }),
      },
    } as unknown as vscode.ExtensionContext;

    activate(context);

    expect(statusBarItems).toHaveLength(1);
    expect(statusBarItems[0].text).toContain('Disconnected');
    expect(statusBarItems[0].show).toHaveBeenCalledTimes(1);
    expect(registeredCommands.has('qag.connect')).toBe(true);
    expect(registeredCommands.has('qag.disconnect')).toBe(true);
    expect(registeredCommands.has('qag.openDashboard')).toBe(true);
    expect(registeredCommands.has('qag.generatePlan')).toBe(true);
    expect([...registeredCommands.keys()]).toEqual([
      'qag.signInWithGoogle',
      'qag.startRuntime',
      'qag.stopRuntime',
      'qag.restartRuntime',
      'qag.runtimeStatus',
      'qag.connect',
      'qag.disconnect',
      'qag.openDashboard',
      'qag.generatePlan',
      'qag.showPlan',
      'qag.refreshPlan',
      'qag.reviewPatch',
      'qag.showActivity',
      'qag.reassessPhase',
      'qag.requestModelAssistance',
    ]);
    expect(registeredViews).toEqual(['qag.taskTree', 'qag.activityView']);
    expect(registeredCommandCalls.filter((command) => command === 'qag.connect')).toHaveLength(1);
    expect(outputLines).toContainEqual(expect.stringContaining('"event":"activation.started"'));
    expect(outputLines).toContainEqual(expect.stringContaining('"event":"activation.completed"'));
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"command.registered","command":"qag.connect"'),
    );

    await registeredCommands.get('qag.showPlan')!();
    await registeredCommands.get('qag.generatePlan')!();
    await registeredCommands.get('qag.refreshPlan')!();
    await registeredCommands.get('qag.reviewPatch')!();
    expect(warningMessages).toEqual(
      expect.arrayContaining([
        expect.stringContaining('QAG is disconnected'),
        expect.stringContaining('Connect a workspace before reviewing a patch'),
        expect.stringContaining('Run “QAG: Connect Workspace” first'),
      ]),
    );
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"command.invoked","command":"qag.refreshPlan"'),
    );
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"command.failed","command":"qag.refreshPlan"'),
    );
    expect(outputChannelShows[0]).toHaveBeenCalled();

    // Connect without a stored session -> signs in and stores both tokens in SecretStorage
    // (Backend isn't running in unit test, so status transitions cleanly to Offline)
    await registeredCommands.get('qag.connect')!();
    expect(secretsMap.get('qag.accessToken')).toBe('jwt_secret_token_from_prompt');
    expect(secretsMap.get('qag.refreshToken')).toBe('refresh_secret_token_from_prompt');
    expect(statusBarItems[0].text).toContain('Offline');
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"connect.handler.entered"'),
    );
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"connect.email_prompt.before"'),
    );
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"connect.password_prompt.after"'),
    );
    expect(outputLines.join('\n')).not.toContain('jwt_secret_token_from_prompt');
    expect(outputLines.join('\n')).not.toContain('refresh_secret_token_from_prompt');

    // Open dashboard -> opens project URL
    await registeredCommands.get('qag.openDashboard')!();
    expect(openedUrls).toEqual(['http://127.0.0.1:8000/projects/proj_host_01']);

    // Disconnect -> deletes token from SecretStorage and resets status bar
    await registeredCommands.get('qag.disconnect')!();
    expect(secretsMap.has('qag.accessToken')).toBe(false);
    expect(secretsMap.has('qag.refreshToken')).toBe(false);
    expect(statusBarItems[0].text).toContain('Disconnected');
    expect(infoMessages).toContain('QAG disconnected.');

    deactivate();
    expect(statusBarItems[0].hide).toHaveBeenCalled();
  });

  it('logs project and token prompt entry and completion paths', async () => {
    configValues.set('projectId', '');
    const context = {
      subscriptions: [] as vscode.Disposable[],
      secrets: {
        get: vi.fn(async () => undefined),
        store: vi.fn(async () => undefined),
        delete: vi.fn(async () => undefined),
      },
      globalState: {
        get: <T>(_key: string, fallback?: T): T => fallback as T,
        update: vi.fn(async () => undefined),
      },
    } as unknown as vscode.ExtensionContext;

    activate(context);
    await registeredCommands.get('qag.connect')!();

    expect(inputBoxes).toHaveBeenCalledTimes(3);
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"connect.project_id_prompt.before"'),
    );
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"connect.project_id_prompt.after"'),
    );
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"connect.email_prompt.before"'),
    );
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"connect.password_prompt.after"'),
    );
    deactivate();
  });

  it('rejects invalid server configuration before prompting for credentials', async () => {
    configValues.set('serverUrl', 'file:///tmp/not-an-api');
    const context = {
      subscriptions: [] as vscode.Disposable[],
      secrets: {
        get: vi.fn(async () => undefined),
        store: vi.fn(async () => undefined),
        delete: vi.fn(async () => undefined),
      },
      globalState: {
        get: <T>(_key: string, fallback?: T): T => fallback as T,
        update: vi.fn(async () => undefined),
      },
    } as unknown as vscode.ExtensionContext;

    activate(context);
    await registeredCommands.get('qag.connect')!();

    expect(inputBoxes).not.toHaveBeenCalled();
    expect(warningMessages).toContain(
      'QAG server URL must be an HTTP(S) API v1 URL without credentials, query parameters, or a fragment.',
    );
    expect(outputLines).toContainEqual(
      expect.stringContaining('"event":"command.failed","command":"qag.connect"'),
    );
    deactivate();
  });
});
