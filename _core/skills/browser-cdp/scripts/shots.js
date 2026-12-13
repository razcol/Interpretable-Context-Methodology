// --shots parsing for screenshot.js (module, not a CLI). One shot is one verify row captured from a page that is loaded once per viewport.
//   [{"name":"row3","selector":"#hero"},
//    {"name":"row4","selector":".faq","annotations":[{"type":"box","selector":".faq h2","badge":4}]},
//    {"name":"row5"}, {"name":"row6","fullPage":true,"viewports":["1440x900"]}]
// Keys: name (required, file base), selector | fullPage:true (not both; neither = viewport shot), annotations (see annotate.js),
// viewports (optional subset of --viewports), allowBlank (optional boolean: skip the blank-capture check for a legitimately solid element;
// set it per shot here, not with the top-level --allow-blank). Anything else is a USAGE error. Output files: <name>__<W>x<H>[__full|__sel-<slug>].png
// Framing (opt-in, see annotate.js): context ("auto" or 1..600, needs selector), contextMin (28..400), contextMax (contextMin..600), contextRect
// {x,y,width,height} (document pixels, not with context or fullPage) and twinOut (directory of the tight twin <name>__<W>x<H>__tight.png).
// The top-level --context, --context-min, --context-max and --twin-out are defaults for every shot (--context only for shots with a selector and no contextRect).
import fs from 'node:fs';
import { CliError, EXIT, parseViewport } from './lib.js';
import { validateAnnotations, validateFraming } from './annotate.js';

const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;
const KEYS = ['name', 'selector', 'fullPage', 'annotations', 'viewports', 'allowBlank', 'context', 'contextMin', 'contextMax', 'contextRect', 'twinOut'];
const MAX_SHOTS = 50;
const MAX_BYTES = 256 * 1024;
const CONFLICTS = ['selector', 'fullPage', 'name', 'annotations', 'annotationsFile', 'allowBlank', 'contextRect'];
const FLAG = { fullPage: '--full-page', annotationsFile: '--annotations-file', allowBlank: '--allow-blank' };

const usage = (msg, details) => new CliError('USAGE', msg, EXIT.USAGE, details);
const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

/** File name suffix for a capture kind; the same rule for one-row calls and --shots. */
export function fileSuffix(selector, fullPage) {
  if (selector) return `__sel-${selector.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 30)}`;
  return fullPage ? '__full' : '';
}

export const vpKey = (vp) => `${vp.width}x${vp.height}`;

/** Order inside one page: viewport shots, then element shots, then full-page shots, each group in input order. */
export const captureOrder = (shots) => [...shots.filter((s) => !s.selector && !s.fullPage), ...shots.filter((s) => s.selector), ...shots.filter((s) => s.fullPage)];

/** Returns null when neither --shots nor --shots-file is given, else the validated shot list. */
export function loadShots(args, viewports, framing = {}) {
  if (args.shots === undefined && args.shotsFile === undefined) return null;
  if (args.shots !== undefined && args.shotsFile !== undefined) throw usage('Use either --shots or --shots-file, not both');
  const bad = CONFLICTS.filter((k) => args[k] !== undefined && args[k] !== false);
  if (bad.length) throw usage(`--shots cannot be combined with ${bad.map((k) => FLAG[k] || `--${k.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}`).join(', ')}`);
  let raw = args.shots;
  if (args.shotsFile !== undefined) {
    let size;
    try {
      size = fs.statSync(args.shotsFile).size;
    } catch (e) {
      throw new CliError('FILE_NOT_FOUND', `Cannot read --shots-file ${args.shotsFile}: ${e.message}`, EXIT.USAGE);
    }
    if (size > MAX_BYTES) throw usage(`--shots-file is larger than ${MAX_BYTES} bytes`);
    raw = fs.readFileSync(args.shotsFile, 'utf8');
  }
  const keys = viewports.map(vpKey);
  const twinSeen = new Set();
  if (new Set(keys).size !== keys.length) throw usage('--viewports lists a viewport twice; --shots needs each width once');
  let list;
  try {
    list = JSON.parse(raw);
  } catch (e) {
    throw usage(`--shots is not valid JSON: ${e.message}`);
  }
  if (!Array.isArray(list) || list.length === 0) throw usage('--shots must be a non-empty JSON array');
  if (list.length > MAX_SHOTS) throw usage(`--shots has more than ${MAX_SHOTS} entries`);
  const seen = new Set();
  return list.map((s, i) => {
    const where = `shots[${i}]`;
    if (!isObj(s)) throw usage(`${where} must be an object`);
    const unknown = Object.keys(s).filter((k) => !KEYS.includes(k));
    if (unknown.length) throw usage(`${where}: unknown key ${unknown.map((k) => `"${k}"`).join(', ')}`, { allowed: KEYS });
    if (typeof s.name !== 'string' || !NAME_RE.test(s.name)) throw usage(`${where}: "name" must match ${NAME_RE}`);
    if (s.selector !== undefined && (typeof s.selector !== 'string' || s.selector.trim() === '')) throw usage(`${where}: "selector" must be a non-empty string`);
    if (s.fullPage !== undefined && s.fullPage !== true) throw usage(`${where}: "fullPage" must be true when present`);
    if (s.selector !== undefined && s.fullPage) throw usage(`${where}: use either "selector" or "fullPage", not both`);
    if (s.allowBlank !== undefined && typeof s.allowBlank !== 'boolean') throw usage(`${where}: "allowBlank" must be a boolean`);
    const fr = validateFraming(s, where, { defaults: framing });
    const twinOut = fr.twinOut !== undefined ? fr.twinOut : framing.twinOut;
    const annotations = s.annotations === undefined ? [] : validateAnnotations(s.annotations, `${where}.annotations`);
    let vps = keys;
    if (s.viewports !== undefined) {
      if (!Array.isArray(s.viewports) || s.viewports.length === 0 || s.viewports.some((v) => typeof v !== 'string')) throw usage(`${where}: "viewports" must be a non-empty array of WxH strings`);
      vps = s.viewports.map((v) => vpKey(parseViewport(v.trim())));
      const missing = vps.filter((v) => !keys.includes(v));
      if (missing.length) throw usage(`${where}: viewport ${missing.join(', ')} is not in --viewports`);
      if (new Set(vps).size !== vps.length) throw usage(`${where}: "viewports" lists a width twice`);
      vps = keys.filter((k) => vps.includes(k));
    }
    const suffix = fileSuffix(s.selector, s.fullPage);
    for (const k of vps) {
      const file = `${s.name}__${k}${suffix}.png`;
      if (seen.has(file)) throw usage(`${where}: would write ${file}, which another shot already writes`);
      seen.add(file);
      if (twinOut !== undefined) {
        const twin = `${twinOut}/${s.name}__${k}__tight.png`;
        if (twinSeen.has(twin)) throw usage(`${where}: would write the twin ${twin}, which another shot already writes`);
        twinSeen.add(twin);
      }
    }
    const { twinOut: ownTwin, ...fr2 } = fr;
    return { index: i, name: s.name, ...fr2, ...(ownTwin !== undefined ? { twinOut: ownTwin } : {}), ...(s.selector ? { selector: s.selector } : {}), ...(s.fullPage ? { fullPage: true } : {}), annotations, viewports: vps, ...(s.allowBlank ? { allowBlank: true } : {}) };
  });
}
