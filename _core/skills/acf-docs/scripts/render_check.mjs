#!/usr/bin/env node
// Render a CMS map and run the scripted checks.
// Usage: render_check.mjs --dir MAPDIR [--out-dir DIR] [--profile NAME] [--port N] [--final SLUG] [--report FILE]
//                         [--allow-latin "Word,Word"] [--append-log LOGFILE] [--repo DIR] [--ref REF]
//                         [--skip C7,C9] [--keep-browser]
//   --append-log LOGFILE appends the browser-cdp usage line to LOGFILE (default: $BCDP_LOG when set; otherwise only printed).
//   --repo/--ref: where C7 looks up each fact's evidence (default ~/ora-next, origin/dev).
//   --skip: check ids reported as skipped, not run (use only for the accepted legacy maps, which predate C7).
//   MAPDIR holds map.html and src/. The PNG is written to OUT-DIR (default MAPDIR/out) as map__2800x<H>.png, where H is the
//   <body> height read from the page, never typed. A second render with the svg#ov layer hidden is kept in memory for the
//   "marks hide content" check.
//   --final SLUG also copies the PNG to MAPDIR/cms-SLUG-mapping-overlay-he.png (-2, -3 ... when the name exists)
//   and verifies the copy is byte-identical (criterion 8).
//   Own browser profile and port: pass the run's profile (lowercase, digits, hyphens) and CDP port. Stopped at the end.
// Prints one JSON object. Exit 0: every check passed. Exit 12: at least one check failed (details in "checks").
// Checks: C1 size, C2 numbers complete, C3 arrows, C4 marks vs content, C5 Hebrew/RTL, C6 crop bounds,
//   C7 facts have a code file and their evidence string is in it, C8 final copy, C9 no placeholders left,
//   C10 text fits its box, C11 no credential-shaped strings in the map folder, C12 every design panel carries marks (a panel with
//   data-design="mobile|desktop" carries a mark for every number, or the legend card says data-absent="mobile:reason"),
//   C13 no long blank stretch in a WP crop (blank editor bodies are cropped to label, toolbar and first lines).
// Works on any map whose marks live in svg#ov and whose screenshots sit in .crop divs (the accepted OND maps too).
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import os from 'node:os';
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const BCDP = process.env.BCDP_SKILL || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../browser-cdp');
const { PNG } = createRequire(BCDP + '/package.json')('pngjs');
const lib = await import(BCDP + '/scripts/lib.js');
const { startBrowser, stopBrowser, withBrowser, freshPage, gotoStable } = lib;

const argv = process.argv.slice(2);
const opt = (n, d) => { const i = argv.indexOf('--' + n); return i < 0 ? d : argv[i + 1]; };
const dir = path.resolve(opt('dir', '.'));
const outDir = path.resolve(opt('out-dir', path.join(dir, 'out')));
const profile = opt('profile', 'acfdocs');
const port = Number(opt('port', 9491));
const repo = opt('repo', path.join(os.homedir(), 'ora-next'));
const ref = opt('ref', 'origin/dev');
const skip = new Set(String(opt('skip', '')).split(',').filter(Boolean));
const logFile = opt('append-log', process.env.BCDP_LOG || null);
const W = 2800;
const sha = (b) => crypto.createHash('sha256').update(b).digest('hex');
const checks = [];
const check = (id, name, pass, detail) => checks.push(skip.has(id) ? { id, name, pass: true, skipped: true } : { id, name, pass: Boolean(pass), detail });

