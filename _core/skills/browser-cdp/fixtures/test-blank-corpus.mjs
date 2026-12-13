// Offline test for the blank-capture guard: frozen PNGs (fixtures/blank-corpus/, copied from real captures, unannotated)
// plus the pure helpers redactUrl and blankStem. No browser needed.
// Usage: node fixtures/test-blank-corpus.mjs     Prints one line per case; exits 1 when any case fails.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { checkBlank, redactUrl, blankStem } from '../scripts/blank.js';

const dir = path.join(path.dirname(fileURLToPath(import.meta.url)), 'blank-corpus');
const manifest = JSON.parse(fs.readFileSync(path.join(dir, 'manifest.json'), 'utf8'));
let failed = 0;
const report = (ok, label, detail = '') => {
  if (!ok) failed++;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}${detail ? ` ${detail}` : ''}`);
};

for (const e of manifest) {
  const file = path.join(dir, e.file);
  if (!fs.existsSync(file)) {
    report(false, e.file, 'missing');
    continue;
  }
  const buf = fs.readFileSync(file);
  const sha = crypto.createHash('sha256').update(buf).digest('hex');
  if (sha !== e.sha256) {
    report(false, e.file, `sha256 mismatch (${sha})`);
    continue;
  }
  const res = checkBlank(buf, null);
  const px = res.pixels;
  report(res.blank === e.expectedBlank, e.file, `blank=${res.blank} want=${e.expectedBlank} chRange=${px.chRange} minEdges=${px.minEdges}`);
}

const eq = (label, got, want) => report(got === want, label, got === want ? '' : `got ${JSON.stringify(got)} want ${JSON.stringify(want)}`);
eq('redactUrl-query', redactUrl('http://127.0.0.1:1/render?blankfirst=1&secret=topsecret'), 'http://127.0.0.1:1/render?<redacted>');
eq('redactUrl-hash-and-credentials', redactUrl('https://user:pw@example.com/a/b?token=abc#frag'), 'https://example.com/a/b?<redacted>');
eq('redactUrl-no-query-unchanged', redactUrl('https://example.com/a'), 'https://example.com/a');
eq('redactUrl-invalid-url', redactUrl('not a url?x=1#h'), 'not a url');
eq('blankStem-appends-viewport', blankStem('row 1', '1440x900'), 'row-1__1440x900');
eq('blankStem-no-duplicate-viewport', blankStem('ib1__1440x900', '1440x900'), 'ib1__1440x900');

console.log(failed ? `${failed} FAILED` : `all ${manifest.length} corpus files and 6 helper checks passed`);
process.exit(failed ? 1 : 0);
