const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const yauzl = require('yauzl');

const extensionRoot = path.resolve(__dirname, '..');
const manifest = require(path.join(extensionRoot, 'package.json'));
const vsixPath = process.env.QAG_VSIX_PATH
  ? path.resolve(process.env.QAG_VSIX_PATH)
  : path.join(extensionRoot, `${manifest.name}-${manifest.version}.vsix`);

function listEntries(filePath) {
  return new Promise((resolve, reject) => {
    yauzl.open(filePath, { lazyEntries: true }, (error, zipFile) => {
      if (error || !zipFile) {
        reject(error ?? new Error(`Could not open VSIX: ${filePath}`));
        return;
      }

      const entries = [];
      zipFile.on('error', reject);
      zipFile.on('entry', (entry) => {
        entries.push(entry.fileName);
        zipFile.readEntry();
      });
      zipFile.on('end', () => resolve(entries));
      zipFile.readEntry();
    });
  });
}

function readEntry(filePath, targetName) {
  return new Promise((resolve, reject) => {
    yauzl.open(filePath, { lazyEntries: true }, (error, zipFile) => {
      if (error || !zipFile) {
        reject(error ?? new Error(`Could not open VSIX: ${filePath}`));
        return;
      }

      let found = false;
      zipFile.on('error', reject);
      zipFile.on('entry', (entry) => {
        if (entry.fileName !== targetName) {
          zipFile.readEntry();
          return;
        }

        found = true;
        zipFile.openReadStream(entry, (streamError, stream) => {
          if (streamError || !stream) {
            reject(streamError ?? new Error(`Could not read VSIX entry: ${targetName}`));
            return;
          }

          const chunks = [];
          stream.on('data', (chunk) => chunks.push(chunk));
          stream.on('error', reject);
          stream.on('end', () => {
            zipFile.close();
            resolve(Buffer.concat(chunks));
          });
        });
      });
      zipFile.on('end', () => {
        if (!found) {
          reject(new Error(`VSIX is missing ${targetName}`));
        }
      });
      zipFile.readEntry();
    });
  });
}

async function main() {
  assert.ok(fs.existsSync(vsixPath), `VSIX does not exist: ${vsixPath}`);
  const entries = await listEntries(vsixPath);
  const packagedManifest = JSON.parse(
    (await readEntry(vsixPath, 'extension/package.json')).toString('utf8'),
  );
  assert.equal(packagedManifest.icon, 'media/icon.png', 'VSIX manifest points to the expected icon');
  const iconPath = `extension/${packagedManifest.icon}`;
  assert.ok(entries.includes(iconPath), `VSIX is missing its icon: ${iconPath}`);
  const packagedIcon = await readEntry(vsixPath, iconPath);
  assert.equal(packagedIcon.toString('hex', 0, 8), '89504e470d0a1a0a', 'Packaged icon is a PNG');
  assert.equal(packagedIcon.readUInt32BE(16), 128, 'Packaged icon width must be 128px');
  assert.equal(packagedIcon.readUInt32BE(20), 128, 'Packaged icon height must be 128px');
  const runtimePath = `extension/${packagedManifest.main.replace(/^\.\//, '')}`;
  assert.ok(entries.includes(runtimePath), `VSIX is missing its main entry: ${runtimePath}`);
  assert.ok(entries.includes('extension/readme.md'), 'VSIX is missing its README');
  assert.ok(entries.includes('extension/LICENSE.txt'), 'VSIX is missing its license');
  for (const runtimeAsset of [
    'extension/runtime/apps/api/main.py',
    'extension/runtime/apps/api/local_launcher.py',
    'extension/runtime/requirements.lock',
    'extension/runtime/dashboard/index.html',
    'extension/runtime/packages/event-schemas/python/qag_event_schemas/models.py',
    'extension/runtime/packages/shared-types/schemas',
  ]) {
    assert.ok(
      entries.some((entry) => entry === runtimeAsset || entry.startsWith(`${runtimeAsset}/`)),
      `VSIX is missing bundled local runtime asset: ${runtimeAsset}`,
    );
  }
  assert.ok(
    !entries.some((entry) => /(?:^|\/)(?:__pycache__|node_modules|tests)\//.test(entry)),
    'VSIX contains development-only Python or Node assets',
  );

  const packagedRuntime = await readEntry(vsixPath, runtimePath);
  const builtRuntime = fs.readFileSync(path.resolve(extensionRoot, packagedManifest.main));
  assert.ok(
    packagedRuntime.equals(builtRuntime),
    'Packaged runtime does not match the current built dist entry point',
  );

  const runtimeSource = packagedRuntime.toString('utf8');
  const unresolvedQagImports = Array.from(
    runtimeSource.matchAll(
      /\b(?:from\s*|import\s*(?:\(\s*)?|require\s*\(\s*)["'](@qag\/[^"']+)["']/g,
    ),
    (match) => match[1],
  );
  assert.deepEqual(
    unresolvedQagImports,
    [],
    `VSIX runtime contains unresolved QAG imports: ${unresolvedQagImports.join(', ')}`,
  );
  assert.match(runtimeSource, /\bfrom\s*["']vscode["']/, 'VS Code API must remain external');
  assert.ok(
    !entries.some((entry) => /^extension\/(?:src|scripts|node_modules|__tests__)\//.test(entry)),
    'VSIX contains source, dependencies, or tests that should not be packaged',
  );

  console.log(
    `Verified ${path.basename(vsixPath)}: bundled runtime matches dist, vscode is external, and no @qag runtime imports remain.`,
  );
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