// ------------------------------------------------------------------ geometry helpers
const inRect = (p, r, tol = 0) => p[0] >= r.x - tol && p[0] <= r.x + r.w + tol && p[1] >= r.y - tol && p[1] <= r.y + r.h + tol;
function segSeg(a, b, c, d) {
  const o = (p, q, r) => Math.sign((q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]));
  const on = (p, q, r) => Math.min(p[0], q[0]) <= r[0] && r[0] <= Math.max(p[0], q[0]) && Math.min(p[1], q[1]) <= r[1] && r[1] <= Math.max(p[1], q[1]);
  const o1 = o(a, b, c), o2 = o(a, b, d), o3 = o(c, d, a), o4 = o(c, d, b);
  if (o1 !== o2 && o3 !== o4) return true;
  return (o1 === 0 && on(a, b, c)) || (o2 === 0 && on(a, b, d)) || (o3 === 0 && on(c, d, a)) || (o4 === 0 && on(c, d, b));
}
function segRect(a, b, r) {
  if (inRect(a, r) || inRect(b, r)) return true;
  const c = [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.h], [r.x, r.y + r.h]];
  return [0, 1, 2, 3].some((i) => segSeg(a, b, c[i], c[(i + 1) % 4]));
}
function distSeg(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy;
  const t = l2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2)) : 0;
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
}
const parsePath = (d) => (d.match(/-?\d+(\.\d+)?/g) || []).map(Number).reduce((a, v, i, all) => (i % 2 ? a : [...a, [v, all[i + 1]]]), []);

// ------------------------------------------------------------------ page dump (runs in the page)
function dumpPage() {
  const box = (e) => { const b = e.getBoundingClientRect(); return { x: b.x + scrollX, y: b.y + scrollY, w: b.width, h: b.height }; };
  const attrs = (e) => Object.fromEntries([...e.attributes].map((a) => [a.name, a.value]));
  const crops = [...document.querySelectorAll('.crop')].map((c) => {
    const i = c.querySelector('img');
    return { ...box(c), src: i ? i.getAttribute('src') : null, natW: i ? i.naturalWidth : 0, natH: i ? i.naturalHeight : 0, complete: i ? i.complete && i.naturalWidth > 0 : false, imgLeft: i ? parseFloat(i.style.left) : 0, imgTop: i ? parseFloat(i.style.top) : 0, imgW: i ? parseFloat(i.style.width) || i.getBoundingClientRect().width : 0 };
  });
  const sel = (s) => [...document.querySelectorAll(s)].map((e) => ({ ...box(e), cls: e.className && e.className.baseVal === undefined ? e.className : e.tagName.toLowerCase() }));
  const texts = [];
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    const p = n.parentElement;
    if (p && !['SCRIPT', 'STYLE'].includes(p.tagName) && n.nodeValue.trim()) texts.push(n.nodeValue.trim());
  }
  return {
    lang: document.documentElement.lang, dir: document.documentElement.dir,
    bodyH: document.body.getBoundingClientRect().height, bodyW: document.body.getBoundingClientRect().width,
    scrollW: document.documentElement.scrollWidth,
    ovH: (document.querySelector('svg#ov') || { getBoundingClientRect: () => ({ height: -1 }) }).getBoundingClientRect().height,
    crops,
    obstacles: [...sel('.panel'), ...sel('.tips'), ...sel('.legend'), ...sel('h1'), ...sel('.lead'), ...sel('.note'), ...sel('.count'), ...sel('.ph')],
    panels: [...document.querySelectorAll('.panel')].map((e) => ({ ...box(e), design: e.getAttribute('data-design'), title: ((e.querySelector('.ttl') || {}).textContent || '').trim() })),
    ph: [...document.querySelectorAll('.ph')].map((e) => ({ ...box(e), c: e.style.getPropertyValue('--c').trim().toLowerCase() })),
    cards: [...document.querySelectorAll('.legend .card')].map((c) => ({ n: (c.querySelector('.n') || {}).textContent, c: c.style.getPropertyValue('--c').trim().toLowerCase(), gray: c.getAttribute('data-gray'), absent: c.getAttribute('data-absent'), text: c.innerText })),
    svg: [...document.querySelectorAll('svg#ov *')].map((e) => ({ tag: e.tagName.toLowerCase(), a: attrs(e), t: e.tagName === 'text' ? e.textContent : undefined })),
    tips: [...document.querySelectorAll('.tips li')].map((li) => ({ text: li.textContent.trim(), src: li.getAttribute('data-src'), evidence: li.getAttribute('data-evidence') })),
    // C10: a box whose content is taller/wider than the box, or a child that ends outside it (tips list, cards, placeholders, panels)
    overflow: [...document.querySelectorAll('.tips, .legend, .card, .ph, .panel')].map((e) => {
      const b = e.getBoundingClientRect();
      const kids = [...e.querySelectorAll('li, p, .h, .ttl, .sub')].map((k) => k.getBoundingClientRect()).filter((k) => k.width && k.height);
      const outY = Math.max(0, ...kids.map((k) => k.bottom - b.bottom)), outX = Math.max(0, ...kids.map((k) => Math.max(b.left - k.left, k.right - b.right)));
      const sh = e.scrollHeight - e.clientHeight, sw = e.scrollWidth - e.clientWidth;
      return { el: e.className + (e.querySelector('.n') ? ' ' + e.querySelector('.n').textContent : ''), over: [Math.round(Math.max(sw, outX)), Math.round(Math.max(sh, outY))] };
    }).filter((o) => o.over[0] > 1 || o.over[1] > 1),
    texts,
    imgs: [...document.querySelectorAll('img')].map((i) => ({ src: i.getAttribute('src'), ok: i.complete && i.naturalWidth > 0 })),
  };
}

