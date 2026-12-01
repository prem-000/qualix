import { QagApiError, QagAuthenticationError } from '@qag/api-contracts/client';
import type { TokenResponse } from '@qag/api-contracts';

export const ACCESS_TOKEN_SECRET_KEY = 'qag.accessToken';
export const REFRESH_TOKEN_SECRET_KEY = 'qag.refreshToken';

export interface SecretStorageLike {
  get(key: string): PromiseLike<string | undefined>;
  store(key: string, value: string): PromiseLike<void>;
  delete(key: string): PromiseLike<void>;
}

export class AuthenticationManager {
  private refreshInProgress: Promise<string> | null = null;
  private signInPrompted = false;

  constructor(
    private readonly secrets: SecretStorageLike,
    private readonly refreshTokens: (refreshToken: string) => Promise<TokenResponse>,
    private readonly onSignInRequired: () => Promise<void> | void,
    private readonly onDiagnostic?: (
      event: string,
      details: Record<string, unknown>,
    ) => void,
  ) {}

  async getAccessToken(): Promise<string | null> {
    return (await this.secrets.get(ACCESS_TOKEN_SECRET_KEY)) ?? null;
  }

  async hasTokenPair(): Promise<boolean> {
    const [accessToken, refreshToken] = await Promise.all([
      this.secrets.get(ACCESS_TOKEN_SECRET_KEY),
      this.secrets.get(REFRESH_TOKEN_SECRET_KEY),
    ]);
    return Boolean(accessToken && refreshToken);
  }

  async storeTokenPair(tokens: TokenResponse): Promise<void> {
    await this.secrets.store(REFRESH_TOKEN_SECRET_KEY, tokens.refresh_token);
    await this.secrets.store(ACCESS_TOKEN_SECRET_KEY, tokens.access_token);
    this.signInPrompted = false;
    this.onDiagnostic?.('auth.token_pair.stored', {
      accessTokenPresent: true,
      refreshTokenPresent: true,
    });
  }

  async clearCredentials(): Promise<void> {
    await Promise.all([
      this.secrets.delete(ACCESS_TOKEN_SECRET_KEY),
      this.secrets.delete(REFRESH_TOKEN_SECRET_KEY),
    ]);
    this.onDiagnostic?.('auth.credentials.cleared', {});
  }

  async refreshAccessToken(rejectedAccessToken: string | null): Promise<string> {
    const currentAccessToken = await this.getAccessToken();
    if (!currentAccessToken) {
      this.onDiagnostic?.('auth.refresh.access_token_missing', {});
      return this.requireSignIn();
    }

    if (currentAccessToken !== rejectedAccessToken) {
      this.onDiagnostic?.('auth.refresh.reused_newer_access_token', {});
      return currentAccessToken;
    }

    if (!this.refreshInProgress) {
      this.onDiagnostic?.('auth.refresh.started', {});
      this.refreshInProgress = this.rotateTokenPair();
    } else {
      this.onDiagnostic?.('auth.refresh.joined_in_progress', {});
    }

    const refresh = this.refreshInProgress;
    try {
      return await refresh;
    } finally {
      if (this.refreshInProgress === refresh) {
        this.refreshInProgress = null;
      }
    }
  }

  async handleAuthenticationFailure(): Promise<void> {
    await this.clearCredentials();
    await this.notifySignInRequired();
  }

  private async rotateTokenPair(): Promise<string> {
    const refreshToken = await this.secrets.get(REFRESH_TOKEN_SECRET_KEY);
    this.onDiagnostic?.('auth.refresh_token.lookup', {
      refreshTokenPresent: Boolean(refreshToken),
    });
    if (!refreshToken) {
      return this.requireSignIn();
    }

    try {
      const tokens = await this.refreshTokens(refreshToken);
      if (!tokens.access_token || !tokens.refresh_token) {
        throw new Error('The QAG backend returned an incomplete token pair.');
      }
      this.onDiagnostic?.('auth.refresh.token_pair_received', {
        accessTokenPresent: true,
        refreshTokenPresent: true,
      });
      await this.storeTokenPair(tokens);
      this.onDiagnostic?.('auth.refresh.completed', {});
      return tokens.access_token;
    } catch (error) {
      this.onDiagnostic?.('auth.refresh.failed', {
        status: error instanceof QagApiError ? error.status : undefined,
        failureKind: error instanceof QagApiError ? 'http_error' : 'network_or_client_error',
        errorName: error instanceof Error ? error.name : 'UnknownError',
      });
      if (error instanceof QagApiError && error.status === 401) {
        await this.requireSignIn(error);
      }
      throw error;
    }
  }

  private async requireSignIn(cause?: QagApiError): Promise<never> {
    this.onDiagnostic?.('auth.sign_in_required', {
      status: cause?.status,
    });
    await this.clearCredentials();
    await this.notifySignInRequired();
    throw new QagAuthenticationError(
      cause?.payload ?? null,
      'QAG credentials are no longer valid. Sign in again to continue.',
    );
  }

  private async notifySignInRequired(): Promise<void> {
    if (this.signInPrompted) {
      return;
    }
    this.signInPrompted = true;
    await this.onSignInRequired();
  }
}
