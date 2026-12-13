// Usage: node scripts/screenshot.js --url URL [--viewports 1280x800,375x812] [--full-page | --selector CSS]
//        [--out-dir DIR (default: ~/.cache/browser-cdp/out or $BCDP_OUT)] [--name BASE] [--wait-for CSS | --ready CSS] [--profile NAME] [--timeout MS]
//        [--annotations '<json array>' | --annotations-file FILE] [--concurrency N] [--allow-blank]
//        [--shots '<json array>' | --shots-file FILE]
//        [--context auto|N [--context-min PX] [--context-max PX] | --context-rect x,y,w,h] [--twin-out DIR]
// Output files: <out-dir>/<name>__<W>x<H>[__full|__sel-<slug>].png  (name defaults to a slug of the URL)
// Every viewport is its own fresh tab with the cache off. Viewports load one after the other by default; --concurrency 2 to 6 loads them at the
// same time (1 to 6, default 1; a headed browser gets 1).
// Blank-capture check: every tight unannotated capture is checked (DOM content + pixels, scripts/blank.js) before any overlay is drawn. A blank
// capture is retaken once in a fresh tab with a new navigation. Still blank: both PNGs and a redacted trace JSON go to <out-dir>/blank/
// (<name>__<W>x<H>__try1|2.png|json), the capture file is not written, other viewports still finish, exit 12 (BLANK_CAPTURE).
// --allow-blank skips the check (a legitimately solid element); with --shots set "allowBlank":true on that shot instead.
// --ready CSS replaces the fixed network-idle wait: wait until the element is visible and its images are loaded (networkSettled is then null).
// --shots captures several rows of one URL from one page load per viewport (see scripts/shots.js and references/one-render.md).
// --annotations draws box/arrow/badge marks in a temporary DOM/SVG overlay (#__bcdp-overlay) that is removed right after the
// capture; each screenshots[] entry then carries annotations: [{index, type, selector?, applied, rect?, reason?}].
// A selector that is not on the page gives applied:false (exit stays 0). Schema: see scripts/annotate.js.
// Context framing (opt-in, needs --selector): --context auto|N saves the reviewer image as a clip around the target (auto: nearest parent block, margin
// between --context-min 28..400 (default 32) and --context-max (default 160); N: fixed 1..600 px). --context-rect x,y,w,h replays a recorded clip.
// Annotations then draw outside the target (off-target mode, see annotate.js) and each entry gains capture: {clip, target, margins, clamped, source}.
// --twin-out DIR also writes the tight unannotated capture as <DIR>/<name>__<W>x<H>__tight.png (entry.twin). Without these flags nothing changes.
import fs from 'node:fs';
import path from 'node:path';
import { parseArgs, run, withBrowser, freshPage, gotoStable, freezeAnimations, parseViewport, slugFromUrl, ensureDir, fileInfo, profileOf, timeoutOf, runsConcurrently, waitForSelector, concurrencyOf, readyOf, eachViewport, unwrapAll, mapError, CliError, EXIT, DEFAULT_OUT } from './lib.js';
import { loadAnnotations, withAnnotations, captureFramed, framingFromArgs } from './annotate.js';
import { loadShots, fileSuffix, vpKey, captureOrder } from './shots.js';
import { probeDomContent, checkBlank, blankStem, allocateBlankPrefix, saveBlankArtifact } from './blank.js';

function pngSize(file) {
  const b = fs.readFileSync(file);
  return { width: b.readUInt32BE(16), height: b.readUInt32BE(20) };
}

const toBuf = (u8) => Buffer.from(u8);

/**
 * Capture one shot ({selector?, fullPage?, annotations, allowBlank?, context?, contextMin?, contextMax?, contextRect?}) of a loaded page into file.
 * With framing or a twin file the W8 loop in annotate.js (captureFramed) runs; otherwise the code below, unchanged.
 * The blank check runs on the tight unannotated capture, before any overlay exists.
 * Returns { blank: false, applied } (file written), or { blank: true, rawBuf, check } (file not written).
 */