// ------------------------------------------------------------------ main
const mapFile = path.join(dir, 'map.html');
if (!fs.existsSync(mapFile)) { console.log(JSON.stringify({ ok: false, error: `no map.html in ${dir}` })); process.exit(1); }
const html = fs.readFileSync(mapFile, 'utf8');
fs.mkdirSync(outDir, { recursive: true });

let status = await startBrowser({ profile, port });
let D, marksBuf, plainBuf, H;
try {
  await withBrowser(profile, async (browser) => {
    const page = await freshPage(browser, { width: W, height: 1000 });
    await gotoStable(page, 'file://' + mapFile);
    await page.waitForFunction(() => [...document.images].every((i) => i.complete), { timeout: 15000 }).catch(() => {});
    D = await page.evaluate(dumpPage);
    H = Math.round(D.bodyH);
    await page.setViewport({ width: W, height: H, deviceScaleFactor: 1 });
    const file = path.join(outDir, `map__${W}x${H}.png`);
    await page.screenshot({ path: file });
    marksBuf = fs.readFileSync(file);
    await page.addStyleTag({ content: 'svg#ov{display:none!important}' });
    plainBuf = Buffer.from(await page.screenshot());
    await page.close();
  });
} finally {
  if (!argv.includes('--keep-browser')) await stopBrowser(profile);
}

const pngFile = path.join(outDir, `map__${W}x${H}.png`);
const A = PNG.sync.read(marksBuf), B = PNG.sync.read(plainBuf);

// C1 size
const stale = fs.readdirSync(outDir).filter((f) => /^map__\d+x\d+\.png$/.test(f) && f !== path.basename(pngFile));
check('C1', 'png width 2800, height = body height = svg#ov height, no stale render, no horizontal overflow',
  A.width === W && A.height === H && Number.isInteger(D.bodyH) && D.ovH === D.bodyH && stale.length === 0 && D.scrollW <= W,
  { ovH: D.ovH, pngW: A.width, pngH: A.height, bodyH: D.bodyH, scrollW: D.scrollW, stale });

// numbers
const cards = D.cards.filter((c) => /^\d+$/.test(c.n || '')); // cards with a non-numeric badge ("i") are gray notes, not numbers
const nums = cards.map((c) => c.n);
const colorOf = Object.fromEntries(cards.map((c) => [c.n, c.c]));
const isWp = (s) => /(^|\/)wp/i.test(s || '');
const cropAt = (p) => D.crops.find((c) => inRect(p, c));
const rects = D.svg.filter((e) => e.tag === 'rect').map((e) => ({ x: +e.a.x, y: +e.a.y, w: +e.a.width, h: +e.a.height, c: (e.a.stroke || '').toLowerCase(), fill: e.a['fill-opacity'] === undefined ? 1 : +e.a['fill-opacity'], dashed: Boolean(e.a['stroke-dasharray'] && e.a['stroke-dasharray'] !== 'none') }));
const arrows = D.svg.filter((e) => e.tag === 'path' && e.a['marker-end']).map((e) => ({ c: (e.a.stroke || '').toLowerCase(), pts: parsePath(e.a.d) }));
const badges = D.svg.filter((e) => e.tag === 'circle' && +e.a.r >= 10).map((e) => ({ x: +e.a.cx, y: +e.a.cy, r: +e.a.r, c: (e.a.fill || '').toLowerCase() }));

