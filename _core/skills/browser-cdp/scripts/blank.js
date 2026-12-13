// Blank-capture guard shared by screenshot.js, interact.js and fixtures/test-blank-corpus.mjs (module, not a CLI).
// A capture is blank when the page HAS visible content (text, img, svg, canvas, video, form controls) but the pixels inside
// the content rectangles show no strokes and no contrast. An element with no content at all (a decorative colour block) is not blank.
// Two halves: probeDomContent (runs in the page, on the tight unannotated capture frame) and analyzePixels (decodes the PNG).
// Never uses whole-image dominant-colour share: a 97% dark footer with light text is a good capture.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { PNG } from 'pngjs';
import { ensureDir } from './lib.js';

export const EDGE_DELTA = 15; // max(|dR|, |dG|, |dB|) between adjacent pixels to count as a stroke edge
export const MIN_CH_RANGE = 20; // minimum max(R_range, G_range, B_range) across the scanned region
export const MIN_EDGES = 4; // minimum of min(hEdges, vEdges) across the scanned region
export const MAX_CONTENT_RECTS = 200;
const PAD = 2; // px added around each content rect for anti-aliasing

/** Runs in the page. Arguments arrive as data. Returns the visible content rectangles relative to the capture frame. */
function probeInPage(target, fullPage, maxRects) {
  const de = document.documentElement;
  const body = document.body || de;
  const root = target || body;
  let originX = 0;
  let originY = 0;
  let capW = window.innerWidth;
  let capH = window.innerHeight;
  if (target) {
    const t = target.getBoundingClientRect();
    originX = t.left;
    originY = t.top;
    capW = t.width;
    capH = t.height;
  } else if (fullPage) {
    originX = -window.scrollX;
    originY = -window.scrollY;
    capW = Math.max(de.scrollWidth, body.scrollWidth);
    capH = Math.max(de.scrollHeight, body.scrollHeight);
  }
  const isVisible = (el) => {
    const cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden' && parseFloat(cs.opacity || '1') > 0.05;
  };
  // Ancestors (up to the root) that clip their overflow also clip the content: visually hidden text must not count.
  const clipCache = new Map();
  const clipOf = (el) => {
    if (clipCache.has(el)) return clipCache.get(el);
    let c = null;
    for (let a = el; a && a !== root && a !== de; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (cs.overflowX !== 'visible' || cs.overflowY !== 'visible') {
        const r = a.getBoundingClientRect();
        c = c ? { l: Math.max(c.l, r.left), t: Math.max(c.t, r.top), r: Math.min(c.r, r.right), b: Math.min(c.b, r.bottom) } : { l: r.left, t: r.top, r: r.right, b: r.bottom };
      }
    }
    clipCache.set(el, c);
    return c;
  };
  const rects = [];
  let textCount = 0;
  let mediaCount = 0;
  const push = (r, clip) => {
    let l = r.left;
    let t = r.top;
    let rr = r.right;
    let b = r.bottom;
    if (clip) {
      l = Math.max(l, clip.l);
      t = Math.max(t, clip.t);
      rr = Math.min(rr, clip.r);
      b = Math.min(b, clip.b);
    }
    const x0 = Math.max(0, l - originX);
    const y0 = Math.max(0, t - originY);
    const x1 = Math.min(capW, rr - originX);
    const y1 = Math.min(capH, b - originY);
    if (x1 - x0 < 1 || y1 - y0 < 1) return null;
    return { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
  };
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.nodeValue || !node.nodeValue.trim()) continue;
    const el = node.parentElement;
    if (!el || !isVisible(el)) continue;
    const cs = getComputedStyle(el);
    if (parseFloat(cs.fontSize || '0') <= 0) continue;
    const m = /rgba\([^)]*,\s*([0-9.]+)\s*\)/.exec(cs.color || '');
    if (m && parseFloat(m[1]) <= 0.05) continue;
    const range = document.createRange();
    range.selectNodeContents(node);
    const clip = clipOf(el);
    for (const r of range.getClientRects()) {
      const p = push(r, clip);
      if (p) {
        rects.push(p);
        textCount++;
      }
    }
  }
  const SEL = 'img, svg, canvas, video, iframe, input, textarea, select, button';
  const media = [...(root.matches(SEL) ? [root] : []), ...root.querySelectorAll(SEL)];
  for (const el of media) {
    if (!isVisible(el)) continue;
    if (el.matches('img') && !(el.complete && el.naturalWidth > 0)) continue;
    const p = push(el.getBoundingClientRect(), el === root ? null : clipOf(el.parentElement || el));
    if (p && p.width >= 2 && p.height >= 2) {
      rects.push(p);
      mediaCount++;
    }
  }
  let contentRects = rects;
  if (rects.length > maxRects) contentRects = rects.slice(0, maxRects);
  if (contentRects.length === 0 && textCount + mediaCount > 0) contentRects = [{ x: 0, y: 0, width: capW, height: capH }];
  return {
    hasContent: textCount > 0 || mediaCount > 0,
    textCount,
    mediaCount,
    contentRectCount: contentRects.length,
    contentRects,
    targetRect: { x: Math.round(originX), y: Math.round(originY), width: Math.round(capW), height: Math.round(capH) },
  };
}