async function captureAndCheck(page, shot, file, timeout, twinFile) {
  if (shot.context || shot.contextRect || twinFile) {
    const el = shot.selector ? await waitForSelector(page, shot.selector, timeout) : null;
    return captureFramed(page, el, shot, file, twinFile);
  }
  const withNotes = shot.annotations.length > 0;
  if (shot.selector) {
    const el = await waitForSelector(page, shot.selector, timeout);
    // With annotations, settle the scroll first so the overlay and the element clip agree.
    if (withNotes) await el.evaluate((e) => e.scrollIntoView({ block: 'center', inline: 'center' }));
    if (shot.allowBlank) return { blank: false, applied: (await withAnnotations(page, shot.annotations, { target: el }, () => el.screenshot({ path: file }))).annotations };
    const dom = await probeDomContent(page, el, { fullPage: false });
    const rawBuf = toBuf(await el.screenshot(withNotes ? {} : { path: file }));
    const check = checkBlank(rawBuf, dom);
    if (check.blank) {
      fs.rmSync(file, { force: true });
      return { blank: true, rawBuf, check };
    }
    if (!withNotes) return { blank: false, applied: undefined };
    return { blank: false, applied: (await withAnnotations(page, shot.annotations, { target: el }, () => el.screenshot({ path: file }))).annotations };
  }
  const fullPage = Boolean(shot.fullPage);
  if (shot.allowBlank) return { blank: false, applied: (await withAnnotations(page, shot.annotations, { fullPage }, () => page.screenshot({ path: file, fullPage }))).annotations };
  const dom = await probeDomContent(page, null, { fullPage });
  const rawBuf = toBuf(await page.screenshot(withNotes ? { fullPage } : { path: file, fullPage }));
  const check = checkBlank(rawBuf, dom);
  if (check.blank) {
    fs.rmSync(file, { force: true });
    return { blank: true, rawBuf, check };
  }
  if (!withNotes) return { blank: false, applied: undefined };
  return { blank: false, applied: (await withAnnotations(page, shot.annotations, { fullPage }, () => page.screenshot({ path: file, fullPage }))).annotations };
}

const traceMeta = (vp, nav, shot, name, url, check) => ({ script: 'screenshot.js', maxTries: 2, retakeMode: 'fresh-tab', url, finalUrl: nav.finalUrl, viewport: vpKey(vp), name, selector: shot.selector || null, fullPage: Boolean(shot.fullPage), check });
const blankMessage = (check) => `Screenshot stayed blank after 2 tries (${check.reason})`;

const entryOf = (vp, file, nav, applied, extra = {}) => ({ viewport: vpKey(vp), ...fileInfo(file), image: pngSize(file), networkSettled: nav.networkSettled, ...(nav.ready ? { ready: nav.ready } : {}), ...(applied ? { annotations: applied } : {}), ...(extra.capture ? { capture: extra.capture } : {}), ...(extra.twin ? { twin: extra.twin } : {}) });

/** Before every shot after the first on one page: back to the top, so an element capture starts where a fresh load would. */
const resetScroll = (page) => page.evaluate(() => { window.scrollTo(0, 0); return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); });

const shotEntry = (vp, shot, file, nav, applied, extra) => ({ name: shot.name, ...entryOf(vp, file, nav, shot.annotations.length ? applied : undefined, extra), ...(shot.selector ? { selector: shot.selector } : {}), ...(shot.fullPage ? { fullPage: true } : {}) });

/** Where the tight twin of a shot goes: <twinOut>/<name>__<W>x<H>__tight.png (the shot's own twinOut wins over --twin-out). */
const twinFileOf = (shot, vp, o) => (shot.twinOut || o.twinOut ? path.join(shot.twinOut || o.twinOut, `${shot.name}__${vpKey(vp)}__tight.png`) : undefined);

/** The blank shots of one viewport, taken again from one fresh tab with a new navigation (its own full timeout). Still blank: exit 12 for that shot only. */
async function retakeShots(browser, vp, toRetake, results, o) {
  let page;
  try {
    page = await freshPage(browser, vp, { window: o.window });
    const nav = await gotoStable(page, o.url, { timeout: o.timeout, waitFor: o.waitFor, ready: o.ready });
    await freezeAnimations(page);
    for (const [k, item] of toRetake.entries()) {
      try {
        if (k > 0) await resetScroll(page);
        const res = await captureAndCheck(page, item.shot, item.file, o.timeout, item.twinFile);
        if (!res.blank) {
          results.push({ shot: item.shot, entry: { ...shotEntry(vp, item.shot, item.file, nav, res.applied, res), retake: { tries: 2, recovered: true, blankTry1: item.art1.jsonPath } } });
          continue;
        }
        const art2 = saveBlankArtifact(o.outDir, item.prefix, 2, res.rawBuf, traceMeta(vp, nav, item.shot, item.shot.name, o.url, res.check));
        fs.rmSync(item.file, { force: true });
        results.push({ shot: item.shot, error: new CliError('BLANK_CAPTURE', blankMessage(res.check), EXIT.BLANK, { tries: 2, traces: [item.art1.jsonPath, art2.jsonPath], pngs: [item.art1.pngPath, art2.pngPath] }) });
      } catch (e) {
        results.push({ shot: item.shot, error: mapError(e) });
      }
    }
  } catch (e) {
    const err = mapError(e);
    for (const item of toRetake) if (!results.some((r) => r.shot === item.shot)) results.push({ shot: item.shot, error: err });
  } finally {
    if (page) await page.close();
  }
}

