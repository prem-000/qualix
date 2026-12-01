import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import Ajv2020 from 'ajv/dist/2020.js';
import addFormats from 'ajv-formats';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const rootDir = path.resolve(__dirname, '../..');
const packagesDir = path.join(rootDir, 'packages');

function findSchemaFiles(dir) {
  const results = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      results.push(...findSchemaFiles(full));
    } else if (entry.name.endsWith('.schema.json')) {
      results.push(full);
    }
  }
  return results.sort();
}

const schemaFiles = findSchemaFiles(packagesDir);
const ajv = new Ajv2020({
  strict: true,
  allErrors: true,
  allowUnionTypes: true,
});
addFormats(ajv);

const docs = [];
for (const file of schemaFiles) {
  const doc = JSON.parse(fs.readFileSync(file, 'utf8'));
  docs.push({ file, doc });
  ajv.addSchema(doc, doc.$id);
}

let errors = 0;
for (const { file, doc } of docs) {
  const rel = path.relative(rootDir, file).replace(/\\/g, '/');
  try {
    ajv.compile(doc);
  } catch (err) {
    errors += 1;
    console.error(`[AJV STRICT ERROR] ${rel}: ${err.message}`);
  }
}

if (errors > 0) {
  console.error(`Ajv strict validation FAILED with ${errors} error(s).`);
  process.exit(1);
}
console.log(`Ajv strict Draft 2020-12 validation PASSED across ${docs.length} schemas.`);
