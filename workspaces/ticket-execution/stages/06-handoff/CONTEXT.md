# Stage 06: Handoff

version: 1

Hand you the work ready to review: the app running on the changed code, the exact local URLs, what to look at on each, and the one word that releases it. Then stop. Nothing is committed or pushed.

## Inputs

| Source | File/Location | Section/Scope | Why |
|--------|--------------|---------------|-----|
| Stage 05 | `<runs>/<RUN>/05-verify/verify-report.md` | Full file | Results, evidence, what was not verified |
| Stage 05 | `<runs>/<RUN>/05-verify/dev-server.json` | Full file | Port, app root, dev artifacts |
| Stage 04 | `<runs>/<RUN>/04-implement/implement-record.md` | "branch", "work tree", "app root", "Files changed" | What changed and where |
| Stage 04b | `<runs>/<RUN>/04b-review/review.json`, when it exists | "verdict", "reviewedTo", open "findings", "behaviourChange" | The review line and every open finding in the message and `handoff.md` (`references/handoff-message.md`); no file means no review ran |
| Stage 03b | `<runs>/<RUN>/03b-baseline/baseline-record.md`, when it exists | "branch" | The branch point for PR skip case 4 |
| Stage 07 | `<runs>/<RUN>/07-release/release-record.md` | "start", "pushed", "added after handoff" (when it exists) | Files already committed, files added after the earlier handoff |
| Stage 08 | `<runs>/<RUN>/08-pr-feedback/feedback-record.md` | "Questions", "Proposed review rules" (on a feedback pass) | Named in the message |
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | "base", "base ref", "Review URLs", "Acceptance checklist" | Diff base, where to look and what for |
| Message | `references/handoff-message.md` | Full file | URL rules, message and `handoff.md` shape |
| Run records | `../../shared/run-records.md` | "Pass history" | The move at the start and its file name |
| Tools | `../../shared/tools.md` | "run_claim.py", "dev_server.py", "review_urls.py", "Writing records" | The run's ports, server check, changed files to routes |
| Repos | `<data-root>/workspaces/ticket-execution/repos.md` | The root's row, its "Notes", and its "Test logins" row | Test route, PR target, sign-in |
| Repo rows | `../../shared/repo-rows.md` | "Columns", "Rules", "Base forms", "Test logins" | How to read the row, the PR skip |
| Stage 03, 01 | `<runs>/<RUN>/03-plan/plan.md` "Questions", "Risks", any "conflict" line; `<runs>/<RUN>/01-intake/intake.md` | Lines that flag Jira text or comments against a ticket screenshot; every `kind: behaviour` question without `answered:` | Conflicts and behaviour defaults to surface in `handoff.md` |
| Tool | `../../tools/evidence_html.py` | Header docstring (`--help`) | One self-contained `evidence.html`: Before (Baseline) from `03b-baseline/shots/` beside Annotated After from `05-verify/shots/` (explicit reviewer-image pairing: top-level `row<N>__<W>x<H>` files only, one per row and width; `raw/` twins and `__tight` files are never paired), one card per row and width, plus ticket attachments when present, collapsed |
| Browser | `../../../../_core/skills/browser-cdp/SKILL.md` | "Which script to run", "Interaction steps" | The fresh request |
| Sign-in | `../05-verify/references/verify-steps.md` | "Pages behind a login" | The one call for a page behind a login |

## Process

