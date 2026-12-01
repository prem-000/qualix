import { describe, expect, it, vi } from 'vitest';
import { createWebApiClient, getStoredRefreshToken, getStoredToken, setStoredTokens } from '@/lib/api';

describe('web API session lifecycle', () => {
  it('rotates session-scoped tokens and retries a rejected request once', async () => {
    setStoredTokens({ accessToken: 'expired', refreshToken: 'refresh-old' });
    const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/auth/refresh')) {
        expect(JSON.parse(String(init?.body))).toEqual({ refresh_token: 'refresh-old' });
        return new Response(JSON.stringify({
          access_token: 'fresh', refresh_token: 'refresh-new', token_type: 'Bearer', expires_in: 900,
        }), { status: 200 });
      }
      const auth = new Headers(init?.headers).get('Authorization');
      if (auth === 'Bearer expired') return new Response('{}', { status: 401 });
      return new Response(JSON.stringify({ projects: [], total: 0 }), { status: 200 });
    });
    const client = createWebApiClient({ baseUrl: 'http://qag.test/api/v1', fetchImpl });

    await expect(client.listProjects()).resolves.toEqual({ projects: [], total: 0 });
    expect(getStoredToken()).toBe('fresh');
    expect(getStoredRefreshToken()).toBe('refresh-new');
    expect(fetchImpl).toHaveBeenCalledTimes(3);
  });

  it('clears both per-tab credentials after refresh rejection', async () => {
    setStoredTokens({ accessToken: 'expired', refreshToken: 'refresh-old' });
    const onAuthenticationFailure = vi.fn();
    const client = createWebApiClient({
      baseUrl: 'http://qag.test/api/v1',
      onAuthenticationFailure,
      fetchImpl: vi.fn(async () => new Response('{}', { status: 401 })),
    });

    await expect(client.listProjects()).rejects.toThrow('HTTP 401');
    expect(getStoredToken()).toBeNull();
    expect(getStoredRefreshToken()).toBeNull();
    expect(onAuthenticationFailure).toHaveBeenCalledOnce();
  });

  it('shares one refresh request between concurrent expired-token requests', async () => {
    setStoredTokens({ accessToken: 'expired', refreshToken: 'refresh-old' });
    let releaseRefresh: (() => void) | undefined;
    const refreshGate = new Promise<void>((resolve) => {
      releaseRefresh = resolve;
    });
    let refreshRequests = 0;
    let protectedRequests = 0;
    const fetchImpl = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input).endsWith('/auth/refresh')) {
        refreshRequests += 1;
        await refreshGate;
        return new Response(JSON.stringify({
          access_token: 'fresh', refresh_token: 'refresh-new', token_type: 'Bearer', expires_in: 900,
        }), { status: 200 });
      }
      protectedRequests += 1;
      const auth = new Headers(init?.headers).get('Authorization');
      if (auth === 'Bearer expired') return new Response('{}', { status: 401 });
      return new Response(JSON.stringify({ projects: [], total: 0 }), { status: 200 });
    });
    const client = createWebApiClient({ baseUrl: 'http://qag.test/api/v1', fetchImpl });

    const requests = [client.listProjects(), client.listProjects()];
    await vi.waitFor(() => expect(protectedRequests).toBe(2));
    await vi.waitFor(() => expect(refreshRequests).toBe(1));
    releaseRefresh?.();

    await expect(Promise.all(requests)).resolves.toEqual([
      { projects: [], total: 0 },
      { projects: [], total: 0 },
    ]);
    expect(refreshRequests).toBe(1);
    expect(getStoredRefreshToken()).toBe('refresh-new');
  });

  it('clears an expired session when no refresh token is stored', async () => {
    setStoredTokens(null);
    window.sessionStorage.setItem('qag.web.accessToken', 'expired');
    const onAuthenticationFailure = vi.fn();
    const client = createWebApiClient({
      baseUrl: 'http://qag.test/api/v1',
      onAuthenticationFailure,
      fetchImpl: vi.fn(async () => new Response('{}', { status: 401 })),
    });

    await expect(client.listProjects()).rejects.toThrow('Session refresh token is unavailable');
    expect(getStoredToken()).toBeNull();
    expect(getStoredRefreshToken()).toBeNull();
    expect(onAuthenticationFailure).toHaveBeenCalledOnce();
  });
});
