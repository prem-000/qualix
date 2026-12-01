import { QagApiClient, type FetchLike } from '@qag/api-contracts/client';
import type { TokenResponse } from '@qag/api-contracts';

const ACCESS_TOKEN_STORAGE_KEY = 'qag.web.accessToken';
const REFRESH_TOKEN_STORAGE_KEY = 'qag.web.refreshToken';

export function getApiBaseUrl(): string {
  if (process.env.NEXT_PUBLIC_QAG_API_URL) {
    return process.env.NEXT_PUBLIC_QAG_API_URL;
  }
  if (typeof window !== 'undefined') {
    return `${window.location.origin}/api/v1`;
  }
  return 'http://127.0.0.1:8000/api/v1';
}

export async function exchangeLocalDashboardTicket(code: string): Promise<TokenResponse> {
  const response = await fetch(`${getApiBaseUrl()}/local/dashboard/exchange`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
  });
  if (!response.ok) {
    throw new Error(`Local dashboard sign-in failed (HTTP ${response.status}).`);
  }
  return (await response.json()) as TokenResponse;
}

export function getStoredToken(): string | null {
  if (typeof window === 'undefined') {
    return null;
  }
  return window.sessionStorage.getItem(ACCESS_TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (typeof window === 'undefined') {
    return;
  }
  if (token) {
    window.sessionStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, token);
  } else {
    window.sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
  }
}

export function getStoredRefreshToken(): string | null {
  if (typeof window === 'undefined') {
    return null;
  }
  return window.sessionStorage.getItem(REFRESH_TOKEN_STORAGE_KEY);
}

export function setStoredTokens(tokens: { accessToken: string; refreshToken: string } | null): void {
  if (typeof window === 'undefined') {
    return;
  }
  if (tokens) {
    window.sessionStorage.setItem(ACCESS_TOKEN_STORAGE_KEY, tokens.accessToken);
    window.sessionStorage.setItem(REFRESH_TOKEN_STORAGE_KEY, tokens.refreshToken);
  } else {
    window.sessionStorage.removeItem(ACCESS_TOKEN_STORAGE_KEY);
    window.sessionStorage.removeItem(REFRESH_TOKEN_STORAGE_KEY);
  }
}

export function createWebApiClient(opts?: {
  baseUrl?: string;
  getToken?: () => string | null;
  onTokenRefresh?: (tokens: { accessToken: string; refreshToken: string }) => void;
  onAuthenticationFailure?: () => void;
  fetchImpl?: FetchLike;
}): QagApiClient {
  let client: QagApiClient;
  let refreshInFlight: Promise<string> | null = null;
  client = new QagApiClient({
    baseUrl: opts?.baseUrl ?? getApiBaseUrl(),
    getAccessToken: () => (opts?.getToken ? opts.getToken() : getStoredToken()),
    refreshAccessToken: async () => {
      if (!refreshInFlight) {
        const pending = (async () => {
          const refreshToken = getStoredRefreshToken();
          if (!refreshToken) {
            setStoredTokens(null);
            opts?.onAuthenticationFailure?.();
            throw new Error('Session refresh token is unavailable');
          }
          const refreshed = await client.authRefresh({ refresh_token: refreshToken });
          const tokens = { accessToken: refreshed.access_token, refreshToken: refreshed.refresh_token };
          setStoredTokens(tokens);
          opts?.onTokenRefresh?.(tokens);
          return tokens.accessToken;
        })();
        refreshInFlight = pending;
        void pending.then(
          () => {
            if (refreshInFlight === pending) refreshInFlight = null;
          },
          () => {
            if (refreshInFlight === pending) refreshInFlight = null;
          },
        );
      }
      return refreshInFlight;
    },
    onAuthenticationFailure: () => {
      setStoredTokens(null);
      opts?.onAuthenticationFailure?.();
    },
    fetchImpl: opts?.fetchImpl,
  });
  return client;
}

export function newIdempotencyKey(prefix: string): string {
  const rand =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID().replace(/-/g, '')
      : `${Date.now()}${Math.random().toString(16).slice(2, 10)}`;
  return `${prefix}-${rand.slice(0, 24)}`;
}
