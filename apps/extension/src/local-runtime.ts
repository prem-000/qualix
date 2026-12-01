import { createHash, randomBytes } from 'node:crypto';
import { execFile, spawn, type ChildProcess } from 'node:child_process';
import { createServer } from 'node:net';
import { promisify } from 'node:util';
import { access, mkdir, open, readFile, unlink, writeFile } from 'node:fs/promises';
import path from 'node:path';
import type { TokenResponse } from '@qag/api-contracts';
import type { SecretStorageLike } from './authentication.js';

const execFileAsync = promisify(execFile);
const RUNTIME_KEY_SECRET = 'qag.localRuntimeKey';
const JWT_SECRET_SECRET = 'qag.localJwtSecret';
const PROFILE_EMAIL_SECRET = 'qag.localProfileEmail';
const PROFILE_PASSWORD_SECRET = 'qag.localProfilePassword';
const MODEL_API_KEY_SECRET = 'qag.geminiApiKey';
const RECOVERY_WINDOW_MS = 120_000;
const MAX_RECOVERY_ATTEMPTS = 3;

export interface RuntimeHealth {
  status: 'ok';
  database: 'ready';
  orchestrator: 'ready';
  agents: string[];
}

export interface LocalRuntimeOptions {
  extensionPath: string;
  storagePath: string;
  preferredPort: number;
  pythonPath: string;
  secrets: SecretStorageLike;
  confirmDependencyInstall: () => Promise<boolean>;
  onDiagnostic?: (event: string, details: Record<string, unknown>) => void;
  onUnexpectedExit?: () => void;
}

export class LocalRuntimeError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'LocalRuntimeError';
  }
}

interface PythonCommand {
  executable: string;
  args: string[];
}

interface LockRecord {
  ownerPid: number;
  port: number;
  nonce: string;
}

interface RuntimeSecrets {
  runtimeKey: string;
  jwtSecret: string;
  modelApiKey?: string;
}

export class LocalRuntimeManager {
  private readonly runtimePath: string;
  private readonly runtimeStoragePath: string;
  private readonly lockPath: string;
  private child: ChildProcess | null = null;
  private selectedPort: number | null = null;
  private runtimeSecrets: RuntimeSecrets | null = null;
  private startPromise: Promise<number> | null = null;
  private stopping = false;
  private recoveryTimes: number[] = [];

  constructor(private readonly options: LocalRuntimeOptions) {
    this.runtimePath = path.join(options.extensionPath, 'runtime');
    this.runtimeStoragePath = path.join(options.storagePath, 'qag-runtime');
    this.lockPath = path.join(this.runtimeStoragePath, 'runtime.lock');
  }

  get baseUrl(): string | null {
    return this.selectedPort === null
      ? null
      : `http://127.0.0.1:${this.selectedPort}/api/v1`;
  }

  async status(): Promise<RuntimeHealth | null> {
    const secrets = this.runtimeSecrets ?? (await this.loadRuntimeSecrets());
    if (!secrets) {
      return null;
    }
    for (const port of this.candidatePorts()) {
      const health = await this.requestHealth(port, secrets.runtimeKey);
      if (health) {
        this.selectedPort = port;
        return health;
      }
    }
    return null;
  }

  async start(): Promise<number> {
    if (this.startPromise) {
      return this.startPromise;
    }
    this.startPromise = this.startInternal();
    try {
      return await this.startPromise;
    } finally {
      this.startPromise = null;
    }
  }

  async stop(): Promise<void> {
    this.stopping = true;
    try {
      const port = this.selectedPort;
      const secrets = this.runtimeSecrets ?? (await this.loadRuntimeSecrets());
      if (port !== null && secrets) {
        await this.requestShutdown(port, secrets.runtimeKey);
      }
      const child = this.child;
      if (child && child.exitCode === null) {
        child.kill('SIGTERM');
        await this.waitForChildExit(child, 5_000);
        if (child.exitCode === null) {
          child.kill('SIGKILL');
        }
      }
      this.child = null;
      this.selectedPort = null;
      await this.releaseOwnedLock();
    } finally {
      this.stopping = false;
    }
  }

