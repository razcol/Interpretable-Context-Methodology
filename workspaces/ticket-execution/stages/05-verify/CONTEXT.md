# Stage 05: Verify

version: 1

Check each acceptance line in the running app with a headless browser, and record PASS, FAIL or NOT VERIFIED (`PASS (mocked data)` or `FAIL (mocked data)` for a row proven only on overridden data, with a Mock Before and a Mock After). The dev server stays up for stage 06. The report's first line is `version: 1`.

## Inputs

| Source | File/Location | Section/Scope | Why |
|--------|--------------|---------------|-----|
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | "Acceptance checklist", "Review URLs", "root", "app root" | What to check, where, at which widths; the repo row |
| Stage 04 | `<runs>/<RUN>/04-implement/implement-record.md` | Full file | Work tree, app root, files, lint state |
| Stage 04b | `<runs>/<RUN>/04b-review/review.json`, when it exists | "verdict", open "findings", "behaviourChange" | The review result for the report's `- review:` line; no file means no review ran (an older run), which is not an error |
| Stage 01 | `<runs>/<RUN>/01-intake/attachments/` | Images the checklist names | What it should look like |
| Stage 05 | `<runs>/<RUN>/05-verify/history/<version>-verify-report.md`, the file step 0 moved (none on a first pass) | Full file, the previous pass | Carried rows |
| Run records | `../../shared/run-records.md` | "Pass history" | The move at the start and its file name |
| Stage 03b | `<runs>/<RUN>/03b-baseline/baseline-record.md` | Full file (when present) | Baseline server, rows captured, widths, rows with no baseline, `- needs-mock-data:` rows |
| Stage 03b | `<runs>/<RUN>/03b-baseline/shots/` | `row<N>__<W>x<H>.png` (when present) | The Before shot each post-change screenshot is compared with |
| Steps | `references/verify-steps.md` | Full file | Version and scope, server, browser commands, report shape |
| Mock harness | `references/mock-harness.md` | Full file, only for a `mockable: yes` row whose page does not render | The harness route, its control check, and its removal |
| Tools | `../../shared/tools.md` | "run_claim.py", "dev_server.py", "version_snapshot.py", "reverify_scope.py", "Writing records" | The run's ports, start or reuse the server |
| Browser | `../../../../_core/skills/browser-cdp/SKILL.md` | "Which script to run", "Output contract", "Interaction steps" | Screenshots, annotations, measure, interact, capture |
| Dev loop | `../../../../_core/skills/next-dev-loop-fast/SKILL.md` | "Start or reuse the server", "Freshness rules" | Whether and how the server starts with the prefetch, and the rules that keep loads fresh |
| Repos | `<data-root>/workspaces/ticket-execution/repos.md` | The root's row (its Repo value), "Test logins" (the root's row), and "Notes" lines for the run's key and repo | Sign-in steps file, secret key names, form submits, re-verify scope |
| Repo rows | `../../shared/repo-rows.md` | "Test logins" | What Session and Form submits mean |

## Process

