// Usage: node scripts/screenshot.js --url URL [--viewports 1280x800,375x812] [--full-page | --selector CSS]
//        [--out-dir DIR (default: ~/.cache/browser-cdp/out or $BCDP_OUT)] [--name BASE] [--wait-for CSS | --ready CSS] [--profile NAME] [--timeout MS]
//        [--annotations '<json array>' | --annotations-file FILE] [--concurrency N]
//        [--shots '<json array>' | --shots-file FILE]
// Output files: <out-dir>/<name>__<W>x<H>[__full|__sel-<slug>].png  (name defaults to a slug of the URL)
// Every viewport is its own fresh tab with the cache off. Tabs load at the same time (--concurrency, default 3, 1 to 6; a headed browser gets 1).
// --ready CSS replaces the fixed network-idle wait: wait until the element is visible and its images are loaded (networkSettled is then null).
// --shots captures several rows of one URL from one page load per viewport (see scripts/shots.js and references/one-render.md).
// --annotations draws box/arrow/badge marks in a temporary DOM/SVG overlay (#__bcdp-overlay) that is removed right after the
// capture; each screenshots[] entry then carries annotations: [{index, type, selector?, applied, rect?, reason?}].
// A selector that is not on the page gives applied:false (exit stays 0). Schema: see scripts/annotate.js.
import fs from 'node:fs';
import path from 'node:path';
import { parseArgs, run, withBrowser, freshPage, gotoStable, freezeAnimations, parseViewport, slugFromUrl, ensureDir, fileInfo, profileOf, timeoutOf, runsConcurrently, waitForSelector, concurrencyOf, readyOf, eachViewport, unwrapAll, mapError, CliError, EXIT, DEFAULT_OUT } from './lib.js';
import { loadAnnotations, withAnnotations } from './annotate.js';
import { loadShots, fileSuffix, vpKey, captureOrder } from './shots.js';

function pngSize(file) {
  const b = fs.readFileSync(file);
  return { width: b.readUInt32BE(16), height: b.readUInt32BE(20) };
}

/** Capture one shot ({selector?, fullPage?, annotations}) of a loaded page into file. Returns the annotation results, or undefined. */
async function captureShot(page, shot, file, timeout) {
  if (shot.selector) {
    const el = await waitForSelector(page, shot.selector, timeout);
    // With annotations, settle the scroll first so the overlay and the element clip agree.
    if (shot.annotations.length) await el.evaluate((e) => e.scrollIntoView({ block: 'center', inline: 'center' }));
    return (await withAnnotations(page, shot.annotations, { target: el }, () => el.screenshot({ path: file }))).annotations;
  }
  return (await withAnnotations(page, shot.annotations, { fullPage: Boolean(shot.fullPage) }, () => page.screenshot({ path: file, fullPage: Boolean(shot.fullPage) }))).annotations;
}

const entryOf = (vp, file, nav, applied) => ({ viewport: vpKey(vp), ...fileInfo(file), image: pngSize(file), networkSettled: nav.networkSettled, ...(nav.ready ? { ready: nav.ready } : {}), ...(applied ? { annotations: applied } : {}) });

/** Before every shot after the first on one page: back to the top, so an element capture starts where a fresh load would. */
const resetScroll = (page) => page.evaluate(() => { window.scrollTo(0, 0); return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); });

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
    for (const [k, shot] of captureOrder(shots).entries()) {
      try {
        if (k > 0) await resetScroll(page);
        const file = path.join(o.outDir, `${shot.name}__${vpKey(vp)}${fileSuffix(shot.selector, shot.fullPage)}.png`);
        const applied = await captureShot(page, shot, file, o.timeout);
        results.push({ shot, entry: { name: shot.name, ...entryOf(vp, file, nav, shot.annotations.length ? applied : undefined), ...(shot.selector ? { selector: shot.selector } : {}), ...(shot.fullPage ? { fullPage: true } : {}) } });
      } catch (e) {
        results.push({ shot, error: mapError(e) });
      }
    }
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
    strings: ['url', 'out-dir', 'viewports', 'name', 'selector', 'wait-for', 'ready', 'profile', 'timeout', 'annotations', 'annotations-file', 'concurrency', 'shots', 'shots-file'],
    booleans: ['full-page'],
    required: ['url'],
  });
  if (args.selector && args.fullPage) throw new CliError('USAGE', 'Use either --selector or --full-page, not both', EXIT.USAGE);
  const shotsMode = args.shots !== undefined || args.shotsFile !== undefined;
  const annotations = shotsMode ? [] : loadAnnotations(args);
  const ready = readyOf(args);
  concurrencyOf(args, null); // bad --concurrency is USAGE before any browser work
  const viewports = (args.viewports || '1280x800').split(',').map((s) => parseViewport(s.trim()));
  const shots = loadShots(args, viewports);
  const outDir = ensureDir(args.outDir || DEFAULT_OUT);
  const base = args.name || slugFromUrl(args.url);
  const suffix = fileSuffix(args.selector, args.fullPage);
  const one = { selector: args.selector, fullPage: args.fullPage, annotations };

  return withBrowser(profileOf(args), async (browser, status) => {
    const limit = concurrencyOf(args, status);
    const concurrent = runsConcurrently(viewports, limit); // a lone tab needs no window of its own
    if (shots) return runShots(browser, status, shots, viewports, { url: args.url, outDir, waitFor: args.waitFor, ready }, args);
    const timeout = timeoutOf(args, concurrent);
    const done = await eachViewport(viewports, limit, async (vp) => {
      const page = await freshPage(browser, vp, { window: concurrent });
      try {
        const nav = await gotoStable(page, args.url, { timeout, waitFor: args.waitFor, ready });
        await freezeAnimations(page);
        const file = path.join(outDir, `${base}__${vp.width}x${vp.height}${suffix}.png`);
        const applied = await captureShot(page, one, file, timeout);
        return { nav, entry: entryOf(vp, file, nav, applied) };
      } finally {
        await page.close();
      }
    }, { stopOnError: true });
    const values = unwrapAll(done);
    const { nav } = values[values.length - 1];
    return { url: args.url, finalUrl: nav.finalUrl, status: nav.status, screenshots: values.map((v) => v.entry) };
  });
});