/** One page load per viewport, all its shots from that load. A failing shot does not stop the others. */
async function shotsPage(browser, vp, shots, o) {
  const page = await freshPage(browser, vp, { window: o.window });
  const results = [];
  try {
    let nav;
    try {
      nav = await gotoStable(page, o.url, { timeout: o.timeout, waitFor: o.waitFor, ready: o.ready });
      await freezeAnimations(page);
    } catch (e) {
      const err = mapError(e);
      return { page: { viewport: vpKey(vp), error: { code: err.code, message: err.message } }, results: shots.map((s) => ({ shot: s, error: err })) };
    }
    const toRetake = [];
    for (const [k, shot] of captureOrder(shots).entries()) {
      try {
        if (k > 0) await resetScroll(page);
        const file = path.join(o.outDir, `${shot.name}__${vpKey(vp)}${fileSuffix(shot.selector, shot.fullPage)}.png`);
        const twinFile = twinFileOf(shot, vp, o);
        const res = await captureAndCheck(page, shot, file, o.timeout, twinFile);
        if (res.blank) {
          const prefix = allocateBlankPrefix(path.join(o.outDir, 'blank'), blankStem(shot.name, vpKey(vp)));
          const art1 = saveBlankArtifact(o.outDir, prefix, 1, res.rawBuf, traceMeta(vp, nav, shot, shot.name, o.url, res.check));
          toRetake.push({ shot, file, prefix, art1, twinFile });
          continue;
        }
        results.push({ shot, entry: shotEntry(vp, shot, file, nav, res.applied, res) });
      } catch (e) {
        results.push({ shot, error: mapError(e) });
      }
    }
    if (toRetake.length) await retakeShots(browser, vp, toRetake, results, o);
    const { status, finalUrl, networkSettled, ready } = nav;
    return { page: { viewport: vpKey(vp), status, finalUrl, networkSettled, ...(ready ? { ready } : {}) }, results };
  } finally {
    await page.close();
  }
}

async function runShots(browser, status, shots, viewports, o, args) {
  const pageViewports = viewports.filter((vp) => shots.some((s) => s.viewports.includes(vpKey(vp))));
  const limit = concurrencyOf(args, status);
  const concurrent = runsConcurrently(pageViewports, limit);
  const done = await eachViewport(pageViewports, limit, (vp) => shotsPage(browser, vp, shots.filter((s) => s.viewports.includes(vpKey(vp))), { ...o, timeout: timeoutOf(args, concurrent), window: concurrent }));
  const pages = [];
  const byShot = new Map(shots.map((s) => [s.index, []]));
  done.forEach((d, i) => {
    if (d.error) throw d.error; // opening the tab itself failed; nothing sensible to report per shot
    pages.push(d.value.page);
    for (const r of d.value.results) byShot.get(r.shot.index).push({ vp: vpKey(pageViewports[i]), ...r });
  });
  const screenshots = [];
  const failed = [];
  const order = new Map(viewports.map((vp, i) => [vpKey(vp), i]));
  for (const s of shots) {
    for (const r of byShot.get(s.index).sort((a, b) => order.get(a.vp) - order.get(b.vp))) {
      if (r.error) failed.push({ name: s.name, viewport: r.vp, code: r.error.code, message: r.error.message, exit: r.error.exit, ...(r.error.details ? { details: r.error.details } : {}) });
      else screenshots.push(r.entry);
    }
  }
  const last = [...pages].reverse().find((p) => !p.error);
  const result = { url: o.url, finalUrl: last ? last.finalUrl : null, status: last ? last.status : null, pages, screenshots };
  if (failed.length) {
    const first = failed[0];
    throw new CliError(first.code, `${failed.length} of ${failed.length + screenshots.length} captures failed; first: ${first.name} at ${first.viewport}: ${first.message}`, first.exit, { ...result, failed: failed.map(({ exit, ...f }) => f) });
  }
  return result;
}