0. Crash recovery first: when `05-verify/harness-manifest.json` or `harness-dev-server.json` exists, stop that server and run `harness_guard.py remove` (`references/mock-harness.md` "Steps", crash recovery); on exit 3 return `blocked: harness not removed`. Then, when `verify-report.md` exists, move it to `05-verify/history/<version>-verify-report.md` (`../../shared/run-records.md` "Pass history"); that moved file is the previous report. Then sort the checklist before any server or browser. When "Form submits" is not `yes`, every row that sends a form is NOT VERIFIED with "submit not allowed", and it gets no browser. A row whose Check says `not checkable locally` is NOT VERIFIED with that text, and it gets no browser. When no row remains, write the report (after step 0a) and return. Do not start the server or the browser for an empty remainder.
0a. Version and scope (`references/verify-steps.md` "Version and scope"), before step 0's early return: the tree must equal `implement-record.md` "tree", otherwise write the blocked report and return; then decide which rows run and which are carried from the previous report.
1. Start or reuse the dev server for the app root (`dev_server.py up` reuses the one `03b-baseline` started when it still runs on the same `<app>`) as `references/verify-steps.md` "Server" says (with `--preload` when Notes has `dev prefetch: on`, `--nm-template` when it has `nm template: on`). When lint was deferred, run it now. `eslint` reporting a JSON or config file (for example `He.json`) as ignored, or printing no output for it, is an expected no-op, not a failure (`references/verify-steps.md` "Lint").
2. Start the headless browser only when a row remains: the run's own profile and port (`references/verify-steps.md` "Run ports and browser"), or reuse it when it already runs.
3. For each remaining row, run its check on its URL at its widths in a fresh browser context. One `interact.js` call covers every remaining row on the same page and width. For a page behind a login, that context signs in only through the root's steps file (`references/verify-steps.md` "Pages behind a login"). Send a form only as "Form submits" says. For each UI-changing row, name the screenshot like its baseline (`row<N>__<W>x<H>`), pass annotations on only the changed region, and pass `--context-rect <x>,<y>,<w>,<h>` from the baseline's `- capture:` line (`--context auto` when it has none) plus `--twin-out <runs>/<RUN>/05-verify/raw` on `screenshot.js`, or `contextRect` / `"context":"auto"` and `--twin-out` on `interact.js` (`references/verify-steps.md` "Annotated screenshots"), marking the property the row tests, not text, and never on a cookie bar (`references/verify-steps.md` "Semantic annotations"). Open every screenshot and compare it with its `03b-baseline/shots/` match (when present) and with the ticket image. Console and page errors: on a page behind a login, take `consoleErrors` from that page's sign-in call, and do not run `capture.js` there. On a page with no login, run `capture.js` once per review URL. Errors never add a sign-in call. One exception: retry a page and width once, at most, whatever the cause, when its single sign-in call aborts on an overlay or selector error before it read any evidence (`references/verify-steps.md` "Pages behind a login"), or when the lack of data shows only after the call (reported `1 retry on <page>, other data`, `references/verify-steps.md` "Before NOT VERIFIED"), instead of leaving its rows NOT VERIFIED.
3a. After step 3, run the data-override mock (`references/verify-steps.md` "Temporary override") on its own, never waiting for the user to ask, for each row that is NOT VERIFIED for lack of data, or whose live data cannot reproduce or discriminate it, when its plan Check has `; mock point: <file>`, a Notes line names one, `baseline-record.md` has `- needs-mock-data: row <N>`, or the live shots show the edge case is missing. A plan with no `; mock point:` is no reason to stop: when the data boundary in the real app is clear (a prop, fetch or client component data entry), name it in `verify-report.md` and run the pass. Each row gets a Mock Before (the unchanged `<base ref>` code plus the data override, the bug must show) in `shots/mock/before/` and a Mock After (the fixed code plus the same override) in `shots/mock/after/`, with the override saved in `05-verify/mock-data/`; then revert and run the revert check, before step 4. Before and After proven: the row is `PASS (mocked data)` in the primary table (verified proof; `FAIL (mocked data)` starts the FAIL loop); no Mock Before: it stays NOT VERIFIED with the reason. With no mock point and a page that does not render, a plan Check ending `mockable: yes` and a `repos.md` "Mock harness" row, run `references/mock-harness.md` instead (a control check first, the harness removed and its route proven 404 before step 4); that isolated component stays `PASS (mock)`. When a revert check still fails, write the report and return `blocked: override not reverted`; when the harness is not removed, return `blocked: harness not removed`.
4. Write `verify-report.md`. Write only inside `<runs>/<RUN>/05-verify/`, except the mock-point and restored files and the temporary harness file of step 3a (`references/verify-steps.md` "Write scope"): no `/tmp/*.json` scratch files (keep temporary JSON in that folder or pass it inline), and no append to `log/browser-cdp/LOG.md` (stage 05 workers do not write skill logs).
5. On any FAIL caused by the change, keep the rows in the report. Do not edit code (except step 3a) and do not open stage 04.
6. Stop the browser. Leave the dev server running. Return the report path and each audit row. Do not open stage 06.

## Audit