// C2 numbers complete
const wpCrops = D.crops.filter((c) => isWp(c.src));
const wpX0 = Math.min(1e9, ...wpCrops.map((c) => c.x)), wpX1 = Math.max(-1, ...wpCrops.map((c) => c.x + c.w));
const c2 = {};
for (const c of cards) {
  const mine = rects.filter((r) => r.c === c.c);
  const centre = (r) => [r.x + r.w / 2, r.y + r.h / 2];
  const wp = mine.filter((r) => { const cr = cropAt(centre(r)); return cr ? isWp(cr.src) : (centre(r)[0] >= wpX0 && centre(r)[0] <= wpX1); }).length; // a box on a drawn schematic beside the WP crops counts as WP
  const design = mine.filter((r) => { const cr = cropAt(centre(r)); return cr && !isWp(cr.src); }).length + D.ph.filter((p) => p.c === c.c).length;
  const arrow = arrows.filter((a) => a.c === c.c).length;
  const badge = badges.filter((b) => b.c === c.c).length;
  const gray = c.gray != null && c.gray !== '';
  c2[c.n] = { wp, design, arrow, badge, card: true, gray: gray ? c.gray : null, ok: wp >= 1 && (design >= 1 || gray) && arrow >= 1 && badge >= 1 };
}
const dupColors = new Set(cards.map((c) => c.c)).size !== cards.length;
check('C2', 'every number has a WP box, a design box (or a stated gray reason), an arrow, a badge and a legend card; colours unique',
  cards.length > 0 && !dupColors && Object.values(c2).every((v) => v.ok), c2);

// C12 design panels carry marks. A design panel = a .panel that holds a non-WP crop. Each one needs at least one numbered box.
// A panel that is a full view of the design (data-design="mobile" or "desktop") needs a box for every numbered field, unless the
// legend card of that number says why it is absent here: data-absent="mobile:reason" (several: "mobile:reason;desktop:reason").
const designCrops = D.crops.filter((c) => !isWp(c.src));
const cropMid = (c) => [c.x + c.w / 2, c.y + c.h / 2];
const designPanels = D.panels.map((p) => ({ ...p, crops: designCrops.filter((c) => inRect(cropMid(c), p)) })).filter((p) => p.crops.length);
const markedOn = (p, colour) => rects.filter((r) => r.c === colour && p.crops.some((c) => inRect([r.x + r.w / 2, r.y + r.h / 2], c))).length;
const c12 = designPanels.map((p) => {
  const numbered = cards.filter((c) => !(c.gray != null && c.gray !== ''));
  const marked = numbered.filter((c) => markedOn(p, c.c) > 0).map((c) => c.n);
  const row = { panel: p.design || p.title, declared: Boolean(p.design), marked, missing: [], absent: {}, absentButMarked: [] };
  if (p.design) for (const c of numbered) {
    const rec = Object.fromEntries(String(c.absent || '').split(';').map((x) => x.trim()).filter(Boolean).map((x) => [x.split(':')[0].trim(), x.split(':').slice(1).join(':').trim()]));
    const why = rec[p.design];
    if (marked.includes(c.n)) { if (why) row.absentButMarked.push(c.n); continue; }
    if (why) row.absent[c.n] = why; else row.missing.push(c.n);
  }
  row.visible = p.design ? numbered.length - Object.keys(row.absent).length : marked.length;
  row.ok = marked.length > 0 && row.missing.length === 0 && row.absentButMarked.length === 0;
  return row;
});
check('C12', 'every design panel carries at least one numbered box; a data-design panel carries every number or the card states data-absent="panel:reason"',
  designPanels.length > 0 && c12.every((r) => r.ok), c12);

