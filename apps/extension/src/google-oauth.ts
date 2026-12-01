import http from 'node:http';
import type { TokenResponse } from '@qag/api-contracts';
import type { QagApiClient } from '@qag/api-contracts/client';
import type { AuthenticationManager } from './authentication.js';

export interface GoogleSignInUser {
  id: string;
  email: string;
  display_name: string;
}

export interface GoogleSignInResult {
  tokens: TokenResponse;
  user?: GoogleSignInUser;
}

export interface GoogleSignInOptions {
  authClient: Pick<QagApiClient, 'getGoogleOAuthStartUrl' | 'authGoogleExchange'>;
  authentication: Pick<AuthenticationManager, 'storeTokenPair'>;
  openExternal: (url: string) => PromiseLike<boolean> | boolean;
  timeoutMs?: number;
}

const SUCCESS_HTML = `<!doctype html>
<html><body style="font-family:system-ui,sans-serif;padding:2rem;background:#0f172a;color:#f8fafc;">
<h2>QUALIX Sign-In Complete</h2>
<p>You are now authenticated. You may close this browser tab and return to VS Code.</p>
</body></html>`;

const ERROR_HTML = (reason: string) => `<!doctype html>
<html><body style="font-family:system-ui,sans-serif;padding:2rem;background:#0f172a;color:#fecaca;">
<h2>QUALIX Sign-In Failed</h2>
<p>${reason.replace(/[<>&"']/g, '')}</p>
</body></html>`;

export async function signInWithGoogleInBrowser(
  options: GoogleSignInOptions,
): Promise<GoogleSignInResult> {
  const timeoutMs = options.timeoutMs ?? 120_000;
  let server: http.Server | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const cleanup = () => {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    if (server) {
      server.close();
      server = null;
    }
  };

  return await new Promise<GoogleSignInResult>((resolve, reject) => {
    let settled = false;
    const finishResolve = (res: GoogleSignInResult) => {
      if (settled) return;
      settled = true;
      cleanup();
      resolve(res);
    };
    const finishReject = (err: Error) => {
      if (settled) return;
      settled = true;
      cleanup();
      reject(err);
    };

    server = http.createServer(async (req, res) => {
      try {
        const reqUrl = new URL(req.url ?? '/', 'http://127.0.0.1');
        if (reqUrl.pathname !== '/callback') {
          res.writeHead(404, { 'Content-Type': 'text/plain' });
          res.end('Not found');
          return;
        }
        const oauthError = reqUrl.searchParams.get('oauth_error');
        const oauthCode = reqUrl.searchParams.get('oauth_code');
        if (oauthError) {
          res.writeHead(400, { 'Content-Type': 'text/html; charset=utf-8' });
          res.end(ERROR_HTML(`Google sign-in failed: ${oauthError}`));
          finishReject(new Error(`Google sign-in failed: ${oauthError}`));
          return;
        }
        if (!oauthCode) {
          res.writeHead(400, { 'Content-Type': 'text/html; charset=utf-8' });
          res.end(ERROR_HTML('Missing OAuth handoff code.'));
          finishReject(new Error('Missing OAuth handoff code.'));
          return;
        }

        const exchange = await options.authClient.authGoogleExchange({ code: oauthCode });
        await options.authentication.storeTokenPair(exchange);
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
        res.end(SUCCESS_HTML);
        finishResolve({ tokens: exchange, user: exchange.user });
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        res.writeHead(500, { 'Content-Type': 'text/html; charset=utf-8' });
        res.end(ERROR_HTML(msg));
        finishReject(err instanceof Error ? err : new Error(msg));
      }
    });

    server.on('error', (err) => {
      finishReject(err instanceof Error ? err : new Error(String(err)));
    });

    server.listen(0, '127.0.0.1', async () => {
      try {
        const addr = server?.address();
        if (!addr || typeof addr === 'string') {
          throw new Error('Failed to bind local OAuth callback port.');
        }
        const redirectTo = `http://127.0.0.1:${addr.port}/callback`;
        const authUrl = options.authClient.getGoogleOAuthStartUrl('vscode_extension', redirectTo);
        timer = setTimeout(() => {
          finishReject(new Error('Google sign-in timed out waiting for browser callback.'));
        }, timeoutMs);
        const opened = await options.openExternal(authUrl);
        if (!opened) {
          finishReject(new Error('Unable to open system browser for Google sign-in.'));
        }
      } catch (err) {
        finishReject(err instanceof Error ? err : new Error(String(err)));
      }
    });
  });
}
