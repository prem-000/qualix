import { describe, expect, it, vi } from 'vitest';
import http from 'node:http';
import { AuthenticationManager, type SecretStorageLike } from '../authentication.js';
import { signInWithGoogleInBrowser } from '../google-oauth.js';

function memorySecrets(): SecretStorageLike {
  const store = new Map<string, string>();
  return {
    get: async (k) => store.get(k),
    store: async (k, v) => {
      store.set(k, v);
    },
    delete: async (k) => {
      store.delete(k);
    },
  };
}

describe('VS Code Extension Google OAuth', () => {
  it('completes loopback callback, exchanges handoff code, stores SecretStorage tokens, and supports logout', async () => {
    const secrets = memorySecrets();
    const auth = new AuthenticationManager(
      secrets,
      async () => ({
        access_token: 'refreshed',
        refresh_token: 'refreshed_r',
        token_type: 'Bearer',
        expires_in: 900,
        scope: ['projects:read'],
      }),
      async () => {},
    );

    const authClient = {
      getGoogleOAuthStartUrl: (_client: 'web' | 'vscode_extension', redirectTo: string) =>
        `http://127.0.0.1:8000/api/v1/auth/google/start?client=vscode_extension&redirect_to=${encodeURIComponent(redirectTo)}`,
      authGoogleExchange: vi.fn().mockResolvedValue({
        access_token: 'jwt_access_google',
        refresh_token: 'jwt_refresh_google',
        token_type: 'Bearer' as const,
        expires_in: 900,
        scope: ['projects:read', 'projects:write'],
        user: {
          id: 'user_g1',
          email: 'google.dev@example.com',
          display_name: 'Google Dev',
        },
      }),
    };

    const res = await signInWithGoogleInBrowser({
      authClient,
      authentication: auth,
      openExternal: async (url) => {
        const parsed = new URL(url);
        const redirectTo = parsed.searchParams.get('redirect_to')!;
        await new Promise<void>((resolve, reject) => {
          http.get(`${redirectTo}?oauth_code=qag_oc_test_123`, (resp) => {
            expect(resp.statusCode).toBe(200);
            resp.resume();
            resp.on('end', () => resolve());
          }).on('error', reject);
        });
        return true;
      },
    });

    expect(res.user?.email).toBe('google.dev@example.com');
    expect(await auth.getAccessToken()).toBe('jwt_access_google');
    expect(await auth.hasTokenPair()).toBe(true);

    await auth.clearCredentials();
    expect(await auth.getAccessToken()).toBeNull();
    expect(await auth.hasTokenPair()).toBe(false);
  });

  it('rejects cleanly when callback receives oauth_error', async () => {
    const secrets = memorySecrets();
    const auth = new AuthenticationManager(secrets, vi.fn(), vi.fn());
    const authClient = {
      getGoogleOAuthStartUrl: (_client: 'web' | 'vscode_extension', redirectTo: string) =>
        `http://127.0.0.1:8000/api/v1/auth/google/start?redirect_to=${encodeURIComponent(redirectTo)}`,
      authGoogleExchange: vi.fn(),
    };

    await expect(
      signInWithGoogleInBrowser({
        authClient,
        authentication: auth,
        openExternal: async (url) => {
          const redirectTo = new URL(url).searchParams.get('redirect_to')!;
          await new Promise<void>((resolve, reject) => {
            http.get(`${redirectTo}?oauth_error=access_denied`, (resp) => {
              expect(resp.statusCode).toBe(400);
              resp.resume();
              resp.on('end', () => resolve());
            }).on('error', reject);
          });
          return true;
        },
      }),
    ).rejects.toThrow(/access_denied/);
  });
});
