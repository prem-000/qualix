import type { SyncChangeItem } from '@qag/api-contracts';
import type { ProjectConsentConfig, RawWorkspaceChange, UploadDiffMode } from './types.js';

const DEFAULT_SENSITIVE_PATH_PATTERNS = [
  '.env',
  '.env.*',
  '**/.env',
  '**/.env.*',
  '**/*.pem',
  '**/*.key',
  '**/*.p12',
  '**/*.pfx',
  '**/id_rsa',
  '**/id_ed25519',
  '**/.git/**',
  '**/node_modules/**',
  '**/.venv/**',
  '**/__pycache__/**',
];

const SECRET_VALUE_PATTERNS: RegExp[] = [
  /AKIA[0-9A-Z]{16}/g,
  /ghp_[A-Za-z0-9]{20,}/g,
  /github_pat_[A-Za-z0-9_]{20,}/g,
  /sk-[A-Za-z0-9]{20,}/g,
  /AIza[0-9A-Za-z\-_]{20,}/g,
  /-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----/g,
  /(?:api[_-]?key|secret|password|passwd|token|bearer)\s*[:=]\s*['"]?[A-Za-z0-9._\-/+]{8,}['"]?/gi,
];

function normalizePath(p: string): string {
  return p.replace(/\\/g, '/').replace(/^\.\//, '').trim();
}

function globToRegex(glob: string): RegExp {
  const norm = normalizePath(glob);
  const escaped = norm
    .replace(/[.+^${}()|[\]\\]/g, '\\$&')
    .replace(/\*\*\//g, '__GLOBSTAR_SLASH__')
    .replace(/\*\*/g, '__GLOBSTAR__')
    .replace(/\*/g, '[^/]*')
    .replace(/\?/g, '[^/]')
    .replace(/__GLOBSTAR_SLASH__/g, '(?:.*/)?')
    .replace(/__GLOBSTAR__/g, '.*');
  return new RegExp(`^${escaped}$`);
}

export function matchesAnyPattern(filePath: string, patterns: string[]): boolean {
  const norm = normalizePath(filePath);
  const basename = norm.split('/').pop() ?? norm;
  for (const raw of patterns) {
    const pat = raw.trim();
    if (!pat || pat.startsWith('#')) {
      continue;
    }
    const clean = pat.replace(/^\/+/, '').replace(/\/+$/, '');
    const regex = globToRegex(clean);
    if (regex.test(norm) || regex.test(basename)) {
      return true;
    }
    if (norm.startsWith(`${clean}/`) || norm === clean) {
      return true;
    }
  }
  return false;
}

export function containsSecret(text: string): boolean {
  return SECRET_VALUE_PATTERNS.some((re) => {
    re.lastIndex = 0;
    return re.test(text);
  });
}

export function redactSecrets(text: string): { redacted: string; foundSecret: boolean } {
  let out = text;
  let foundSecret = false;
  for (const re of SECRET_VALUE_PATTERNS) {
    re.lastIndex = 0;
    if (re.test(out)) {
      foundSecret = true;
      re.lastIndex = 0;
      out = out.replace(re, '[REDACTED_SECRET]');
    }
  }
  return { redacted: out, foundSecret };
}

export function summarizeDiff(diffContent: string, existingSummary?: string): string {
  if (existingSummary) {
    return redactSecrets(existingSummary).redacted;
  }
  const lines = diffContent.split(/\r?\n/);
  let added = 0;
  let removed = 0;
  for (const line of lines) {
    if (line.startsWith('+') && !line.startsWith('+++')) {
      added += 1;
    } else if (line.startsWith('-') && !line.startsWith('---')) {
      removed += 1;
    }
  }
  return `summary_only: +${added} -${removed} lines`;
}

export interface CollectionGateResult {
  accepted: SyncChangeItem[];
  droppedIgnored: string[];
  droppedOutOfScope: string[];
  droppedSecretPaths: string[];
  redactedCount: number;
}

export class CollectionGate {
  private readonly ignorePatterns: string[];

  constructor(gitignoreLines: string[] = []) {
    this.ignorePatterns = [...DEFAULT_SENSITIVE_PATH_PATTERNS, ...gitignoreLines];
  }

  evaluate(
    changes: RawWorkspaceChange[],
    consent: ProjectConsentConfig,
  ): CollectionGateResult {
    const result: CollectionGateResult = {
      accepted: [],
      droppedIgnored: [],
      droppedOutOfScope: [],
      droppedSecretPaths: [],
      redactedCount: 0,
    };

    if (!consent.allowSync) {
      result.droppedOutOfScope.push(...changes.map((c) => normalizePath(c.path)));
      return result;
    }

    const allIgnores = [...this.ignorePatterns, ...consent.extraIgnorePatterns];

    for (const change of changes) {
      const normPath = normalizePath(change.path);
      if (!normPath) {
        continue;
      }

      if (matchesAnyPattern(normPath, allIgnores)) {
        result.droppedIgnored.push(normPath);
        continue;
      }

      if (
        consent.explicitScopes.length > 0 &&
        !matchesAnyPattern(normPath, consent.explicitScopes)
      ) {
        result.droppedOutOfScope.push(normPath);
        continue;
      }

      if (containsSecret(normPath)) {
        result.droppedSecretPaths.push(normPath);
        continue;
      }

      const diffSummary = this.sanitizeDiff(
        change.diffContent,
        change.diffSummary,
        consent.uploadDiffMode,
      );
      if (diffSummary.wasRedacted) {
        result.redactedCount += 1;
      }

      const item: SyncChangeItem = {
        path: normPath,
        change_type: change.changeType,
        detected_at: change.detectedAt,
      };
      if (change.previousPath) {
        item.previous_path = normalizePath(change.previousPath);
      }
      if (diffSummary.summary !== undefined) {
        item.diff_summary = diffSummary.summary;
      }
      result.accepted.push(item);
    }

    return result;
  }

  private sanitizeDiff(
    diffContent: string | undefined,
    diffSummary: string | undefined,
    mode: UploadDiffMode,
  ): { summary?: string; wasRedacted: boolean } {
    if (mode === 'none') {
      return { summary: undefined, wasRedacted: false };
    }
    if (mode === 'summary_only') {
      const raw = diffContent
        ? summarizeDiff(diffContent, diffSummary)
        : diffSummary
          ? redactSecrets(diffSummary).redacted
          : undefined;
      if (raw === undefined) {
        return { summary: undefined, wasRedacted: false };
      }
      const hadSecret =
        (diffContent ? containsSecret(diffContent) : false) ||
        (diffSummary ? containsSecret(diffSummary) : false);
      return { summary: raw, wasRedacted: hadSecret || Boolean(diffContent) };
    }

    // mode === 'full'
    const text = diffContent ?? diffSummary;
    if (!text) {
      return { summary: undefined, wasRedacted: false };
    }
    const { redacted, foundSecret } = redactSecrets(text);
    return { summary: redacted, wasRedacted: foundSecret };
  }
}