// C13 no long blank stretch in a WP crop (candidate rows: uniform, light, across the middle of the crop; editor bodies and empty areas)
const BLANK_LIMIT = 150;
const c13 = [];
for (const cr of wpCrops) {
  const x0 = Math.ceil(cr.x) + 80, x1 = Math.floor(cr.x + cr.w) - 80;
  let run = 0, best = 0, at = 0;
  for (let y = Math.max(0, Math.ceil(cr.y)); y < Math.min(H, Math.floor(cr.y + cr.h)); y++) {
    let lo = 255, hi = 0;
    for (let x = x0; x < x1; x++) { const i = (W * y + x) << 2; const l = 0.299 * B.data[i] + 0.587 * B.data[i + 1] + 0.114 * B.data[i + 2]; if (l < lo) lo = l; if (l > hi) hi = l; }
    if (lo >= 225 && hi - lo <= 12) { run++; if (run > best) { best = run; at = y - run + 1; } } else run = 0;
  }
  c13.push({ src: cr.src, at: [Math.round(cr.x), Math.round(cr.y)], longestBlankRun: best, from: at });
}
check('C13', `no blank stretch taller than ${BLANK_LIMIT} px in a WP crop: crop empty editor bodies to the label, toolbar and first lines`,
  c13.every((r) => r.longestBlankRun <= BLANK_LIMIT), c13);

// C3 arrows: no arrow-arrow crossing; no arrow through a crop/panel/text block other than the ones holding its two ends
const cross = [];
for (let i = 0; i < arrows.length; i++) for (let j = i + 1; j < arrows.length; j++) {
  if (arrows[i].c === arrows[j].c) continue;
  const P = arrows[i].pts, Q = arrows[j].pts;
  for (let a = 0; a + 1 < P.length; a++) for (let b = 0; b + 1 < Q.length; b++) if (segSeg(P[a], P[a + 1], Q[b], Q[b + 1])) cross.push([nums[cards.findIndex((c) => c.c === arrows[i].c)], nums[cards.findIndex((c) => c.c === arrows[j].c)]]);
}
const thru = [];
const obst = [...D.crops.map((c) => ({ ...c, cls: 'crop:' + c.src })), ...D.obstacles];
for (const a of arrows) {
  const n = nums[cards.findIndex((c) => c.c === a.c)];
  const first = a.pts[0], last = a.pts[a.pts.length - 1];
  for (const o of obst) {
    if (inRect(first, o, 2) || inRect(last, o, 16)) continue;
    for (let s = 0; s + 1 < a.pts.length; s++) if (segRect(a.pts[s], a.pts[s + 1], o)) { thru.push({ n, through: o.cls, at: [Math.round(o.x), Math.round(o.y)] }); break; }
  }
}
check('C3', 'arrows do not cross each other and do not cut through a screenshot, panel or text block other than the start and end ones',
  arrows.length > 0 && cross.length === 0 && thru.length === 0, { arrows: arrows.length, crossings: cross, cutThrough: thru });

