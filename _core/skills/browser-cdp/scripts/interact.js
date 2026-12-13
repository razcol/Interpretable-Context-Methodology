// Usage: node scripts/interact.js (--steps '<json array>' and/or --steps-file FILE; file steps run first) [--url URL] [--new-tab | --fresh-context]
//        [--secrets-file FILE] [--responses 'substr,substr'] [--viewport 1280x800] [--out-dir DIR] [--profile NAME] [--timeout MS]
// Runs steps in order on the current tab (the tab is kept open between calls so later calls continue the flow).
// --fresh-context runs the steps in a new browser context (no cookies, storage or cache) and closes it at the end.
// --responses records responses whose URL or request body contains one of the substrings (status, body start).
// Stops at the first failing step. Actions:
//   {"action":"goto","url":"https://..."}
//   {"action":"click","selector":"css","jsClick":false}   (jsClick:true dispatches DOM .click() on the element, so overlapping fixed widgets cannot intercept it)
//   {"action":"hover","selector":"css"}
//   {"action":"type","selector":"css","text":"...","clear":true}   (clear defaults to true)
//   {"action":"type","selector":"css","secret":"NAME"}   (types NAME from --secrets-file; the value is never printed)
//   {"action":"press","key":"Enter"}
//   {"action":"select","selector":"css","value":"..."}
//   {"action":"wait_for","selector":"css","state":"visible|hidden"}  or  {"action":"wait_for","text":"..."}
//   {"action":"get_text","selector":"css"}
//   {"action":"get_attr","selector":"css","attr":"aria-label"}   (value is null when the attribute is absent)
//   {"action":"eval","expression":"document.title"}   (read-only DOM inspection; mutating expressions are refused; the result is scrubbed)
//   {"action":"assert_text","contains":"...","selector":"css(optional, default body)"}
//   {"action":"assert_url","contains":"..."}
//   {"action":"screenshot","name":"file-base","fullPage":false,"selector":"css(optional)","annotations":[...](optional),"allowBlank":false(optional)}
//     framing (opt-in, annotate.js): "context":"auto"|N (needs selector), "contextMin", "contextMax", "contextRect":{x,y,width,height}, "twinOut":"dir";
//     --twin-out DIR is the default twinOut. The reviewer image is then a clip around the target with off-target annotations (result: capture),
//     and the tight unannotated twin is written as <twinOut>/<name>__tight.png (result: twin). Without these keys nothing changes.
//     blank-capture check: the tight unannotated capture is checked (DOM content + pixels, scripts/blank.js) before any overlay is drawn. A blank
//     capture is retaken once (a fresh tab with a new navigation, or in place when an earlier step changed the page state), then the step fails
//     with exit 12 (BLANK_CAPTURE); both PNGs and a redacted trace JSON are in <out-dir>/blank/. allowBlank:true skips the check for a legitimately solid element.
//     annotations: box/arrow/badge marks drawn in a temporary overlay removed right after capture (schema: scripts/annotate.js);
//     the result then has annotations: [{index, type, selector?, applied, rect?, reason?}]. A missing selector gives applied:false, not a failure.
// On a failing step the error carries details.consoleErrors, details.responses and details.steps (steps completed so far), scrubbed like normal output.
import fs from 'node:fs';
import path from 'node:path';
import { parseArgs, run, withBrowser, freshPage, gotoStable, freezeAnimations, parseViewport, ensureDir, fileInfo, profileOf, timeoutOf, waitForSelector, CliError, EXIT, DEFAULT_OUT } from './lib.js';
import { validateAnnotations, withAnnotations, captureFramed, validateFraming } from './annotate.js';
import { probeDomContent, checkBlank, blankStem, allocateBlankPrefix, saveBlankArtifact } from './blank.js';

const ACTIONS = ['goto', 'click', 'hover', 'type', 'press', 'select', 'wait_for', 'get_text', 'get_attr', 'eval', 'assert_text', 'assert_url', 'screenshot'];

async function settle(page) {
  try {
    await page.waitForNetworkIdle({ idleTime: 300, timeout: 5000 });
  } catch {
    /* best effort */
  }
}

function parseSteps(raw, from) {
  let steps;
  try {
    steps = JSON.parse(raw);
  } catch (e) {
    throw new CliError('USAGE', `Steps in ${from} are not valid JSON: ${e.message}`, EXIT.USAGE);
  }
  if (!Array.isArray(steps)) throw new CliError('USAGE', `Steps in ${from} must be a JSON array`, EXIT.USAGE);
  return steps;
}

