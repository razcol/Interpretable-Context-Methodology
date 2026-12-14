// Tests for scripts/align.js (W5): offline on the frozen OND-84 corpus (no browser), then live on fixtures/align.html.
// Usage: node fixtures/test-align.mjs [--offline-only]
//   Offline needs only node. Live starts its own throwaway browser (BCDP_HOME in a temp dir, a free CDP port) and fixture server, and stops both.
// Prints one line per check ("ok   ..." or "FAIL ...") and exits 1 when any check fails.
import fs from 'node:fs';
import os from 'node:os';
import net from 'node:net';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { PNG } from 'pngjs';
import { norm, fmt } from '../scripts/align.js';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const corpus = path.join(root, 'fixtures/align-corpus');
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'bcdp-align-'));
const offlineOnly = process.argv.includes('--offline-only');

let checks = 0;
let failed = 0;
const report = (ok, label, detail = '') => {
  checks++;
  if (!ok) failed++;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}${!ok && detail ? ` (${detail})` : ''}`);
};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function align(args, env = {}) {
  const r = spawnSync('node', [path.join(root, 'scripts/align.js'), ...args], { encoding: 'utf8', cwd: root, env: { ...process.env, ...env }, maxBuffer: 64 * 1024 * 1024 });
  let json = null;
  try {
    json = JSON.parse(r.stdout);
  } catch { /* not JSON */ }
  return { code: r.status, stdout: r.stdout, json };
}
const writeJson = (name, v) => {
  const f = path.join(tmp, name);
  fs.writeFileSync(f, JSON.stringify(v));
  return f;
};

// ------------------------------------------------------------------ offline: frozen corpus

const manifest = JSON.parse(fs.readFileSync(path.join(corpus, 'manifest.json'), 'utf8'));
const cases = JSON.parse(fs.readFileSync(path.join(corpus, 'cases.json'), 'utf8'));

{
  const bad = manifest.files.filter((f) => crypto.createHash('sha256').update(fs.readFileSync(path.join(corpus, f.file))).digest('hex') !== f.sha256);
  report(bad.length === 0, `corpus: ${manifest.files.length} PNGs match manifest.json sha256`, bad.map((f) => f.file).join(', '));
  const onDisk = fs.readdirSync(corpus).filter((f) => f.endsWith('.png')).sort();
  report(same(onDisk, manifest.files.map((f) => f.file).sort()), 'corpus: no PNG outside manifest.json, none missing');
  const used = new Set(cases.map((c) => c.image));
  report(manifest.files.every((f) => used.has(f.file)), 'corpus: every PNG has at least one case in cases.json');
}

const byImage = new Map();
for (const c of cases) {
  if (!byImage.has(c.image)) byImage.set(c.image, []);
  byImage.get(c.image).push(c);
}

for (const [image, list] of byImage) {
  const file = writeJson('cases.json', list.map(({ name, a, b, y }) => ({ name, a, b, y })));
  const run = () => align(['--image', path.join(corpus, image), '--cases', file]);
  const first = run();
  const results = first.json && first.json.results;
  if (!results || results.length !== list.length) {
    report(false, `offline ${image}`, `exit ${first.code}: ${first.stdout.slice(0, 200)}`);
    continue;
  }
  list.forEach((c, i) => {
    const r = results[i];
    const sw = r.sweep.map((s) => s.offset);
    // Object.is: the offset must be +0, never -0.
    report(Object.is(r.offset, c.expect) && r.verdict === c.expectVerdict && same(sw, c.expectSweep), `offline ${c.name} (${image.split('__')[0]}): ${r.offsetText} ${r.verdict}, sweep 30/50/70 = ${sw.join('/')}`, `want ${c.expect} ${c.expectVerdict} ${c.expectSweep.join('/')}`);
  });
  const again = [run().stdout, run().stdout];
  report(again.every((s) => s === first.stdout), `offline determinism ${image}: 3 runs, byte-identical output`);
}
report([...byImage.values()].some((l) => l.length === 3), 'offline multi-target: one image carries 3 targets (v6 row 4 footer)');

// ------------------------------------------------------------------ offline: rule properties on synthetic PNGs

function synth(name, { bg, ink, w = 60, h = 30, blocks }) {
  const png = new PNG({ width: w, height: h });
  for (let i = 0; i < w * h; i++) png.data.set([bg, bg, bg, 255], i * 4);
  for (const [x0, y0, bw, bh, v = ink] of blocks) for (let y = y0; y < y0 + bh; y++) for (let x = x0; x < x0 + bw; x++) png.data.set([v, v, v, 255], (y * w + x) * 4);
  const f = path.join(tmp, `${name}.png`);
  fs.writeFileSync(f, PNG.sync.write(png));
  return f;
}
const one = (file, kase) => align(['--image', file, '--cases', writeJson('one.json', [kase])]).json.results[0];

{
  // A is 6 px tall (rows 12..17, middle 14.5); B is 10 px tall (rows 10..19, middle 14.5): level.
  const blocks = (v) => [[5, 12, 5, 6, v], [20, 10, 8, 10, v]];
  const dark = one(synth('pol-dark', { bg: 16, ink: 240, blocks: blocks(240) }), { name: 'light on dark', a: [3, 12], b: [18, 30], y: [8, 22] });
  const light = one(synth('pol-light', { bg: 245, ink: 10, blocks: blocks(10) }), { name: 'dark on light', a: [3, 12], b: [18, 30], y: [8, 22] });
  report(dark.offset === 0 && light.offset === 0 && dark.verdict === 'PASS' && light.verdict === 'PASS', 'rule: light-on-dark and dark-on-light read the same (polarity-agnostic)', `${dark.offset} / ${light.offset}`);

  const ul = one(synth('underline', { bg: 16, ink: 240, blocks: [[5, 12, 5, 6], [20, 10, 8, 10], [20, 22, 8, 2]] }), { name: 'underline', a: [3, 12], b: [18, 30], y: [8, 26] });
  report(ul.offset === 0 && same(ul.sweep.map((s) => s.bRows), [[10, 19], [10, 19], [10, 19]]), 'rule: tallest ink run wins, a 2 px underline below B is dropped', JSON.stringify(ul.sweep.map((s) => s.bRows)));

  const faint = one(synth('faint', { bg: 16, ink: 240, blocks: [[5, 12, 5, 6, 60], [20, 10, 8, 10, 240]] }), { name: 'faint A', a: [3, 12], b: [18, 30], y: [8, 22] });
  report(faint.verdict === 'NO_INK' && faint.offset === null, 'rule: a part far fainter than the strongest ink has no ink at 50% (NO_INK, not a guess)', `${faint.verdict} ${faint.offset}`);

  const blank = one(synth('blank', { bg: 16, ink: 16, blocks: [] }), { name: 'blank', a: [3, 12], b: [18, 30], y: [8, 22] });
  report(blank.verdict === 'NO_INK', 'rule: a blank box is NO_INK');

  const kase = { a: [3, 12], b: [18, 30], y: [8, 22] };
  const at = (name, y, h) => one(synth(name, { bg: 16, ink: 240, blocks: [[5, y, 5, h], [20, 10, 8, 10]] }), { name, ...kase });
  const [low, high, half, neg, edge] = [at('low', 13, 6), at('high', 11, 6), at('half', 13, 5), at('neg', 12, 5), at('edge', 14, 5)];
  report(low.offset === 1 && low.verdict === 'FAIL' && high.offset === -1 && high.verdict === 'FAIL', 'rule: sign is + when A is lower (+1.0 FAIL, -1.0 FAIL)', `${low.offset} / ${high.offset}`);
  report(half.offset === 0.5 && half.verdict === 'PASS' && neg.offset === -0.5 && neg.verdict === 'PASS' && edge.offset === 1.5 && edge.verdict === 'FAIL', 'rule: verdict is |offset| <= 0.5 (+0.5 PASS, -0.5 PASS, +1.5 FAIL)', `${half.offset} / ${neg.offset} / ${edge.offset}`);

  // The geometry of fixtures/align.html #c-dense: A 6x6 and a 10x10 block B fill more than half of the box, so ink outvotes the background.
  const dense = one(synth('dense', { bg: 16, ink: 240, w: 60, h: 40, blocks: [[20, 17, 6, 6], [29, 15, 10, 10]] }), { name: 'dense', a: [20, 27], b: [28, 39], y: [13, 27] });
  report(Array.isArray(dense.warnings) && dense.warnings.length === 1, 'rule: ranges cut tight around solid ink (box border disagrees with the background) carry a warning', JSON.stringify(dense.warnings));
}
report(Object.is(norm(-0), 0) && Object.is(norm(0), 0) && norm(-1.5) === -1.5 && fmt(-0) === '0.0' && fmt(0.5) === '+0.5' && fmt(-1) === '-1.0', 'rule: -0 is normalized to 0 (norm, fmt)');

// ------------------------------------------------------------------ offline: --rects (interact.js PNG + DOM rects) and CLI contract

{
  // Row 4 v6 at 1920: the footer2 rects of the asterisk and the digits, in page pixels of a screenshot whose crop origin is (100,300).
  const png = path.join(corpus, 'v6-row4__1920x1080.png');
  const rectsCrop = [{ name: 'footer2', a: [92, 12, 5, 5], b: [98, 11, 25, 7] }];
  const shifted = [{ name: 'footer2', a: { x: 192, y: 312, width: 5, height: 5 }, b: [198, 311, 25, 7] }];
  const r1 = align(['--image', png, '--rects', writeJson('rects.json', rectsCrop)]).json;
  const r2 = align(['--image', png, '--rects', writeJson('rects2.json', shifted), '--origin', '100,300']).json;
  report(r1 && r2 && r1.results[0].offset === 0.5 && same(r1.results, r2.results), 'rects: DOM rects of an interact.js PNG give +0.5, and --origin gives the same result for page-pixel rects', r1 && r1.results ? `${r1.results[0].offsetText}` : '');

  const a = align(['--image', path.join(corpus, 'baseline-row6__1920x1080__sel-header-phone.png'), '--cases', writeJson('c1.json', [{ name: 'x', a: [0, 9], b: [10, 43], y: [0, 28] }]), '--assert']);
  report(a.code === 6 && a.json && a.json.error.code === 'ASSERTION_FAILED' && a.json.error.details.results[0].offset === -1, '--assert: exits 6 (ASSERTION_FAILED) on the -1.0 baseline and keeps the result in details');
  const p = align(['--image', path.join(corpus, 'raw-row6__1920x1080__sel-header-phone.png'), '--cases', writeJson('c2.json', [{ name: 'x', a: [0, 9], b: [10, 43], y: [0, 24] }]), '--assert']);
  report(p.code === 0 && p.json.allPass === true, '--assert: exits 0 when every case is PASS');
  const img = path.join(corpus, 'raw-row6__1920x1080__sel-header-phone.png');
  const usage = [
    ['--image and --url together', ['--image', img, '--url', 'http://127.0.0.1:1/']],
    ['--image without --cases or --rects', ['--image', img]],
    ['--image with both --cases and --rects', ['--image', img, '--cases', writeJson('c3.json', []), '--rects', writeJson('r3.json', [])]],
    ['live option in offline mode', ['--image', img, '--cases', writeJson('c4.json', [{ name: 'x', a: [0, 9], b: [10, 43], y: [0, 24] }]), '--target', '#x']],
    ['live mode without --part-a', ['--url', 'http://127.0.0.1:1/', '--target', '#x', '--part-b', '#y']],
    ['no mode', []],
    ['unknown option', ['--image', img, '--nope', '1']],
    ['range outside the image', ['--image', img, '--cases', writeJson('c5.json', [{ name: 'x', a: [100, 120], b: [10, 43], y: [0, 24] }])]],
  ];
  for (const [label, args] of usage) {
    const r = align(args);
    report(r.code === 1 && r.json && r.json.ok === false && r.json.error.code === 'USAGE', `usage: ${label} exits 1 (USAGE)`, `exit ${r.code} ${r.json && r.json.error ? r.json.error.code : ''}`);
  }
  const m = align(['--image', path.join(tmp, 'nope.png'), '--cases', writeJson('c6.json', [{ name: 'x', a: [0, 9], b: [10, 43], y: [0, 24] }])]);
  report(m.code === 1 && m.json.error.code === 'FILE_NOT_FOUND', 'usage: missing PNG exits 1 (FILE_NOT_FOUND)');
}

// ------------------------------------------------------------------ live: fixtures/align.html

async function live() {
  const freePort = () => new Promise((res, rej) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => {
      const { port } = s.address();
      s.close(() => res(port));
    });
    s.on('error', rej);
  });
  const home = path.join(tmp, 'home');
  const env = { BCDP_HOME: home };
  const cdp = await freePort();
  const web = await freePort();
  const prof = 'align-test';
  const out = path.join(tmp, 'out');
  fs.mkdirSync(out, { recursive: true });
  const node = (script, args) => spawnSync('node', [path.join(root, script), ...args], { encoding: 'utf8', cwd: root, env: { ...process.env, ...env }, maxBuffer: 64 * 1024 * 1024 });
  let server = null;
  try {
    const started = node('scripts/browser.js', ['start', '--profile', prof, '--port', String(cdp)]);
    if (started.status !== 0) throw new Error(`browser start failed: ${started.stdout}${started.stderr}`);
    server = spawn('node', [path.join(root, 'fixtures/serve.js'), String(web)], { stdio: 'ignore' });
    const U = `http://127.0.0.1:${web}/align`;
    for (let i = 0; i < 40; i++) {
      try {
        if ((await fetch(U)).ok) break;
      } catch { /* not up yet */ }
      await new Promise((r) => setTimeout(r, 200));
    }
    const base = ['--url', U, '--profile', prof, '--viewport', '640x900', '--out-dir', out];
    const sel = (id, b = '.b') => ['--target', `#${id}`, '--part-a', `#${id} .a`, '--part-b', `#${id} ${b}`];
    const live1 = (id, extra = [], b) => align([...base, ...sel(id, b), '--name', id, ...extra], env);

    // [id, expected offset, expected DOM rect of A and B (viewport px; the page is shorter than the viewport, so no scroll), part-b selector, note]
    const table = [
      ['c-level', 0, [10, 17, 6, 6], [40, 15, 10, 10], '.b', 'level'],
      ['c-low', 2, [10, 79, 6, 6], [40, 75, 10, 10], '.b', 'A 2 px low'],
      ['c-high', -1, [10, 136, 6, 6], [40, 135, 10, 10], '.b', 'A 1 px high'],
      ['c-half', 0.5, [10, 198, 6, 5], [40, 195, 10, 10], '.b', 'half pixel (5 px against 10 px)'],
      ['c-fract', 1, [10, 257.5, 6, 6], [40, 255, 10, 10], '.b', 'fractional rect y 257.5: paint snaps to 258'],
      ['c-small', -0.5, [10, 318, 3, 3], [40, 315, 10, 10], '.b', '3 px part'],
      ['c-underline', 0, [10, 377, 6, 6], [40, 375, 10, 14], '.bw', 'underline under B dropped'],
      ['c-light', 0, [10, 437, 6, 6], [40, 435, 10, 10], '.b', 'dark ink on a light background'],
      ['c-adjacent', 0, [20.390625, 497, 6.1875, 6], [28.59375, 495, 4, 10], '.b', 'fractional x, 2 px between the parts'],
    ];
    for (const [id, want, ra, rb, b, note] of table) {
      const r = live1(id, [], b);
      const res = r.json && r.json.results && r.json.results[0];
      report(r.code === 0 && res && Object.is(res.offset, want) && same(r.json.rects.a, ra) && same(r.json.rects.b, rb), `live ${id} (${note}): offset ${res ? res.offsetText : '?'}, DOM rects a=${JSON.stringify(ra)} b=${JSON.stringify(rb)}`, r.json ? JSON.stringify({ offset: res && res.offset, rects: r.json.rects }) : r.stdout.slice(0, 200));
    }

    const level1 = live1('c-level');
    const level2 = live1('c-level');
    const level3 = live1('c-level');
    report(level1.stdout === level2.stdout && level2.stdout === level3.stdout && level1.code === 0, 'live determinism: 3 runs of c-level give byte-identical output (same PNG sha256)');
    const dense = live1('c-dense');
    report(dense.json && dense.json.results[0].warnings && dense.json.results[0].warnings.length === 1, 'live c-dense: 10 px block B next to A trips the polarity warning (mechanical guard)');

    // hover mode: the row only moves under the pointer.
    const noHover = live1('c-hover');
    const hover = live1('c-hover', ['--hover', '#c-hover']);
    const hv = hover.json && hover.json.results[0];
    report(noHover.json && noHover.json.results[0].offset === 0 && hv && hv.offset === 3 && hv.verdict === 'FAIL' && hover.json.hover === '#c-hover', `live hover: without --hover ${noHover.json && noHover.json.results[0].offsetText}, with --hover '#c-hover' ${hv && hv.offsetText}`);
    const hover2 = live1('c-hover', ['--hover', '#c-hover']);
    report(hover.stdout === hover2.stdout, 'live hover determinism: repeated --hover runs are byte-identical');

    // the PNG the live mode saved, measured offline from the DOM rects with --rects, must give the same reading.
    const png = hover.json.image.path;
    const rects = writeJson('live-rects.json', [{ name: 'c-hover (hover)', a: hover.json.rects.a, b: hover.json.rects.b }]);
    const off = align(['--image', png, '--rects', rects]).json;
    report(off && off.results[0].offset === 3 && same(off.results[0].sweep, hv.sweep), 'live to offline: the saved PNG with its DOM rects (--rects) reproduces the live reading and sweep');

    // interact.js route: hover, read the rects with eval, take the viewport screenshot, then measure offline.
    const steps = [
      { action: 'hover', selector: '#c-hover' },
      { action: 'eval', expression: '[...document.querySelectorAll("#c-hover .a, #c-hover .b")].map((e) => ((r) => [r.x, r.y, r.width, r.height])(e.getBoundingClientRect()))' },
      { action: 'screenshot', name: 'hv-interact' },
    ];
    const ia = node('scripts/interact.js', ['--profile', prof, '--viewport', '640x900', '--url', U, '--out-dir', out, '--steps', JSON.stringify(steps)]);
    let ij = null;
    try {
      ij = JSON.parse(ia.stdout);
    } catch { /* reported below */ }
    if (!ij || !ij.ok) {
      report(false, 'interact.js route: hover + eval rects + screenshot', ia.stdout.slice(0, 200));
    } else {
      const [ra, rb] = ij.results.find((s) => s.action === 'eval').value;
      const shot = ij.results.find((s) => s.action === 'screenshot').file.path;
      const r = align(['--image', shot, '--rects', writeJson('ia-rects.json', [{ name: 'hover row', a: ra, b: rb }])]).json;
      report(r && r.results[0].offset === 3, 'interact.js route: hover + eval rects + screenshot, then align.js --image --rects reads +3.0', r && r.results ? r.results[0].offsetText : '');
    }

    // live failures
    const missing = align([...base, '--target', '#c-level', '--part-a', '#nope', '--part-b', '#c-level .b', '--timeout', '3000'], env);
    report(missing.code === 4 && missing.json.error.code === 'ELEMENT_NOT_FOUND', 'live: a missing --part-a exits 4 (ELEMENT_NOT_FOUND)', `exit ${missing.code}`);
    const port = live1('c-level', ['--port', String(cdp)]);
    const wrong = live1('c-level', ['--port', String(cdp + 1)]);
    report(port.code === 0 && wrong.code === 2 && wrong.json.error.code === 'PORT_MISMATCH', 'live: --port matching the profile works, a different one exits 2 (PORT_MISMATCH)', `exit ${port.code}/${wrong.code}`);
    const asserted = live1('c-low', ['--assert']);
    report(asserted.code === 6 && asserted.json.error.code === 'ASSERTION_FAILED', 'live: --assert exits 6 on a +2.0 row');
  } finally {
    node('scripts/browser.js', ['stop', '--profile', prof]);
    if (server) server.kill();
  }
}

if (!offlineOnly) {
  try {
    await live();
  } catch (e) {
    report(false, 'live setup', e.message);
  }
}

fs.rmSync(tmp, { recursive: true, force: true });
console.log(`align tests: ${checks} checks, ${failed} failed`);
process.exit(failed ? 1 : 0);