// C4 marks vs content (pixel comparison with and without svg#ov)
const maxFill = Math.max(0, ...rects.map((r) => r.fill));
const ring = (x, y) => rects.some((r) => {
  const dx = Math.max(r.x - x, 0, x - (r.x + r.w)), dy = Math.max(r.y - y, 0, y - (r.y + r.h));
  const outside = Math.hypot(dx, dy);
  const insideD = Math.min(x - r.x, r.x + r.w - x, y - r.y, r.y + r.h - y);
  return (outside === 0 && insideD >= 0 && insideD <= 4) || (outside > 0 && outside <= 4);
});
const hidden = {};
const _unused = cards.map((c) => [c.n, parseInt(c.c.slice(1, 3), 16), parseInt(c.c.slice(3, 5), 16), parseInt(c.c.slice(5, 7), 16)]);
for (const cr of D.crops) {
  const wp = isWp(cr.src);
  for (let y = Math.max(0, Math.floor(cr.y)); y < Math.min(H, Math.ceil(cr.y + cr.h)); y++) for (let x = Math.max(0, Math.floor(cr.x)); x < Math.min(W, Math.ceil(cr.x + cr.w)); x++) {
    const i = (W * y + x) << 2;
    const d = Math.max(Math.abs(A.data[i] - B.data[i]), Math.abs(A.data[i + 1] - B.data[i + 1]), Math.abs(A.data[i + 2] - B.data[i + 2]));
    if (d <= 33 || ring(x, y)) continue;
    const lum = 0.299 * B.data[i] + 0.587 * B.data[i + 1] + 0.114 * B.data[i + 2];
    if (wp && lum >= 215) continue; // covered pixel was blank background, nothing hidden
    let best = null, bd = 1e9;
    for (const b of badges) { const dd = Math.hypot(x - b.x, y - b.y) - b.r; if (dd < bd) { bd = dd; best = b.c; } }
    for (const a of arrows) for (let q = 0; q + 1 < a.pts.length; q++) { const dd = distSeg([x, y], a.pts[q], a.pts[q + 1]); if (dd < bd) { bd = dd; best = a.c; } }
    best = best ? nums[cards.findIndex((c) => c.c === best)] : null;
    const key = (bd < 8 && best ? best : '?') + (wp ? ':wp' : ':design');
    hidden[key] = (hidden[key] || 0) + 1;
  }
}
const WP_LIMIT = 250, DESIGN_LIMIT = 4000;
const over = Object.entries(hidden).filter(([k, v]) => v > (k.endsWith(':wp') ? WP_LIMIT : DESIGN_LIMIT));
check('C4', `marks do not hide screenshot content: box fills <= 0.12, covered non-blank pixels outside outlines <= ${WP_LIMIT} per number on WP crops and <= ${DESIGN_LIMIT} on design crops`,
  maxFill <= 0.12 && over.length === 0, { maxBoxFill: maxFill, coveredPixelsByNumber: hidden, over });

// C5 Hebrew and RTL
const allow = new Set(['h1', 'h2', 'h3', 'h4', 'p', 'span', 'div', 'img', 'alt', 'acf', 'cms', 'seo', 'url', 'html', 'lazy', ...String(opt('allow-latin', '')).split(',').filter(Boolean).map((s) => s.toLowerCase())]);
const latin = [];
for (const t of D.texts) for (const tok of t.match(/[A-Za-z][A-Za-z0-9]*/g) || []) if (tok.length > 1 && !allow.has(tok.toLowerCase())) latin.push(tok);
check('C5', 'html lang=he dir=rtl; no Latin words in visible text except the allow list', D.lang === 'he' && D.dir === 'rtl' && latin.length === 0, { lang: D.lang, dir: D.dir, latinTokens: [...new Set(latin)] });

// C6 crop windows inside their source images, source files exist (S2-c: bounds only)
const c6 = D.crops.map((c) => {
  const s = c.imgW / (c.natW || 1);
  const sx = -c.imgLeft / s, sy = -c.imgTop / s, sw = c.w / s, sh = c.h / s;
  const inside = c.complete && sx >= -0.6 && sy >= -0.6 && sx + sw <= c.natW + 0.6 && sy + sh <= c.natH + 0.6;
  return { src: c.src, window: [sx, sy, sw, sh].map((v) => Math.round(v * 10) / 10), image: [c.natW, c.natH], inside };
});
check('C6', 'every crop window lies inside its source image and every image loads', c6.length > 0 && c6.every((c) => c.inside) && D.imgs.every((i) => i.ok), c6);

