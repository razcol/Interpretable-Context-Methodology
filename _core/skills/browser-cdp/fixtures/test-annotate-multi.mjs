// Automated check of the multi-element annotation features of scripts/annotate.js on an RTL page (fixtures/annotate-multi.html):
// `all: true` (every visible match, hidden and 0x0 skipped), `measure`, `guide-y` / `guide-x`, framed (off-target) shots, backward compatibility,
// strict validation, and RTL-safe labels (no bidi reordering of "2-bullet card" on a dir="rtl" page).
// Prereq: a running browser (node scripts/browser.js start; BCDP_HOME set for a throwaway one).
// Usage: node fixtures/test-annotate-multi.mjs [BASE_URL [OUT_DIR]]   (without BASE_URL it starts fixtures/serve.js on $PORT or 8767)
// Prints one line per check and exits 1 when any check fails.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
let server = null;
let U = process.argv[2];
if (!U) {
  const port = process.env.PORT || '8767';
  server = spawn('node', [path.join(root, 'fixtures/serve.js'), port], { stdio: 'ignore' });
  U = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 40; i++) {
    try {
      if ((await fetch(`${U}/annotate-multi`)).ok) break;
    } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 200));
  }
}
const OUT = process.argv[3] || fs.mkdtempSync(path.join(os.tmpdir(), 'bcdp-multi-'));
const SHOTS = path.join(OUT, 'shots');
fs.mkdirSync(SHOTS, { recursive: true });
const PAGE = `${U}/annotate-multi`;
const profile = process.env.BCDP_PROFILE || 'default';