0. When `handoff.md` exists, first move it to `06-handoff/history/<version>-handoff.md` (`../../shared/run-records.md` "Pass history"). Then, when the assignment says the checklist cannot be verified on this backend (submit not allowed), skip steps 1 to 4 and continue at step 5. The not-ready line gives that reason. Do not open a browser.
1. Confirm the server is alive before any URL goes into the message: `dev_server.py status --app-root <app root>`, unsandboxed (`required_permissions: all`). A sandboxed status that says "not answering" is not a reason to restart. This holds after an idle pause too (the run waited on a checkpoint, a long gap since verify, or a session resume): a server that was up at verify may be gone, so check again here and never reuse an earlier "up". When an unsandboxed status says no match answers, run `up` again (background, as in `shared/tools.md`) with the same state file and the run's dev port, then run `status` again. Exit 0 from `up` means the starter returned. It is not a later check. When the server still does not answer after that restart, do not post a live review URL: mark every URL as stopped (`stopped, not answering`) with the start command (`cd <app root> && npm run dev`), and use the not-ready line.
2. Run `review_urls.py` with the server's port, `--base <base ref>` (the plan's `base ref` line; a plan without one means `origin/<base>`, `<base>` from the plan's `base` line or, without one, the row's Base) and the repo's test route. Follow what the row's Test route and the repo's line under "Notes" say about which page to review and which page not to use.
3. When verify already has a screenshot of the review page, the server was not restarted, and the working tree is unchanged since verify, reuse that screenshot. Do not sign in again. Otherwise request the first review URL in a fresh browser context: `node <browser-cdp>/scripts/navigate.js --fresh-context --url <url>` (start the browser first with `browser.js start --profile <run id in lowercase> --port <run's cdp port>`, the run's own profile and port from `run_claim.py port --key <RUN> --kind cdp` in `shared/tools.md`, pass the same `--profile` to every script, and stop it after). `--port` belongs on `browser.js` only. For a root in "Test logins", use the single sign-in call from verify-steps "Pages behind a login", with `goto` to the first URL and a screenshot, and only when this step is not reusing verify's shot. On a root whose Session in `<data-root>/workspaces/ticket-execution/repos.md` "Test logins" is `sessionStorage`, do not run `navigate.js --fresh-context`, `screenshot.js` or `capture.js` on the review URL. If one ran anyway, ignore what it returned. Record what came back: the acceptance screen, a login page, or no answer. Keep a URL only when that screen shows the change. Drop `review_urls.py` hits that do not render it. A status under 500 does not keep a URL.
4. Remove any leftover mock harness first: `python3 <ws>/tools/harness_guard.py remove --work-tree <work tree> --run <RUN> --run-dir <runs>/<RUN> --compare-tree <verify-report.md "- version:" tree>` (a no-op without `05-verify/harness-manifest.json`; exit 3 means return `blocked: harness not removed`, no handoff). Then collect the diff summary: `git -C <work tree> status --short` and `git -C <work tree> diff --stat <base ref>`, leaving out dev artifacts and anything in `shared/git-rules.md` "Never staged".
5. Write `handoff.md` as `references/handoff-message.md` says. Its first line is `version: 1`. When the fresh request did not show the acceptance screen, or verify was skipped because submits are not allowed, use the not-ready line. When no page is known, say so in the message. Do not stop to ask. Copy stage 05's listed image differences into the message and `handoff.md` as `references/handoff-message.md` says. When the plan or intake flags a conflict between the Jira text or comments and a ticket screenshot (casing, copy, numbers), write it as one short note in `handoff.md` and the message, naming both sides and which one the change followed. Do not pick one silently.
   Build the screenshot page: `python3 <ws>/tools/evidence_html.py <runs>/<RUN> --key <KEY>` (its default output is `<runs>/<RUN>/06-handoff/evidence.html`). It bundles the Before vs. Annotated After proof into one self-contained page: a sticky sidebar with jump links and filters, one card per checklist row with viewport tabs, side-by-side and flip compare, and click-to-zoom lightbox (plus ticket attachments in a collapsed "Ticket Reference"). Mocked-data Before/After shots (`05-verify/shots/mock/before/` and `shots/mock/after/`, or legacy `shots/mock/*`) attach right inside their owning row's card with `PASS (mocked data)` / `FAIL (mocked data)` (or harness `PASS (mock)`) badges. When its JSON `framingMismatch` is not empty, add one clause after the evidence line in the message and `handoff.md`: "Before and After differ in size for <stems>." A run without `03b-baseline/shots/` gets the older Ticket vs verified layout. Put the `wslPath` and the `html` Linux path it prints beside the raw `shots/` path in the message and `handoff.md`, as `references/handoff-message.md` says. When it exits non-zero or prints `"ok": false`, give the raw paths only and say in one clause that the page was not built.
6. Post that message once. Return the path to `handoff.md` and the full message text, unchanged: in a harness where your post reaches the orchestrator and not the user, the orchestrator posts it to the user as is. The message always carries the evidence line. Do not open stage 07. The session that spawned you waits for `approve`, `commit`, `change`, or `stop` (with `on <base>` / `as <label>` when applicable).

## Checkpoints

| After Step | Agent Presents | Human Decides |
|------------|---------------|---------------|
| 6 | The handoff message | `approve`, `commit`, `change`, or `stop` |

## Audit

| Check | Pass Condition |
|-------|---------------|
| Running | A fresh context returns the acceptance screen on the first URL, directly or right after the root's documented sign-in, or verify's screenshot of that screen is reused because the server was not restarted and the tree is unchanged. When verify was skipped because submits are not allowed, the message says that and does not claim an acceptance screen. The message quotes what came back. Status codes on other routes do not pass this. On a `sessionStorage` root, Running is judged from the signed-in tab of each page and width pair (the call that ran the steps file, then `goto` for that pair) or from verify's reused shot of that pair, not from one tab for every URL. A result from a tab that did not run the steps file is not evidence either way. It is not recorded as a login page, does not trigger the not-ready line, and is not quoted |
| URLs | At least one URL, or the message says plainly that none is known and why |
| Alive | `dev_server.py status` ran unsandboxed in this stage and answered before any live URL was posted. A server that did not answer was restarted and re-checked, or its URLs are marked stopped. No dead URL is posted as live |
| Evidence page | `06-handoff/evidence.html` exists and the message and `handoff.md` give both its `\\wsl.localhost\...` path and its Linux path beside the raw shots path, or say the page was not built, and the return carries the message with that line |
| Conflicts | Each conflict between Jira text or comments and a ticket screenshot that the plan or intake flagged is a short note in `handoff.md` and the message, naming both sides |
| Nothing staged | `git diff --cached` empty, and HEAD is the same at the end of this stage as at its start |
| Honest | FAIL and NOT VERIFIED rows appear in the message before the URLs. A PASS the fresh request did not show is reported as not verified for you. Each image difference stage 05 listed for an image-tied row is in the message before the URLs, as a note. It does not change a PASS, the ready line, or the checklist count. Two image reads that disagree on a model name are not a FAIL and do not block PASS |
| Files | The file list matches `git status` minus dev artifacts |
| No extra sign-in | Verify's screenshot of the review page was reused when the server was not restarted and the working tree was unchanged since verify |

## Outputs

| Artifact | Location | Format |
|----------|----------|--------|
| Handoff | `<runs>/<RUN>/06-handoff/handoff.md` | See `references/handoff-message.md` |
| Evidence page | `<runs>/<RUN>/06-handoff/evidence.html` | One self-contained HTML file, images embedded, from `tools/evidence_html.py`: Before (Baseline) vs. Annotated After side by side, one card per row and width at the same scale, plus ticket attachments when present, collapsed |
