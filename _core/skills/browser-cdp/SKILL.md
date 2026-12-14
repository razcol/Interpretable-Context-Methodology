---
name: browser-cdp
description: "Drive a real Chrome browser through fixed, JSON-in/JSON-out scripts built on the Chrome DevTools Protocol. Use for visual tests (screenshots at set viewports, baseline diffs), gathering page context (DOM, accessibility tree, text, console and network errors), scripted interaction (click, type, forms), and cookie/storage handling, on localhost or external sites."
status: provisional (approved 2026-10-04, tested on fixtures and public pages, WSL Chrome headless only)
license: N/A (internal)
---

# Browser CDP

Agents pick a script and fill in arguments. They never write raw CDP or Puppeteer code.
Every script prints exactly one JSON object and exits non-zero on failure.

## Status: provisional

Tested so far: headless Chrome inside WSL2, fixture pages, and public pages.
Not tested: Windows Chrome from WSL, authenticated real sites. Headed mode starts and captures correctly under WSLg, but window visibility was not checked.
**Every time this skill is used, append to `<data-root>/log/browser-cdp/LOG.md`** (what was attempted, outcome, surprises). `<data-root>` is the folder `python3 ../../data-root/data_root.py resolve` prints when run from this skill folder (see "Data root" in `_core/CONVENTIONS.md`). Never create a log file in this skill folder. If you were told not to write outside your task's files, put the same note in your own report instead.

## First-time setup

Read `references/setup.md` once. Short version: `cd` to this skill folder, run `npm install`, confirm Chrome exists.

## Start and stop the browser

Scripts attach to one long-lived Chrome, so cookies and the open tab survive between calls.

```bash
node scripts/browser.js start            # headless, profile "default", port 9333
node scripts/browser.js status
node scripts/browser.js stop
```

Inside a workflow run, never use the default profile or port: start the run's own profile on the CDP port the run's claim gives (`run_claim.py port --kind cdp`, see "Run claims" in `_core/CONVENTIONS.md`), and pass that `--profile` to every script, so two runs never share sign-ins, tabs or screenshots. Use `--profile NAME --port N` on `browser.js start` for a separate login/identity. Each profile has its own cookie jar on disk. The port is stored in the profile state file. Later scripts take `--profile` and do not take `--port`.

`--port` is accepted only by `browser.js`, and by `align.js` in live mode, where it only checks that the profile's browser runs on that port (exit 2, `PORT_MISMATCH`, when it does not). Passing it to `navigate.js`, `snapshot.js`, `interact.js`, `screenshot.js`, `measure.js` or `capture.js` exits USAGE.

`--fresh-context` is accepted only by `navigate.js` and `interact.js`. `snapshot.js` does not have it.

A profile name must match `^[a-z0-9][a-z0-9-]{0,40}$`: lowercase letters, digits and hyphens. `NSS4-handoff` is rejected; `nss4-handoff` is valid.

## Which script to run