// With both, the file's steps run first (a shared login), then --steps.
function loadSteps(args) {
  if (!args.steps && !args.stepsFile) throw new CliError('USAGE', 'Provide --steps JSON or --steps-file FILE', EXIT.USAGE);
  let fileRaw;
  if (args.stepsFile) {
    try {
      fileRaw = fs.readFileSync(args.stepsFile, 'utf8');
    } catch {
      throw new CliError('FILE_NOT_FOUND', `Steps file not readable: ${args.stepsFile}`, EXIT.USAGE);
    }
  }
  const steps = [
    ...(fileRaw !== undefined ? parseSteps(fileRaw, '--steps-file') : []),
    ...(args.steps ? parseSteps(args.steps, '--steps') : []),
  ];
  if (steps.length === 0) throw new CliError('USAGE', 'Steps must be a non-empty JSON array', EXIT.USAGE);
  steps.forEach((s, i) => {
    if (!s || !ACTIONS.includes(s.action)) throw new CliError('USAGE', `Step ${i}: unknown action "${s && s.action}". Allowed: ${ACTIONS.join(', ')}`, EXIT.USAGE);
    if (s.annotations !== undefined) {
      if (s.action !== 'screenshot') throw new CliError('USAGE', `Step ${i} (${s.action}): "annotations" is only valid on a screenshot step`, EXIT.USAGE);
      validateAnnotations(s.annotations, `Step ${i} annotations`);
    }
    const framingKeys = ['context', 'contextMin', 'contextMax', 'contextRect', 'twinOut'].filter((k) => s[k] !== undefined);
    if (framingKeys.length) {
      if (s.action !== 'screenshot') throw new CliError('USAGE', `Step ${i} (${s.action}): ${framingKeys.map((k) => `"${k}"`).join(', ')} only valid on a screenshot step`, EXIT.USAGE);
      validateFraming(s, `Step ${i} (screenshot)`, { fullPage: s.fullPage === true });
    }
    if (s.allowBlank !== undefined) {
      if (s.action !== 'screenshot') throw new CliError('USAGE', `Step ${i} (${s.action}): "allowBlank" is only valid on a screenshot step`, EXIT.USAGE);
      if (typeof s.allowBlank !== 'boolean') throw new CliError('USAGE', `Step ${i} (screenshot): "allowBlank" must be a boolean`, EXIT.USAGE);
    }
  });
  return steps;
}

const need = (s, i, key) => {
  if (s[key] === undefined) throw new CliError('USAGE', `Step ${i} (${s.action}) needs "${key}"`, EXIT.USAGE);
  return s[key];
};