/** Half 1. targetHandle: the element being captured, or null for a viewport / full-page capture. */
export async function probeDomContent(page, targetHandle, { fullPage = false } = {}) {
  return page.evaluate(probeInPage, targetHandle || null, Boolean(fullPage), MAX_CONTENT_RECTS);
}

/** Half 2. contentRects (capture-relative) limits the scan; null scans the whole image. */
export function analyzePixels(pngBuffer, contentRects = null) {
  const png = PNG.sync.read(pngBuffer);
  const { width: w, height: h, data } = png;
  let region = 'full-image';
  let mask = null;
  if (Array.isArray(contentRects) && contentRects.length > 0) {
    mask = new Uint8Array(w * h);
    let any = false;
    for (const r of contentRects) {
      const x0 = Math.max(0, Math.floor(r.x) - PAD);
      const y0 = Math.max(0, Math.floor(r.y) - PAD);
      const x1 = Math.min(w, Math.ceil(r.x + r.width) + PAD);
      const y1 = Math.min(h, Math.ceil(r.y + r.height) + PAD);
      for (let y = y0; y < y1; y++) {
        for (let x = x0; x < x1; x++) {
          mask[y * w + x] = 1;
          any = true;
        }
      }
    }
    if (any) region = 'content-rects';
    else mask = null;
  }
  const inMask = (x, y) => mask === null || mask[y * w + x] === 1;
  let minR = 255, maxR = 0, minG = 255, maxG = 0, minB = 255, maxB = 0;
  let hEdges = 0;
  let vEdges = 0;
  let pixelsScanned = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      if (!inMask(x, y)) continue;
      pixelsScanned++;
      const i = (y * w + x) * 4;
      const R = data[i], G = data[i + 1], B = data[i + 2];
      if (R < minR) minR = R;
      if (R > maxR) maxR = R;
      if (G < minG) minG = G;
      if (G > maxG) maxG = G;
      if (B < minB) minB = B;
      if (B > maxB) maxB = B;
      if (x + 1 < w && inMask(x + 1, y)) {
        const j = i + 4;
        if (Math.max(Math.abs(R - data[j]), Math.abs(G - data[j + 1]), Math.abs(B - data[j + 2])) >= EDGE_DELTA) hEdges++;
      }
      if (y + 1 < h && inMask(x, y + 1)) {
        const j = i + w * 4;
        if (Math.max(Math.abs(R - data[j]), Math.abs(G - data[j + 1]), Math.abs(B - data[j + 2])) >= EDGE_DELTA) vEdges++;
      }
    }
  }
  const chRange = pixelsScanned ? Math.max(maxR - minR, maxG - minG, maxB - minB) : 0;
  return { region, pixelsScanned, chRange, hEdges, vEdges, minEdges: Math.min(hEdges, vEdges), image: { width: w, height: h } };
}

