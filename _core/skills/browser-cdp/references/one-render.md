# One render per verify row

`screenshot.js` and `measure.js` load all viewports of a call at the same time. `screenshot.js --shots` also takes every row that shares a URL from one page load per width. Use it when a verify pass has several rows on the same URL, or when one row has several widths, on a dev server where each page load is slow.

## What stays the same

- Each viewport is its own page load at that width, with the browser cache off. The viewport is set before the page loads, because pages read `window.innerWidth` at mount. "Load once, then resize" does not give the same page.
- Without the new options, a call gives the same JSON, file names, PNG bytes and exit codes as before. Only the wall time drops.

## Concurrent viewports (both scripts)

`--concurrency N` (1 to 6, default 3) sets how many viewports load at once. Anything else is USAGE.

- Tabs start in `--viewports` order. Results come back in that order, whatever order they finish.
- Chrome shows only one tab per window, and a hidden tab gets no animation frames. So when more than one tab runs at once, each gets its own window and renders like a lone foreground tab. Opening three windows costs about 1 s.
- A headed browser always runs one at a time. A single viewport, or `--concurrency 1`, uses one ordinary tab as before.
- Each extra tab is one more render on the server, and on a CMS-backed app about 10 to 12 more parallel CMS queries. If the server or CMS struggles, use `--concurrency 1`.
- If a viewport fails, no new tab starts, running tabs finish, and the error is the one of the first failed viewport in `--viewports` order. Files of other viewports may already be written. With a width repeated but not next to its twin (`A,B,C,A`), the repeat runs in A's worker and can stop C before it starts, so the error can differ from a one-by-one run.
- Concurrent loads on a slow dev server take longer each. When more than one viewport page runs at once and the call has no `--timeout`, the default is 60000 ms instead of 30000 ms (for `--shots`, counted over the widths that have rows). A lone viewport, `--concurrency 1` and a headed browser keep 30000 ms. `--timeout MS` always wins. Only the wait before a failing call gives up changes.

## Several rows from one load (`screenshot.js --shots`)

`--shots '<json array>'` or `--shots-file FILE` (not both; the file is at most 256 KB). Each element is one verify row:

```json
[{"name":"row3","selector":"#hero"},
 {"name":"row4","selector":".faq","annotations":[{"type":"box","selector":".faq h2","badge":4}]},
 {"name":"row5"},
 {"name":"row6","fullPage":true,"viewports":["1440x900"]}]
```

| Key | Meaning |
|-----|---------|
| `name` | Required. File base name, `^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$`, so a file cannot leave `--out-dir`. |
| `selector` | Capture that element. |
| `fullPage` | `true` captures the whole page. Not with `selector`. With neither, the row is a viewport shot. |
| `annotations` | The same array as `--annotations` (see "Annotated screenshots" in `../SKILL.md`). Only this row gets them. |
| `viewports` | Optional. Widths for this row, each one also in `--viewports`. Default: all of them. |

Rules, all USAGE (exit 1) when broken: no unknown key; 1 to 50 rows; no two rows writing the same file; `--viewports` lists each width once; `--shots` cannot be combined with `--selector`, `--full-page`, `--name`, `--annotations` or `--annotations-file`. `--wait-for`, `--ready`, `--timeout`, `--concurrency` and `--out-dir` apply to the whole call.

Files are named as one old call per row would write them: `<name>__<W>x<H>[__full|__sel-<slug>].png`. Row names such as `row<N>` therefore pair up in the evidence report as before.

Output:

```json
{"ok": true, "url": "...", "finalUrl": "...", "status": 200,
 "pages": [{"viewport": "375x812", "status": 200, "finalUrl": "...", "networkSettled": true}],
 "screenshots": [{"name": "row3", "viewport": "375x812", "path": "...", "bytes": 1, "sha256": "...", "image": {"width": 375, "height": 90}, "networkSettled": true, "selector": "#hero"}]}
```

`screenshots` is in row order, then viewport order. `selector` and `fullPage` come last and appear only on rows that have them. `annotations` appears only on rows with annotations. Key order inside an entry is not a contract.

Inside one page the captures run as: viewport shots, then element shots, then full-page shots, each group in row order. Before every capture after the first the page scrolls to the top, so an element capture starts as it would after a fresh load. The pixels equal one load per row (checked in `fixtures/run-one-render.sh`). A page that changes after scrolling (reveal-once content, a header that stays collapsed) can still differ from a fresh load: give that row its own call.

A failing row does not stop the others. The call finishes every row, then exits with the code of the first failure and puts the whole result in `error.details`: `{url, finalUrl, status, pages, screenshots, failed: [{name, viewport, code, message, details?}]}`. A page that does not load fails each of its rows with that code.

## `--ready CSS` (both scripts)

Replaces the fixed 500 ms network-idle wait. After `load`, wait until the element exists, is visible (non-zero box, not `visibility: hidden`) and every `img` inside it that is not `loading="lazy"` has loaded, then wait for fonts. Never found: `ELEMENT_NOT_FOUND` (exit 4). Found but never ready within `--timeout`: `TIMEOUT` (exit 5). Both carry `details.selector`.

- Name the element whose content the row checks, so the wait is for that content and not for the network.
- With `--ready`, `networkSettled` is `null` (idle was not measured) and the entry has `ready: "<css>"`.
- `--ready` and `--wait-for` together are USAGE. Without `--ready` the wait is as before.

## `measure.js`

Gets `--concurrency` and `--ready`, not `--shots`: overflow belongs to the page at a width, so a second selector on the same load adds no overflow information. Output and exit 11 are as before.

## Examples

```bash
# one row, three widths: three page loads at the same time
node scripts/screenshot.js --url http://localhost:3000/ --viewports 375x812,1440x900,1920x1080 \
  --selector '#hero' --name row3 --out-dir ./shots --timeout 60000

# three rows on one URL: three page loads in total, not nine
node scripts/screenshot.js --url http://localhost:3000/ --viewports 375x812,1440x900,1920x1080 --out-dir ./shots --timeout 60000 \
  --shots '[{"name":"row3","selector":"#hero"},{"name":"row4","selector":"#faq"},{"name":"row5","selector":"footer"}]'
```

The gain is per URL. Rows on different URLs share nothing and only get the concurrent widths.

## Tests

`PORT=<free> BCDP_HOME=<tmp> bash fixtures/run-one-render.sh` (the timeout default checks t1 to t3 take about 100 s) and `... bash fixtures/run-compat.sh <base copy of this folder>`. Both need a throwaway browser; see "Files" in `../SKILL.md`.
