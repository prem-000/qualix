import { createHash } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import path from 'node:path';

export interface WorkspaceManifests {
  packageJson?: string;
  pyprojectToml?: string;
  requirementsTxt?: string;
  pomXml?: string;
  gradle?: string;
  goMod?: string;
  cargoToml?: string;
}

export async function inspectWorkspace(workspaceRoot: string): Promise<{
  displayName: string;
  projectTypes: string[];
}> {
  const manifestNames: Array<[keyof WorkspaceManifests, string]> = [
    ['packageJson', 'package.json'],
    ['pyprojectToml', 'pyproject.toml'],
    ['requirementsTxt', 'requirements.txt'],
    ['pomXml', 'pom.xml'],
    ['gradle', 'build.gradle'],
    ['gradle', 'build.gradle.kts'],
    ['goMod', 'go.mod'],
    ['cargoToml', 'Cargo.toml'],
  ];
  const manifests: WorkspaceManifests = {};
  for (const [key, fileName] of manifestNames) {
    try {
      const contents = await readFile(path.join(workspaceRoot, fileName), 'utf8');
      manifests[key] = manifests[key] ? `${manifests[key]}\n${contents}` : contents;
    } catch (error) {
      if (!isNodeError(error, 'ENOENT')) {
        throw error;
      }
    }
  }
  return {
    displayName: workspaceDisplayName(workspaceRoot),
    projectTypes: detectProjectTypes(manifests),
  };
}

export function detectProjectTypes(manifests: WorkspaceManifests): string[] {
  const projectTypes = new Set<string>();
  const packageJson = manifests.packageJson ? JSON.parse(manifests.packageJson) as unknown : null;
  if (packageJson !== null) {
    if (!isRecord(packageJson)) {
      throw new Error('The workspace package.json must contain a JSON object.');
    }
    const dependencies = {
      ...asRecord(packageJson.dependencies),
      ...asRecord(packageJson.devDependencies),
      ...asRecord(packageJson.peerDependencies),
    };
    projectTypes.add('Node.js');
    if ('next' in dependencies) {
      projectTypes.add('Next.js');
    }
    if ('react' in dependencies) {
      projectTypes.add('React');
    }
  }

  const pythonManifest = `${manifests.pyprojectToml ?? ''}\n${manifests.requirementsTxt ?? ''}`;
  if (manifests.pyprojectToml || manifests.requirementsTxt) {
    projectTypes.add('Python');
  }
  if (/\bfastapi\b/i.test(pythonManifest)) {
    projectTypes.add('FastAPI');
  }
  if (manifests.pomXml || manifests.gradle) {
    projectTypes.add('Java');
  }
  if (manifests.goMod) {
    projectTypes.add('Go');
  }
  if (manifests.cargoToml) {
    projectTypes.add('Rust');
  }

  return projectTypes.size > 0 ? [...projectTypes] : ['Other'];
}

export function stableWorkspaceProjectId(workspaceRoot: string): string {
  const resolvedPath = path.resolve(workspaceRoot).replace(/\\/g, '/');
  const normalizedPath =
    process.platform === 'win32' ? resolvedPath.toLowerCase() : resolvedPath;
  const digest = createHash('sha256').update(normalizedPath).digest('hex').slice(0, 32);
  return `proj_local_${digest}`;
}

export function workspaceDisplayName(workspaceRoot: string): string {
  return path.basename(path.resolve(workspaceRoot)) || 'Workspace';
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function asRecord(value: unknown): Record<string, unknown> {
  return isRecord(value) ? value : {};
}

function isNodeError(error: unknown, code: string): boolean {
  return error instanceof Error && 'code' in error && error.code === code;
}