  async ensureLocalProfile(baseUrl: string): Promise<TokenResponse> {
    const secrets = this.runtimeSecrets ?? (await this.loadRuntimeSecrets());
    if (!secrets) {
      throw new LocalRuntimeError('The local runtime credential has not been initialized.');
    }
    const email = await this.getOrCreateSecret(
      PROFILE_EMAIL_SECRET,
      'local-profile@qag.invalid',
    );
    const password = await this.getOrCreateSecret(
      PROFILE_PASSWORD_SECRET,
      randomBytes(32).toString('hex'),
    );
    const response = await fetch(`${baseUrl}/local/bootstrap`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-QAG-Runtime-Key': secrets.runtimeKey,
      },
      body: JSON.stringify({
        email,
        password,
        display_name: 'Local QAG Profile',
      }),
    });
    if (!response.ok) {
      throw new LocalRuntimeError(
        `Local profile setup failed (HTTP ${response.status}). Check the QAG output for details.`,
      );
    }
    return (await response.json()) as TokenResponse;
  }

  async createDashboardTicket(
    baseUrl: string,
    accessToken: string,
    refreshAccessToken: () => Promise<string>,
  ): Promise<string> {
    let response = await this.requestDashboardTicket(baseUrl, accessToken);
    if (response.status === 401) {
      response = await this.requestDashboardTicket(baseUrl, await refreshAccessToken());
    }
    if (!response.ok) {
      throw new LocalRuntimeError(
        `Dashboard sign-in could not be prepared (HTTP ${response.status}).`,
      );
    }
    const payload = (await response.json()) as { code?: unknown };
    if (typeof payload.code !== 'string' || payload.code.length < 32) {
      throw new LocalRuntimeError('The local backend returned an invalid dashboard ticket.');
    }
    return payload.code;
  }

  async setGeminiApiKey(apiKey: string): Promise<void> {
    const trimmed = apiKey.trim();
    if (!trimmed) {
      throw new LocalRuntimeError('A non-empty Gemini API key is required.');
    }
    await this.options.secrets.store(MODEL_API_KEY_SECRET, trimmed);
    this.runtimeSecrets = null;
  }

  async dispose(): Promise<void> {
    this.stopping = true;
    if (this.child && this.child.exitCode === null) {
      this.child.kill('SIGTERM');
      await this.waitForChildExit(this.child, 5_000);
      if (this.child.exitCode === null) {
        this.child.kill('SIGKILL');
      }
    }
    this.child = null;
    this.selectedPort = null;
    await this.releaseOwnedLock();
    this.stopping = false;
  }

  private async startInternal(): Promise<number> {
    const existing = await this.status();
    if (existing && this.selectedPort !== null) {
      this.options.onDiagnostic?.('runtime.connected_existing', {
        port: this.selectedPort,
        agentCount: existing.agents.length,
      });
      return this.selectedPort;
    }

    await mkdir(this.runtimeStoragePath, { recursive: true });
    const lock = await this.acquireStartupLock();
    if (!lock) {
      const attached = await this.waitForExistingRuntime();
      if (attached !== null) {
        return attached;
      }
      throw new LocalRuntimeError(
        'Another QAG window is initializing the local runtime, but it did not become ready.',
      );
    }

    try {
      const secrets = await this.getOrCreateRuntimeSecrets();
      this.runtimeSecrets = secrets;
      const detectedPython = await this.findPython();
      await this.ensureDependencies(detectedPython);
      const port = await this.choosePort(secrets.runtimeKey);
      await this.runMigrations(port, secrets);
      await this.launchBackend(detectedPython, port, secrets);
      this.selectedPort = port;
      this.options.onDiagnostic?.('runtime.started', { port });
      return port;
    } finally {
      await this.releaseOwnedLock(lock.nonce);
    }
  }

  private async findPython(): Promise<PythonCommand> {
    const configured = this.options.pythonPath.trim();
    const candidates: PythonCommand[] = configured
      ? [{ executable: configured, args: [] }]
      : process.platform === 'win32'
        ? [
            { executable: 'py', args: ['-3.11'] },
            { executable: 'python', args: [] },
          ]
        : [
            { executable: 'python3', args: [] },
            { executable: 'python', args: [] },
          ];

    for (const candidate of candidates) {
      try {
        const { stdout } = await execFileAsync(
          candidate.executable,
          [...candidate.args, '-c', 'import sys; print("%d.%d" % sys.version_info[:2])'],
          { windowsHide: true, timeout: 10_000 },
        );
        const match = stdout.trim().match(/^(\d+)\.(\d+)$/);
        if (match && (Number(match[1]) > 3 || (Number(match[1]) === 3 && Number(match[2]) >= 11))) {
          return candidate;
        }
      } catch {
        continue;
      }
    }
    throw new LocalRuntimeError(
      'Python 3.11 or newer was not found. Install Python and set qag.pythonPath if needed.',
    );
  }

  private async ensureDependencies(python: PythonCommand): Promise<void> {
    const lockFile = path.join(this.runtimePath, 'requirements.lock');
    const venvPath = path.join(this.runtimeStoragePath, 'venv');
    const venvPython =
      process.platform === 'win32'
        ? path.join(venvPath, 'Scripts', 'python.exe')
        : path.join(venvPath, 'bin', 'python');
    const markerPath = path.join(this.runtimeStoragePath, 'requirements.sha256');
    const lockContents = await readFile(lockFile);
    const lockHash = createHash('sha256').update(lockContents).digest('hex');
    let installedHash: string | null = null;
    try {
      installedHash = (await readFile(markerPath, 'utf8')).trim();
      await access(venvPython);
    } catch {
      installedHash = null;
    }
    if (installedHash === lockHash) {
      return;
    }

    const approved = await this.options.confirmDependencyInstall();
    if (!approved) {
      throw new LocalRuntimeError('QAG runtime setup was cancelled; no Python dependencies were installed.');
    }

    if (installedHash === null) {
      await this.runCommand(
        python.executable,
        [...python.args, '-m', 'venv', venvPath],
        { cwd: this.runtimePath },
      );
    }
    await this.runCommand(
      venvPython,
      [
        '-m',
        'pip',
        'install',
        '--disable-pip-version-check',
        '--require-hashes',
        '-r',
        lockFile,
      ],
      { cwd: this.runtimePath },
    );
    await writeFile(markerPath, lockHash, 'utf8');
  }

  private async runMigrations(port: number, secrets: RuntimeSecrets): Promise<void> {
    const env = this.backendEnvironment(port, secrets);
    const venvPython =
      process.platform === 'win32'
        ? path.join(this.runtimeStoragePath, 'venv', 'Scripts', 'python.exe')
        : path.join(this.runtimeStoragePath, 'venv', 'bin', 'python');
    await this.runCommand(
      venvPython,
      ['-m', 'alembic', '-c', path.join(this.runtimePath, 'alembic.ini'), 'upgrade', 'head'],
      { cwd: this.runtimePath, env },
    );
  }

  private async launchBackend(
    _python: PythonCommand,
    port: number,
    secrets: RuntimeSecrets,
  ): Promise<void> {
    const venvPython =
      process.platform === 'win32'
        ? path.join(this.runtimeStoragePath, 'venv', 'Scripts', 'python.exe')
        : path.join(this.runtimeStoragePath, 'venv', 'bin', 'python');
    const child = spawn(venvPython, ['-m', 'apps.api.local_launcher'], {
      cwd: this.runtimePath,
      env: this.backendEnvironment(port, secrets),
      stdio: 'ignore',
      windowsHide: true,
    });
    this.child = child;
    child.once('error', () => {
      if (this.child === child) {
        this.child = null;
      }
    });
    child.once('exit', () => {
      if (this.child !== child) {
        return;
      }
      this.child = null;
      if (!this.stopping) {
        this.options.onDiagnostic?.('runtime.process_exited', { port });
        this.scheduleRecovery();
      }
    });

    const deadline = Date.now() + 45_000;
    while (Date.now() < deadline) {
      if (child.exitCode !== null) {
        throw new LocalRuntimeError(
          `The QAG backend exited during startup (code ${child.exitCode}). Check Python dependencies and the local database.`,
        );
      }
      const health = await this.requestHealth(port, secrets.runtimeKey);
      if (health) {
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
    child.kill('SIGTERM');
    throw new LocalRuntimeError(
      'The QAG backend did not become healthy within 45 seconds. Check the QAG output and local database.',
    );
  }

  private backendEnvironment(port: number, secrets: RuntimeSecrets): NodeJS.ProcessEnv {
    const pythonPaths = [
      this.runtimePath,
      path.join(this.runtimePath, 'packages', 'shared-types', 'python'),
      path.join(this.runtimePath, 'packages', 'event-schemas', 'python'),
      path.join(this.runtimePath, 'packages', 'api-contracts', 'python'),
    ];
    const storageDatabase = path.join(this.runtimeStoragePath, 'qag.sqlite').replace(/\\/g, '/');
    const safeHostEnvironment: NodeJS.ProcessEnv = {};
    for (const key of [
      'PATH',
      'SYSTEMROOT',
      'WINDIR',
      'TEMP',
      'TMP',
      'USERPROFILE',
      'HOME',
      'APPDATA',
      'LOCALAPPDATA',
    ]) {
      const value = process.env[key];
      if (value) {
        safeHostEnvironment[key] = value;
      }
    }
    return {
      ...safeHostEnvironment,
      PYTHONPATH: pythonPaths.join(path.delimiter),
      PYTHONDONTWRITEBYTECODE: '1',
      PYTHONUNBUFFERED: '1',
      QAG_LOCAL_RUNTIME: '1',
      QAG_LOCAL_BOOTSTRAP_KEY: secrets.runtimeKey,
      QAG_LOCAL_HOST: '127.0.0.1',
      QAG_LOCAL_PORT: String(port),
      QAG_DASHBOARD_DIR: path.join(this.runtimePath, 'dashboard'),
      QAG_ENV: 'production',
      JWT_SECRET: secrets.jwtSecret,
      JWT_ALGORITHM: 'HS256',
      DATABASE_URL: `sqlite+pysqlite:///${encodeURI(storageDatabase)}`,
      CORS_ORIGINS: `http://127.0.0.1:${port}`,
      MODEL_API_KEY: secrets.modelApiKey ?? '',
      QAG_REQUIRE_DOCKER_SANDBOX: '1',
    };
  }

  private async choosePort(runtimeKey: string): Promise<number> {
    for (const port of this.candidatePorts()) {
      if (await this.requestHealth(port, runtimeKey)) {
        this.selectedPort = port;
        return port;
      }
      if (await this.isPortAvailable(port)) {
        this.selectedPort = port;
        return port;
      }
    }
    throw new LocalRuntimeError(
      `No available loopback port was found in the range ${this.options.preferredPort}-${this.options.preferredPort + 32}.`,
    );
  }

  private candidatePorts(): number[] {
    const ports: number[] = [];
    for (let offset = 0; offset <= 32; offset += 1) {
      const port = this.options.preferredPort + offset;
      if (port <= 65535) {
        ports.push(port);
      }
    }
    return ports;
  }

  private async isPortAvailable(port: number): Promise<boolean> {
    return new Promise((resolve) => {
      const server = createServer();
      server.once('error', () => resolve(false));
      server.listen(port, '127.0.0.1', () => {
        server.close(() => resolve(true));
      });
    });
  }

  private async requestHealth(port: number, runtimeKey: string): Promise<RuntimeHealth | null> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 1_000);
    try {
      const response = await fetch(`http://127.0.0.1:${port}/api/v1/local/status`, {
        headers: { 'X-QAG-Runtime-Key': runtimeKey },
        signal: controller.signal,
      });
      if (!response.ok) {
        return null;
      }
      const payload = (await response.json()) as Partial<RuntimeHealth>;
      if (
        payload.status === 'ok' &&
        payload.database === 'ready' &&
        payload.orchestrator === 'ready' &&
        Array.isArray(payload.agents)
      ) {
        return payload as RuntimeHealth;
      }
      return null;
    } catch {
      return null;
    } finally {
      clearTimeout(timeout);
    }
  }

  private async requestShutdown(port: number, runtimeKey: string): Promise<void> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 2_000);
    try {
      await fetch(`http://127.0.0.1:${port}/api/v1/local/shutdown`, {
        method: 'POST',
        headers: { 'X-QAG-Runtime-Key': runtimeKey },
        signal: controller.signal,
      });
    } catch {
      this.options.onDiagnostic?.('runtime.shutdown_request_failed', { port });
    } finally {
      clearTimeout(timeout);
    }
    const deadline = Date.now() + 5_000;
    while (Date.now() < deadline) {
      if (!(await this.requestHealth(port, runtimeKey))) {
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    throw new LocalRuntimeError(
      'The local backend did not stop after the shutdown request; refusing to start a second runtime.',
    );
  }

  private requestDashboardTicket(baseUrl: string, accessToken: string): Promise<Response> {
    return fetch(`${baseUrl}/local/dashboard/ticket`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${accessToken}`,
        'Content-Type': 'application/json',
      },
      body: '{}',
    });
  }

  private async getOrCreateRuntimeSecrets(): Promise<RuntimeSecrets> {
    const [runtimeKey, jwtSecret, modelApiKey] = await Promise.all([
      this.getOrCreateSecret(RUNTIME_KEY_SECRET, randomBytes(32).toString('hex')),
      this.getOrCreateSecret(JWT_SECRET_SECRET, randomBytes(48).toString('hex')),
      this.options.secrets.get(MODEL_API_KEY_SECRET),
    ]);
    return { runtimeKey, jwtSecret, modelApiKey };
  }

  private async loadRuntimeSecrets(): Promise<RuntimeSecrets | null> {
    const [runtimeKey, jwtSecret, modelApiKey] = await Promise.all([
      this.options.secrets.get(RUNTIME_KEY_SECRET),
      this.options.secrets.get(JWT_SECRET_SECRET),
      this.options.secrets.get(MODEL_API_KEY_SECRET),
    ]);
    return runtimeKey && jwtSecret ? { runtimeKey, jwtSecret, modelApiKey } : null;
  }

  private async getOrCreateSecret(key: string, generated: string): Promise<string> {
    const existing = await this.options.secrets.get(key);
    if (existing) {
      return existing;
    }
    await this.options.secrets.store(key, generated);
    return (await this.options.secrets.get(key)) ?? generated;
  }

  private async acquireStartupLock(): Promise<LockRecord | null> {
    const nonce = randomBytes(16).toString('hex');
    const record: LockRecord = {
      ownerPid: process.pid,
      port: this.options.preferredPort,
      nonce,
    };
    try {
      const file = await open(this.lockPath, 'wx');
      await file.writeFile(JSON.stringify(record), 'utf8');
      await file.close();
      return record;
    } catch (error) {
      if (!isNodeError(error, 'EEXIST')) {
        throw error;
      }
    }

    const attachedPort = await this.waitForExistingRuntime();
    if (attachedPort !== null) {
      this.selectedPort = attachedPort;
      return null;
    }
    const lock = await this.readLock();
    if (lock && !isProcessRunning(lock.ownerPid)) {
      await unlink(this.lockPath).catch((error: unknown) => {
        if (!isNodeError(error, 'ENOENT')) {
          throw error;
        }
      });
      return this.acquireStartupLock();
    }
    return null;
  }

  private async waitForExistingRuntime(): Promise<number | null> {
    const deadline = Date.now() + 60_000;
    while (Date.now() < deadline) {
      const secrets = await this.loadRuntimeSecrets();
      if (secrets) {
        for (const port of this.candidatePorts()) {
          if (await this.requestHealth(port, secrets.runtimeKey)) {
            this.runtimeSecrets = secrets;
            this.selectedPort = port;
            return port;
          }
        }
      }
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
    return null;
  }

  private async readLock(): Promise<LockRecord | null> {
    try {
      const value = JSON.parse(await readFile(this.lockPath, 'utf8')) as Partial<LockRecord>;
      return typeof value.ownerPid === 'number' &&
        typeof value.port === 'number' &&
        typeof value.nonce === 'string'
        ? (value as LockRecord)
        : null;
    } catch {
      return null;
    }
  }

  private async releaseOwnedLock(nonce?: string): Promise<void> {
    const lock = await this.readLock();
    if (lock?.ownerPid === process.pid && (!nonce || lock.nonce === nonce)) {
      await unlink(this.lockPath).catch((error: unknown) => {
        if (!isNodeError(error, 'ENOENT')) {
          throw error;
        }
      });
    }
  }

  private async runCommand(
    executable: string,
    args: string[],
    options: { cwd: string; env?: NodeJS.ProcessEnv },
  ): Promise<void> {
    try {
      await execFileAsync(executable, args, {
        cwd: options.cwd,
        env: options.env,
        windowsHide: true,
        timeout: 15 * 60_000,
        maxBuffer: 8 * 1024 * 1024,
      });
    } catch (error) {
      const code = getErrorCode(error);
      throw new LocalRuntimeError(
        `QAG runtime setup command failed${code ? ` (code ${code})` : ''}. Check Python and dependency installation diagnostics.`,
      );
    }
  }

  private async waitForChildExit(child: ChildProcess, timeoutMs: number): Promise<void> {
    if (child.exitCode !== null) {
      return;
    }
    await Promise.race([
      new Promise<void>((resolve) => child.once('exit', () => resolve())),
      new Promise<void>((resolve) => setTimeout(resolve, timeoutMs)),
    ]);
  }

  private scheduleRecovery(): void {
    const now = Date.now();
    this.recoveryTimes = this.recoveryTimes.filter((time) => now - time < RECOVERY_WINDOW_MS);
    if (this.recoveryTimes.length >= MAX_RECOVERY_ATTEMPTS) {
      this.options.onDiagnostic?.('runtime.recovery_limit_reached', {});
      return;
    }
    this.recoveryTimes.push(now);
    this.options.onUnexpectedExit?.();
  }
}

function isProcessRunning(pid: number): boolean {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return isNodeError(error, 'EPERM');
  }
}

function isNodeError(error: unknown, code: string): boolean {
  return error instanceof Error && 'code' in error && error.code === code;
}

function getErrorCode(error: unknown): string | null {
  return error instanceof Error && 'code' in error && typeof error.code === 'string'
    ? error.code
    : null;
}