| Need | Script | Key arguments | You get |
|------|--------|---------------|---------|
| Is this page reachable and ready? | `navigate.js` | `--url`, `--fresh-context` for a visitor with no cookies or storage | status, final URL, title, ready time |
| Screenshot(s) | `screenshot.js` | `--url`, `--viewports 375x812,1280x800`, `--full-page` or `--selector`, optional `--annotations` / `--annotations-file`, `--shots` / `--shots-file` (several rows from one load), `--ready`, `--concurrency`, `--allow-blank`, `--context auto\|N` with `--context-min` / `--context-max`, `--context-rect x,y,w,h`, `--twin-out DIR` (see "Context framing") | PNG paths, sizes, sha256, per-annotation `applied` results. A blank capture is retaken once, then exit 12 |
| Console, page errors, failed/4xx requests | `capture.js` | `--url`, `--out details.json` | counts plus the first 50 of each |
| Page structure for reasoning | `snapshot.js` | `--url`, `--mode a11y\|dom\|html\|text`, `--selector` | file path plus stats |
| Compare two screenshots | `diff.js` | `--baseline`, `--current`, `--max-diff-ratio`, `--init` | match, diff ratio, diff PNG |
| Does a local page scroll sideways? | `measure.js` | `--url` (localhost or file:// only), `--viewports 1920x1080,1440x900,1100x800`, `--selector`, `--ready`, `--concurrency` | per viewport: `scrollWidth`, `innerWidth`, `overflowPx`, section box, screenshot |
| Click, type, submit, assert | `interact.js` | `--steps '[...]'` (a `screenshot` step takes optional `allowBlank: true`, `context`, `contextMin`, `contextMax`, `contextRect`, `twinOut`), optional `--twin-out DIR`, `--url`, `--fresh-context`, `--secrets-file`, `--responses` | per-step results, console errors, matched responses |
| How far is part A above or below part B (an asterisk against its digits)? | `align.js` | offline `--image PNG --cases FILE` or `--rects FILE`; live `--url`, `--target`, `--part-a`, `--part-b`, optional `--hover`, `--viewport`, `--assert` (see "Alignment measure") | per case: offset in px (+ means A lower), PASS/FAIL, 30/50/70 % sweep |
| Cookies and localStorage | `state.js` | `cookies-get`, `cookies-set`, `storage-get`, ... | redacted values by default |

Snapshot modes:
- `a11y`: "what can a user do here". A JSON list of `{depth, role, name, value?, props?}`. Pages with no semantic headings will have none in this list.
- `dom`: element tree with ids, classes and key attributes. Use it to find selectors and headings (`--max-depth` limits size).
- `text`: the readable content as plain text.
- `html`: raw markup, only when you need it.

## Where output goes

Screenshots, snapshots and `interact.js` screenshots are written to `--out-dir DIR`. The default is `~/.cache/browser-cdp/out` (or `$BCDP_OUT`), never the skill folder. `snapshot.js` and `capture.js` also accept `--out FILE` for an exact path. The JSON result always carries the real paths.

## Output contract

Success: `{"ok": true, ...}` and exit 0. Failure: `{"ok": false, "error": {"code", "message", "details"?}}`.

| Exit | Code examples | Meaning |
|------|---------------|---------|
| 1 | USAGE, FILE_NOT_FOUND | Bad arguments. Fix the call. |
| 2 | BROWSER_NOT_RUNNING, BROWSER_UNREACHABLE, PORT_MISMATCH | Run `browser.js start`. |
| 3 | NAVIGATION_FAILED | Page unreachable (DNS, refused, bad TLS). |
| 4 | ELEMENT_NOT_FOUND | Selector not present within `--timeout`. |
| 5 | TIMEOUT | Navigation or wait exceeded `--timeout` (default 30000 ms; 60000 ms when `--concurrency 2` or more runs several viewport pages at once, see `references/one-render.md`). |
| 6 | ASSERTION_FAILED | An `assert_*` step did not hold, or `align.js --assert` found a case that is not PASS. |
| 10 | DIFF_DETECTED | Only with `diff.js --fail-on-diff`. |
| 11 | OVERFLOW_DETECTED | `measure.js`: at least one viewport scrolls sideways. `error.details` holds the full per-viewport result. |
| 12 | BLANK_CAPTURE | Capture stayed blank after one retake. Both blank PNGs and redacted trace JSON are in `<out-dir>/blank/`. |
| 99 | INTERNAL | Unexpected. Log it in `<data-root>/log/browser-cdp/LOG.md`. |

An HTTP 404 or 500 is not a script failure. Check `status` in the JSON.

## Determinism rules (already built in, do not fight them)

- Each screenshot, snapshot, capture and navigate call opens a fresh tab and closes it after. Each viewport of `screenshot.js` and `measure.js` is its own fresh tab with the cache off, set to its width before the page loads. The viewports of one call load one after the other (default 1 tab; opt in to parallel loads with `--concurrency 2..6`).
- Device scale factor 1, animations and transitions disabled, reduced motion on, fonts awaited, network idle awaited (or the `--ready` element, see `references/one-render.md`).
- File names are `<name>__<W>x<H>[__full|__sel-x].png`. Same command, same names.
- Page text, time, ads and other live content can still change pixels. For diffs on live sites use `--max-diff-ratio` and compare against a baseline from the same machine.

## One render per row

A verify row usually needs one URL at several widths, and a pass often has several rows on one URL. Do not call `screenshot.js` once per row and width. Name all widths in `--viewports` (sequential by default; `--concurrency 2..6` loads them at the same time) and put all rows of that URL in one `--shots` array (one page load per width). Every capture gets an automatic blank-capture guard (DOM content plus pixels, on the tight unannotated image): a blank capture is retaken once, then the call exits 12 with both PNGs and a redacted trace in `<out-dir>/blank/`. `--allow-blank` (or `"allowBlank": true` on a `--shots` row or an `interact.js` `screenshot` step) skips it for an element that is solid on purpose. `--ready CSS` waits for the named element instead of a fixed network-idle wait. Concurrency cap and headed rule, `--shots` schema and output, failure output, `--ready` rules and examples: `references/one-render.md`. Existing calls need no change.

## Annotated screenshots

`screenshot.js` (`--annotations '<json>'` or `--annotations-file FILE`, never both: USAGE) and the `interact.js` `screenshot` action (`annotations: [...]`) can mark up a capture. Marks are a temporary DOM/SVG overlay (`#__bcdp-overlay`, `pointer-events: none`, `z-index: 2147483647`) injected just before the capture and removed in a `finally` right after it, so the page is left untouched and a later clean shot of the same tab has `diffRatio` 0. No image library or new dependency is involved. The code is `scripts/annotate.js`.

Annotations are a JSON array. Bad JSON, a non-array, an unknown `type`, an unknown key or a bad field value is `USAGE` (exit 1).

| `type` | Fields | Draws |
|--------|--------|-------|
| `box` | `selector` or `rect {x,y,width,height}` (one required), `badge` (number or string), `label`, `color`, `padding` (default 4), `all` (default false), `measure` (`height\|width\|size\|top\|bottom`, needs `selector`) | A stroked rectangle around the target. The badge sits on the top-left outer corner; the label sits above the top edge (below the bottom edge when there is no room above). |
| `arrow` | `to` (required) and optional `from`, each `{x,y}` or a CSS selector; `label`, `color` | A line with an arrowhead. A selector end stops at the element's edge, not its center. Without `from` the tail starts 90 px away diagonally. The label sits behind the tail. |
| `badge` | `selector` or both `x` and `y`; `text` (required); `position` `top-left` (default) `\|top-right\|bottom-left\|bottom-right` (selector only); `color`; `all` | A small pill centered on the element's outer corner or on the point. |
| `guide-y` / `guide-x` | `selector` (required); `all`; `edge` (`guide-y`: `top` default `\|bottom\|center`; `guide-x`: `left` default `\|right\|center`); `label`; `color` | A dashed horizontal (`guide-y`) or vertical (`guide-x`) reference line at that edge, with a small pill. It runs across the group (min to max of the matched elements, 8 px beyond each end), or the parent's extent for one element, and a dot marks where each element meets it. |

- Default color is `#ff2d55`. `color` accepts hex, a color name, `rgb()` or `hsl()`. Text is limited to 120 characters. If both `selector` and coordinates are given, the selector wins.
- Coordinates you pass (`rect`, points, `x`/`y`) are in the capture frame: viewport pixels for a normal shot (overlay `position: fixed`), document pixels for `--full-page` / `fullPage` (overlay `position: absolute`, scroll offset added to selector rects), and pixels relative to the element's top-left for `--selector` (overlay clipped to the element; selectors elsewhere on the page only draw where they overlap it). The `rect` in the results uses the same frame.
- Badges and labels are clamped inside the frame, so they never leave the image and stay off the target's center.
- **RTL-safe labels (guaranteed).** The overlay container, its `<svg>` and every label/badge text are forced to `dir="ltr"`, `direction: ltr` and `unicode-bidi: isolate` (`all: initial` does not reset those two), so a label like `2-bullet card` or `h=934px` is never reordered into `bullet card-2` on a Hebrew/Arabic page. Nothing to pass; it holds for every type, including framed shots.
- **`all: true`** (box, badge, guides; needs `selector`): marks EVERY visible match instead of the first one. Elements that are `display:none`, `visibility:hidden` or 0x0 are skipped (counted in `skippedHidden`). Each element gets its own box, badge and label. In `label` / `text` / guide `label`, `{n}` becomes the 1-based position (`"card {n}"` -> `card 2`); a numeric `badge` / `text` counts up from its value (`1, 2, 3`), a string repeats. No visible match -> `applied: false`. Default `false` is the old first-match behavior, unchanged.
- **`measure`** (box): appends the element's rendered size to the label, joined with ` · ` after your `label`: `height` -> `h=934px`, `width` -> `w=320px`, `size` -> `320×934px`, `top` -> `top=412px`, `bottom` -> `bottom=1346px` (e.g. `card 1 · h=934px`). Values are whole px from `getBoundingClientRect()`; `top` / `bottom` are document pixels (viewport value plus scroll), so they do not depend on the scroll. The result carries them: `measured: {height: 934}` (single box), or with `all: true` `measured: {height: [934, 934, 780]}` plus `spread: {height: 154}` (max minus min) and per-element `items[]` (`{n, applied, rect, measured, label}`). That is the card-height proof for a row: one call, numbers in the JSON and in the image.
- **`guide-y` / `guide-x`**: use them to show alignment across cards (prices, CTAs, card tops or bottoms): `{"type":"guide-y","selector":".price","all":true,"label":"price"}`. The pill reads `Δ=24px` when the matched elements differ at that edge, `aligned (0px)` when they do not (`label · Δ=...` with a label), or the coordinate (`y=412px` / `x=1048px`) for one element. The line sits at the first element's edge; the dots show the others. Result: `edge`, `count`, `measured: {<edge>: [document px...]}`, `spread: {<edge>: N}`, `aligned: true|false`, `label` (the pill text), `rect` (the line). In a framed shot (`--context`) the line is cut wherever it would enter a target, and dropped with a `reason` when nothing is left.
- With `all: true` a result is still one entry per annotation: `applied` is true when at least one element was drawn, `all: true`, `matched` (visible elements), `items[]`, and `rect` (union). Bad `all` / `measure` / `edge` values are `USAGE`.
- Each screenshot result (every `screenshots[]` entry, or the step result in `interact.js`) gets `annotations: [{index, type, selector?, applied, rect?, reason?}]`. A selector that is missing, invalid, zero-size or entirely outside the capture area gives `applied: false` with a `reason`; the run still exits 0. Check `applied` before trusting a mark. Without annotations the key is absent and output is unchanged. For an arrow, `selector` is the `to` selector (or the `from` selector when `to` is a point).

```bash
node scripts/screenshot.js --url http://localhost:3000/ --name home --out-dir ./shots \
  --annotations '[{"type":"box","selector":"#cta","badge":1,"label":"primary action"},{"type":"arrow","to":"#price","label":"wrong"}]'

# every card with its height, and a guide across the price blocks (Δ=0 means aligned)
node scripts/screenshot.js --url http://localhost:3000/ --name cards --out-dir ./shots \
  --annotations '[{"type":"box","selector":".card","all":true,"badge":1,"label":"card {n}","measure":"height"},{"type":"guide-y","selector":".card .price","all":true,"label":"price"}]'
```

Annotated PNGs are for humans and reports, not baselines: do not pass them to `diff.js` as the baseline. Take a clean shot for diffs. Re-verify with `bash fixtures/run-annotate.sh [OUT_DIR]` (browser started; it starts the fixture server itself if port 8765 is free). It ends with `fixtures/test-framing.mjs` and `fixtures/test-annotate-multi.mjs` (`all`, `measure`, guides, validation and the RTL glyph-order probe on `fixtures/annotate-multi.html`).

### Context framing and off-target annotations

Opt-in, so a call without the flags below is unchanged (same output, same pixels; `fixtures/run-compat.sh`). `ticket-execution` stages 03b and 05 always pass them.

- `--context auto|N` (needs `--selector`; not with `--full-page`): the PNG is a clip around the target instead of the tight crop. `auto` takes the nearest parent block, with margins between `--context-min` (28 to 400, default 32) and `--context-max` (up to 600, default 160); `N` (1 to 600) is a fixed margin. The clip is clamped to the document. Per shot: `context`, `contextMin`, `contextMax` in `--shots` rows and `screenshot` steps (the top-level flags are defaults).
- `--context-rect x,y,w,h` replays a recorded clip (document pixels) exactly; not with `--context`, `--full-page` or `--shots` (use `contextRect` per shot). With `--selector` the blank check and the twin still use that element.
- `--twin-out DIR` writes the tight unannotated capture as `<DIR>/<name>__<W>x<H>__tight.png` (`<DIR>/<name>__tight.png` in `interact.js`). Order per shot: tight capture and blank check first (the blank check never sees the clip or an overlay), then the twin, then the clip with the overlay.
- Result keys appear only when used: `capture: {clip, target, margins, clamped, source}` and `twin: {path, ..., image}`. `margins` are target-to-clip-edge distances.
- Off-target drawing (every annotation in a framed shot): no pixel is drawn inside the target rect rounded outward by 1 px. A box is stroked at least 4 px outside it (`padding` below 4 is raised to 4); badges and labels sit outside the box in the first of top, bottom, left, right that fits; an arrow stops 4 px short. A target under 28 px, or with text or an element within 6 px, gets an inward-pointing pointer (for narrow targets under 16 px, such as an asterisk, with a short shaft when unlabeled) or an inward-pointing bracket (wider targets) plus an outward label (`form: "callout"`, else `"box"`). Passed coordinates stay relative to the target's top-left. When nothing fits inside the clip, the mark is dropped with `applied: false` and a `reason` mentioning the margin.
- Re-verify with `bash fixtures/run-annotate.sh` (it ends with `fixtures/test-framing.mjs`: `diffPixels` is 0 inside the target and the adjacent digits of `fixtures/framing.html`).

## Alignment measure

`align.js` answers "is the asterisk level with its digits" from pixels, not from DOM boxes (a box is taller than its glyph, so two level boxes can hold glyphs that are not level). It reads the INK rows of two parts in an unannotated scale-1 PNG: offset = middle row of A's ink minus middle row of B's ink, in px, positive when A is lower. Verdict PASS when `|offset| <= 0.5`.

- Rule: background is the most common luminance in the box holding both parts (light or dark text both work); a pixel is ink when its distance from the background is at least a fraction of the strongest ink of either part; a part's ink is its tallest run of ink rows, so an underline or a neighbouring line is dropped. The result carries the 30, 50 and 70 % readings (`sweep`); the verdict uses 50 %, and `stable` says whether all three give the same verdict. `-0` is reported as `0`. A part too faint for the 50 % line gives `NO_INK`, never a guess.
- Offline, no browser: `node scripts/align.js --image shot.png --cases cases.json`, where `cases.json` is `[{"name":"footer1","a":[x0,x1],"b":[x0,x1],"y":[y0,y1]}]` (half-open pixel ranges: A's columns, B's columns, the shared row band; several targets per image). Measure a PNG that has no annotation drawn on it: the unannotated `raw/..__tight.png` twin, or a crop with no overlay.
- Offline from DOM rects, for a row `interact.js` captured (hover, drawer): in the same call, `eval` the two rects (`getBoundingClientRect` as `[x,y,w,h]`) and take a viewport `screenshot`, then `node scripts/align.js --image shot.png --rects rects.json [--origin x,y]` with `[{"name":"drawer","a":[x,y,w,h],"b":[x,y,w,h]}]` (`--origin` is the page position of the PNG's top-left when it is a crop). Ranges are the rects rounded outward and the band is both rects plus `--pad` px (default 2).
- Live, one call: `node scripts/align.js --profile <p> --url URL --target '<css>' --part-a '<css>' --part-b '<css>' [--hover '<css>'] [--viewport 1440x900] [--ready CSS | --wait-for CSS] [--out-dir DIR --name BASE]`. It opens a fresh tab, hovers `--hover` (else scrolls `--target` into view), reads both rects, takes a viewport PNG (`<name>__<W>x<H>__align.png`) and measures it. One viewport per call; call again per width. Output has `rects` (viewport px) and `image` (path, sha256).
- A result with `warnings` means the box border and the background disagree: ink outvoted the background because the ranges are cut tight around solid blocks. Widen the ranges or band before trusting it. Real glyphs do not trigger it.
- `--assert` exits 6 when any case is not PASS (the full result stays in `error.details`). Without it a FAIL is a normal `ok: true` result to read.
- Re-verify with `node fixtures/test-align.mjs` (offline part: `--offline-only`, node only; live part starts its own throwaway browser and fixture server). `fixtures/align-corpus/` holds frozen real captures with `manifest.json` (sha256) and `cases.json` (ranges and expected offsets); never edit or regenerate them.

## Interaction steps

`interact.js` reuses the current tab, so a login flow can span several calls. It stops at the first failing step and reports `failedStep`.
Actions: `goto`, `click`, `hover`, `type`, `press`, `select`, `wait_for` (selector or text), `get_text`, `get_attr`, `eval`, `assert_text`, `assert_url`, `screenshot`.
Full examples: `references/recipes.md`.

| Action | Fields | Notes |
|--------|--------|-------|
| `click` | `selector`, optional `jsClick: true` | `jsClick` waits for the selector, then calls the DOM `.click()` on the element directly. Use it when a fixed overlay (for example the Next.js dev badge) sits over the target and swallows a real pointer click. Result has `jsClick: true`. |
| `hover` | `selector` | Waits for the element to be visible, then moves the pointer over it (`page.hover`). A fixed overlay on top of the element receives the hover instead. |
| `get_attr` | `selector`, `attr` | Result `{attr, value}`; `value` is `null` when the attribute is absent. Truncated at 2000 characters. |
| `eval` | `expression` | Evaluates a read-only DOM inspection expression on the page (for example `document.title` or `[...document.querySelectorAll("a")].length`). The result is scrubbed through the secrets list and returned as `value` (JSON-serializable, over 4000 characters becomes `{truncated, preview}`). |
| `screenshot` | `name`, optional `fullPage: true`, optional `selector`, optional `annotations: [...]`, optional `allowBlank: true` | `fullPage` captures the whole scrollable page. `selector` scrolls the element into view and captures just that element (it wins over `fullPage`). The result has `file` and echoes `fullPage` or `selector`. With `annotations` the result also has `annotations: [{index, type, selector?, applied, rect?, reason?}]` (see "Annotated screenshots"). Bad annotations exit USAGE before any step runs; `annotations` on any other action is USAGE too. The tight unannotated capture is checked for blank first; a blank one is retaken once (a fresh tab with a new navigation, or in place when an earlier step changed the page), then the step fails with exit 12 (`BLANK_CAPTURE`, traces in `<out-dir>/blank/`). `allowBlank: true` skips the check; it is USAGE on any other action. |

`eval` is a safety net, not a sandbox. It refuses with `USAGE` any expression that, after string literals are removed, contains an assignment, `++`/`--`, `new`, `delete`, `fetch`/`XMLHttpRequest`/`WebSocket`/`sendBeacon`, timers, `eval`/`Function`/`import`, storage or `cookie` or `location`/`history` access, or a mutating call (`.click(`, `.submit(`, `.remove(`, `.append*(`, `.setAttribute(`, `.set*(`, `.dispatchEvent(`, `.scroll*(` and similar). Use `click`/`type` steps to change the page, never `eval`.

### Errors keep the evidence

When a step fails, the error is `{"ok": false, "error": {"code", "message", "details"}}` and `details` always holds what was gathered up to that point, scrubbed of secrets exactly like normal output:

- `failedStep`: index of the failing step (`-1` for the `--url` navigation).
- `steps`: results of the steps completed before the failure (same shape as `results` on success; `completed` is the same list, kept for older callers).
- `consoleErrors`: console errors and page errors seen so far (first 20), so a failed probe click or wait never hides an earlier error.
- `responses`: matched `--responses` entries so far (`[]` when none).
- `currentUrl`, plus any step-specific detail such as `selector`.

- `--steps-file` and `--steps` together: the file's steps run first, then `--steps`. Use it for a shared login file followed by the page check.
- `--fresh-context`: the steps run in a new browser context (no cookies, storage or cache from the profile), closed when the call ends. Put a login and the page check in the same call.
- `{"action":"type","selector":"...","secret":"NAME"}` with `--secrets-file FILE` types the value of `NAME=` from that file. The value is replaced by `<secret NAME>` everywhere in the output.
- `--responses 'a,b'` records each response whose URL or request body contains one of the substrings: method, URL, status and the first 2000 characters of the body (long tokens redacted). Use it to read what a form submit returned instead of writing your own Puppeteer listener.

## Secrets

- `state.js` hides cookie and storage values on stdout. `--show-values` prints them. Avoid it.
- `--out` files contain real values (mode 0600). Keep them out of git and out of your replies.
- Never put tokens in commands, scripts or this folder. Log in once in a dedicated profile (see recipes) and let the profile hold the session.
- A test identity for a local dev server goes in a secrets file outside every repo (mode 0600) and is typed with `"secret"` steps. Do not open or print that file.
- Chrome 136+ ignores debug ports on the default profile, so these scripts always use their own profile directory under `~/.cache/browser-cdp/profiles/`.

## Files

- `references/setup.md`: install and verify
- `references/recipes.md`: the first test case, visual regression loop, login reuse, data gathering
- `references/one-render.md`: sequential default and opt-in concurrent viewports, `--shots`, `--ready`, `--concurrency`, the blank-capture guard
- `references/troubleshooting.md`: common failures and fixes
- `fixtures/blank-corpus/`: frozen real PNGs (4 blank, 9 good) with `manifest.json`; `node fixtures/test-blank-corpus.mjs` checks the detector offline (no browser)
- `fixtures/align-corpus/`, `fixtures/align.html`, `fixtures/test-align.mjs`: frozen OND-84 PNGs (`manifest.json` sha256, `cases.json` ranges and expected offsets), a block fixture page served at `/align` by `fixtures/serve.js`, and the offline plus live test of `align.js`
- `fixtures/`: a local test page and server plus `run-all.sh`, `run-extra.sh`, `run-persist.sh`, `run-annotate.sh` to re-verify the scripts after any change. `run-one-render.sh` and `run-compat.sh` need a throwaway browser: `BCDP_HOME=<tmp dir>`, `node scripts/browser.js start --port <free port>`, then `PORT=<free port> OLD=<base copy of this folder> bash fixtures/run-one-render.sh [OUT_DIR]` and `PORT=<free port> bash fixtures/run-compat.sh <base copy of this folder> [OUT_DIR]`. They start their own fixture servers and never use a real site
- `<data-root>/log/browser-cdp/LOG.md`: usage log, keep updating

## Checking a section export

A section exported from Figma is verified at two levels.

- **Level 1, export fidelity.** Screenshot the figma-cli HTML preview (`file://`) at the Figma frame size with `screenshot.js`, then `diff.js --baseline <figma-cli render PNG> --current <screenshot> --max-diff-ratio 1`. Report `diffRatio`. Fonts that are not installed and image smoothing move many pixels, so treat it as a number to compare between runs, not a pass mark.
- **Level 2, in the app.** Run `measure.js --url http://localhost:3000/<route> --selector '#<order>'` at 1920, 1440 and 1100. Exit 0 means no horizontal overflow at any width. Exit 11 means it overflows; `error.details.results` says where and by how much.

`measure.js` refuses any URL that is not `http://localhost`, `http://127.0.0.1` or `file://`. Its fixtures test is `bash fixtures/run-measure.sh [OUT_DIR]` with the browser started.

