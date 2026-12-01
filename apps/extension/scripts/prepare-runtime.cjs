const fs = require('node:fs');
const path = require('node:path');

const extensionRoot = path.resolve(__dirname, '..');
const repositoryRoot = path.resolve(extensionRoot, '..', '..');
const runtimeRoot = path.join(extensionRoot, 'runtime');
const dashboardOutput = path.join(repositoryRoot, 'apps', 'web', 'out');
const dependencyLock = path.join(extensionRoot, 'runtime-requirements.lock');

function copyTree(relativePath) {
  const source = path.join(repositoryRoot, relativePath);
  if (!fs.existsSync(source)) {
    throw new Error(`Required local runtime source is missing: ${relativePath}`);
  }
  const destination = path.join(runtimeRoot, relativePath);
  fs.cpSync(source, destination, {
    recursive: true,
    filter: (entry) => {
      const name = path.basename(entry);
      return (
        name !== '__pycache__' &&
        name !== 'tests' &&
        name !== 'node_modules' &&
        name !== '.git' &&
        !name.endsWith('.pyc') &&
        !name.endsWith('.pyo') &&
        !name.startsWith('.env')
      );
    },
  });
}

function main() {
  if (!fs.existsSync(path.join(dashboardOutput, 'index.html'))) {
    throw new Error('Build the static dashboard before packaging: npm run build -w @qag/web');
  }
  if (!fs.existsSync(dependencyLock)) {
    throw new Error('The pinned runtime dependency lock is missing.');
  }

  fs.rmSync(runtimeRoot, { recursive: true, force: true });
  fs.mkdirSync(runtimeRoot, { recursive: true });
  for (const relativePath of [
    'apps/api',
    'core',
    'agents',
    'infrastructure',
    'integrations',
    'packages/shared-types/python',
    'packages/shared-types/schemas',
    'packages/event-schemas/python',
    'packages/event-schemas/schemas',
    'packages/api-contracts/python',
    'packages/api-contracts/schemas',
  ]) {
    copyTree(relativePath);
  }

  fs.copyFileSync(path.join(repositoryRoot, 'alembic.ini'), path.join(runtimeRoot, 'alembic.ini'));
  fs.copyFileSync(dependencyLock, path.join(runtimeRoot, 'requirements.lock'));
  fs.cpSync(dashboardOutput, path.join(runtimeRoot, 'dashboard'), { recursive: true });
  console.log('Prepared bundled QAG API, orchestrator, schemas, migrations, and dashboard assets.');
}

main();
