// Usage (offline, no browser):
//   node scripts/align.js --image PNG (--cases cases.json | --rects rects.json [--origin x,y]) [--assert]
// Usage (live, one fresh tab):
//   node scripts/align.js --url URL --target CSS --part-a CSS --part-b CSS [--hover CSS] [--viewport 1280x800] [--profile NAME] [--port N]
//        [--out-dir DIR] [--name BASE] [--ready CSS | --wait-for CSS] [--timeout MS] [--pad PX] [--assert]
// Measures how far part A sits below (+) or above (-) part B, in whole or half pixels, from the INK of an unannotated scale-1 PNG:
// the asterisk of "*6853" against its digits, an icon against its label, a badge against its text.
//   offset = middle row of A's ink minus middle row of B's ink. Verdict PASS when |offset| <= 0.5 (the 50 % reading), else FAIL.
// Ink rule (frozen from the OND-84 v6 verify driver):
//   1. Background = most common luminance (steps of 4) in the box that holds both parts. Polarity does not matter (light or dark text).
//   2. contrast(pixel) = |luminance - background|. cmax = the larger of A's and B's strongest pixel contrast, so a faint part is judged
//      against the strongest ink on the page, not against itself.
//   3. A row is ink when some pixel of the part's x range has contrast >= f * cmax. The part's ink is the TALLEST run of consecutive ink rows
//      (an underline or a neighbouring line is a shorter run and is dropped; a tie takes the topmost run).
//   4. The sweep reads f = 30 %, 50 % and 70 %. The verdict uses 50 %. `stable` is true when all three readings give the same verdict.
//   5. -0 is reported as 0.
//   A case whose box border disagrees with the background carries `warnings`: ink that outvotes the background (ranges cut tight around
//   solid blocks) flips the polarity and the reading is then wrong.
// Ranges are half-open pixel ranges in the PNG: a:[x0,x1) is A's columns, b:[x0,x1) is B's, y:[y0,y1) is the band both share.
// Offline cases file: [{"name":"footer1","a":[x0,x1],"b":[x0,x1],"y":[y0,y1]}, ...] (several targets per image).
// Rects file (for an interact.js hover/drawer screenshot): [{"name":"drawer","a":[x,y,w,h],"b":[x,y,w,h]}] with rects in the PNG's pixels (the
// arrays an interact.js `eval` of getBoundingClientRect returns; {x,y,width,height} also works). --origin x,y is the page position of the PNG's
// top-left corner when the PNG is a crop. Ranges are the rects rounded outward; y is both rects' union plus --pad (default 2).
// Live mode takes one viewport screenshot (no overlay) after --hover (the pointer moves over that element first) or after scrolling --target
// into view, then measures from the rects of --part-a and --part-b. --port only checks that the profile's browser runs on that port.
// Output: one JSON object, same contract as the other scripts. --assert exits 6 (ASSERTION_FAILED) when any case is not PASS.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { PNG } from 'pngjs';
import { parseArgs, run, withBrowser, freshPage, gotoStable, freezeAnimations, parseViewport, slugFromUrl, ensureDir, fileInfo, profileOf, timeoutOf, waitForSelector, CliError, EXIT, DEFAULT_OUT } from './lib.js';

export const SWEEP = [0.3, 0.5, 0.7];
export const TOLERANCE = 0.5;

const lum = (png, x, y) => {
  const i = (png.width * y + x) << 2;
  return 0.299 * png.data[i] + 0.587 * png.data[i + 1] + 0.114 * png.data[i + 2];
};
/** -0 becomes 0 (and nothing else changes). */
export const norm = (v) => (v === 0 ? 0 : v);
export const fmt = (v) => (v === null ? null : `${v > 0 ? '+' : ''}${norm(v).toFixed(1)}`);

function groups(rows) {
  const g = [];
  for (const y of rows) {
    if (g.length && y === g[g.length - 1][g[g.length - 1].length - 1] + 1) g[g.length - 1].push(y);
    else g.push([y]);
  }
  return g;
}

const modeOf = (h) => [...h.entries()].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0];

/**
 * Most common luminance (steps of 4) in the box and the most common luminance on the box's one-pixel border ring
 * (the ranges are cut around the glyphs, so the ring is normally background).
 */
function backgroundOf(png, x0, x1, y0, y1) {
  const all = new Map();
  const ring = new Map();
  for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) {
    const k = Math.round(lum(png, x, y) / 4);
    all.set(k, (all.get(k) || 0) + 1);
    if (x === x0 || x === x1 - 1 || y === y0 || y === y1 - 1) ring.set(k, (ring.get(k) || 0) + 1);
  }
  return { bg: modeOf(all)[0] * 4, ringBg: modeOf(ring)[0] * 4 };
}