let failed = 0;
const report = (ok, label, detail = '') => {
  if (!ok) failed++;
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}${!ok && detail ? ` (${detail})` : ''}`);
};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

function cli(script, args) {
  const r = spawnSync('node', [path.join(root, 'scripts', script), ...args], { encoding: 'utf8', cwd: root, maxBuffer: 64 * 1024 * 1024 });
  let json = null;
  try {
    json = JSON.parse(r.stdout);
  } catch { /* not JSON */ }
  return { code: r.status, json };
}
const shot = (name, annotations, extra = []) => {
  const r = cli('screenshot.js', ['--url', PAGE, '--name', name, '--out-dir', SHOTS, '--annotations', JSON.stringify(annotations), '--profile', profile, ...extra]);
  return { code: r.code, anns: r.json && r.json.screenshots ? r.json.screenshots[0].annotations : null, json: r.json };
};

try {
  // ---- (1) all + measure on boxes
  {
    const r = shot('multi-box', [
      { type: 'box', selector: '.cards .card', all: true, measure: 'height', label: 'card {n}', badge: 1 },
      { type: 'box', selector: '#solo', measure: 'size', label: 'solo' },
      { type: 'box', selector: '#solo', measure: 'width' },
      { type: 'box', selector: '#solo', measure: 'top' },
      { type: 'box', selector: '#solo', measure: 'bottom' },
    ]);
    report(r.code === 0 && Array.isArray(r.anns) && r.anns.length === 5, 'multi-box exits 0 with 5 results', JSON.stringify(r.json && r.json.error));
    const a = r.anns || [];
    const m = a[0] || {};
    report(m.applied === true && m.all === true && m.matched === 3 && m.skippedHidden === 3, 'all: 3 visible cards drawn, 3 hidden/0x0/display:none skipped', JSON.stringify(m));
    report(Array.isArray(m.items) && m.items.length === 3 && m.items.every((i) => i.applied && i.rect), 'all: one applied item (with rect) per element');
    report(same(m.measured && m.measured.height, [200, 200, 260]) && m.spread && m.spread.height === 60, 'measure height: [200,200,260], spread 60', JSON.stringify(m.measured));
    report(same((m.items || []).map((i) => i.label), ['card 1 · h=200px', 'card 2 · h=200px', 'card 3 · h=260px']), 'label = "card {n}" + measured height per element', JSON.stringify((m.items || []).map((i) => i.label)));
    report(m.items && m.items.every((i, k) => same(i.measured, { height: [200, 200, 260][k] })), 'each item carries its own measured value');
    const s = a[1] || {};
    report(s.applied === true && same(s.measured, { width: 200, height: 40 }) && s.label === 'solo · 200×40px' && !('items' in s) && !('all' in s), 'single measure size: 200×40px, label prefix kept, no items key', JSON.stringify(s));
    report(a[2] && a[2].measured && a[2].measured.width === 200 && a[2].label === 'w=200px', 'measure width -> "w=200px"', JSON.stringify(a[2]));
    report(a[3] && a[3].measured && Number.isInteger(a[3].measured.top) && a[3].label === `top=${a[3].measured.top}px`, 'measure top -> "top=Npx" (document px)', JSON.stringify(a[3]));
    report(a[4] && a[4].measured && a[4].measured.bottom === a[3].measured.top + 40 && a[4].label === `bottom=${a[4].measured.bottom}px`, 'measure bottom = top + 40', JSON.stringify(a[4]));
  }

  // ---- (2) guides
  {
    const r = shot('multi-guides', [
      { type: 'guide-y', selector: '.price', all: true, label: 'price' },
      { type: 'guide-y', selector: '.cards .card', all: true },
      { type: 'guide-y', selector: '.cards .card', all: true, edge: 'bottom', label: 'bottoms' },
      { type: 'guide-x', selector: '#solo', edge: 'left' },
      { type: 'guide-y', selector: '.cards .card', all: true, edge: 'center', color: '#2563eb' },
      { type: 'guide-x', selector: '.cards .card', all: true, edge: 'right' },
      { type: 'guide-y', selector: '#nope' },
    ]);
    const a = r.anns || [];
    report(r.code === 0 && a.length === 7, 'guides exit 0 with 7 results');
    report(a[0] && a[0].applied && a[0].edge === 'top' && a[0].count === 3 && a[0].spread.top === 24 && a[0].aligned === false && a[0].label === 'price · Δ=24px', 'price tops differ: Δ=24px, aligned false, default edge top', JSON.stringify(a[0]));
    report(a[1] && a[1].applied && a[1].spread.top === 0 && a[1].aligned === true && a[1].label === 'aligned (0px)', 'card tops equal: "aligned (0px)"', JSON.stringify(a[1]));
    report(a[2] && a[2].applied && a[2].edge === 'bottom' && a[2].spread.bottom === 60 && a[2].label === 'bottoms · Δ=60px', 'card bottoms differ: Δ=60px', JSON.stringify(a[2]));
    report(a[3] && a[3].applied && a[3].count === 1 && /^x=\d+px$/.test(a[3].label) && a[3].rect.width === 0 && a[3].rect.height > 40, 'single guide-x: coordinate label, line spans the parent height', JSON.stringify(a[3]));
    report(a[4] && a[4].applied && a[4].edge === 'center' && a[4].spread.center === 30, 'center edge: spread 30 (heights 200 vs 260)', JSON.stringify(a[4]));
    report(a[5] && a[5].applied && a[5].edge === 'right' && a[5].spread.right === 472 && a[5].label === 'Δ=472px', 'guide-x right over 3 side-by-side cards: Δ=472px (2 x (220 + 16 gap))', JSON.stringify(a[5]));
    report(a[6] && a[6].applied === false && /not found/.test(a[6].reason), 'missing guide selector -> applied:false, exit 0');
  }

  // ---- (3) backward compatibility and unmatched/hidden
  {
    const r = shot('multi-compat', [
      { type: 'box', selector: '.cards .card', badge: 1, label: 'first only' },
      { type: 'badge', selector: '.price', text: 2 },
      { type: 'arrow', to: '#solo', label: 'solo' },
      { type: 'box', selector: '.ghost-none', all: true },
      { type: 'box', selector: '.nope', all: true },
      { type: 'badge', selector: '.price', text: 'P{n}', all: true, position: 'top-right' },
    ]);
    const a = r.anns || [];
    const first = a[0] || {};
    report(first.applied === true && !('items' in first) && !('all' in first) && !('measured' in first) && !('label' in first) && first.rect && first.rect.width === 220, 'default all:false still marks only the first match (same result keys)', JSON.stringify(first));
    report(a[1] && a[1].applied === true && a[2] && a[2].applied === true, 'single badge and arrow unchanged');
    report(a[3] && a[3].applied === false && /no visible element/.test(a[3].reason), 'all on only-hidden elements -> applied:false "no visible element"', JSON.stringify(a[3]));
    report(a[4] && a[4].applied === false && /not found/.test(a[4].reason), 'all on a missing selector -> applied:false "not found"');
    report(a[5] && a[5].applied === true && a[5].matched === 3 && a[5].items.length === 3, 'badge all: one badge per visible match', JSON.stringify(a[5]));
  }

  // ---- (4) framed (off-target) shot with all + measure + guides: still exits 0 and draws
  {
    const r = shot('multi-framed', [
      { type: 'box', selector: '.cards .card', all: true, measure: 'height', label: 'card {n}' },
      { type: 'guide-y', selector: '.cards .card', all: true, edge: 'bottom' },
    ], ['--selector', '.cards', '--context', '60']);
    const a = r.anns || [];
    report(r.code === 0 && a.length === 2, 'framed shot exits 0', JSON.stringify(r.json && r.json.error));
    report(a[0] && a[0].matched === 3 && a[0].items.some((i) => i.applied) && same(a[0].measured && a[0].measured.height, [200, 200, 260]), 'framed all + measure: elements drawn, heights recorded', JSON.stringify(a[0]));
    report(a[1] && (a[1].applied === true ? a[1].spread.bottom === 60 : /keep-out|margin/.test(a[1].reason)), 'framed guide: drawn outside the targets or dropped with a reason', JSON.stringify(a[1]));
  }

  // ---- (5) validation: USAGE, exit 1
  for (const [label, ann] of [
    ['all needs selector', [{ type: 'box', rect: { x: 1, y: 1, width: 5, height: 5 }, all: true }]],
    ['all must be boolean', [{ type: 'box', selector: '#solo', all: 'yes' }]],
    ['unknown measure', [{ type: 'box', selector: '#solo', measure: 'depth' }]],
    ['measure needs selector', [{ type: 'box', rect: { x: 1, y: 1, width: 5, height: 5 }, measure: 'height' }]],
    ['measure not on badge', [{ type: 'badge', selector: '#solo', text: 1, measure: 'height' }]],
    ['guide-y rejects edge left', [{ type: 'guide-y', selector: '#solo', edge: 'left' }]],
    ['guide-x rejects edge top', [{ type: 'guide-x', selector: '#solo', edge: 'top' }]],
    ['guide needs selector', [{ type: 'guide-y' }]],
    ['guide rejects unknown key', [{ type: 'guide-y', selector: '#solo', badge: 1 }]],
  ]) {
    const r = cli('screenshot.js', ['--url', PAGE, '--annotations', JSON.stringify(ann), '--profile', profile]);
    report(r.code === 1 && r.json && r.json.error && r.json.error.code === 'USAGE', `validation: ${label}`, `exit ${r.code}`);
  }

  // ---- (6) RTL-safe labels: drive the overlay directly and read the glyph order of every label
  {
    const { withBrowser, freshPage, gotoStable } = await import(path.join(root, 'scripts/lib.js'));
    const { applyAnnotations, removeOverlay } = await import(path.join(root, 'scripts/annotate.js'));
    const LABELS = ['2-bullet card', 'h=934px', '320×934px'];
    await withBrowser(profile, async (browser) => {
      const page = await freshPage(browser, { width: 1280, height: 800 });
      try {
        await gotoStable(page, PAGE);
        const rtl = await page.evaluate(() => getComputedStyle(document.documentElement).direction);
        report(rtl === 'rtl', 'fixture page is rtl');
        // control: a plain svg text on this rtl page IS reordered, so the glyph-order probe below can detect a regression
        const control = await page.evaluate((text) => {
          const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
          const t = document.createElementNS('http://www.w3.org/2000/svg', 'text');
          t.setAttribute('y', '20');
          t.textContent = text;
          svg.appendChild(t);
          document.body.appendChild(svg);
          const xs = Array.from({ length: text.length }, (_, i) => t.getStartPositionOfChar(i).x);
          svg.remove();
          return xs.every((x, i) => i === 0 || x >= xs[i - 1]);
        }, LABELS[0]);
        report(control === false, 'control: an unprotected svg label on this rtl page is reordered (probe is sensitive)');
        await applyAnnotations(page, [
          { type: 'box', selector: '.cards .card', all: true, label: LABELS[0], badge: 1, measure: 'height' },
          { type: 'box', selector: '#solo', label: LABELS[2] },
          { type: 'guide-y', selector: '.price', all: true, label: LABELS[1] },
          { type: 'badge', selector: '#solo', text: 'A-1' },
        ]);
        const probe = await page.evaluate(() => {
          const box = document.getElementById('__bcdp-overlay');
          const bs = getComputedStyle(box);
          const svg = box.querySelector('svg');
          const texts = Array.from(svg.querySelectorAll('text')).filter((t) => t.getAttribute('visibility') !== 'hidden');
          return {
            box: { direction: bs.direction, bidi: bs.unicodeBidi, dir: box.getAttribute('dir') },
            svg: { direction: getComputedStyle(svg).direction },
            texts: texts.map((t) => {
              const cs = getComputedStyle(t);
              const xs = Array.from({ length: t.textContent.length }, (_, i) => t.getStartPositionOfChar(i).x);
              return { text: t.textContent, direction: cs.direction, bidi: cs.unicodeBidi, dir: t.getAttribute('dir'), ordered: xs.every((x, i) => i === 0 || x >= xs[i - 1]) };
            }),
          };
        });
        report(probe.box.direction === 'ltr' && probe.box.bidi === 'isolate' && probe.box.dir === 'ltr' && probe.svg.direction === 'ltr', 'overlay container + svg: dir=ltr, direction ltr, unicode-bidi isolate', JSON.stringify(probe.box));
        report(probe.texts.length >= 8 && probe.texts.every((t) => t.direction === 'ltr' && t.bidi === 'isolate' && t.dir === 'ltr'), `all ${probe.texts.length} label/badge texts are ltr + isolate`, JSON.stringify(probe.texts.find((t) => t.direction !== 'ltr')));
        report(probe.texts.every((t) => t.ordered), 'every label keeps left-to-right glyph order on the rtl page', JSON.stringify(probe.texts.filter((t) => !t.ordered)));
        const texts = probe.texts.map((t) => t.text);
        report(texts.includes('2-bullet card · h=200px') && texts.includes(LABELS[2]) && texts.some((t) => t.startsWith(`${LABELS[1]} · Δ=`)), 'label text is stored unchanged (no reordering of the characters)', JSON.stringify(texts));
        await removeOverlay(page);
        const gone = await page.evaluate(() => document.getElementById('__bcdp-overlay') === null);
        report(gone, 'overlay removed after the probe');
      } finally {
        await page.close();
      }
    });
  }
} catch (e) {
  report(false, 'test run completed', e && e.stack ? e.stack : String(e));
} finally {
  if (server) server.kill();
}

console.log(failed ? `${failed} check(s) failed` : 'all checks passed');
process.exit(failed ? 1 : 0);
