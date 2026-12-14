// Non-destructive screenshot annotations for browser-cdp (module, not a CLI).
// Injects a temporary DOM/SVG overlay (#__bcdp-overlay) into the page, the caller captures, and the overlay is
// removed in a finally block right after the capture. No image library is involved.
// All text is written with textContent and all attributes with setAttribute (never innerHTML), and colors are
// validated against a strict pattern, so annotation input cannot inject markup or CSS into the page.
//
// Annotation schema (JSON array of objects, unknown keys and unknown types are USAGE errors):
//   {"type":"box",   "selector"?:css, "rect"?:{x,y,width,height}, "badge"?:number|string, "label"?:string, "color"?:string, "padding"?:number,
//                    "all"?:boolean, "measure"?:"height"|"width"|"size"|"top"|"bottom"}
//   {"type":"arrow", "from"?:{x,y}|css, "to":{x,y}|css, "label"?:string, "color"?:string}
//   {"type":"badge", "selector"?:css, "x"?:number, "y"?:number, "text":string|number, "position"?:"top-left"|"top-right"|"bottom-left"|"bottom-right", "color"?:string, "all"?:boolean}
//   {"type":"guide-y"|"guide-x", "selector":css, "all"?:boolean, "edge"?:"top"|"bottom"|"center" (guide-y) | "left"|"right"|"center" (guide-x), "label"?:string, "color"?:string}
// "all": true marks EVERY visible match of the selector (hidden and 0x0 elements are skipped) instead of the first one. In "label", "{n}" becomes the 1-based
// position of the element; a numeric "badge"/"text" counts up from its value. "measure" appends the element's rendered size or position to the label
// ("card 1 · h=934px"; top/bottom are document pixels) and is returned in the result. A guide is a dashed line at the chosen edge across the group
// (the parent's width for one element), with a pill showing the coordinate, or "Δ=24px" / "aligned (0px)" when several elements are compared.
// Every drawn label is forced to direction:ltr + unicode-bidi:isolate (and dir="ltr"), so "2-bullet card" is never reordered on an RTL page.
// A box needs "selector" or "rect"; a badge needs "selector" or both "x" and "y". When both are given, the selector wins.
//
// Coordinates you pass (rect, points, x/y) are in the capture frame:
//   viewport capture   -> viewport pixels (overlay is position:fixed)
//   fullPage capture   -> document pixels (overlay is position:absolute, scroll offset added to selector rects)
//   element capture    -> pixels relative to the top-left of the captured element (overlay clipped to the element)
// Selectors are always resolved against the whole document, so inside an element capture they only draw where
// they intersect the captured element. Badges and labels sit on outer corners and are clamped inside the frame.
//
// Context framing (opt-in, see computeContextClip and captureFramed below): the reviewer image is a clip of the page around the target
// (--context auto|N, --context-rect), the overlay is drawn in off-target mode (no drawn pixel inside the target rect rounded outward
// by 1 px; tiny or crowded targets get margin ticks plus an outward label), and a tight unannotated twin can be written next to it.
// Coordinates you pass keep the element-relative origin of a tight --selector capture. Without these options nothing here runs.
import fs from 'node:fs';
import path from 'node:path';
import { CliError, EXIT, ensureDir, fileInfo } from './lib.js';
import { probeDomContent, checkBlank } from './blank.js';

export const OVERLAY_ID = '__bcdp-overlay';