// C7 each "good to know" fact names its code file
// C7 (evidence lookup from candidate B): data-evidence must be a literal string of the file at REF.
const fileCache = {};
const showFile = (src) => {
  if (!(src in fileCache)) { try { fileCache[src] = execFileSync('git', ['-C', repo, 'show', `${ref}:${src}`], { encoding: 'utf8', maxBuffer: 1 << 24, stdio: ['ignore', 'pipe', 'ignore'] }); } catch { fileCache[src] = null; } }
  return fileCache[src];
};
const tipRows = D.tips.map((t) => {
  const named = Boolean(t.src && /\.[a-z]{1,4}$/i.test(t.src));
  const body = named ? showFile(t.src) : null;
  const found = Boolean(body !== null && t.evidence && body.includes(t.evidence));
  return { text: t.text.slice(0, 40), src: t.src, evidence: t.evidence, fileAtRef: body !== null, evidenceFound: found };
});
check('C7', `every "good to know" item has data-src (a repo file present at ${ref}) and data-evidence found literally in that file`,
  D.tips.length > 0 && tipRows.every((t) => t.fileAtRef && t.evidenceFound), tipRows);

// C9 placeholders
const leftovers = (html.match(/TODO|\{\{[^}]*\}\}/g) || []);
check('C9', 'no TODO or {{placeholder}} left in map.html', leftovers.length === 0, leftovers);

// C10 text fits its box (overflow check from candidate C)
check('C10', 'no text runs past its tips box, legend card, placeholder or panel', D.overflow.length === 0, D.overflow);

// C11 no credential-shaped strings in the map folder (pattern list from candidate B; values are never printed)
const credHits = [];
const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]));
for (const f of walk(dir)) if (/\.(json|html|md|txt|mjs|js|sh)$/.test(f)) {
  if (/ATATT[A-Za-z0-9_-]{10,}|JIRA_API_TOKEN\s*=\s*\S+|figd_[A-Za-z0-9_-]{10,}|password\s*[:=]\s*\S+|Authorization:\s*(Basic|Bearer)\s+\S+/i.test(fs.readFileSync(f, 'utf8'))) credHits.push(path.relative(dir, f));
}
check('C11', 'no token-shaped string in any text file of the map folder', credHits.length === 0, { files: credHits });

// provenance
const srcDir = path.join(dir, 'src');
const inputs = fs.existsSync(srcDir) ? fs.readdirSync(srcDir).sort().map((f) => { const b = fs.readFileSync(path.join(srcDir, f)); return { file: 'src/' + f, bytes: b.length, sha256: sha(b), usedByMap: D.imgs.some((i) => i.src === 'src/' + f) }; }) : [];

// C8 final copy
let final = null;
const slug = opt('final', null);
if (slug) {
  let n = '', k = 1;
  while (fs.existsSync(path.join(dir, `cms-${slug}-mapping-overlay-he${n}.png`))) n = '-' + ++k;
  final = path.join(dir, `cms-${slug}-mapping-overlay-he${n}.png`);
  fs.copyFileSync(pngFile, final);
  check('C8', 'final PNG is byte-identical to out/map__WxH.png', sha(fs.readFileSync(final)) === sha(marksBuf), { final, sha256: sha(marksBuf) });
}

const result = {
  ok: checks.every((c) => c.pass), dir, png: pngFile, pngSha256: sha(marksBuf), pngSize: [A.width, A.height], bodyHeight: D.bodyH, final,
  numbers: nums, inputs, checks,
  browser: { profile, port, stopped: !argv.includes('--keep-browser') },
  logLine: `- ${new Date().toISOString().slice(0, 10)} acf-docs render_check (profile ${profile}, port ${port}): rendered file:// ${mapFile} at ${W}x${H}, browser stopped. Outcome: ${checks.every((c) => c.pass) ? 'all checks passed' : 'failed ' + checks.filter((c) => !c.pass).map((c) => c.id).join(',')}.`,
};
if (opt('report')) fs.writeFileSync(opt('report'), JSON.stringify(result, null, 2));
if (logFile) fs.appendFileSync(logFile, '\n' + result.logLine + '\n');
console.log(JSON.stringify(result, null, 2));
process.exit(result.ok ? 0 : 12);