// KEY=VALUE lines; blank lines and # comments ignored; surrounding quotes stripped.
function loadSecrets(file) {
  if (!file) return {};
  let text;
  try {
    text = fs.readFileSync(file, 'utf8');
  } catch {
    throw new CliError('FILE_NOT_FOUND', `Secrets file not readable: ${file}`, EXIT.USAGE);
  }
  const out = {};
  for (const line of text.split(/\r?\n/)) {
    const m = /^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$/.exec(line);
    if (m && !line.trimStart().startsWith('#')) out[m[1]] = m[2].replace(/^(['"])(.*)\1$/, '$2');
  }
  return out;
}

// Secret values must never reach stdout, even inside page text or error messages.
function scrub(value, secrets) {
  let json = JSON.stringify(value);
  for (const [name, v] of Object.entries(secrets)) {
    if (v) json = json.split(JSON.stringify(v).slice(1, -1)).join(`<secret ${name}>`);
  }
  return JSON.parse(json);
}

// Best-effort guard for the eval action: only expressions that read the DOM. String and template literals are
// stripped first so quoted text such as a[href="x"] does not trip the checks. This is a safety net, not a sandbox.
const EVAL_DENY = [
  [/(^|[^=!<>])=(?![=>])/, 'assignment'],
  [/\+\+|--/, 'increment/decrement'],
  [/\b(delete|new|import|eval|Function|fetch|XMLHttpRequest|WebSocket|sendBeacon|setTimeout|setInterval|localStorage|sessionStorage|indexedDB|cookie|location|history|alert|confirm|prompt)\b/, 'forbidden identifier'],
  [/\.\s*(click|submit|focus|blur|remove|replaceWith|replaceChildren|append|prepend|appendChild|removeChild|insertBefore|insertAdjacentHTML|insertAdjacentElement|setAttribute|removeAttribute|toggleAttribute|toggle|add|dispatchEvent|write|writeln|open|close|reset|scroll\w*|set\w*|execCommand|requestFullscreen|play|pause|click\w*)\s*\(/, 'mutating call'],
];
function assertReadOnlyExpression(expr) {
  const stripped = expr
    .replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*/g, '')
    .replace(/'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`(?:\\.|[^`\\])*`/g, '""');
  for (const [re, why] of EVAL_DENY) {
    if (re.test(stripped)) throw new CliError('USAGE', `eval expression refused (${why}). Only read-only DOM inspection is allowed.`, EXIT.USAGE);
  }
}

const redactBody = (t) => t.replace(/[A-Za-z0-9+/_=-]{32,}/g, '<redacted>').slice(0, 2000);

run(async () => {
  const args = parseArgs(process.argv.slice(2), {
    strings: ['steps', 'steps-file', 'url', 'viewport', 'out-dir', 'profile', 'timeout', 'secrets-file', 'responses', 'twin-out'],
    booleans: ['new-tab', 'fresh-context'],
  });
  const steps = loadSteps(args);
  const secrets = loadSecrets(args.secretsFile);
  steps.forEach((s, i) => {
    if (s.secret !== undefined && secrets[s.secret] === undefined) {
      throw new CliError('USAGE', `Step ${i}: secret "${s.secret}" is not in ${args.secretsFile ? 'the secrets file' : '--secrets-file (not given)'}`, EXIT.USAGE);
    }
  });
  if (args.twinOut !== undefined && (typeof args.twinOut !== 'string' || args.twinOut.trim() === '')) throw new CliError('USAGE', '--twin-out must be a directory path', EXIT.USAGE);
  const timeout = timeoutOf(args);
  const outDir = ensureDir(args.outDir || DEFAULT_OUT);
  const vp = parseViewport(args.viewport || '1280x800');
  const watch = (args.responses || '').split(',').map((x) => x.trim()).filter(Boolean);

  try {
    return scrub(await withBrowser(profileOf(args), (browser) => runSteps(browser, args, steps, secrets, { timeout, outDir, vp, watch })), secrets);
  } catch (e) {
    if (e instanceof CliError && e.details) e.details = scrub(e.details, secrets);
    if (e && e.message) e.message = scrub(e.message, secrets);
    throw e;
  }
});

async function runSteps(browser, args, steps, secrets, { timeout, outDir, vp, watch }) {
  const context = args.freshContext ? await browser.createBrowserContext() : null;
  try {
    let page;
    if (context) {
      page = await freshPage(context, vp);
    } else if (!args.newTab) {
      // Only real content tabs count. Chrome also exposes internal pages (chrome://omnibox-popup..., devtools) as "pages".
      const pages = (await browser.pages()).filter((p) => !p.isClosed() && /^(https?:|file:|about:blank$)/.test(p.url()));
      page = [...pages].reverse().find((p) => p.url() !== 'about:blank') || pages[pages.length - 1];
    }
    if (!page) page = await freshPage(browser, vp);
    else await page.setViewport({ ...vp, deviceScaleFactor: 1 });

    const consoleErrors = [];
    page.on('console', (m) => m.type() === 'error' && consoleErrors.push(m.text()));
    page.on('pageerror', (e) => consoleErrors.push(`pageerror: ${e.message}`));

    const pending = [];
    if (watch.length) {
      page.on('response', (res) => {
        const req = res.request();
        const hay = `${res.url()}\n${req.postData() || ''}`;
        const matched = watch.find((w) => hay.includes(w));
        if (!matched) return;
        pending.push(
          res
            .text()
            .then((t) => redactBody(t))
            .catch(() => null)
            .then((body) => ({ match: matched, method: req.method(), url: res.url(), status: res.status(), body })),
        );
      });
    }

    const results = [];
    // True once a step may have changed the page (open drawer, hover, typed text): a blank retake then repaints this tab in place
    // instead of reloading. Unknown state counts as changed: with no --url the tab comes from an earlier call.
    let mutatedSinceNav = !args.url;
    // Evidence gathered so far is attached to every failure, so a failed probe never wipes out earlier console errors.
    const fail = async (label, e, extra = {}) => {
      const timedOut = e && e.name === 'TimeoutError';
      const base = e instanceof CliError ? e : new CliError(timedOut ? 'TIMEOUT' : 'STEP_FAILED', e && e.message ? e.message : String(e), timedOut ? EXIT.TIMEOUT : EXIT.INTERNAL);
      const responses = await Promise.all(pending).catch(() => []);
      return new CliError(base.code, `${label} failed: ${base.message}`, base.exit, {
        ...(base.details || {}),
        ...extra,
        steps: results,
        completed: results,
        currentUrl: page.url(),
        consoleErrors: consoleErrors.slice(0, 20),
        responses,
      });
    };

    if (args.url) {
      try {
        const nav = await gotoStable(page, args.url, { timeout });
        results.push({ step: -1, action: 'goto(--url)', status: nav.status, url: nav.finalUrl });
        mutatedSinceNav = false;
      } catch (e) {
        throw await fail('--url navigation', e, { failedStep: -1 });
      }
    }

    for (let i = 0; i < steps.length; i++) {
      const s = steps[i];
      try {
        const r = { step: i, action: s.action };
        switch (s.action) {
          case 'goto': {
            const nav = await gotoStable(page, need(s, i, 'url'), { timeout });
            Object.assign(r, { status: nav.status, url: nav.finalUrl });
            mutatedSinceNav = false;
            break;
          }
          case 'click': {
            const el = await waitForSelector(page, need(s, i, 'selector'), timeout, { visible: true });
            if (s.jsClick === true) {
              await el.evaluate((e) => e.click());
              r.jsClick = true;
            } else {
              await el.click();
            }
            await settle(page);
            mutatedSinceNav = true;
            break;
          }
          case 'hover': {
            await waitForSelector(page, need(s, i, 'selector'), timeout, { visible: true });
            await page.hover(s.selector);
            mutatedSinceNav = true;
            break;
          }
          case 'type': {
            const el = await waitForSelector(page, need(s, i, 'selector'), timeout, { visible: true });
            if (s.clear !== false) await el.evaluate((e) => { e.focus(); if ('value' in e) e.value = ''; });
            if (s.secret !== undefined) {
              await el.type(String(secrets[s.secret]));
              r.secret = s.secret;
            } else {
              await el.type(String(need(s, i, 'text')));
            }
            mutatedSinceNav = true;
            break;
          }
          case 'press':
            await page.keyboard.press(need(s, i, 'key'));
            await settle(page);
            mutatedSinceNav = true;
            break;
          case 'select': {
            await waitForSelector(page, need(s, i, 'selector'), timeout);
            const chosen = await page.select(s.selector, String(need(s, i, 'value')));
            if (chosen.length === 0) throw new CliError('ELEMENT_NOT_FOUND', `Option "${s.value}" not found in ${s.selector}`, EXIT.ELEMENT);
            await settle(page);
            mutatedSinceNav = true;
            break;
          }
          case 'wait_for':
            if (s.text !== undefined) {
              await page.waitForFunction((t) => document.body && document.body.innerText.includes(t), { timeout }, String(s.text));
            } else {
              await waitForSelector(page, need(s, i, 'selector'), timeout, s.state === 'hidden' ? { hidden: true } : { visible: true });
            }
            break;
          case 'get_text': {
            const el = await waitForSelector(page, need(s, i, 'selector'), timeout);
            r.text = (await el.evaluate((e) => e.innerText)).slice(0, 2000);
            break;
          }
          case 'get_attr': {
            const el = await waitForSelector(page, need(s, i, 'selector'), timeout);
            const attr = String(need(s, i, 'attr'));
            const v = await el.evaluate((e, a) => e.getAttribute(a), attr);
            r.attr = attr;
            r.value = scrub(v === null ? null : String(v).slice(0, 2000), secrets);
            break;
          }
          case 'eval': {
            const expression = String(need(s, i, 'expression'));
            assertReadOnlyExpression(expression);
            const v = await page.evaluate(expression);
            let json = JSON.stringify(v === undefined ? null : v);
            if (json.length > 4000) json = JSON.stringify({ truncated: true, preview: json.slice(0, 4000) });
            r.value = scrub(JSON.parse(json), secrets);
            break;
          }
          case 'assert_text': {
            const text = await page.evaluate((sel) => (sel ? document.querySelector(sel) : document.body)?.innerText ?? null, s.selector || null);
            if (text === null) throw new CliError('ELEMENT_NOT_FOUND', `Selector "${s.selector}" not found`, EXIT.ELEMENT);
            if (!text.includes(String(need(s, i, 'contains')))) throw new CliError('ASSERTION_FAILED', `Text does not contain "${s.contains}"`, EXIT.ASSERT);
            break;
          }
          case 'assert_url':
            if (!page.url().includes(String(need(s, i, 'contains')))) throw new CliError('ASSERTION_FAILED', `URL "${page.url()}" does not contain "${s.contains}"`, EXIT.ASSERT);
            break;
          case 'screenshot': {
            const safeName = String(need(s, i, 'name')).replace(/[^a-zA-Z0-9._-]/g, '-');
            const file = path.join(outDir, `${safeName}.png`);
            const fullPage = s.fullPage === true;
            // The blank check runs on the tight unannotated capture, before any overlay is drawn.
            const fr = validateFraming(s, `Step ${i} (screenshot)`, { fullPage });
            const twinDir = fr.twinOut !== undefined ? fr.twinOut : args.twinOut;
            const twinFile = twinDir ? path.join(twinDir, `${safeName}__tight.png`) : undefined;
            const takeOnce = async (target) => {
              await freezeAnimations(target);
              let el = null;
              if (s.selector !== undefined) {
                el = await waitForSelector(target, s.selector, timeout, { visible: true });
                await el.evaluate((e) => e.scrollIntoView({ block: 'center', inline: 'center' }));
              }
              if (fr.context || fr.contextRect || twinFile) return captureFramed(target, el, { ...fr, fullPage, annotations: Array.isArray(s.annotations) ? s.annotations : [], allowBlank: s.allowBlank === true }, file, twinFile);
              const shoot = (opts) => (el ? el.screenshot(opts) : target.screenshot({ ...opts, fullPage }));
              const annotated = () => withAnnotations(target, s.annotations, el ? { target: el } : { fullPage }, () => shoot({ path: file }));
              if (s.allowBlank) return { blank: false, applied: (await annotated()).annotations };
              const dom = await probeDomContent(target, el, { fullPage });
              const withNotes = Array.isArray(s.annotations) && s.annotations.length > 0;
              const rawBuf = Buffer.from(await shoot(withNotes ? {} : { path: file }));
              const check = checkBlank(rawBuf, dom);
              if (check.blank) {
                fs.rmSync(file, { force: true });
                return { blank: true, rawBuf, check };
              }
              return { blank: false, applied: withNotes ? (await annotated()).annotations : undefined };
            };
            let res = await takeOnce(page);
            let retake;
            if (res.blank) {
              const vpStr = `${vp.width}x${vp.height}`;
              const prefix = allocateBlankPrefix(path.join(outDir, 'blank'), blankStem(safeName, vpStr));
              const retakeMode = mutatedSinceNav ? 'repaint-in-place' : 'fresh-tab';
              const meta = (check) => ({ script: 'interact.js', maxTries: 2, retakeMode, url: page.url(), finalUrl: page.url(), viewport: vpStr, name: safeName, selector: s.selector, fullPage, check });
              const art1 = saveBlankArtifact(outDir, prefix, 1, res.rawBuf, meta(res.check));
              if (retakeMode === 'fresh-tab') {
                const retakePage = await freshPage(context || browser, vp);
                try {
                  await gotoStable(retakePage, page.url(), { timeout });
                  res = await takeOnce(retakePage);
                } finally {
                  await retakePage.close().catch(() => {});
                }
              } else {
                await page.evaluate(() => { window.scrollTo(0, 0); return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))); });
                await page.evaluate(() => (document.fonts ? document.fonts.ready.then(() => true) : true));
                await settle(page);
                res = await takeOnce(page);
              }
              if (res.blank) {
                const art2 = saveBlankArtifact(outDir, prefix, 2, res.rawBuf, meta(res.check));
                fs.rmSync(file, { force: true });
                throw new CliError('BLANK_CAPTURE', `Screenshot "${s.name}" stayed blank after 2 tries (${res.check.reason})`, EXIT.BLANK, { name: s.name, viewport: vpStr, tries: 2, retakeMode, traces: [art1.jsonPath, art2.jsonPath], pngs: [art1.pngPath, art2.pngPath] });
              }
              retake = { tries: 2, recovered: true, mode: retakeMode, blankTry1: art1.jsonPath };
            }
            if (s.selector !== undefined) r.selector = s.selector;
            else if (fullPage) r.fullPage = true;
            r.file = fileInfo(file);
            if (res.applied) r.annotations = res.applied;
            if (res.capture) r.capture = res.capture;
            if (res.twin) r.twin = res.twin;
            if (retake) r.retake = retake;
            break;
          }
          default:
            break;
        }
        results.push(r);
      } catch (e) {
        throw await fail(`Step ${i} (${s.action})`, e, { failedStep: i });
      }
    }
    await settle(page);
    const responses = await Promise.all(pending);
    return {
      currentUrl: page.url(),
      stepsRun: steps.length,
      results,
      consoleErrors: consoleErrors.slice(0, 20),
      ...(watch.length ? { responses } : {}),
      ...(context ? { freshContext: true } : {}),
    };
  } finally {
    if (context) await context.close().catch(() => {});
  }
}