function contrastOf(png, x0, x1, y0, y1, bg) {
  let m = 0;
  for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) m = Math.max(m, Math.abs(lum(png, x, y) - bg));
  return m;
}

/** First and last row of the tallest run of ink rows, or null. */
function inkRows(png, x0, x1, y0, y1, bg, thr) {
  const rows = [];
  for (let y = y0; y < y1; y++) {
    for (let x = x0; x < x1; x++) {
      if (Math.abs(lum(png, x, y) - bg) >= thr) {
        rows.push(y);
        break;
      }
    }
  }
  const tallest = groups(rows).sort((p, q) => q.length - p.length)[0];
  return tallest ? [tallest[0], tallest[tallest.length - 1]] : null;
}

/** Measure one case on a decoded PNG. kase = {name, a:[x0,x1], b:[x0,x1], y:[y0,y1]}. Pure and deterministic. */
export function measureCase(png, kase) {
  const clamp = (v, hi) => Math.max(0, Math.min(hi, v));
  const rangeOf = (r, hi, what) => {
    if (!Array.isArray(r) || r.length !== 2 || !r.every(Number.isFinite)) throw new CliError('USAGE', `Case "${kase.name}": ${what} must be [start,end] numbers`, EXIT.USAGE);
    const lo = clamp(Math.floor(r[0]), hi);
    const up = clamp(Math.ceil(r[1]), hi);
    if (up <= lo) throw new CliError('USAGE', `Case "${kase.name}": ${what} ${JSON.stringify(r)} is empty inside the ${png.width}x${png.height} image`, EXIT.USAGE);
    return [lo, up];
  };
  const a = rangeOf(kase.a, png.width, 'a');
  const b = rangeOf(kase.b, png.width, 'b');
  const y = rangeOf(kase.y, png.height, 'y');
  const { bg, ringBg } = backgroundOf(png, Math.min(a[0], b[0]), Math.max(a[1], b[1]), y[0], y[1]);
  const cmax = Math.max(contrastOf(png, a[0], a[1], y[0], y[1], bg), contrastOf(png, b[0], b[1], y[0], y[1], bg));
  // Ink that fills most of the box (ranges cut tight around a solid block) can outvote the background and flip the polarity: say so.
  const warnings = [];
  if (Math.abs(ringBg - bg) >= 8) warnings.push(`the box border is luminance ${ringBg} but the background was read as ${bg}: the ink may be outvoting the background (ranges too tight around solid ink)`);
  const out = { name: kase.name, a, b, y, bg, cmax, ...(warnings.length ? { warnings } : {}) };
  if (cmax < 1) return { ...out, offset: null, offsetText: null, verdict: 'NO_INK', stable: false, sweep: SWEEP.map((f) => ({ pct: Math.round(f * 100), offset: null })) };
  const sweep = SWEEP.map((f) => {
    const ra = inkRows(png, a[0], a[1], y[0], y[1], bg, f * cmax);
    const rb = inkRows(png, b[0], b[1], y[0], y[1], bg, f * cmax);
    const pct = Math.round(f * 100);
    return ra && rb ? { pct, offset: norm((ra[0] + ra[1]) / 2 - (rb[0] + rb[1]) / 2), aRows: ra, bRows: rb } : { pct, offset: null, aRows: ra, bRows: rb };
  });
  const main = sweep.find((s) => s.pct === 50);
  const verdictOf = (s) => (s.offset === null ? 'NO_INK' : Math.abs(s.offset) <= TOLERANCE ? 'PASS' : 'FAIL');
  const verdict = verdictOf(main);
  return { ...out, offset: main.offset, offsetText: fmt(main.offset), verdict, stable: sweep.every((s) => verdictOf(s) === verdict), sweep };
}

export function measureImage(png, cases) {
  const results = cases.map((c) => measureCase(png, c));
  return { results, allPass: results.length > 0 && results.every((r) => r.verdict === 'PASS') };
}

// ---------------------------------------------------------------- inputs

function readJson(file, what) {
  let text;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch (e) {
    throw new CliError('FILE_NOT_FOUND', `Cannot read ${what} ${file}: ${e.message}`, EXIT.USAGE);
  }
  try {
    return JSON.parse(text);
  } catch (e) {
    throw new CliError('USAGE', `${what} ${file} is not valid JSON: ${e.message}`, EXIT.USAGE);
  }
}

function readPng(file) {
  let buf;
  try {
    buf = fs.readFileSync(file);
  } catch (e) {
    throw new CliError('FILE_NOT_FOUND', `Cannot read image ${file}: ${e.message}`, EXIT.USAGE);
  }
  try {
    return PNG.sync.read(buf);
  } catch (e) {
    throw new CliError('USAGE', `${file} is not a readable PNG: ${e.message}`, EXIT.USAGE);
  }
}

