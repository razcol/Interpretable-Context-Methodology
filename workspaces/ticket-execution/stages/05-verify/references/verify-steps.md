# Verify steps

`<ws>` is the workspace folder `../../../shared/tools.md` names (the brief gives its real path). `B` is `<checkout>/_core/skills/browser-cdp`, the browser-cdp folder of the same checkout (`<ws>/../../_core/skills/browser-cdp`). `R` is `<runs>/<RUN>/05-verify`. `<app>` is the app root from `implement-record.md`.

## Version and scope

Run this first, before any server and before step 0's early return, so every report, also one where every row is NOT VERIFIED, has its `- version:` line. `V` and `A` are the `version_snapshot.py` commands of `../../../shared/tools.md` ("`A`" is `--work-tree <work tree> --run <RUN> --run-dir <runs>/<RUN>`). `<repo>` is the Repo value of the `repos.md` row whose Root is the plan's `root`.

1. Version. When `implement-record.md` has a `- tree:` line, run `V take $A --compare-tree <that tree>`:
   - `"equals": true`: write `- version: v<M> (tree <id>)` with the record's `- version:` and `- tree:` values.
   - `"equals": false`: the tree changed after stage 04. Run no row and start nothing. Write the report with `- status: blocked (tree changed after stage 04: <files>)`, where `<files>` is what `V diff $A --from-tree <implement-record.md "tree"> --to worktree` lists, and no rows, then return. The orchestrator's route is in `../../../CLAUDE.md` "Orchestrator".
   - No `- tree:` line (a record from before versions): skip the compare, run `V take $A --record`, write its `version` and `tree` on the `- version:` line, and run every row (scope `no version recorded`).
2. Scope. When the previous report (the file `../CONTEXT.md` step 0 moved to `$R/history/`; no move means none) has a `Verified at` column and a `- version: v<N> (tree <id>)` line, run:

   ```bash
   python3 <ws>/tools/reverify_scope.py $A --from-tree <the previous report's tree> --to-tree <the tree from step 1> \
     --plan <runs>/<RUN>/03-plan/plan.md --report $R/history/<that moved file> --repo <repo> \
     --notes <data-root>/workspaces/ticket-execution/repos.md
   ```

   Otherwise every row runs (scope `no previous version`), and a non-zero exit runs every row too (scope names the exit). Run the `rerun` and `new` rows at all their widths against the same 03b baseline. Copy each `carried` row from the previous report with its Result and `Verified at` value unchanged; its Evidence starts `carried from <that Verified at value>: no changed file in scope`, followed by the previous evidence. Keep the carried rows' screenshots in `$R/shots/`.

## Write scope

Everything this stage writes goes under `R` (`<runs>/<RUN>/05-verify/`). One exception: the mock-point files and the changed files restored from `<base ref>` for a Mock Before, all of step 3a, edited in the work tree and restored before the stage returns ("Temporary override"; their backup stays under `R`, the mock data under `R/mock-data/`), and the temporary harness file of `mock-harness.md`, created in the work tree and removed by `harness_guard.py remove` before the stage returns. Do not write `/tmp/*.json` scratch files: pass JSON inline (`--steps '[...]'`) or keep a temporary file inside `R`. Stage 05 workers do not append to `log/browser-cdp/LOG.md` or any other skill log; the orchestrator owns logs.

## Lint

When lint was deferred to this stage, run the command from `<data-root>/workspaces/ticket-execution/repos.md` "Lint" on the changed files. `eslint` ignoring a JSON or config file (for example `He.json`), or printing nothing for it, is an expected no-op, not a failure. Do not retry with another config and do not count it as a lint error.

## Run ports and browser

Runs on other keys or approaches may be verifying at the same time, so this run uses only its own ports and browser profile. Get them once (each call returns the same port again):

```bash
python3 <ws>/../../_core/data-root/run_claim.py port --ws ticket-execution --key <RUN> --kind dev   # DEV
python3 <ws>/../../_core/data-root/run_claim.py port --ws ticket-execution --key <RUN> --kind cdp   # CDP
node $B/scripts/browser.js start --profile <p> --port <CDP>
```

