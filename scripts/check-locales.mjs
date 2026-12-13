// Checks the 6 translation files in public/locales/ (run by CI, or by hand: node scripts/check-locales.mjs).
//
// Fails when:
//   - a file is not valid JSON
//   - a text in en.json is missing from another language (the user would see English there)
//   - a translation drops or renames a {{placeholder}} (the user would see a blank or "{{n}}")
// Extra keys that en.json no longer has are only counted, not failed (old texts are harmless).
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', 'public', 'locales');
const LANGS = ['en', 'ta', 'hi', 'te', 'kn', 'ml'];

// en.json mixes flat keys ("sms.tabTitle") and nested objects ({ sms: { tabTitle } }); i18next reads both.
function flatten(obj, prefix = '', out = {}) {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (v && typeof v === 'object' && !Array.isArray(v)) flatten(v, key, out);
    else out[key] = String(v);
  }
  return out;
}

const placeholders = (s) => [...s.matchAll(/\{\{\s*([\w.]+)\s*\}\}/g)].map((m) => m[1]).sort().join(',');

const files = {};
let failed = false;
for (const lang of LANGS) {
  const file = path.join(DIR, `${lang}.json`);
  try {
    files[lang] = flatten(JSON.parse(fs.readFileSync(file, 'utf8')));
  } catch (err) {
    console.error(`✗ ${lang}.json: ${err.message}`);
    failed = true;
  }
}
if (failed) process.exit(1);

const en = files.en;
for (const lang of LANGS.filter((l) => l !== 'en')) {
  const tr = files[lang];
  const missing = Object.keys(en).filter((k) => !(k in tr));
  const broken = Object.keys(en).filter((k) => k in tr && placeholders(en[k]) !== placeholders(tr[k]));
  const extra = Object.keys(tr).filter((k) => !(k in en)).length;
  if (missing.length || broken.length) failed = true;
  console.log(`${missing.length || broken.length ? '✗' : '✓'} ${lang}.json: ${Object.keys(tr).length} texts, `
    + `${missing.length} missing, ${broken.length} with wrong {{placeholders}}, ${extra} unused`);
  for (const k of missing.slice(0, 20)) console.log(`    missing: ${JSON.stringify(k)}`);
  for (const k of broken.slice(0, 20)) console.log(`    placeholder: ${JSON.stringify(k)} -> ${JSON.stringify(tr[k])}`);
}
if (failed) {
  console.error('\nFix: add the texts above to every file in public/locales/ (English text as the key).');
  process.exit(1);
}
console.log('All translation files OK.');