run(async () => {
  const args = parseArgs(process.argv.slice(2), {
    strings: ['url', 'out-dir', 'viewports', 'name', 'selector', 'wait-for', 'ready', 'profile', 'timeout', 'annotations', 'annotations-file', 'concurrency', 'shots', 'shots-file', 'context', 'context-min', 'context-max', 'context-rect', 'twin-out'],
    booleans: ['full-page', 'allow-blank'],
    required: ['url'],
  });
  if (args.selector && args.fullPage) throw new CliError('USAGE', 'Use either --selector or --full-page, not both', EXIT.USAGE);
  const shotsMode = args.shots !== undefined || args.shotsFile !== undefined;
  const annotations = shotsMode ? [] : loadAnnotations(args);
  const framing = framingFromArgs(args, { shotsMode });
  const ready = readyOf(args);
  concurrencyOf(args, null); // bad --concurrency is USAGE before any browser work
  const viewports = (args.viewports || '1280x800').split(',').map((s) => parseViewport(s.trim()));
  const shots = loadShots(args, viewports, framing);
  const outDir = ensureDir(args.outDir || DEFAULT_OUT);
  const base = args.name || slugFromUrl(args.url);
  const suffix = fileSuffix(args.selector, args.fullPage);
  const one = { selector: args.selector, fullPage: args.fullPage, annotations, allowBlank: Boolean(args.allowBlank), ...(shotsMode ? {} : { context: framing.context, contextMin: framing.contextMin, contextMax: framing.contextMax, contextRect: framing.contextRect }) };
  const twinOf = (vp) => (framing.twinOut ? path.join(framing.twinOut, `${base}__${vpKey(vp)}__tight.png`) : undefined);

  return withBrowser(profileOf(args), async (browser, status) => {
    const limit = concurrencyOf(args, status);
    const concurrent = runsConcurrently(viewports, limit); // a lone tab needs no window of its own
    if (shots) return runShots(browser, status, shots, viewports, { url: args.url, outDir, waitFor: args.waitFor, ready, twinOut: framing.twinOut }, args);
    const timeout = timeoutOf(args, concurrent);
    const file = (vp) => path.join(outDir, `${base}__${vp.width}x${vp.height}${suffix}.png`);
    const takeOnce = async (vp) => {
      const page = await freshPage(browser, vp, { window: concurrent });
      try {
        const nav = await gotoStable(page, args.url, { timeout, waitFor: args.waitFor, ready });
        await freezeAnimations(page);
        return { nav, res: await captureAndCheck(page, one, file(vp), timeout, twinOf(vp)) };
      } finally {
        await page.close();
      }
    };
    const done = await eachViewport(viewports, limit, async (vp) => {
      const { nav, res } = await takeOnce(vp);
      if (!res.blank) return { nav, entry: entryOf(vp, file(vp), nav, res.applied, res) };
      // Blank: keep the evidence, then one more try in a fresh tab with a new navigation (its own full timeout).
      const prefix = allocateBlankPrefix(path.join(outDir, 'blank'), blankStem(base, vpKey(vp)));
      const art1 = saveBlankArtifact(outDir, prefix, 1, res.rawBuf, traceMeta(vp, nav, one, base, args.url, res.check));
      const { nav: nav2, res: res2 } = await takeOnce(vp);
      if (!res2.blank) return { nav: nav2, entry: { ...entryOf(vp, file(vp), nav2, res2.applied, res2), retake: { tries: 2, recovered: true, blankTry1: art1.jsonPath } } };
      const art2 = saveBlankArtifact(outDir, prefix, 2, res2.rawBuf, traceMeta(vp, nav2, one, base, args.url, res2.check));
      fs.rmSync(file(vp), { force: true });
      return { nav: nav2, blankError: { name: base, viewport: vpKey(vp), code: 'BLANK_CAPTURE', message: blankMessage(res2.check), tries: 2, traces: [art1.jsonPath, art2.jsonPath], pngs: [art1.pngPath, art2.pngPath] } };
    }, { stopOnError: true });
    const values = unwrapAll(done);
    const { nav } = values[values.length - 1];
    const blankFailed = values.filter((v) => v.blankError).map((v) => v.blankError);
    const okEntries = values.filter((v) => v.entry).map((v) => v.entry);
    if (blankFailed.length) {
      throw new CliError('BLANK_CAPTURE', `${blankFailed.length} of ${values.length} captures stayed blank after retake; first: ${blankFailed[0].name} at ${blankFailed[0].viewport}`, EXIT.BLANK, { url: args.url, finalUrl: nav.finalUrl, status: nav.status, screenshots: okEntries, failed: blankFailed });
    }
    return { url: args.url, finalUrl: nav.finalUrl, status: nav.status, screenshots: okEntries };
  });
});