`<p>` is the run id in lowercase (`ond-123` or `ond-123--dev--try-a`); its port and `<p>` are the same in stage 06. Every browser call below carries `--profile <p>`, and `browser.js stop --profile <p>` stops it. Never use the default profile or port: another run's sign-in and tabs live there.

## Server

Skip this section when step 0 of the stage left no row that needs a browser. Write the report with those rows NOT VERIFIED and do not run `up`.

```bash
python3 <ws>/tools/dev_server.py up --app-root <app> --state $R/dev-server.json --port <DEV> --path <first review path>
```

`up` reuses the dev server `03b-baseline` started when it still runs on the same `<app>`; the JSON `port` is then that server's port.

Add `--nm-template` when Notes has `<repo or KEY> nm template: on` (`../../shared/repo-rows.md`). Add `--preload` when `repos.md` Notes has `<repo or KEY> dev prefetch: on` (`../../shared/repo-rows.md`). A reused server keeps the flag it was started with: the JSON `preload` says `on`, `off` or `unknown`, the report says which, and the server is never restarted for it. Rules for the prefetch: `../../../../_core/skills/next-dev-loop-fast/SKILL.md` "Freshness rules".

Run it as a background shell command with no sandbox and full network, then wait for the JSON (up to 10 minutes on a fresh worktree). Use `port` from the JSON for every URL below (it differs from `<DEV>` when `up` reused this app root's server). On exit 6 or 7, read `tail` and the log, fix what the change broke, and run `up` again. An environment failure (AWS, database, VPN) is not the change: record it, mark the rows NOT VERIFIED, and return. Stage 06 reports it.

## Checks

| Check in plan | Command |
|---------------|---------|
| screenshot | `node $B/scripts/screenshot.js --profile <p> --url "http://localhost:<port><path>" --viewports <W>x<H>,... [--selector '<css>' (--context-rect <x>,<y>,<w>,<h> | --context auto)] --name row<N> --out-dir $R/shots --twin-out $R/raw --timeout 120000 [--annotations '[...]']` (see "Annotated screenshots") |
| measure | `node $B/scripts/measure.js --profile <p> --url "http://localhost:<port><path>" --viewports ... [--selector '<css>'] --name row<N> --out-dir $R/shots --timeout 120000` (exit 11 is FAIL; `overflowPx` per width) |
| interact | `node $B/scripts/interact.js --profile <p> --url "http://localhost:<port><path>" --steps '[...]'` with `assert_*` steps for the expected result |
| view source | `curl -s -H 'Cache-Control: no-cache' "http://localhost:<port><path>"` and search the served HTML for the asked markup (heading level, `alt`, `loading="lazy"`, text present in the source) |
| align | `node $B/scripts/align.js --profile <p> --url "http://localhost:<port><path>" --viewport <W>x<H> --target '<css>' --part-a '<css>' --part-b '<css>' [--hover '<css>'] --name row<N> --out-dir $R/raw` (see "Alignment rows") |
| errors | `node $B/scripts/capture.js --profile <p> --url "http://localhost:<port><path>" --out $R/capture-<N>.json` |

Use `--timeout 120000` on the first call to a page; the first compile takes about 30 seconds. Heights for widths: 1920x1080, 1440x900, 1100x800, 768x1024, 375x812.

Extra widths: besides the plan's widths, check one width between each adjacent pair of breakpoints the changed styles use, plus one below the lowest and one above the highest when the plan's widths do not cover them. Read the breakpoints from the changed code (for example the theme's breakpoint values or the media queries in the changed files). An extra width uses the height of the nearest listed width above it (above 1920, use 1080). Check an extra width against the acceptance line only (the change and keep rules below do not apply), and write Evidence `extra width, no baseline` with the file and width.

Change and keep rows, only when `plan.md`'s checklist has a `Kind` column (a plan without one keeps the rules above and in "Annotated screenshots"). Open each after-shot and its baseline `03b-baseline/shots/row<N>__<W>x<H>.png` at every checked width:

- A `kind: change` row whose after-shot matches its baseline at a checked width is FAIL with "after matches baseline at <W>", unless its plan row says `cannot discriminate: <reason>` (then judge it on the acceptance line alone and copy the reason into Evidence).
- When the data that would show the change is missing (live data cannot reproduce or discriminate the row), the "Before NOT VERIFIED" steps apply first, then the "Temporary override" mock runs on its own, with no user request. The row stays NOT VERIFIED only when the mock cannot run or lacks a Mock Before, naming why.
- A `kind: keep` row with a baseline passes only when its after-shot matches the baseline.
- "Matches" is your judgment from the opened screenshots, not a pixel diff. Evidence says what was compared (the baseline file and the width) and names the difference, or says "matches baseline at <W>".

## Annotated screenshots

Every UI row's post-change screenshot — both `change` rows and `keep` rows that pass with no change while verifying the change's domain — is annotated through browser-cdp's DOM/SVG overlay. Do not use `sharp`, `canvas` or an image editor, and do not gate on a pixel diff: this is agent capture plus human review.

- **Name**: use the baseline convention of `03b-baseline/shots/`, `row<N>__<W>x<H>.png` (`--name row<N>` with `screenshot.js`, `"name":"row<N>__<W>x<H>"` in `interact.js`), so `evidence_html.py` pairs Before and Annotated After by filename. The `__sel-<slug>` suffix that `screenshot.js --selector` adds (`row<N>__<W>x<H>__sel-<slug>.png`) is ignored when pairing, so a baseline and an after shot match with different slugs or one without. A `__full` file never pairs.
- **Annotate**: `--annotations '[{"type":"box","selector":"<domain element css>","badge":<N>,"label":"<short>"}]'` on `screenshot.js`, or `"annotations":[...]` in the `interact.js` `screenshot` step. Primitives: `box`, `arrow`, `badge`, `guide-y`, `guide-x`. `--annotations-file <path>` (inside `R`) also works for `screenshot.js`.
- **Same framing as the baseline**: for each row and width with a baseline, take the post-change shot the way the baseline was taken: the same viewport and `--selector`, with the rect from its `- capture:` line in `03b-baseline/baseline-record.md` replayed as `--context-rect <x>,<y>,<w>,<h>` (`"contextRect":{"x":<x>,"y":<y>,"width":<w>,"height":<h>}` in `interact.js`). Always add `--twin-out $R/raw` (`--twin-out` on `interact.js`). A row with no baseline, or one whose edit changed the element so the recorded rect clips it, uses `--context auto` (`"context":"auto"`) and Evidence names the size change. `evidence_html.py` flags a pair whose pixel sizes differ.
- **Scoped, never the whole page**: the evidence shot frames the checked region, the checked element's section through `--selector` or an element `screenshot` step, or a crop of that section's box. A full-page shot is not evidence.
- **Only evidence in `shots/`**: `05-verify/shots/` holds exactly one reviewer image per row and width (`row<N>__<W>x<H>.png`, plus named variants such as `row<N>-<variant>__<W>x<H>.png`). The tight unannotated twin `raw/row<N>__<W>x<H>__tight.png`, full-page captures, uncropped sources, aborted tries and measure images go to `05-verify/raw/`. `evidence_html.py` pairs only the `shots/` reviewer images of both stages; it never reads `raw/`, and lists any other name or subfolder file by path.
- **Domain focus (including `keep` / no-change rows)**: focus annotations on the domain the change addresses — wherever the reviewer needs to look, including `keep` rows that passed with no change. If the ticket changes asterisk alignment, annotate the asterisks on both the changed footer rows and the unchanged `keep` rows (header phone asterisk, contact-block asterisk, table footnote asterisks). If the ticket changes cards, annotate the relevant cards; if it changes a header, annotate the relevant headers.
- **Relevance boundary**: annotate only elements with a real direct or indirect connection to the change (changed targets, or `keep` regression surfaces in the same domain). Never annotate an unrelated element solely because it shares a word or class name (for example, a header in an unrelated file that cannot be directly or indirectly affected by the change). No full-page boxes, no overlapping labels, nothing that covers critical context.
- **Check the JSON**: every entry of the `annotations` array must show `applied: true`. When a selector missed, refine it and re-capture; when no DOM selector fits (for example a pure image or canvas change), say why in `verify-report.md`. `applied: true` only proves a mark was drawn: "Semantic annotations" below decides whether it proves the row.

### Semantic annotations

The mark shows the property the acceptance line tests, on the domain elements that carry it — on both `change` rows and `keep` rows that check that domain. Take it from the plan row's `; annotate:` hint, else from the line. Never box text or a price inside one element to stand for a property of several, and never leave a `keep` row unannotated when its screenshot checks the change's domain subject.

| Row tests | Annotation |
|-----------|------------|
| Equal card or box height | `{"type":"box","selector":"<card container, e.g. .carousel-card>","all":true,"measure":"height"}` on every compared card, plus a `guide-y` across them. Labels show the numbers (`h=934px` vs `h=810px`) |
| Alignment across columns (price, CTA, title at one height) | `all:true` on the aligned elements, plus `guide-y` (rows level) or `guide-x` (columns) |
| Tiny inline target (asterisk, icon, badge next to digits/text) | `{"type":"box","selector":"<exact inline element, e.g. .asterisk>","all":true}` (in a framed shot, `annotate.js` draws an inward-pointing pointer directly at each glyph without touching its pixels); verify on the opened shot that each pointer visibly points at the exact glyph, not floating ambiguously |
| Spacing or gap | `all:true` on the elements either side of the gap, `measure` for the gap |
| Arrow or control state (disabled, hidden) | one `box` or `arrow` on that control, in the state the row names |
| Position or overlap (control over content) | `box` on the control and on the content it must not cover |

- **Same marks Before and After.** In a mock pass (and wherever the baseline can be retaken), annotate Mock Before and Mock After with the same selectors and guides, so the change is the only difference (Before `h=934px` vs `h=810px`, After `h=934px` vs `h=934px`). The 03b baseline stays clean.
- **Unobstructed.** Before the capture, dismiss or scroll clear of cookie bars, fixed bars and chat bubbles (click the banner's accept control in the same fresh context, or scroll the element clear). Never accept a mark that lands on one: re-capture.
- **Open every shot** and check the mark on the picture: it frames the property the line names, on every compared element, with no box on a cookie bar, no label over key content and no unreadable label (RTL pages reorder digits and Latin: keep labels to numbers and short words). A mark that misses the property is re-captured, even with `applied: true`.
- When the installed `annotate.js` ignores `all`, `measure` or a guide (it reports `applied: false` or no change), fall back to one `box` per compared element (`:nth-child(<i>)` selectors) and put the measured numbers in Evidence and the labels. A tool gap is named in the report, never hidden.
- **Compare**: open each post-change screenshot and its baseline `03b-baseline/shots/row<N>__<W>x<H>.png` (when present, read `03b-baseline/baseline-record.md` for rows it skipped), and any ticket attachment. List the differences in Evidence. A row with no baseline says so.

## Alignment rows

A row that says one part is level with, or centered on, another (an asterisk against its digits) is judged on ink, not on boxes or by eye. Use `align.js` live (above), or offline on a clean PNG: `--image $R/raw/row<N>__<W>x<H>__tight.png --cases <file inside $R>` (never an annotated `shots/` image). For a hover or drawer row, take the rects with an `interact.js` `eval` and a viewport `screenshot` in the call that opens it, then `--image <png> --rects <file inside $R>`.

- Evidence quotes `offsetText` and the 30/50/70 `sweep` for each width and names the PNG. PASS needs `verdict: PASS` (`|offset| <= 0.5`). A baseline row is measured the same way on its unannotated 03b image.
- `NO_INK` or a `warnings` entry is not evidence: widen the ranges or band, or mark the row NOT VERIFIED naming it. Opening the PNG stays required (`SKILL.md` "Alignment measure").

A page that needs no login: run the check as a new visitor. An HTTP status is not the check.

A section not on the page (`ELEMENT_NOT_FOUND`) means the CMS page does not include it yet. The row is NOT VERIFIED with "not placed on <path>", not FAIL.

A `TIMEOUT` (exit 5) is not FAIL. Repeat the call once with a larger `--timeout` (for example `240000`). If it times out again, the row is NOT VERIFIED with "timeout at <N> ms".

A `BLANK_CAPTURE` (exit 12) means `screenshot.js` or `interact.js` already retried once and the capture is still blank. Both blank PNGs and redacted trace JSON are under `$R/shots/blank/` (never top-level `$R/shots/`). Open the trace and the PNGs. Never pass `allowBlank` or `--allow-blank` to hide a broken render.
If it stays blank, the row is NOT VERIFIED with "blank capture (exit 12)" and the trace path.

## Pages behind a login

Read the root's row in `<data-root>/workspaces/ticket-execution/repos.md` "Test logins". `L` is its steps file under `<data-root>/workspaces/ticket-execution/logins/`, and `S` is the secrets file that section names (`~/.config/ticket-execution/test-logins.env` by default). Do not open `S`. Each check is one call: a fresh context, the documented sign-in, then the row in the same tab.

```bash
node $B/scripts/interact.js --profile <p> --fresh-context --viewport <W>x<H> --timeout 60000 \
  --url "http://localhost:<port><login path>" --steps-file $L --secrets-file $S --out-dir $R/shots --twin-out $R/raw \
  --steps '[{"action":"goto","url":"http://localhost:<port><path>"}, <row steps>, {"action":"screenshot","name":"row<N>__<W>x<H>","selector":"<css>","contextRect":{...}|"context":"auto","annotations":[{"type":"box","selector":"<changed css>","badge":<N>,"label":"<short>"}]}]'
```

- The sign-in takes about 35 seconds. One `interact.js` call per page and width covers all of that page's remaining rows. The number of sign-ins equals the number of distinct page and width pairs. A second sign-in for the same pair fails the Sign-ins audit row, with one exception: when a page's single sign-in call aborted on an overlay or selector error before reading any evidence (no assert or screenshot result for a row), retry that page once instead of leaving its rows NOT VERIFIED. Record it in the report as `sign-ins: N (1 retry on <page>)`. A call that read evidence and then failed is not retried (except for other data, "Before NOT VERIFIED"), and a retry that aborts again leaves the rows NOT VERIFIED with the failed step.
- PASS when that call shows the acceptance UI. A sign-in done any other way (values typed from a prompt, your own steps, `sessionStorage` written by hand) is NOT VERIFIED with "needs login".
- A root with no "Test logins" row, or a call that fails inside the steps file: NOT VERIFIED with "needs login" and the failed step. A captcha that blocks the sign-in is recorded as such. Do not look for a bypass in the code or the env.
- `screenshot.js`, `measure.js` and `capture.js` open new tabs without the session. On these pages, use the `screenshot` step and `consoleErrors` from `interact.js` instead.

## Form submits

A row whose Check says `submits` sends the form only when the root's "Form submits" in `<data-root>/workspaces/ticket-execution/repos.md` is `yes`. Otherwise the row is NOT VERIFIED with "submit not allowed on this backend" and the browser stays closed for that row. Do not fill the form.

When you submit, add `--responses '<request path or service name>'` and quote the field the row is about (for example `ErrorMessage`) next to the text on screen in Evidence. Do not write your own network listener.

## Before NOT VERIFIED

Before marking a row NOT VERIFIED for lack of data (no record in the state the row needs, an empty list), try other records the account already has, inside the same `interact.js` call: another item of the same list, or another record the account can open. Do not create, edit or delete data to get one. Evidence names the record used.

- When the lack of data shows only after the call, one more call for that page and width is allowed, with other records. Record it as `sign-ins: N (1 retry on <page>, other data)`.
- A page and width gets at most one retry, whatever the cause (an aborted call, "Pages behind a login", or other data); the report names the cause. When the retry also finds no usable record, the row is NOT VERIFIED, naming the missing data and the records tried.

## Temporary override

Stage 05 step 3a, the data-override mock: the real app code on the real page, only its data overridden. It runs on its own, never on a user request, for each row still NOT VERIFIED for lack of data after "Before NOT VERIFIED" when any holds: the plan row's Check ends with `; mock point: <file>` (or a `repos.md` Notes line `- <repo> mock point: <file>: <what it overrides>` names one); `baseline-record.md` has `- needs-mock-data: row <N> (...)`; or live data cannot reproduce or discriminate the row (the edge case is missing, the after-shot matches the baseline for that reason).

No mock point is no reason to stop. When the data boundary in the real app is clear (the prop, fetch or client component where the page gets that data), name it, with its lines, in `verify-report.md` and use it. The row stays NOT VERIFIED only when no clear boundary exists (several services, a gated API, data that needs a write); the report says so.

1. Prepare. Write the smallest data override that gives the row its edge case (for example 4 trims with 5/2/5/3 bullets) and save it in `R/mock-data/` as `override.patch` (a unified diff of the mock point) or `mock-payload.json` (the data). Before the first edit, copy each file to be touched, the mock points and, for the Mock Before, the changed files, to `R/override-backup/<its path in the work tree>`. Do not stage, install or change any other file.
2. Mock Before: the unchanged `<base ref>` code with the override. Restore only the changed files from `<base ref>` (`git -C <work tree> show <base ref>:<path>` over each; a file new in the diff is moved to its backup and left out), then apply the override. Or, only when that is impractical, use a clean temporary worktree at `<base ref>` plus the override, on this run's own ports and under `R`. Capture the row at its page and widths into `R/shots/mock/before/row<N>__<W>x<H>.png`, annotated as "Semantic annotations" says. Open each shot: the bug must show (for example `h=934px` vs `h=810px`). When it does not, the data does not discriminate: change the override once (more extreme data), and when it still does not, there is no Mock Before and the row stays NOT VERIFIED, naming why.
3. Mock After: the fixed code with the same override. Put the changed files back from their backups, apply the same override again, and capture the same page, widths, selectors, annotations and framing into `R/shots/mock/after/row<N>__<W>x<H>.png`. Its sign-in calls (one per page, width and side) are counted apart from the report's `- sign-ins:` line.
4. Result of the row, in the primary table (never a second table):
   - Mock Before reproduces the bug and Mock After shows the fix: `PASS (mocked data)`. It is verified proof (real code, real page, data mocked) and is counted as verified, with the badge always written out.
   - Mock Before reproduces and Mock After does not show the fix: `FAIL (mocked data)`, which starts the FAIL loop like a FAIL row (`../../../CLAUDE.md` "Orchestrator"). Stage 07 lists it as a waiver item.
   - No Mock Before (the bug did not reproduce on the base code): never `PASS (mocked data)`. The row stays NOT VERIFIED with the reason.
5. Revert before step 4 of the stage: copy each backup back over its file. The revert check passes only when `cmp <file> <backup>` matches for every file, `git -C <work tree> status --short` equals what it printed before step 1, and `V take $A --compare-tree <the tree from "Version and scope" step 1>` exits 0 with `"equals": true` (the shared exclusion list applies). Any other exit, or `equals` other than `true`, counts as not reverted. `R/mock-data/` and the shots stay.
6. When the check fails, copy the backups back once and check again. When it still fails, write `- override: NOT REVERTED: <files>` (the `cmp` mismatches and what `V diff $A --from-tree <that tree> --to worktree` lists) and `- status: blocked (override not reverted: <files>)`, turn every `PASS (mocked data)` row into NOT VERIFIED with "override not reverted", keep `R/override-backup/`, and return `blocked: override not reverted`.
7. Delete `R/override-backup/` only after the check passes.

An isolated component harness is not this: no mock point and a page that does not render, a `mockable: yes` row falls back to the harness route in `mock-harness.md` (its steps, control check, `harness_guard.py` cleanup and the `blocked: harness not removed` return). It stays `PASS (mock)` / `FAIL (mock)` in its own mock pass table, because it does not run the full page.

On a scoped re-verify ("Version and scope" step 2) nothing mocked is carried: `reverify_scope.py` carries only a primary Result that is exactly `PASS`, so a `PASS (mocked data)` row runs again (the override is applied again) like any other row it does not carry.

## Report

`R/verify-report.md`:

```markdown
# <KEY> verify

version: 1

- server: http://localhost:<port> from <app> (<reused | started | not started>)
- prefetch: <`on` with the summary line of `python3 <checkout>/_core/skills/next-dev-loop-fast/scripts/prefetch_report.py --log <prefetchLog>` | `off` | `unknown`> (only when `up` printed `preload`)
- lint: <result> (an ignored JSON or config file is a no-op, not a failure)
- review: <verdict of 04b-review/review.json> at <reviewedTo>, <N> open findings (<K> with behaviourChange: true) | not run (older run)
- sign-ins: <N> (add `(1 retry on <page>)` when a page was retried once after an aborted call, or `(1 retry on <page>, other data)` after a retry for other data; at most one retry per page and width)
- result: <N PASS (L live, K mocked data), N FAIL, N NOT VERIFIED> (write `N PASS` alone when K is 0; N counts `PASS` and `PASS (mocked data)` rows, FAIL counts `FAIL` and `FAIL (mocked data)`. When a harness pass ran, append `. Mock pass below: N PASS (mock), N FAIL`)
- version: v<M> (tree <id>)
- scope: <rows re-run, new rows included> re-run, <rows carried> carried (<fullReason, the step 1 or 2 reason, or "scoped">)

| # | Kind | Line | Check | Result | Verified at | Evidence |
|---|------|------|-------|--------|-------------|----------|
| 1 | change | <line> | screenshot 1440, 375 | PASS | v<M> | `shots/row1__1440x900.png` (annotations applied: true), vs baseline `03b-baseline/shots/row1__1440x900.png`: <difference>; matches image-2026...png except <...> |
| 2 | change | <line> | screenshot 1440 | PASS (mocked data) | v<M> | mocked data, real app code: override `<file:lines>`, data `mock-data/override.patch`; Mock Before `shots/mock/before/row2__1440x900.png` (bug reproduces: <numbers>); Mock After `shots/mock/after/row2__1440x900.png` (<numbers>); same selectors and guides on both |

## Data override (temporary, reverted)
<Only when step 3a ran a data override. No table: the rows are in the primary table above.>

- boundary: <file:lines and why it is the data entry, plan mock point | 03b needs-mock-data | found by stage 05>
- data: `05-verify/mock-data/<override.patch | mock-payload.json>`
- before: <base ref> code with the override, bug reproduced: <yes, numbers | no, why>
- override: <file:lines>, backup <05-verify/override-backup/...> (or `NOT REVERTED: <files>`, "Temporary override" step 6); revert check: cmp matched, tree equals true

## Mock pass (temporary harness, removed)
<Only when `mock-harness.md` ran: `- harness:` and `- control:` lines (`mock-harness.md` "Report"), `- result of the mock pass: N PASS (mock), N FAIL (mock)`, and a table whose Result is `PASS (mock)` or `FAIL (mock)`. An isolated component, not the full page.>

## Console and page errors
<New errors per URL, or none.>

## Not verified
<Each row with the reason and what you can do to check it. Or none.>
```

`Kind` is copied from the plan's checklist row (`change` when the plan has no Kind column). `Verified at` is `v<M>` for every row run in this pass, and the previous value for a carried row. A report with no `Verified at` column (a run from before versions) has no previous version: every row runs.

The `- result:` counts are the primary table only, and a `PASS (mocked data)` row is in them (verified, with its badge and the `L live, K mocked data` split). `tools/evidence_html.py` reads that table and line as plain PASS and FAIL, and counts the harness mock pass (a heading containing "Mock pass" and its table of `PASS (mock)` or `FAIL (mock)` rows) apart: a harness row never counts in the primary counts. It embeds the top level of `shots/mock/*` in that section, and `reverify_scope.py` carries only a primary Result that is exactly `PASS`.