const rectArr = (r, what) => {
  const v = Array.isArray(r) ? r : r && typeof r === 'object' ? [r.x, r.y, r.width, r.height] : null;
  if (!v || v.length !== 4 || !v.every(Number.isFinite) || v[2] <= 0 || v[3] <= 0) throw new CliError('USAGE', `${what} must be [x,y,w,h] (positive size) or {x,y,width,height}`, EXIT.USAGE);
  return v;
};

/** Two DOM rects (PNG pixels) to a case: columns of each rect rounded outward, rows of both plus pad. */
export function caseFromRects(name, ra, rb, pad = 2) {
  const [ax, ay, aw, ah] = rectArr(ra, `${name}: a`);
  const [bx, by, bw, bh] = rectArr(rb, `${name}: b`);
  return { name, a: [Math.floor(ax), Math.ceil(ax + aw)], b: [Math.floor(bx), Math.ceil(bx + bw)], y: [Math.floor(Math.min(ay, by)) - pad, Math.ceil(Math.max(ay + ah, by + bh)) + pad] };
}

function casesFromFile(args, pad) {
  if (args.cases !== undefined) {
    const cases = readJson(args.cases, 'cases file');
    if (!Array.isArray(cases) || cases.length === 0) throw new CliError('USAGE', 'Cases file must be a non-empty array of {name, a, b, y}', EXIT.USAGE);
    cases.forEach((c, i) => {
      if (!c || typeof c.name !== 'string' || !c.name) throw new CliError('USAGE', `Case ${i} needs a "name" string`, EXIT.USAGE);
    });
    return cases;
  }
  const rects = readJson(args.rects, 'rects file');
  if (!Array.isArray(rects) || rects.length === 0) throw new CliError('USAGE', 'Rects file must be a non-empty array of {name, a, b}', EXIT.USAGE);
  let ox = 0;
  let oy = 0;
  if (args.origin !== undefined) {
    const m = /^(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)$/.exec(args.origin);
    if (!m) throw new CliError('USAGE', `--origin must be x,y (got "${args.origin}")`, EXIT.USAGE);
    [ox, oy] = [Number(m[1]), Number(m[2])];
  }
  const shift = (r, what) => {
    const [x, y, w, h] = rectArr(r, what);
    return [x - ox, y - oy, w, h];
  };
  return rects.map((r, i) => {
    if (!r || typeof r.name !== 'string' || !r.name) throw new CliError('USAGE', `Rect entry ${i} needs a "name" string`, EXIT.USAGE);
    return caseFromRects(r.name, shift(r.a, `${r.name}: a`), shift(r.b, `${r.name}: b`), pad);
  });
}

const padOf = (args) => {
  if (args.pad === undefined) return 2;
  if (!/^\d+$/.test(args.pad) || Number(args.pad) > 20) throw new CliError('USAGE', `--pad must be an integer from 0 to 20 (got "${args.pad}")`, EXIT.USAGE);
  return Number(args.pad);
};

const finish = (mode, image, res, args) => {
  const out = { mode, image, rule: { tolerance: TOLERANCE, sweepPct: SWEEP.map((f) => Math.round(f * 100)), verdictPct: 50, positive: 'part A lower than part B' }, ...res };
  if (args.assert && !res.allPass) throw new CliError('ASSERTION_FAILED', `${res.results.filter((r) => r.verdict !== 'PASS').length} of ${res.results.length} cases are not PASS`, EXIT.ASSERT, out);
  return out;
};

// ---------------------------------------------------------------- modes

function offline(args) {
  const png = readPng(args.image);
  const res = measureImage(png, casesFromFile(args, padOf(args)));
  return finish('offline', { path: path.resolve(args.image), width: png.width, height: png.height }, res, args);
}

/** Runs in the page: viewport rect of the first match, or null. The selector is data, nothing is evaluated from it. */
const rectOf = (sel) => {
  const el = document.querySelector(sel);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  return [r.x, r.y, r.width, r.height];
};