| Check | Pass Condition |
|-------|---------------|
| Every row | Each checklist row has a result and evidence (a screenshot path, a number, or the HTML line) |
| Real check | A PASS comes from a fresh browser context (after the root's documented sign-in when the page needs one) or from the served HTML of the acceptance screen. Any other session, and lint, are never a PASS |
| Submits | No form was sent unless the root's "Form submits" is `yes`; each sent form has its response quoted |
| Images | Each row tied to a ticket image has its screenshot opened and compared, differences listed |
| Annotations | Every UI-changing row's post-change screenshot carries targeted, non-obstructing annotations with `applied: true` in the JSON `annotations` array (changed region only, no full-page box, no label covering key context), or `verify-report.md` gives the reason no selector applied. Each shot has the baseline's framing (same viewport and selector, same rule and rect as the baseline's `- capture:` line) and frames the changed region, not the whole page; `shots/` holds one reviewer file per row and width, and the tight twin `raw/row<N>__<W>x<H>__tight.png`, raw and full-page captures sit in `raw/`. Each row with a baseline in `03b-baseline/shots/` notes the baseline comparison. **Semantic:** each shot was opened and the mark frames the exact property the line names (card height: every compared card boxed with `all`, `measure: "height"` and a `guide-y`, never text inside one card; alignment, spacing and control state likewise, `references/verify-steps.md` "Semantic annotations"), is not on a cookie bar, fixed bar or chat bubble, and `applied: true` alone does not pass the row. Mock Before and Mock After carry the same marks |
| Discriminates | Every change row with a baseline names the difference, or is FAIL or NOT VERIFIED under the Checks rule, or its plan row says cannot discriminate. A plan with no Kind column skips this row |
| Errors | New console or page errors on the review URLs are listed. On a page behind a login they come from the sign-in call's `consoleErrors`. A `capture.js` result for that page is not evidence |
| Clean | Browser stopped; dev server running; `git diff --cached` still empty |
| No idle browser | No browser was started when no row needed one |
| Sign-ins | The number of sign-in calls equals the number of distinct page and width pairs among the rows that needed a browser. A page and width may add at most one retry: after a first call that aborted before reading evidence (`sign-ins: N (1 retry on <page>)`), or for other data (`sign-ins: N (1 retry on <page>, other data)`). Calls of the mock pass (step 3a) count apart, one per page and width |
| Mock automatic | Every row with `; mock point:`, a `needs-mock-data` line, or live data that could not reproduce or discriminate it got the data-override pass, or is NOT VERIFIED with a stated reason (no clear data boundary, no Mock Before). No row waits for the user to ask |
| Mock Before and After | Every `PASS (mocked data)` or `FAIL (mocked data)` row has a Mock Before in `shots/mock/before/` (opened, the bug shows) and a Mock After in `shots/mock/after/` (same override, selectors and marks), and `05-verify/mock-data/` holds the override. A row with no Mock Before is not `PASS (mocked data)` |
| Mock cleanup | No override or harness ran, or (override) cmp matched, the status equals its start and equals is true before any `PASS (mocked data)` or `FAIL (mocked data)`, or (harness) the manifest is gone, `treeEquals` is true, `verify-gone` printed 404, and the control check passed before any `PASS (mock)` or `FAIL (mock)` |
| Version | The tree at start equals implement-record.md version |
| Scope | Every row is run at this version or carried with the version and reason |
| Write scope | Every file written is under `<runs>/<RUN>/05-verify/`, except the mock-point files, the files restored from `<base ref>` and the harness file of step 3a, restored or removed before return (`references/verify-steps.md` "Write scope"). No `/tmp/*.json`, no `log/browser-cdp/LOG.md` entry |

## Outputs

| Artifact | Location | Format |
|----------|----------|--------|
| Report | `<runs>/<RUN>/05-verify/verify-report.md` | See `references/verify-steps.md` "Report" |
| Screenshots | `<runs>/<RUN>/05-verify/shots/` | PNG, annotated, scoped to the changed region with the baseline's framing, one file per row and width, named `row<N>__<W>x<H>.png` like `03b-baseline/shots/` |
| Mock Before | `<runs>/<RUN>/05-verify/shots/mock/before/` | PNG, `row<N>__<W>x<H>.png`: the `<base ref>` code with the data override, annotated |
| Mock After | `<runs>/<RUN>/05-verify/shots/mock/after/` | PNG, `row<N>__<W>x<H>.png`: the fixed code with the same override, same marks |
| Mock data | `<runs>/<RUN>/05-verify/mock-data/` | `override.patch` or `mock-payload.json`: the data override, so the mock can be inspected and repeated |
| Harness screenshots | `<runs>/<RUN>/05-verify/shots/mock/` | PNG, `row<N>__<W>x<H>.png`; a mock harness pass only (`PASS (mock)`); embedded by `evidence_html.py` in the mock pass, never paired |
| Raw captures | `<runs>/<RUN>/05-verify/raw/` | Tight twins `row<N>__<W>x<H>__tight.png`, full-page captures, uncropped sources, aborted tries and measure images. Never in `shots/` |
| Server state | `<runs>/<RUN>/05-verify/dev-server.json`, `dev-server.log` | Written by `dev_server.py up`; stage 06 and `stop` read it |