const summary = (dom) => (dom ? { hasContent: dom.hasContent, textCount: dom.textCount, mediaCount: dom.mediaCount, contentRectCount: dom.contentRectCount, targetRect: dom.targetRect } : null);

/** dom is the probeDomContent result, or null (offline corpus: pixels only, whole image). */
export function checkBlank(pngBuffer, dom = null) {
  if (dom && dom.hasContent === false) return { blank: false, reason: 'no-dom-content', dom: summary(dom), pixels: null };
  const pixels = analyzePixels(pngBuffer, dom ? dom.contentRects : null);
  const isBlank = pixels.chRange < MIN_CH_RANGE || pixels.minEdges < MIN_EDGES;
  if (isBlank) return { blank: true, reason: `low-contrast-or-no-strokes (chRange=${pixels.chRange}, minEdges=${pixels.minEdges})`, dom: summary(dom), pixels };
  return { blank: false, reason: 'ok', dom: summary(dom), pixels };
}

/** The query string can carry tokens: keep the page, drop the secrets. */
export function redactUrl(raw) {
  try {
    const u = new URL(raw);
    const hadQuery = Boolean(u.search);
    u.search = '';
    u.hash = '';
    u.username = '';
    u.password = '';
    return u.toString() + (hadQuery ? '?<redacted>' : '');
  } catch {
    return String(raw).split('?')[0].split('#')[0];
  }
}

export function blankStem(name, vpStr) {
  const safe = String(name).replace(/[^a-zA-Z0-9._-]/g, '-');
  return safe.endsWith(`__${vpStr}`) ? safe : `${safe}__${vpStr}`;
}

/** First prefix whose __try1 files do not exist yet (stem, stem-2, stem-3, ...). Try 1 and try 2 of one capture share it. */
export function allocateBlankPrefix(blankDir, stem) {
  const taken = (p) => fs.existsSync(path.join(blankDir, `${p}__try1.png`)) || fs.existsSync(path.join(blankDir, `${p}__try1.json`));
  if (!taken(stem)) return stem;
  for (let n = 2; ; n++) if (!taken(`${stem}-${n}`)) return `${stem}-${n}`;
}

/** Writes <outDir>/blank/<prefix>__try<N>.{png,json}. meta: script, maxTries, retakeMode, url, finalUrl, viewport, name, selector, fullPage, allowBlank?, check. */
export function saveBlankArtifact(outDir, prefix, tryNum, pngBuffer, meta) {
  const blankDir = ensureDir(path.join(outDir, 'blank'));
  const pngPath = path.join(blankDir, `${prefix}__try${tryNum}.png`);
  const jsonPath = path.join(blankDir, `${prefix}__try${tryNum}.json`);
  fs.writeFileSync(pngPath, pngBuffer);
  const { check } = meta;
  const trace = {
    script: meta.script,
    try: tryNum,
    maxTries: meta.maxTries ?? 2,
    retakeMode: meta.retakeMode,
    timestamp: new Date().toISOString(),
    url: redactUrl(meta.url),
    finalUrl: redactUrl(meta.finalUrl || meta.url),
    viewport: meta.viewport,
    name: meta.name,
    selector: meta.selector || null,
    fullPage: Boolean(meta.fullPage),
    png: pngPath,
    sha256: crypto.createHash('sha256').update(pngBuffer).digest('hex'),
    bytes: pngBuffer.length,
    image: { width: pngBuffer.readUInt32BE(16), height: pngBuffer.readUInt32BE(20) },
    dom: check.dom,
    pixels: check.pixels ? { region: check.pixels.region, pixelsScanned: check.pixels.pixelsScanned, chRange: check.pixels.chRange, hEdges: check.pixels.hEdges, vEdges: check.pixels.vEdges, minEdges: check.pixels.minEdges } : null,
    blank: check.blank,
    reason: check.reason,
  };
  fs.writeFileSync(jsonPath, JSON.stringify(trace, null, 2) + '\n');
  return { pngPath, jsonPath };
}
