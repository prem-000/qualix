import { describe, expect, it, vi } from 'vitest';
import {
  QagApiClient,
  QagApiError,
  QagAuthenticationError,
  type FetchLike,
} from '@qag/api-contracts/client';
import type { TokenResponse } from '@qag/api-contracts';
import {
  ACCESS_TOKEN_SECRET_KEY,
  AuthenticationManager,
  REFRESH_TOKEN_SECRET_KEY,
  type SecretStorageLike,
} from '../authentication.js';

class MemorySecrets implements SecretStorageLike {
  readonly values = new Map<string, string>();

  async get(key: string): Promise<string | undefined> {
    return this.values.get(key);
  }

  async store(key: string, value: string): Promise<void> {
    this.values.set(key, value);
  }

  async delete(key: string): Promise<void> {
    this.values.delete(key);
  }
}

const initialTokens: TokenResponse = {
  access_token: 'expired-access-token',
  refresh_token: 'refresh-token-1',
  token_type: 'Bearer',
  expires_in: 900,
  scope: ['projects:read'],
};

const rotatedTokens: TokenResponse = {
  ...initialTokens,
  access_token: 'fresh-access-token',
  refresh_token: 'refresh-token-2',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

async function setup(fetchImpl: FetchLike) {
  const secrets = new MemorySecrets();
  secrets.values.set(ACCESS_TOKEN_SECRET_KEY, initialTokens.access_token);
  secrets.values.set(REFRESH_TOKEN_SECRET_KEY, initialTokens.refresh_token);
  const signInRequired = vi.fn();
  const diagnostics: Array<{ event: string; details: Record<string, unknown> }> = [];
  const onDiagnostic = (event: string, details: Record<string, unknown>) => {
    diagnostics.push({ event, details });
  };
  const refreshClient = new QagApiClient({ baseUrl: 'https://qag.test/api/v1', fetchImpl });
  const auth = new AuthenticationManager(
    secrets,
    (refreshToken) => refreshClient.authRefresh({ refresh_token: refreshToken }),
    signInRequired,
    onDiagnostic,
  );
  const client = new QagApiClient({
    baseUrl: 'https://qag.test/api/v1',
    getAccessToken: () => auth.getAccessToken(),
    refreshAccessToken: (rejectedToken) => auth.refreshAccessToken(rejectedToken),
    onAuthenticationFailure: () => auth.handleAuthenticationFailure(),
    onDiagnostic,
    fetchImpl,
  });
  return { auth, client, diagnostics, secrets, signInRequired };
}

describe('QAG authentication lifecycle', () => {
  it('rotates tokens and retrieves the Master Plan using the replacement access token', async () => {
    let resourceRequests = 0;
    let refreshRequests = 0;
    let refreshBody: string | undefined;
    let retryAuthorization: string | undefined;
    const planResponse = {
      project_id: 'proj_existing',
      plan_version: 1,
      plan_status: 'pending_approval',
      current_phase: 'decision_engine',
      tasks: Array.from({ length: 9 }, (_, index) => ({ id: `task_${index}` })),
      dependencies: Array.from({ length: 8 }, (_, index) => ({ task_id: `task_${index}` })),
      next_eligible_task_ids: [],
      updated_at: '2026-11-30T00:00:00Z',
    };
    const fetchImpl: FetchLike = async (input, init) => {
      if (input.endsWith('/auth/refresh')) {
        refreshRequests += 1;
        refreshBody = init?.body as string;
        expect((init?.headers as Record<string, string>).Authorization).toBeUndefined();
        return jsonResponse(rotatedTokens);
      }
      resourceRequests += 1;
      if ((init?.headers as Record<string, string>).Authorization === 'Bearer expired-access-token') {
        return jsonResponse({ code: 'token_expired', message: 'Expired' }, 401);
      }
      retryAuthorization = (init?.headers as Record<string, string>).Authorization;
      return jsonResponse(planResponse);
    };
    const { client, diagnostics, secrets } = await setup(fetchImpl);

    const plan = await client.getProjectPlan('proj_existing');

    expect(resourceRequests).toBe(2);
    expect(refreshRequests).toBe(1);
    expect(refreshBody).toBe(JSON.stringify({ refresh_token: initialTokens.refresh_token }));
    expect(retryAuthorization).toBe(`Bearer ${rotatedTokens.access_token}`);
    expect(plan.tasks).toHaveLength(9);
    expect(plan.dependencies).toHaveLength(8);
    expect(plan.plan_status).toBe('pending_approval');
    expect(secrets.values.get(ACCESS_TOKEN_SECRET_KEY)).toBe(rotatedTokens.access_token);
    expect(secrets.values.get(REFRESH_TOKEN_SECRET_KEY)).toBe(rotatedTokens.refresh_token);
    expect(diagnostics.map(({ event }) => event)).toEqual(
      expect.arrayContaining([
        'api.auth_refresh.required',
        'api.request.retrying',
        'auth.refresh.started',
        'auth.refresh.completed',
      ]),
    );
    expect(JSON.stringify(diagnostics)).not.toContain(initialTokens.access_token);
    expect(JSON.stringify(diagnostics)).not.toContain(initialTokens.refresh_token);
    expect(JSON.stringify(diagnostics)).not.toContain(rotatedTokens.access_token);
    expect(JSON.stringify(diagnostics)).not.toContain(rotatedTokens.refresh_token);
  });

  it('shares one rotation across concurrent requests using the rejected token', async () => {
    let refreshRequests = 0;
    let releaseRefresh!: () => void;
    const refreshGate = new Promise<void>((resolve) => {
      releaseRefresh = resolve;
    });
    const fetchImpl: FetchLike = async (input, init) => {
      if (input.endsWith('/auth/refresh')) {
        refreshRequests += 1;
        await refreshGate;
        return jsonResponse(rotatedTokens);
      }
      const token = (init?.headers as Record<string, string>).Authorization;
      return token === 'Bearer expired-access-token'
        ? jsonResponse({ code: 'token_expired', message: 'Expired' }, 401)
        : jsonResponse({});
    };
    const { client } = await setup(fetchImpl);

    const requests = Promise.all([
      client.getProjectPlan('proj_existing'),
      client.getProjectSummary('proj_existing'),
    ]);
    await vi.waitFor(() => expect(refreshRequests).toBe(1));
    releaseRefresh();
    await requests;

    expect(refreshRequests).toBe(1);
  });

  it('clears credentials and requests sign-in when the refresh token is revoked', async () => {
    const fetchImpl: FetchLike = async (input) =>
      input.endsWith('/auth/refresh')
        ? jsonResponse({ code: 'authentication_required', message: 'Revoked' }, 401)
        : jsonResponse({ code: 'token_expired', message: 'Expired' }, 401);
    const { client, secrets, signInRequired } = await setup(fetchImpl);

    await expect(client.getProjectPlan('proj_existing')).rejects.toBeInstanceOf(
      QagAuthenticationError,
    );

    expect(secrets.values.has(ACCESS_TOKEN_SECRET_KEY)).toBe(false);
    expect(secrets.values.has(REFRESH_TOKEN_SECRET_KEY)).toBe(false);
    expect(signInRequired).toHaveBeenCalledTimes(1);
  });

  it('does not discard credentials or request sign-in when the backend is offline', async () => {
    const fetchImpl: FetchLike = async () => {
      throw new TypeError('fetch failed');
    };
    const { client, secrets, signInRequired } = await setup(fetchImpl);

    await expect(client.getProjectPlan('proj_existing')).rejects.toThrow('fetch failed');

    expect(secrets.values.get(ACCESS_TOKEN_SECRET_KEY)).toBe(initialTokens.access_token);
    expect(secrets.values.get(REFRESH_TOKEN_SECRET_KEY)).toBe(initialTokens.refresh_token);
    expect(signInRequired).not.toHaveBeenCalled();
  });

  it('preserves credentials and distinguishes a network failure during refresh', async () => {
    const fetchImpl: FetchLike = async (input) => {
      if (input.endsWith('/auth/refresh')) {
        throw new TypeError('fetch failed');
      }
      return jsonResponse({ code: 'token_expired', message: 'Expired' }, 401);
    };
    const { client, diagnostics, secrets, signInRequired } = await setup(fetchImpl);

    await expect(client.getProjectPlan('proj_existing')).rejects.toThrow('fetch failed');

    expect(secrets.values.get(ACCESS_TOKEN_SECRET_KEY)).toBe(initialTokens.access_token);
    expect(secrets.values.get(REFRESH_TOKEN_SECRET_KEY)).toBe(initialTokens.refresh_token);
    expect(signInRequired).not.toHaveBeenCalled();
    expect(diagnostics).toContainEqual(
      expect.objectContaining({
        event: 'auth.refresh.failed',
        details: expect.objectContaining({
          failureKind: 'network_or_client_error',
          errorName: 'TypeError',
        }),
      }),
    );
  });

  it('does not refresh more than once when the retried request is still unauthorized', async () => {
    let resourceRequests = 0;
    let refreshRequests = 0;
    const fetchImpl: FetchLike = async (input) => {
      if (input.endsWith('/auth/refresh')) {
        refreshRequests += 1;
        return jsonResponse(rotatedTokens);
      }
      resourceRequests += 1;
      return jsonResponse({ code: 'authentication_required', message: 'Unauthorized' }, 401);
    };
    const { client, secrets, signInRequired } = await setup(fetchImpl);

    await expect(client.getProjectPlan('proj_existing')).rejects.toBeInstanceOf(
      QagAuthenticationError,
    );

    expect(resourceRequests).toBe(2);
    expect(refreshRequests).toBe(1);
    expect(secrets.values.size).toBe(0);
    expect(signInRequired).toHaveBeenCalledTimes(1);
  });

  it('preserves stored credentials on a non-authentication refresh failure', async () => {
    const fetchImpl: FetchLike = async (input) =>
      input.endsWith('/auth/refresh')
        ? jsonResponse({ code: 'server_error', message: 'Unavailable' }, 503)
        : jsonResponse({ code: 'token_expired', message: 'Expired' }, 401);
    const { client, diagnostics, secrets, signInRequired } = await setup(fetchImpl);

    await expect(client.getProjectPlan('proj_existing')).rejects.toBeInstanceOf(QagApiError);
    const refreshError = diagnostics.find(
      ({ event }) => event === 'auth.refresh.failed',
    );
    expect(refreshError?.details).toMatchObject({
      status: 503,
      failureKind: 'http_error',
    });

    expect(secrets.values.get(ACCESS_TOKEN_SECRET_KEY)).toBe(initialTokens.access_token);
    expect(secrets.values.get(REFRESH_TOKEN_SECRET_KEY)).toBe(initialTokens.refresh_token);
    expect(signInRequired).not.toHaveBeenCalled();
  });
});