const KEYS = {
  box: ['type', 'selector', 'rect', 'badge', 'label', 'color', 'padding', 'all', 'measure'],
  arrow: ['type', 'from', 'to', 'label', 'color'],
  badge: ['type', 'selector', 'x', 'y', 'text', 'position', 'color', 'all'],
  'guide-y': ['type', 'selector', 'all', 'edge', 'label', 'color'],
  'guide-x': ['type', 'selector', 'all', 'edge', 'label', 'color'],
};
const POSITIONS = ['top-left', 'top-right', 'bottom-left', 'bottom-right'];
const MEASURES = ['height', 'width', 'size', 'top', 'bottom'];
const GUIDE_EDGES = { 'guide-y': ['top', 'bottom', 'center'], 'guide-x': ['left', 'right', 'center'] };
const COLOR_RE = /^(#[0-9a-fA-F]{3,8}|[a-zA-Z]{3,20}|(rgb|hsl)a?\(\s*[\d.\s,%/-]+\))$/;
const MAX_TEXT = 120;

const usage = (msg, details) => new CliError('USAGE', msg, EXIT.USAGE, details);
const isNum = (v) => typeof v === 'number' && Number.isFinite(v);
const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

function checkString(a, where, key, { required = false } = {}) {
  const v = a[key];
  if (v === undefined) {
    if (required) throw usage(`${where}: "${key}" is required`);
    return;
  }
  if (typeof v !== 'string' || v.length === 0 || v.length > MAX_TEXT) throw usage(`${where}: "${key}" must be a non-empty string of at most ${MAX_TEXT} characters`);
}

function checkText(a, where, key, { required = false } = {}) {
  const v = a[key];
  if (v === undefined) {
    if (required) throw usage(`${where}: "${key}" is required`);
    return;
  }
  if (!(typeof v === 'string' && v.length > 0 && v.length <= MAX_TEXT) && !isNum(v)) throw usage(`${where}: "${key}" must be a number or a non-empty string of at most ${MAX_TEXT} characters`);
}

function checkPoint(v, where, key) {
  if (typeof v === 'string') {
    if (v.length === 0) throw usage(`${where}: "${key}" selector must not be empty`);
    return;
  }
  if (!isObj(v) || !isNum(v.x) || !isNum(v.y) || Object.keys(v).some((k) => k !== 'x' && k !== 'y')) {
    throw usage(`${where}: "${key}" must be {x, y} (numbers) or a CSS selector string`);
  }
}

/** Validate a parsed annotations array. Returns the array unchanged. Throws CliError USAGE (exit 1). */
export function validateAnnotations(list, from = 'annotations') {
  if (!Array.isArray(list)) throw usage(`${from} must be a JSON array`);
  list.forEach((a, i) => {
    const where = `${from}[${i}]`;
    if (!isObj(a)) throw usage(`${where} must be an object`);
    if (!Object.prototype.hasOwnProperty.call(KEYS, a.type)) throw usage(`${where}: unknown type "${a.type}". Allowed: ${Object.keys(KEYS).join(', ')}`);
    const unknown = Object.keys(a).filter((k) => !KEYS[a.type].includes(k));
    if (unknown.length) throw usage(`${where}: unknown key(s) ${unknown.map((k) => `"${k}"`).join(', ')} for type "${a.type}"`, { allowed: KEYS[a.type] });
    if (a.color !== undefined && (typeof a.color !== 'string' || !COLOR_RE.test(a.color))) throw usage(`${where}: "color" must be a hex, named, rgb() or hsl() color`);
    if (a.selector !== undefined) checkString(a, where, 'selector');
    if (a.all !== undefined) {
      if (typeof a.all !== 'boolean') throw usage(`${where}: "all" must be true or false`);
      if (a.all && a.selector === undefined) throw usage(`${where}: "all": true needs "selector"`);
    }
    if (a.type === 'box') {
      if (a.selector === undefined && a.rect === undefined) throw usage(`${where}: box needs "selector" or "rect"`);
      if (a.measure !== undefined) {
        if (!MEASURES.includes(a.measure)) throw usage(`${where}: "measure" must be one of ${MEASURES.join(', ')}`);
        if (a.selector === undefined) throw usage(`${where}: "measure" needs "selector"`);
      }
      if (a.rect !== undefined) {
        const r = a.rect;
        if (!isObj(r) || !['x', 'y', 'width', 'height'].every((k) => isNum(r[k])) || Object.keys(r).some((k) => !['x', 'y', 'width', 'height'].includes(k)) || r.width <= 0 || r.height <= 0) {
          throw usage(`${where}: "rect" must be {x, y, width, height} with positive width and height`);
        }
      }
      checkText(a, where, 'badge');
      checkString(a, where, 'label');
      if (a.padding !== undefined && (!isNum(a.padding) || a.padding < 0 || a.padding > 200)) throw usage(`${where}: "padding" must be a number between 0 and 200`);
    } else if (a.type === 'arrow') {
      if (a.to === undefined) throw usage(`${where}: arrow needs "to"`);
      checkPoint(a.to, where, 'to');
      if (a.from !== undefined) checkPoint(a.from, where, 'from');
      checkString(a, where, 'label');
    } else if (a.type === 'guide-y' || a.type === 'guide-x') {
      if (a.selector === undefined) throw usage(`${where}: ${a.type} needs "selector"`);
      if (a.edge !== undefined && !GUIDE_EDGES[a.type].includes(a.edge)) throw usage(`${where}: "edge" of ${a.type} must be one of ${GUIDE_EDGES[a.type].join(', ')}`);
      checkString(a, where, 'label');
    } else {
      checkText(a, where, 'text', { required: true });
      if (a.selector === undefined && !(isNum(a.x) && isNum(a.y))) throw usage(`${where}: badge needs "selector" or both "x" and "y"`);
      if (a.x !== undefined && !isNum(a.x)) throw usage(`${where}: "x" must be a number`);
      if (a.y !== undefined && !isNum(a.y)) throw usage(`${where}: "y" must be a number`);
      if (a.position !== undefined && !POSITIONS.includes(a.position)) throw usage(`${where}: "position" must be one of ${POSITIONS.join(', ')}`);
    }
  });
  return list;
}

/** Parse annotation JSON text. Bad JSON, non-array, unknown type or bad field -> CliError USAGE (exit 1). */
export function parseAnnotations(raw, from = 'annotations') {
  let list;
  try {
    list = JSON.parse(raw);
  } catch (e) {
    throw usage(`${from} is not valid JSON: ${e.message}`);
  }
  return validateAnnotations(list, from);
}

/** From parsed CLI args (--annotations / --annotations-file). Returns [] when neither is given. */
export function loadAnnotations(args) {
  if (args.annotations !== undefined && args.annotationsFile !== undefined) {
    throw usage('Use either --annotations or --annotations-file, not both');
  }
  if (args.annotations !== undefined) return parseAnnotations(args.annotations, '--annotations');
  if (args.annotationsFile !== undefined) {
    let raw;
    try {
      raw = fs.readFileSync(args.annotationsFile, 'utf8');
    } catch {
      throw new CliError('FILE_NOT_FOUND', `Annotations file not readable: ${args.annotationsFile}`, EXIT.USAGE);
    }
    return parseAnnotations(raw, '--annotations-file');
  }
  return [];
}

// ---------------------------------------------------------------- framing options (screenshot.js, shots.js, interact.js)

export const CONTEXT_MIN_DEFAULT = 32;
export const CONTEXT_MAX_DEFAULT = 160;
const intText = (v) => (typeof v === 'string' && /^-?\d+$/.test(v.trim()) ? Number(v) : v);

function checkInt(v, lo, hi, where, name) {
  const n = intText(v);
  if (!Number.isInteger(n) || n < lo || n > hi) throw usage(`${where}: "${name}" must be an integer from ${lo} to ${hi}`);
  return n;
}

/** "auto" or an integer 1..600. CLI values arrive as strings. */
export function parseContext(v, where = '--context') {
  if (v === 'auto') return 'auto';
  return checkInt(v, 1, 600, where, 'context');
}

export function checkRect(r, where) {
  if (!isObj(r) || !['x', 'y', 'width', 'height'].every((k) => isNum(r[k])) || Object.keys(r).some((k) => !['x', 'y', 'width', 'height'].includes(k)) || r.x < 0 || r.y < 0 || r.width <= 0 || r.height <= 0) {
    throw usage(`${where}: must be {x, y, width, height} with x >= 0, y >= 0, width > 0, height > 0`);
  }
  return { x: r.x, y: r.y, width: r.width, height: r.height };
}

/** "x,y,w,h" (document pixels) from --context-rect. */
export function parseRectText(text, where = '--context-rect') {
  const parts = String(text).split(',').map((p) => p.trim());
  const nums = parts.map((p) => (p === '' ? NaN : Number(p)));
  if (parts.length !== 4 || nums.some((n) => !Number.isFinite(n))) throw usage(`${where} must be four numbers x,y,w,h`);
  return checkRect({ x: nums[0], y: nums[1], width: nums[2], height: nums[3] }, where);
}

/**
 * Validate the framing keys of one object (a --shots entry, an interact.js step, or the CLI flags in camelCase).
 * `defaults` carries the CLI-level context / contextMin / contextMax. Returns only the keys that are set; {} means the pre-W8 code path.
 */
export function validateFraming(o, where, { defaults = {}, hasSelector = o.selector !== undefined, fullPage = Boolean(o.fullPage) } = {}) {
  const out = {};
  if (o.context !== undefined) {
    if (!hasSelector) throw usage(`${where}: "context" needs a selector`);
    if (fullPage) throw usage(`${where}: "context" cannot be combined with fullPage`);
    if (o.contextRect !== undefined) throw usage(`${where}: use either "context" or "contextRect", not both`);
    out.context = parseContext(o.context, `${where}: "context"`);
  }
  if (o.contextRect !== undefined) {
    if (fullPage) throw usage(`${where}: "contextRect" cannot be combined with fullPage`);
    out.contextRect = checkRect(o.contextRect, `${where}: "contextRect"`);
  }
  const effective = out.context !== undefined ? out.context : o.contextRect === undefined && hasSelector && !fullPage ? defaults.context : undefined;
  if (o.contextMin !== undefined || o.contextMax !== undefined) {
    if (effective === undefined && defaults.context === undefined) throw usage(`${where}: "contextMin" and "contextMax" need "context"`);
  }
  if (o.contextMin !== undefined) out.contextMin = checkInt(o.contextMin, 28, 400, where, 'contextMin');
  const min = out.contextMin !== undefined ? out.contextMin : defaults.contextMin !== undefined ? defaults.contextMin : CONTEXT_MIN_DEFAULT;
  if (o.contextMax !== undefined) out.contextMax = checkInt(o.contextMax, min, 600, where, 'contextMax');
  else if (effective !== undefined && defaults.contextMax !== undefined && defaults.contextMax < min) throw usage(`${where}: contextMax ${defaults.contextMax} is below contextMin ${min}`);
  if (o.twinOut !== undefined) {
    if (typeof o.twinOut !== 'string' || o.twinOut.trim() === '') throw usage(`${where}: "twinOut" must be a non-empty string`);
    out.twinOut = o.twinOut;
  }
  if (effective !== undefined && out.context === undefined) out.context = effective;
  if (out.context !== undefined) {
    if (out.contextMin === undefined && defaults.contextMin !== undefined) out.contextMin = defaults.contextMin;
    if (out.contextMax === undefined && defaults.contextMax !== undefined) out.contextMax = defaults.contextMax;
  }
  return out;
}

/** Framing flags of screenshot.js (--context, --context-min, --context-max, --context-rect, --twin-out). {} when none is given. */
export function framingFromArgs(args, { shotsMode = false } = {}) {
  const has = ['context', 'contextMin', 'contextMax', 'contextRect', 'twinOut'].some((k) => args[k] !== undefined);
  if (!has) return {};
  if (args.contextRect !== undefined) {
    if (shotsMode) throw usage('--context-rect cannot be used with --shots; set "contextRect" on each shot');
    if (args.context !== undefined) throw usage('Use either --context or --context-rect, not both');
    if (args.fullPage) throw usage('--context-rect cannot be combined with --full-page');
  }
  const out = {};
  if (args.context !== undefined) {
    out.context = parseContext(args.context);
    if (!shotsMode && args.fullPage) throw usage('--context cannot be combined with --full-page');
    if (!shotsMode && !args.selector) throw usage('--context needs --selector');
  }
  if (args.contextMin !== undefined) {
    if (!shotsMode && args.context === undefined) throw usage('--context-min needs --context');
    out.contextMin = checkInt(args.contextMin, 28, 400, '--context-min', 'context-min');
  }
  if (args.contextMax !== undefined) {
    if (!shotsMode && args.context === undefined) throw usage('--context-max needs --context');
    const min = out.contextMin !== undefined ? out.contextMin : CONTEXT_MIN_DEFAULT;
    out.contextMax = checkInt(args.contextMax, min, 600, '--context-max', 'context-max');
  }
  if (args.contextRect !== undefined) out.contextRect = parseRectText(args.contextRect);
  if (args.twinOut !== undefined) {
    if (typeof args.twinOut !== 'string' || args.twinOut.trim() === '') throw usage('--twin-out must be a directory path');
    out.twinOut = args.twinOut;
  }
  return out;
}

// ---------------------------------------------------------------- context clip

// Runs in the page. Returns the document-pixel clip around the target, the target rect, per-side margins and clamp flags.
function contextClipInPage(el, o) {
  const de = document.documentElement;
  const docW = Math.max(de.scrollWidth, document.body ? document.body.scrollWidth : 0, window.innerWidth);
  const docH = Math.max(de.scrollHeight, document.body ? document.body.scrollHeight : 0, window.innerHeight);
  const sx = window.scrollX;
  const sy = window.scrollY;
  let tx = 0;
  let ty = 0;
  let tw = 0;
  let th = 0;
  if (el) {
    const t = el.getBoundingClientRect();
    tx = t.left + sx;
    ty = t.top + sy;
    tw = t.width;
    th = t.height;
  }
  const clampN = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  let x0;
  let y0;
  let x1;
  let y1;
  let source;
  if (o.contextRect) {
    const r = o.contextRect;
    source = 'rect';
    x0 = Math.floor(r.x);
    y0 = Math.floor(r.y);
    x1 = Math.ceil(r.x + r.width);
    y1 = Math.ceil(r.y + r.height);
  } else if (o.context !== 'auto') {
    const n = Number(o.context);
    source = 'fixed';
    x0 = Math.floor(tx - n);
    y0 = Math.floor(ty - n);
    x1 = Math.ceil(tx + tw + n);
    y1 = Math.ceil(ty + th + n);
  } else {
    source = 'auto';
    const minM = o.contextMin ?? 32;
    const maxM = o.contextMax ?? 160;
    const SEMANTIC = 'section, article, header, footer, main, aside, form, nav, li, tr, [role="region"], [role="dialog"]';
    let parent = null;
    for (let p = el.parentElement; p && p !== document.body && p !== de; p = p.parentElement) {
      const disp = getComputedStyle(p).display;
      if (disp === 'inline' || disp === 'contents') continue;
      const pr = p.getBoundingClientRect();
      const exceedW = pr.width - tw;
      const exceedH = pr.height - th;
      const larger = exceedW > 0.5 || exceedH > 0.5;
      if (!larger) continue;
      if (p.matches(SEMANTIC) || exceedW >= minM || exceedH >= minM) {
        parent = pr;
        break;
      }
    }
    let dL = minM;
    let dR = minM;
    let dT = minM;
    let dB = minM;
    if (parent) {
      dL = clampN(tx - (parent.left + sx), minM, maxM);
      dR = clampN(parent.right + sx - (tx + tw), minM, maxM);
      dT = clampN(ty - (parent.top + sy), minM, maxM);
      dB = clampN(parent.bottom + sy - (ty + th), minM, maxM);
    }
    x0 = Math.floor(tx - dL);
    y0 = Math.floor(ty - dT);
    x1 = Math.ceil(tx + tw + dR);
    y1 = Math.ceil(ty + th + dB);
  }
  const clamped = { top: y0 < 0, right: x1 > docW, bottom: y1 > docH, left: x0 < 0 };
  const cx0 = Math.max(0, Math.min(docW - 1, x0));
  const cy0 = Math.max(0, Math.min(docH - 1, y0));
  const cx1 = Math.max(cx0 + 1, Math.min(docW, x1));
  const cy1 = Math.max(cy0 + 1, Math.min(docH, y1));
  const round = (v) => Math.round(v * 10) / 10;
  return {
    clip: { x: cx0, y: cy0, width: cx1 - cx0, height: cy1 - cy0 },
    target: el ? { x: round(tx), y: round(ty), width: round(tw), height: round(th) } : null,
    margins: el ? { top: round(ty - cy0), right: round(cx1 - (tx + tw)), bottom: round(cy1 - (ty + th)), left: round(tx - cx0) } : null,
    clamped,
    source,
  };
}

/**
 * Document-pixel clip for the reviewer image. opts: { context: 'auto'|N, contextMin, contextMax, contextRect }.
 * contextRect wins and is replayed as given (rounded outward to whole pixels, clamped to the document).
 */
export async function computeContextClip(page, targetHandle, opts) {
  return page.evaluate(contextClipInPage, targetHandle || null, {
    context: opts.context,
    contextMin: opts.contextMin,
    contextMax: opts.contextMax,
    contextRect: opts.contextRect || null,
  });
}

/** Rebase a full-page DOM probe onto a clip, so the blank check of a --context-rect without --selector looks at the clip area. */
function rebaseProbe(dom, clip) {
  const rects = [];
  for (const r of dom.contentRects) {
    const x0 = Math.max(0, r.x - clip.x);
    const y0 = Math.max(0, r.y - clip.y);
    const x1 = Math.min(clip.width, r.x + r.width - clip.x);
    const y1 = Math.min(clip.height, r.y + r.height - clip.y);
    if (x1 - x0 >= 1 && y1 - y0 >= 1) rects.push({ x: x0, y: y0, width: x1 - x0, height: y1 - y0 });
  }
  return { ...dom, hasContent: rects.length > 0, contentRectCount: rects.length, contentRects: rects, targetRect: { x: clip.x, y: clip.y, width: clip.width, height: clip.height } };
}

const pngSizeOf = (file) => {
  const b = fs.readFileSync(file);
  return { width: b.readUInt32BE(16), height: b.readUInt32BE(20) };
};

/**
 * One capture with framing and/or a twin (the W8 loop shared by screenshot.js and interact.js). `el` is the resolved target or null.
 * shot: { annotations, allowBlank?, fullPage?, context?, contextMin?, contextMax?, contextRect? }.
 * Order: settle scroll, tight unannotated capture + blank check (never on the context crop), write the twin, compute the clip,
 * then the reviewer image (clip + overlay in off-target mode). Returns { blank: true, rawBuf, check } (nothing written for `file`)
 * or { blank: false, applied, capture?, twin? }.
 */
export async function captureFramed(page, el, shot, file, twinFile) {
  const withNotes = shot.annotations.length > 0;
  const hasFraming = Boolean(shot.context || shot.contextRect);
  const fullPage = Boolean(shot.fullPage);
  if (el && (withNotes || hasFraming)) {
    await el.evaluate((e) => e.scrollIntoView({ block: 'center', inline: 'center' }));
    await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  }
  let ctx = null;
  if (hasFraming && !el) ctx = await computeContextClip(page, null, shot);
  const tight = async () => Buffer.from(await (el ? el.screenshot() : ctx ? page.screenshot({ clip: ctx.clip, captureBeyondViewport: true }) : page.screenshot({ fullPage })));
  let rawBuf = null;
  if (!shot.allowBlank) {
    let dom;
    if (el) dom = await probeDomContent(page, el, { fullPage: false });
    else if (ctx) dom = rebaseProbe(await probeDomContent(page, null, { fullPage: true }), ctx.clip);
    else dom = await probeDomContent(page, null, { fullPage });
    rawBuf = await tight();
    const check = checkBlank(rawBuf, dom);
    if (check.blank) {
      fs.rmSync(file, { force: true });
      return { blank: true, rawBuf, check };
    }
  } else if (twinFile) {
    rawBuf = await tight();
  }
  let twin;
  if (twinFile) {
    ensureDir(path.dirname(twinFile));
    fs.writeFileSync(twinFile, rawBuf);
    twin = { ...fileInfo(twinFile), image: pngSizeOf(twinFile) };
  }
  if (!hasFraming) {
    const r = await withAnnotations(page, shot.annotations, el ? { target: el } : { fullPage }, () => (el ? el.screenshot({ path: file }) : page.screenshot({ path: file, fullPage })));
    return { blank: false, applied: r.annotations, twin };
  }
  if (!ctx) ctx = await computeContextClip(page, el, shot);
  const r = await withAnnotations(page, shot.annotations, { target: el, contextClip: ctx.clip, offTarget: true }, () => page.screenshot({ path: file, clip: ctx.clip, captureBeyondViewport: true }));
  return { blank: false, applied: r.annotations, capture: ctx, twin };
}

/** Remove the overlay if present. Safe to call at any time. */
export async function removeOverlay(page) {
  await page.evaluate((id) => {
    document.querySelectorAll(`#${id}`).forEach((n) => n.remove());
  }, OVERLAY_ID);
}

/**
 * Draw the overlay. The frame is 'clip' when `contextClip` is given (document pixels, off-target drawing rules when `offTarget`),
 * 'element' when `target` (an ElementHandle) is given, 'document' for fullPage, otherwise 'viewport'.
 * Returns the per-annotation results array.
 */
export async function applyAnnotations(page, annotations, { fullPage = false, target = null, contextClip = null, offTarget = false } = {}) {
  const frame = contextClip ? 'clip' : target ? 'element' : fullPage ? 'document' : 'viewport';
  return page.evaluate(drawOverlay, annotations, frame, OVERLAY_ID, target, contextClip ? { clip: contextClip, offTarget } : null);
}

/**
 * Apply annotations, run capture(), and always remove the overlay right after capture.
 * Returns { value, annotations } where annotations is the results array, or undefined when none were requested
 * (the page is then not touched at all).
 */
export async function withAnnotations(page, annotations, { fullPage = false, target = null, contextClip = null, offTarget = false } = {}, capture) {
  if (!annotations || annotations.length === 0) return { value: await capture(), annotations: undefined };
  let results;
  try {
    results = await applyAnnotations(page, annotations, { fullPage, target, contextClip, offTarget });
    const value = await capture();
    return { value, annotations: results };
  } finally {
    await removeOverlay(page).catch(() => {});
  }
}

// Runs inside the page. Must be self-contained (no outer references).
function drawOverlay(annotations, frameKind, overlayId, target, framing) {
  const NS = 'http://www.w3.org/2000/svg';
  const DEFAULT = '#ff2d55';
  const FONT = '600 12px/1 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif';
  const R = 11; // badge radius
  const MARGIN = 2;
  // `all: initial` does NOT reset direction or unicode-bidi, so on an RTL page every label would inherit rtl and "2-bullet card" would come out
  // as "bullet card-2". Force ltr + isolate on the container, the svg and every text element.
  const BIDI = 'direction:ltr;unicode-bidi:isolate';

  document.querySelectorAll(`#${overlayId}`).forEach((n) => n.remove());

  const sx = window.scrollX;
  const sy = window.scrollY;
  const de = document.documentElement;
  let origin = { x: 0, y: 0 };
  let W;
  let H;
  let toLocal;
  let shift = null; // clip frame: element-relative user coordinates -> frame coordinates
  if (frameKind === 'clip') {
    origin = { x: framing.clip.x, y: framing.clip.y };
    W = framing.clip.width;
    H = framing.clip.height;
    toLocal = (r) => ({ x: r.left + sx - origin.x, y: r.top + sy - origin.y, width: r.width, height: r.height });
    if (target) {
      const t = target.getBoundingClientRect();
      shift = { x: t.left + sx - origin.x, y: t.top + sy - origin.y };
    }
  } else if (frameKind === 'viewport') {
    W = window.innerWidth;
    H = window.innerHeight;
    toLocal = (r) => ({ x: r.left, y: r.top, width: r.width, height: r.height });
  } else if (frameKind === 'document') {
    W = Math.max(de.scrollWidth, document.body ? document.body.scrollWidth : 0);
    H = Math.max(de.scrollHeight, document.body ? document.body.scrollHeight : 0);
    toLocal = (r) => ({ x: r.left + sx, y: r.top + sy, width: r.width, height: r.height });
  } else {
    const t = target.getBoundingClientRect();
    origin = { x: t.left + sx, y: t.top + sy };
    W = t.width;
    H = t.height;
    toLocal = (r) => ({ x: r.left + sx - origin.x, y: r.top + sy - origin.y, width: r.width, height: r.height });
  }

  const box = document.createElement('div');
  box.id = overlayId;
  box.setAttribute('aria-hidden', 'true');
  box.setAttribute('dir', 'ltr');
  const fixed = frameKind === 'viewport';
  const css = {
    all: 'initial',
    position: fixed ? 'fixed' : 'absolute',
    left: `${fixed ? 0 : origin.x}px`,
    top: `${fixed ? 0 : origin.y}px`,
    width: `${W}px`,
    height: `${H}px`,
    margin: '0',
    padding: '0',
    border: '0',
    overflow: 'hidden',
    'pointer-events': 'none',
    'z-index': '2147483647',
    display: 'block',
    contain: 'strict',
    direction: 'ltr',
    'unicode-bidi': 'isolate',
  };
  for (const [k, v] of Object.entries(css)) box.style.setProperty(k, v, 'important');
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('width', String(W));
  svg.setAttribute('height', String(H));
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('dir', 'ltr');
  svg.style.cssText = `display:block;position:absolute;left:0;top:0;pointer-events:none;overflow:hidden;${BIDI}`;
  box.appendChild(svg);
  de.appendChild(box);
  if (!fixed) {
    // Correct for positioned ancestors (html { position: relative } and similar).
    const b = box.getBoundingClientRect();
    const dx = origin.x - sx - b.left;
    const dy = origin.y - sy - b.top;
    if (Math.abs(dx) > 0.5) box.style.setProperty('left', `${origin.x + dx}px`, 'important');
    if (Math.abs(dy) > 0.5) box.style.setProperty('top', `${origin.y + dy}px`, 'important');
  }

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi < lo ? lo : hi, v));
  const round = (v) => Math.round(v * 10) / 10;
  const rr = (r) => ({ x: round(r.x), y: round(r.y), width: round(r.width), height: round(r.height) });

  const host = { cur: svg }; // off-target mode draws each annotation into its own <g>
  const el = (name, attrs, parent = host.cur) => {
    const n = document.createElementNS(NS, name);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
    if (name === 'text') {
      n.setAttribute('dir', 'ltr');
      n.setAttribute('direction', 'ltr');
      n.setAttribute('unicode-bidi', 'isolate');
      n.style.cssText = `${n.getAttribute('style') || ''};${BIDI}`;
    }
    parent.appendChild(n);
    return n;
  };

  const measure = (text) => {
    const t = el('text', { x: 0, y: 0, style: `font:${FONT}`, visibility: 'hidden' });
    t.textContent = text;
    const w = t.getBBox().width;
    t.remove();
    return w;
  };

  // Pill (rounded rect + text) whose top-left is (x, y), clamped to the frame. Returns its rect.
  const pill = (text, x, y, color, minWidth = 0) => {
    const s = String(text);
    const w = Math.max(minWidth, Math.ceil(measure(s)) + 12);
    const h = 20;
    const px = clamp(x, MARGIN, W - w - MARGIN);
    const py = clamp(y, MARGIN, H - h - MARGIN);
    el('rect', { x: px, y: py, width: w, height: h, rx: h / 2, fill: color, stroke: '#ffffff', 'stroke-width': 1.5 });
    const t = el('text', { x: px + w / 2, y: py + h / 2, 'text-anchor': 'middle', 'dominant-baseline': 'central', fill: '#ffffff', style: `font:${FONT}` });
    t.textContent = s;
    return { x: px, y: py, width: w, height: h };
  };

  // Badge centered on (cx, cy), clamped so the whole badge stays inside the frame.
  const badge = (text, cx, cy, color) => {
    const s = String(text);
    const w = Math.max(2 * R, Math.ceil(measure(s)) + 12);
    return pill(s, cx - w / 2, cy - R, color, 2 * R);
  };

  const corner = (r, position) => {
    const left = position.endsWith('left');
    const top = position.startsWith('top');
    return { x: left ? r.x : r.x + r.width, y: top ? r.y : r.y + r.height };
  };

  // `known` is an element already resolved by an `all: true` expansion (then the selector is not queried again).
  const find = (selector, known) => {
    let node = known;
    if (!node) {
      try {
        node = document.querySelector(selector);
      } catch {
        return { error: `invalid selector: ${selector}` };
      }
    }
    if (!node) return { error: `selector not found: ${selector}` };
    const r = toLocal(node.getBoundingClientRect());
    if (r.width <= 0 && r.height <= 0) return { error: `selector matches a zero-size element: ${selector}` };
    return { rect: r, node };
  };

  // ---------------------------------------------------------------- multi-element helpers (all: true, measure, guides)
  const rnd = (v) => Math.round(v);
  const fmtN = (v, n) => (typeof v === 'string' ? v.split('{n}').join(String(n)) : v);
  const isVisible = (n) => {
    const r = n.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    const cs = getComputedStyle(n);
    return cs.display !== 'none' && cs.visibility !== 'hidden';
  };
  // Elements an annotation targets: every visible match (all: true) or the first match (legacy, zero-size is reported later by find()).
  const resolveNodes = (selector, all) => {
    let list;
    try {
      list = all ? Array.from(document.querySelectorAll(selector)) : [document.querySelector(selector)].filter(Boolean);
    } catch {
      return { error: `invalid selector: ${selector}` };
    }
    if (!list.length) return { error: `selector not found: ${selector}` };
    if (!all) return { nodes: list };
    const vis = list.filter(isVisible);
    if (!vis.length) return { error: `selector matches no visible element: ${selector}` };
    return { nodes: vis, total: list.length };
  };
  // Rendered size/position of an element in whole px. top/bottom are document pixels (viewport top + scroll offset), so they do not depend on the scroll.
  const measureNode = (node, kind) => {
    const r = node.getBoundingClientRect();
    const values = { height: rnd(r.height), width: rnd(r.width), top: rnd(r.top + sy), bottom: rnd(r.bottom + sy) };
    if (kind === 'height') return { values: { height: values.height }, text: `h=${values.height}px` };
    if (kind === 'width') return { values: { width: values.width }, text: `w=${values.width}px` };
    if (kind === 'size') return { values: { width: values.width, height: values.height }, text: `${values.width}×${values.height}px` };
    if (kind === 'top') return { values: { top: values.top }, text: `top=${values.top}px` };
    return { values: { bottom: values.bottom }, text: `bottom=${values.bottom}px` };
  };
  // Records the measured values on the result and builds the label text shown on the box ("card 1 · h=934px").
  const noteMeasure = (a, res, node) => {
    const m = measureNode(node, a.measure);
    res.measured = m.values;
    res.label = [a.label, m.text].filter((t) => t !== undefined).join(' · ');
  };
  const unionRect = (rects) => {
    const x0 = Math.min(...rects.map((r) => r.x));
    const y0 = Math.min(...rects.map((r) => r.y));
    const x1 = Math.max(...rects.map((r) => r.x + r.width));
    const y1 = Math.max(...rects.map((r) => r.y + r.height));
    return { x: x0, y: y0, width: x1 - x0, height: y1 - y0 };
  };

  // One entry per annotation: { a, nodes?, error? }. An `all` box/badge or a guide carries its resolved elements; the rest is untouched.
  const plan = annotations.map((a) => {
    if ((a.type === 'box' || a.type === 'badge') && a.all && a.selector !== undefined) return { a, ...resolveNodes(a.selector, true) };
    if (a.type === 'guide-y' || a.type === 'guide-x') return { a, ...resolveNodes(a.selector, Boolean(a.all)) };
    return { a };
  });

  const intersects = (r) => r.x < W && r.y < H && r.x + r.width > 0 && r.y + r.height > 0;

  // Point on the boundary of rect r along the line from its center toward p.
  const edgePoint = (r, p) => {
    const cx = r.x + r.width / 2;
    const cy = r.y + r.height / 2;
    const dx = p.x - cx;
    const dy = p.y - cy;
    if (dx === 0 && dy === 0) return { x: cx, y: cy };
    const k = Math.min(dx !== 0 ? r.width / 2 / Math.abs(dx) : Infinity, dy !== 0 ? r.height / 2 / Math.abs(dy) : Infinity);
    return { x: cx + dx * k, y: cy + dy * k };
  };
  const center = (r) => ({ x: r.x + r.width / 2, y: r.y + r.height / 2 });


  // ---------------------------------------------------------------- off-target mode (context framing)
  // Hard invariant: no drawn pixel inside the target rect rounded outward by 1 px (the keep-out). Strokes keep a 4 px centerline gap,
  // so the inner stroke edge is at least 3 px outside it. Tiny targets (< 28 px) and targets with a glyph or element within 6 px get
  // an inward-pointing pointer (narrow < 16 px) or inward-pointing bracket (wider) plus an outward label (form "callout"); labels sit
  // outside the box in the first of top, bottom, left, right that fits.
  const off = frameKind === 'clip';
  const SAFE_GAP = 4;
  const GAP = 4;
  const TICK = 4;
  const kos = [];
  const shiftRect = (r) => (shift ? { x: r.x + shift.x, y: r.y + shift.y, width: r.width, height: r.height } : { x: r.x, y: r.y, width: r.width, height: r.height });
  const shiftPt = (p) => (shift ? { x: p.x + shift.x, y: p.y + shift.y } : { x: p.x, y: p.y });
  const unshift = (r) => (shift ? { x: r.x - shift.x, y: r.y - shift.y, width: r.width, height: r.height } : r);
  const koOf = (r) => ({ x0: Math.floor(r.x) - 1, y0: Math.floor(r.y) - 1, x1: Math.ceil(r.x + r.width) + 1, y1: Math.ceil(r.y + r.height) + 1 });
  const hitKo = (r, k) => r.x < k.x1 && r.x + r.width > k.x0 && r.y < k.y1 && r.y + r.height > k.y0;
  const containsRect = (k, r) => k.x0 <= r.x && k.y0 <= r.y && k.x1 >= r.x + r.width && k.y1 >= r.y + r.height;
  const insideFrame = (r) => r.x >= MARGIN && r.y >= MARGIN && r.x + r.width <= W - MARGIN && r.y + r.height <= H - MARGIN;
  const inFrame0 = (r) => r.x >= 0 && r.y >= 0 && r.x + r.width <= W && r.y + r.height <= H;
  const rectGap = (a, b) => Math.hypot(Math.max(0, a.x - (b.x + b.width), b.x - (a.x + a.width)), Math.max(0, a.y - (b.y + b.height), b.y - (a.y + a.height)));
  const overlapArea = (a, b) => Math.max(0, Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x)) * Math.max(0, Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y));

  const targetOf = (v) => {
    if (typeof v === 'string') {
      const f = find(v);
      return f.rect ? f.rect : null;
    }
    return v && v.width !== undefined ? shiftRect(v) : null;
  };
  if (off) {
    for (const p of plan) {
      const a = p.a;
      if (p.nodes) {
        for (const n of p.nodes) {
          const f = find(a.selector, n);
          if (f.rect) kos.push(koOf(f.rect));
        }
        continue;
      }
      const list = a.type === 'box' ? [a.selector !== undefined ? a.selector : a.rect] : a.type === 'badge' ? [a.selector] : [a.to, a.from];
      for (const v of list) {
        const r = v === undefined ? null : targetOf(v);
        if (r) kos.push(koOf(r));
      }
    }
  }
  // Rects of text and leaf elements near the target (frame pixels), excluding the target itself and anything overlapping it.
  const neighborsOf = (node, rect) => {
    const out = [];
    let scope = node.parentElement;
    if (scope && scope.parentElement && scope.parentElement !== document.body && scope.parentElement !== de) scope = scope.parentElement;
    if (!scope) return out;
    const keep = (fr) => fr.width > 0 && fr.height > 0 && overlapArea(fr, rect) < 0.01 && rectGap(fr, rect) < 80;
    const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT);
    let count = 0;
    for (let t = walker.nextNode(); t && count < 400; t = walker.nextNode(), count++) {
      if (!t.nodeValue || !t.nodeValue.trim() || node.contains(t)) continue;
      const range = document.createRange();
      range.selectNodeContents(t);
      for (const cr of range.getClientRects()) {
        const fr = toLocal(cr);
        if (keep(fr)) out.push(fr);
      }
    }
    const media = 'img, svg, canvas, video, input, button, select, textarea';
    let seen = 0;
    for (const e of scope.querySelectorAll('*')) {
      if (seen++ > 400) break;
      if (e === node || node.contains(e) || e.contains(node)) continue;
      if (!e.matches(media) && e.children.length > 0) continue;
      if (e.tagName.toLowerCase() !== 'svg' && e.closest('svg')) continue;
      const cs = getComputedStyle(e);
      if (cs.display === 'none' || cs.visibility === 'hidden') continue;
      const fr = toLocal(e.getBoundingClientRect());
      if (keep(fr)) out.push(fr);
    }
    return out;
  };

  const pillSize = (text, minWidth = 0) => ({ w: Math.max(minWidth, Math.ceil(measure(String(text))) + 12), h: 20 });
  // A badge and/or label drawn side by side. items: [{ text, min }]. Returns null when there is nothing to draw.
  const makeGroup = (items) => {
    const parts = items.filter((i) => i.text !== undefined).map((i) => ({ ...i, ...pillSize(i.text, i.min || 0) }));
    if (!parts.length) return null;
    return { parts, w: parts.reduce((n, p) => n + p.w, 0) + 4 * (parts.length - 1), h: 20 };
  };
  const drawGroup = (group, x, y, color) => {
    let px = x;
    for (const p of group.parts) {
      pill(p.text, px, y, color, p.min || 0);
      px += p.w + 4;
    }
  };
  // First of top, bottom, left, right where the group sits outside `outer` ({x0,y0,x1,y1}) inside the frame and clear of `blocked`.
  const placeGroup = (group, outer, ax, ay, blocked) => {
    for (const side of ['top', 'bottom', 'left', 'right']) {
      let x;
      let y;
      if (side === 'top' || side === 'bottom') {
        x = clamp(ax, MARGIN, W - group.w - MARGIN);
        y = side === 'top' ? outer.y0 - group.h - GAP : outer.y1 + GAP;
      } else {
        y = clamp(ay, MARGIN, H - group.h - MARGIN);
        x = side === 'left' ? outer.x0 - group.w - GAP : outer.x1 + GAP;
      }
      const r = { x, y, width: group.w, height: group.h };
      if (insideFrame(r) && !blocked(r)) return { side, x, y, rect: r };
    }
    return null;
  };

  const drawOff = (a, res, color) => {
    const g = document.createElementNS(NS, 'g');
    svg.appendChild(g);
    host.cur = g;
    const abort = (reason, rect) => {
      g.remove();
      return Object.assign(res, { applied: false, ...(rect ? { rect: rr(unshift(rect)) } : {}), reason });
    };
    try {
      if (a.type === 'arrow') return offArrow(a, res, color, g, abort);
      let rect;
      let node = null;
      let anchorPoint = null;
      if (a.selector !== undefined) {
        res.selector = a.selector;
        const f = find(a.selector, a._node);
        if (f.error) return abort(f.error);
        rect = f.rect;
        node = f.node;
        if (a.measure !== undefined) noteMeasure(a, res, node);
      } else if (a.type === 'box') {
        rect = shiftRect(a.rect);
      } else {
        anchorPoint = shiftPt({ x: a.x, y: a.y });
        if (anchorPoint.x < 0 || anchorPoint.y < 0 || anchorPoint.x > W || anchorPoint.y > H) return abort('outside the capture area');
        rect = { x: anchorPoint.x, y: anchorPoint.y, width: 0, height: 0 };
      }
      if (!anchorPoint && !intersects(rect)) return abort('outside the capture area', rect);
      const ko = koOf(rect);
      const avoid = [ko, ...kos.filter((k) => !containsRect(k, rect))];
      const nbs = node ? neighborsOf(node, rect) : [];
      const blockedBy = (r, pad = 0) => avoid.some((k) => hitKo(r, k)) || nbs.some((n) => r.x < n.x + n.width + pad && r.x + r.width > n.x - pad && r.y < n.y + n.height + pad && r.y + r.height > n.y - pad);
      if (a.type === 'badge') {
        const group = makeGroup([{ text: a.text, min: 2 * R }]);
        const pos = a.position || 'top-left';
        const slot = placeGroup(group, ko, pos.endsWith('right') ? ko.x1 - group.w : ko.x0, pos.startsWith('bottom') ? ko.y1 - group.h : ko.y0, (r) => blockedBy(r));
        if (!slot) return abort('insufficient margin for off-target label', rect);
        drawGroup(group, slot.x, slot.y, color);
        res.applied = true;
        res.rect = rr(unshift(slot.rect));
        return res;
      }
      // box
      const group = makeGroup([{ text: a.badge, min: 2 * R }, { text: res.label !== undefined ? res.label : a.label }]);
      const tiny = rect.width < 28 || rect.height < 28;
      const adjacent = nbs.some((n) => rectGap(n, rect) < 6);
      let form = null;
      if (!tiny && !adjacent) {
        const pad = Math.max(SAFE_GAP, a.padding === undefined ? SAFE_GAP : a.padding);
        const sw = pad >= 5 ? 3 : 2;
        const h = sw / 2;
        const x0 = Math.max(ko.x0 - pad, h);
        const y0 = Math.max(ko.y0 - pad, h);
        const x1 = Math.min(ko.x1 + pad, W - h);
        const y1 = Math.min(ko.y1 + pad, H - h);
        const clear = x0 + h <= ko.x0 - 3 && y0 + h <= ko.y0 - 3 && x1 - h >= ko.x1 + 3 && y1 - h >= ko.y1 + 3;
        const bands = [
          { x: x0 - h, y: y0 - h, width: x1 - x0 + sw, height: sw },
          { x: x0 - h, y: y1 - h, width: x1 - x0 + sw, height: sw },
          { x: x0 - h, y: y0 - h, width: sw, height: y1 - y0 + sw },
          { x: x1 - h, y: y0 - h, width: sw, height: y1 - y0 + sw },
        ];
        if (clear && !bands.some((b) => avoid.some((k) => k !== ko && hitKo(b, k)))) {
          el('rect', { x: x0, y: y0, width: x1 - x0, height: y1 - y0, fill: 'none', stroke: color, 'stroke-width': sw, rx: 2 });
          if (group) {
            const slot = placeGroup(group, { x0: x0 - h, y0: y0 - h, x1: x1 + h, y1: y1 + h }, x0 - h, y0 - h, (r) => blockedBy(r));
            if (!slot) return abort('insufficient margin for off-target label', rect);
            drawGroup(group, slot.x, slot.y, color);
          }
          form = 'box';
        }
      }
      if (!form) {
        const TIP_GAP = 2;
        const PTR_H = 6;
        const PTR_HALF_W = 4.5;
        const SHAFT = 6;
        const BRACKET_LEADER = 3;
        for (const side of ['top', 'bottom', 'left', 'right']) {
          const horizontal = side === 'top' || side === 'bottom';
          const dir = side === 'top' || side === 'left' ? -1 : 1;
          const lo = (horizontal ? rect.x : rect.y) + ((horizontal ? rect.width : rect.height) >= 6 ? 1 : 0);
          const hi = (horizontal ? rect.x + rect.width : rect.y + rect.height) - ((horizontal ? rect.width : rect.height) >= 6 ? 1 : 0);
          const mid = (lo + hi) / 2;
          const narrow = hi - lo < 16;
          if (narrow) {
            const tip = horizontal ? (dir < 0 ? ko.y0 : ko.y1) + dir * TIP_GAP : (dir < 0 ? ko.x0 : ko.x1) + dir * TIP_GAP;
            const base = tip + dir * PTR_H;
            const ptrBox = horizontal
              ? { x: mid - PTR_HALF_W, y: Math.min(tip, base), width: PTR_HALF_W * 2, height: PTR_H }
              : { x: Math.min(tip, base), y: mid - PTR_HALF_W, width: PTR_H, height: PTR_HALF_W * 2 };
            const shaftBox = !group
              ? (horizontal
                ? { x: mid - 1.5, y: Math.min(base, base + dir * SHAFT), width: 3, height: SHAFT }
                : { x: Math.min(base, base + dir * SHAFT), y: mid - 1.5, width: SHAFT, height: 3 })
              : null;
            let gr = null;
            if (group) {
              gr = horizontal
                ? { x: clamp(mid - group.w / 2, MARGIN, W - group.w - MARGIN), y: dir < 0 ? base - group.h : base, width: group.w, height: group.h }
                : { x: dir < 0 ? base - group.w : base, y: clamp(mid - group.h / 2, MARGIN, H - group.h - MARGIN), width: group.w, height: group.h };
            }
            const shapes = gr ? [ptrBox, gr] : [ptrBox, shaftBox];
            if (!inFrame0(ptrBox) || (shaftBox && !inFrame0(shaftBox)) || (gr && !insideFrame(gr)) || shapes.some((r) => blockedBy(r, 1))) continue;
            const tri = horizontal
              ? `${mid},${tip} ${mid - PTR_HALF_W},${base} ${mid + PTR_HALF_W},${base}`
              : `${tip},${mid} ${base},${mid - PTR_HALF_W} ${base},${mid + PTR_HALF_W}`;
            if (shaftBox) {
              el('line', horizontal
                ? { x1: mid, y1: base, x2: mid, y2: base + dir * SHAFT, stroke: color, 'stroke-width': 2.5, 'stroke-linecap': 'round' }
                : { x1: base, y1: mid, x2: base + dir * SHAFT, y2: mid, stroke: color, 'stroke-width': 2.5, 'stroke-linecap': 'round' });
            }
            el('polygon', { points: tri, fill: color });
            if (gr) drawGroup(group, gr.x, gr.y, color);
          } else {
            const inner = horizontal ? (dir < 0 ? ko.y0 : ko.y1) + dir * TIP_GAP : (dir < 0 ? ko.x0 : ko.x1) + dir * TIP_GAP;
            const outer = inner + dir * TICK;
            const pts = horizontal ? [[lo, inner], [lo, outer], [hi, outer], [hi, inner]] : [[inner, lo], [outer, lo], [outer, hi], [inner, hi]];
            const bracket = horizontal
              ? { x: lo - 1, y: Math.min(inner, outer) - 1, width: hi - lo + 2, height: TICK + 2 }
              : { x: Math.min(inner, outer) - 1, y: lo - 1, width: TICK + 2, height: hi - lo + 2 };
            const stem = horizontal
              ? { x: mid - 1, y: dir < 0 ? outer - BRACKET_LEADER : outer, width: 2, height: BRACKET_LEADER }
              : { x: dir < 0 ? outer - BRACKET_LEADER : outer, y: mid - 1, width: BRACKET_LEADER, height: 2 };
            let gr = null;
            if (group) {
              gr = horizontal
                ? { x: clamp(mid - group.w / 2, MARGIN, W - group.w - MARGIN), y: dir < 0 ? outer - BRACKET_LEADER - group.h : outer + BRACKET_LEADER, width: group.w, height: group.h }
                : { x: dir < 0 ? outer - BRACKET_LEADER - group.w : outer + BRACKET_LEADER, y: clamp(mid - group.h / 2, MARGIN, H - group.h - MARGIN), width: group.w, height: group.h };
            }
            const shapes = gr ? [bracket, stem, gr] : [bracket];
            if (!shapes.slice(0, 2).every(inFrame0) || (gr && !insideFrame(gr)) || shapes.some((r) => blockedBy(r, 1))) continue;
            el('path', { d: `M${pts.map((q) => q.join(' ')).join(' L')}`, fill: 'none', stroke: color, 'stroke-width': 2, 'stroke-linejoin': 'miter' });
            if (gr) {
              el('line', horizontal ? { x1: mid, y1: outer, x2: mid, y2: outer + dir * BRACKET_LEADER, stroke: color, 'stroke-width': 2 } : { x1: outer, y1: mid, x2: outer + dir * BRACKET_LEADER, y2: mid, stroke: color, 'stroke-width': 2 });
              drawGroup(group, gr.x, gr.y, color);
            }
          }
          form = 'callout';
          break;
        }
        if (!form) return abort('insufficient margin for off-target callout', rect);
      }
      res.applied = true;
      res.form = form;
      res.rect = rr(unshift(rect));
      return res;
    } finally {
      host.cur = svg;
    }
  };

  const offArrow = (a, res, color, g, abort) => {
    const resolve = (v) => {
      if (typeof v === 'string') {
        const f = find(v);
        return f.error ? { error: f.error } : { rect: f.rect };
      }
      return { point: shiftPt(v) };
    };
    const to = resolve(a.to);
    const from = a.from === undefined ? { auto: true } : resolve(a.from);
    const selector = typeof a.to === 'string' ? a.to : typeof a.from === 'string' ? a.from : undefined;
    if (selector !== undefined) res.selector = selector;
    const err = to.error || from.error;
    if (err) return abort(err);
    const toC = to.rect ? center(to.rect) : to.point;
    let fromC;
    if (from.auto) {
      fromC = { x: toC.x - 90 >= 40 ? toC.x - 90 : toC.x + 90, y: toC.y - 90 >= 40 ? toC.y - 90 : toC.y + 90 };
      fromC = { x: clamp(fromC.x, 0, W), y: clamp(fromC.y, 0, H) };
    } else {
      fromC = from.rect ? center(from.rect) : from.point;
    }
    const grown = (r, d) => {
      const k = koOf(r);
      return { x: k.x0 - d, y: k.y0 - d, width: k.x1 - k.x0 + 2 * d, height: k.y1 - k.y0 + 2 * d };
    };
    const avoid = [...(to.rect ? [koOf(to.rect)] : []), ...kos.filter((k) => !(to.rect && containsRect(k, to.rect)))];
    const hitsAny = (pts) => pts.some((p) => avoid.some((k) => p.x > k.x0 - 0.5 && p.x < k.x1 + 0.5 && p.y > k.y0 - 0.5 && p.y < k.y1 + 0.5));
    for (const d of [SAFE_GAP, SAFE_GAP + 4, SAFE_GAP + 8]) {
      const end = to.rect ? edgePoint(grown(to.rect, d), fromC) : toC;
      const start = from.rect ? edgePoint(grown(from.rect, SAFE_GAP), toC) : fromC;
      const len = Math.hypot(end.x - start.x, end.y - start.y);
      if (len < 1) return abort('arrow start and end coincide');
      const ux = (end.x - start.x) / len;
      const uy = (end.y - start.y) / len;
      const head = Math.min(14, len * 0.6);
      const bx = end.x - ux * head;
      const by = end.y - uy * head;
      const wing1 = { x: bx - uy * head * 0.5, y: by + ux * head * 0.5 };
      const wing2 = { x: bx + uy * head * 0.5, y: by - ux * head * 0.5 };
      const samples = [];
      for (let t = 0; t <= len; t += 1) samples.push({ x: start.x + ux * t, y: start.y + uy * t });
      for (const [p, q] of [[end, wing1], [end, wing2], [wing1, wing2]]) for (let t = 0; t <= 1; t += 0.1) samples.push({ x: p.x + (q.x - p.x) * t, y: p.y + (q.y - p.y) * t });
      if (hitsAny(samples)) continue;
      let pillBox = null;
      if (a.label !== undefined) {
        const { w, h } = pillSize(a.label);
        const offd = (w / 2) * Math.abs(ux) + (h / 2) * Math.abs(uy) + 4;
        pillBox = { x: start.x - ux * offd - w / 2, y: start.y - uy * offd - h / 2, width: w, height: h };
        if (!insideFrame(pillBox) || avoid.some((k) => hitKo(pillBox, k))) return abort('insufficient margin for off-target label');
      }
      el('line', { x1: start.x, y1: start.y, x2: bx, y2: by, stroke: color, 'stroke-width': 3, 'stroke-linecap': 'round' });
      el('polygon', { points: `${end.x},${end.y} ${wing1.x},${wing1.y} ${wing2.x},${wing2.y}`, fill: color });
      if (pillBox) pill(a.label, pillBox.x, pillBox.y, color);
      res.applied = true;
      const minX = Math.min(start.x, end.x);
      const minY = Math.min(start.y, end.y);
      res.rect = rr(unshift({ x: minX, y: minY, width: Math.max(start.x, end.x) - minX, height: Math.max(start.y, end.y) - minY }));
      return res;
    }
    return abort('arrow would cross a target');
  };

  // Draws one box / badge / arrow (a = the annotation, or one element of an `all: true` expansion carrying `_node`).
  const drawOne = (a, res, color) => {
    try {
      if (off) return drawOff(a, res, color);
      if (a.type === 'box') {
        let rect;
        if (a.selector !== undefined) {
          res.selector = a.selector;
          const f = find(a.selector, a._node);
          if (f.error) return Object.assign(res, { applied: false, reason: f.error });
          rect = f.rect;
          if (a.measure !== undefined) noteMeasure(a, res, f.node);
        } else {
          rect = { x: a.rect.x, y: a.rect.y, width: a.rect.width, height: a.rect.height };
        }
        if (!intersects(rect)) return Object.assign(res, { applied: false, rect: rr(rect), reason: 'outside the capture area' });
        const pad = a.padding === undefined ? 4 : a.padding;
        const r = { x: rect.x - pad, y: rect.y - pad, width: rect.width + 2 * pad, height: rect.height + 2 * pad };
        el('rect', { x: r.x, y: r.y, width: r.width, height: r.height, fill: 'none', stroke: color, 'stroke-width': 3, rx: 2 });
        let labelX = r.x;
        if (a.badge !== undefined) {
          const c = corner(r, 'top-left');
          const b = badge(a.badge, c.x, c.y, color);
          labelX = b.x + b.width + 4;
        }
        const labelText = res.label !== undefined ? res.label : a.label;
        if (labelText !== undefined) {
          const w = Math.ceil(measure(String(labelText))) + 12;
          const above = r.y - 20 - 4;
          const y = above >= MARGIN ? above : r.y + r.height + 4; // no room above: below the bottom edge
          pill(labelText, clamp(labelX, MARGIN, W - w - MARGIN), y, color);
        }
        res.applied = true;
        res.rect = rr(rect);
      } else if (a.type === 'badge') {
        let anchor;
        if (a.selector !== undefined) {
          res.selector = a.selector;
          const f = find(a.selector, a._node);
          if (f.error) return Object.assign(res, { applied: false, reason: f.error });
          if (!intersects(f.rect)) return Object.assign(res, { applied: false, rect: rr(f.rect), reason: 'outside the capture area' });
          anchor = corner(f.rect, a.position || 'top-left');
        } else {
          anchor = { x: a.x, y: a.y };
          if (anchor.x < 0 || anchor.y < 0 || anchor.x > W || anchor.y > H) return Object.assign(res, { applied: false, reason: 'outside the capture area' });
        }
        const b = badge(a.text, anchor.x, anchor.y, color);
        res.applied = true;
        res.rect = rr(b);
      } else {
        // arrow
        const resolve = (v) => {
          if (typeof v === 'string') {
            const f = find(v);
            return f.error ? { error: f.error } : { rect: f.rect };
          }
          return { point: { x: v.x, y: v.y } };
        };
        const to = resolve(a.to);
        const from = a.from === undefined ? { auto: true } : resolve(a.from);
        const selector = typeof a.to === 'string' ? a.to : typeof a.from === 'string' ? a.from : undefined;
        if (selector !== undefined) res.selector = selector;
        const err = to.error || from.error;
        if (err) return Object.assign(res, { applied: false, reason: err });
        const toC = to.rect ? center(to.rect) : to.point;
        let fromC;
        if (from.auto) {
          // Default tail: 90px away diagonally, on whichever side has room.
          fromC = { x: toC.x - 90 >= 40 ? toC.x - 90 : toC.x + 90, y: toC.y - 90 >= 40 ? toC.y - 90 : toC.y + 90 };
          fromC = { x: clamp(fromC.x, 0, W), y: clamp(fromC.y, 0, H) };
        } else {
          fromC = from.rect ? center(from.rect) : from.point;
        }
        const end = to.rect ? edgePoint(to.rect, fromC) : toC;
        const start = from.rect ? edgePoint(from.rect, toC) : fromC;
        const len = Math.hypot(end.x - start.x, end.y - start.y);
        if (len < 1) return Object.assign(res, { applied: false, reason: 'arrow start and end coincide' });
        const ux = (end.x - start.x) / len;
        const uy = (end.y - start.y) / len;
        const head = Math.min(14, len * 0.6);
        const bx = end.x - ux * head;
        const by = end.y - uy * head;
        el('line', { x1: start.x, y1: start.y, x2: bx, y2: by, stroke: color, 'stroke-width': 3, 'stroke-linecap': 'round' });
        el('polygon', { points: `${end.x},${end.y} ${bx - uy * head * 0.5},${by + ux * head * 0.5} ${bx + uy * head * 0.5},${by - ux * head * 0.5}`, fill: color });
        if (a.label !== undefined) {
          const w = Math.ceil(measure(String(a.label))) + 12;
          const h = 20;
          // Center the pill just behind the tail so it does not sit on the shaft or the target.
          const off = (w / 2) * Math.abs(ux) + (h / 2) * Math.abs(uy) + 4;
          pill(a.label, start.x - ux * off - w / 2, start.y - uy * off - h / 2, color);
        }
        res.applied = true;
        const minX = Math.min(start.x, end.x);
        const minY = Math.min(start.y, end.y);
        res.rect = rr({ x: minX, y: minY, width: Math.max(start.x, end.x) - minX, height: Math.max(start.y, end.y) - minY });
      }
    } catch (e) {
      res.applied = false;
      res.reason = `annotation failed: ${e && e.message ? e.message : String(e)}`;
    }
  };

  // ---------------------------------------------------------------- guides (guide-y / guide-x)
  // A dashed reference line at one edge of the matched element(s). It spans the group (min to max along the line, 8 px beyond each end), or the
  // parent's extent for a single element. With several elements the pill shows the spread of that edge: "Δ=24px" or "aligned (0px)".
  // In a framed shot the line is cut wherever it would enter a keep-out rect, so no pixel lands inside a target.
  const drawGuide = (a, res, color, p) => {
    const horizontal = a.type === 'guide-y';
    const edge = a.edge || (horizontal ? 'top' : 'left');
    res.selector = a.selector;
    res.edge = edge;
    if (a.all) res.all = true;
    if (p.error) return Object.assign(res, { applied: false, reason: p.error });
    const items = [];
    let firstError;
    for (const n of p.nodes) {
      const f = find(a.selector, n);
      if (f.rect) items.push({ node: n, rect: f.rect });
      else if (!firstError) firstError = f.error;
    }
    if (!items.length) return Object.assign(res, { applied: false, reason: firstError });
    if (a.all) {
      res.matched = items.length;
      if (p.total > p.nodes.length) res.skippedHidden = p.total - p.nodes.length;
    }
    // frame coordinate of the edge, and its document-pixel value (unrounded, for the spread)
    const frac = edge === 'center' ? 0.5 : edge === 'bottom' || edge === 'right' ? 1 : 0;
    const refOf = (r) => (horizontal ? r.y + r.height * frac : r.x + r.width * frac);
    const docOf = (n) => {
      const r = n.getBoundingClientRect();
      return horizontal ? r.top + sy + r.height * frac : r.left + sx + r.width * frac;
    };
    const refs = items.map((it) => refOf(it.rect));
    const docs = items.map((it) => docOf(it.node));
    const spread = Math.max(...docs) - Math.min(...docs);
    const aligned = spread < 0.5;
    const along = (r) => (horizontal ? [r.x, r.x + r.width] : [r.y, r.y + r.height]);
    let spans = items.map((it) => along(it.rect));
    if (items.length === 1) {
      const parent = items[0].node.parentElement;
      if (parent) {
        const pr = toLocal(parent.getBoundingClientRect());
        if (pr.width > 0 && pr.height > 0) spans = [...spans, along(pr)];
      }
    }
    const EXT = 8;
    const limit = horizontal ? W : H;
    const lo = Math.max(0, Math.min(...spans.map((s) => s[0])) - EXT);
    const hi = Math.min(limit, Math.max(...spans.map((s) => s[1])) + EXT);
    const at = refs[0];
    const lineRect = horizontal ? { x: lo, y: at, width: Math.max(0, hi - lo), height: 0 } : { x: at, y: lo, width: 0, height: Math.max(0, hi - lo) };
    const shown = () => rr(off ? unshift(lineRect) : lineRect);
    Object.assign(res, { count: items.length, measured: { [edge]: docs.map(rnd) }, spread: { [edge]: rnd(spread) }, aligned });
    if (hi <= lo || at < 0 || at > (horizontal ? H : W)) return Object.assign(res, { applied: false, rect: shown(), reason: 'outside the capture area' });

    const coord = items.length > 1 ? (aligned ? 'aligned (0px)' : `Δ=${rnd(spread)}px`) : `${horizontal ? 'y' : 'x'}=${rnd(docs[0])}px`;
    const text = [a.label, coord].filter((t) => t !== undefined).join(' · ');
    res.label = text;

    const g = off ? document.createElementNS(NS, 'g') : null;
    if (g) {
      svg.appendChild(g);
      host.cur = g;
    }
    const abort = (reason) => {
      if (g) g.remove();
      return Object.assign(res, { applied: false, rect: shown(), reason });
    };
    try {
      let segs = [];
      if (off) {
        const cut = kos
          .filter((k) => (horizontal ? k.y0 - 3 < at && at < k.y1 + 3 : k.x0 - 3 < at && at < k.x1 + 3))
          .map((k) => (horizontal ? [k.x0, k.x1] : [k.y0, k.y1]))
          .sort((x, y) => x[0] - y[0]);
        let cur = lo;
        for (const [c0, c1] of cut) {
          if (c1 <= cur) continue;
          if (c0 >= hi) break;
          if (c0 > cur) segs.push([cur, c0]);
          cur = Math.max(cur, c1);
        }
        if (cur < hi) segs.push([cur, hi]);
        segs = segs.filter((s) => s[1] - s[0] >= 3);
        if (!segs.length) return abort('guide line is hidden by the target keep-out');
      } else {
        segs = [[lo, hi]];
      }
      const lineAttrs = (s0, s1) => (horizontal ? { x1: s0, y1: at, x2: s1, y2: at } : { x1: at, y1: s0, x2: at, y2: s1 });
      for (const [s0, s1] of segs) el('line', { ...lineAttrs(s0, s1), stroke: '#ffffff', 'stroke-width': 4, opacity: 0.65 });
      for (const [s0, s1] of segs) el('line', { ...lineAttrs(s0, s1), stroke: color, 'stroke-width': 2, 'stroke-dasharray': '8 5' });
      if (!off) {
        // a dot where each element really meets the line's axis, so a misaligned element visibly misses the guide
        items.forEach((it, i) => {
          const c = center(it.rect);
          const cx = horizontal ? c.x : refs[i];
          const cy = horizontal ? refs[i] : c.y;
          if (cx >= 0 && cx <= W && cy >= 0 && cy <= H) el('circle', { cx, cy, r: 4, fill: color, stroke: '#ffffff', 'stroke-width': 1.5 });
        });
      }
      const { w, h } = pillSize(text);
      const l0 = segs[0][0];
      const l1 = segs[segs.length - 1][1];
      const candidates = horizontal
        ? [[l0, at - h - 4], [l0, at + 4], [l1 - w, at - h - 4], [l1 - w, at + 4]]
        : [[at + 4, l0], [at - w - 4, l0], [at + 4, l1 - h], [at - w - 4, l1 - h]];
      const rects = candidates.map(([x, y]) => ({ x, y, width: w, height: h }));
      const free = (r) => insideFrame(r) && (!off || !kos.some((k) => hitKo(r, k)));
      const slot = rects.find(free);
      if (!slot && off) return abort('insufficient margin for off-target label');
      const at0 = slot || rects[0];
      pill(text, at0.x, at0.y, color);
      res.applied = true;
      res.rect = shown();
      return res;
    } finally {
      host.cur = svg;
    }
  };

  // ---------------------------------------------------------------- `all: true` on a box or badge: one drawing per visible match
  // The result keeps one entry per annotation: applied is true when at least one element was drawn, items[] holds the per-element results,
  // and with `measure` the values of all elements are listed under measured[key] (document order) with the max-min under spread[key].
  const drawAll = (a, res, color, p) => {
    res.selector = a.selector;
    res.all = true;
    if (p.error) return Object.assign(res, { applied: false, reason: p.error });
    res.matched = p.nodes.length;
    if (p.total > p.nodes.length) res.skippedHidden = p.total - p.nodes.length;
    const items = [];
    p.nodes.forEach((node, i) => {
      const n = i + 1;
      const sub = { ...a, all: undefined, _node: node };
      if (a.type === 'box') {
        if (a.badge !== undefined) sub.badge = typeof a.badge === 'number' ? a.badge + i : fmtN(a.badge, n);
        if (a.label !== undefined) sub.label = fmtN(a.label, n);
      } else {
        sub.text = typeof a.text === 'number' ? a.text + i : fmtN(a.text, n);
      }
      const sr = { index: res.index, type: a.type };
      drawOne(sub, sr, color);
      delete sr.index;
      delete sr.type;
      delete sr.selector;
      items.push({ n, ...sr });
    });
    res.items = items;
    const done = items.filter((it) => it.applied);
    res.applied = done.length > 0;
    if (done.length) res.rect = rr(unionRect(done.map((it) => it.rect)));
    else res.reason = items[0].reason;
    const measured = items.filter((it) => it.measured);
    if (measured.length) {
      res.measured = {};
      res.spread = {};
      for (const k of Object.keys(measured[0].measured)) {
        const vals = measured.map((it) => it.measured[k]);
        res.measured[k] = vals;
        res.spread[k] = Math.max(...vals) - Math.min(...vals);
      }
    }
    return res;
  };

  const results = [];
  plan.forEach((p, index) => {
    const a = p.a;
    const res = { index, type: a.type };
    results.push(res);
    const color = a.color || DEFAULT;
    try {
      if (a.type === 'guide-y' || a.type === 'guide-x') return drawGuide(a.label === undefined ? a : { ...a, label: fmtN(a.label, 1) }, res, color, p);
      if (p.nodes || p.error) return drawAll(a, res, color, p);
      if (a.type === 'box' || a.type === 'badge') {
        const one = { ...a };
        if (a.label !== undefined) one.label = fmtN(a.label, 1);
        if (a.badge !== undefined) one.badge = fmtN(a.badge, 1);
        if (a.text !== undefined) one.text = fmtN(a.text, 1);
        return drawOne(one, res, color);
      }
      return drawOne(a, res, color);
    } catch (e) {
      res.applied = false;
      res.reason = `annotation failed: ${e && e.message ? e.message : String(e)}`;
    }
  });
  return results;
}
