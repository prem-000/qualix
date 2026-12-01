import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import type { GitMetadata } from './types.js';

const execFileAsync = promisify(execFile);

export class GitMonitor {
  constructor(private readonly workspaceRoot: string) {}

  async collectMetadata(): Promise<GitMetadata> {
    const [branch, commitSha, diffStatOutput] = await Promise.all([
      this.runGit(['rev-parse', '--abbrev-ref', 'HEAD']),
      this.runGit(['rev-parse', 'HEAD']),
      this.runGit(['diff', '--numstat']),
    ]);

    const diffStatByFile: Record<string, string> = {};
    if (diffStatOutput) {
      for (const line of diffStatOutput.split(/\r?\n/)) {
        const parts = line.trim().split(/\t+/);
        if (parts.length >= 3) {
          const [added, deleted, filePath] = parts;
          diffStatByFile[filePath.replace(/\\/g, '/')] = `+${added} -${deleted}`;
        }
      }
    }

    return {
      branch: branch || undefined,
      commitSha: commitSha && /^[0-9a-f]{40}$/i.test(commitSha) ? commitSha : undefined,
      diffStatByFile,
    };
  }

  private async runGit(args: string[]): Promise<string | null> {
    try {
      const { stdout } = await execFileAsync('git', args, {
        cwd: this.workspaceRoot,
        timeout: 3000,
      });
      return stdout.trim();
    } catch {
      return null;
    }
  }
}