async function live(args) {
  for (const k of ['target', 'partA', 'partB']) if (args[k] === undefined || args[k] === '') throw new CliError('USAGE', `Live mode needs --${k === 'partA' ? 'part-a' : k === 'partB' ? 'part-b' : k}`, EXIT.USAGE);
  if (args.cases !== undefined || args.rects !== undefined) throw new CliError('USAGE', '--cases and --rects belong to the offline mode (--image)', EXIT.USAGE);
  if (args.ready !== undefined && args.waitFor !== undefined) throw new CliError('USAGE', 'Use either --ready or --wait-for, not both', EXIT.USAGE);
  const vp = parseViewport(args.viewport || '1280x800');
  const pad = padOf(args);
  const timeout = timeoutOf(args);
  const outDir = ensureDir(args.outDir || DEFAULT_OUT);
  const name = args.name || slugFromUrl(args.url);
  return withBrowser(profileOf(args), async (browser, status) => {
    if (args.port !== undefined && String(status.port) !== String(args.port)) {
      throw new CliError('PORT_MISMATCH', `Profile "${profileOf(args)}" runs on port ${status.port}, not ${args.port}. Drop --port or start the browser on that port.`, EXIT.BROWSER);
    }
    const page = await freshPage(browser, vp);
    try {
      await gotoStable(page, args.url, { timeout, waitFor: args.waitFor, ready: args.ready });
      await freezeAnimations(page);
      const target = await waitForSelector(page, args.target, timeout);
      if (args.hover !== undefined) {
        const h = await waitForSelector(page, args.hover, timeout, { visible: true });
        await h.hover();
      } else {
        await target.evaluate((e) => e.scrollIntoView({ block: 'center', inline: 'center' }));
      }
      await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
      const [ra, rb, rt] = [await page.evaluate(rectOf, args.partA), await page.evaluate(rectOf, args.partB), await page.evaluate(rectOf, args.target)];
      if (!ra) throw new CliError('ELEMENT_NOT_FOUND', `--part-a "${args.partA}" not found`, EXIT.ELEMENT, { selector: args.partA });
      if (!rb) throw new CliError('ELEMENT_NOT_FOUND', `--part-b "${args.partB}" not found`, EXIT.ELEMENT, { selector: args.partB });
      for (const [what, r] of [['part-a', ra], ['part-b', rb]]) {
        if (r[2] <= 0 || r[3] <= 0 || r[0] < 0 || r[1] < 0 || r[0] + r[2] > vp.width || r[1] + r[3] > vp.height) {
          throw new CliError('ELEMENT_NOT_FOUND', `--${what} is empty or outside the ${vp.width}x${vp.height} viewport (rect ${JSON.stringify(r)})`, EXIT.ELEMENT, { rect: r });
        }
      }
      const file = path.join(outDir, `${name}__${vp.width}x${vp.height}__align.png`);
      fs.writeFileSync(file, await page.screenshot());
      const png = readPng(file);
      const res = measureImage(png, [caseFromRects(args.hover !== undefined ? `${args.target} (hover)` : args.target, ra, rb, pad)]);
      return finish('live', { ...fileInfo(file), width: png.width, height: png.height }, { url: args.url, viewport: `${vp.width}x${vp.height}`, hover: args.hover || null, rects: { target: rt, a: ra, b: rb }, ...res }, args);
    } finally {
      await page.close();
    }
  });
}

const OFFLINE_ONLY = ['cases', 'rects', 'origin'];
const LIVE_ONLY = ['target', 'part-a', 'part-b', 'hover', 'viewport', 'profile', 'port', 'out-dir', 'name', 'ready', 'wait-for', 'timeout'];

async function main() {
  const args = parseArgs(process.argv.slice(2), {
    strings: ['image', 'cases', 'rects', 'origin', 'url', 'target', 'part-a', 'part-b', 'hover', 'viewport', 'profile', 'port', 'out-dir', 'name', 'ready', 'wait-for', 'timeout', 'pad'],
    booleans: ['assert'],
  });
  const camel = (s) => s.replace(/-([a-z])/g, (_, c) => c.toUpperCase());
  if (args.image !== undefined && args.url !== undefined) throw new CliError('USAGE', 'Use either --image (offline) or --url (live), not both', EXIT.USAGE);
  if (args.image !== undefined) {
    const stray = LIVE_ONLY.filter((k) => args[camel(k)] !== undefined);
    if (stray.length) throw new CliError('USAGE', `--${stray[0]} belongs to the live mode (--url)`, EXIT.USAGE);
    if ((args.cases === undefined) === (args.rects === undefined)) throw new CliError('USAGE', 'Offline mode needs exactly one of --cases FILE or --rects FILE', EXIT.USAGE);
    if (args.origin !== undefined && args.rects === undefined) throw new CliError('USAGE', '--origin goes with --rects', EXIT.USAGE);
    return offline(args);
  }
  if (args.url !== undefined) {
    const stray = OFFLINE_ONLY.filter((k) => args[camel(k)] !== undefined);
    if (stray.length) throw new CliError('USAGE', `--${stray[0]} belongs to the offline mode (--image)`, EXIT.USAGE);
    return live(args);
  }
  throw new CliError('USAGE', 'Pick a mode: --image PNG with --cases|--rects (offline) or --url with --target --part-a --part-b (live)', EXIT.USAGE);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) run(main);
