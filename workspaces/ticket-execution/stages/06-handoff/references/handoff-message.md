# Handoff message

The goal: a super concise, structured report with only the key points needed to review and act. Everything detailed (full diff, screenshots, full verify report, raw shot paths, mock data, server logs) lives in `evidence.html` and `handoff.md` — do not repeat or elaborate it in chat.

## Ready

Ready only when a fresh browser context shows the acceptance screen at the first URL. Then the first line is `**<KEY> — Ready for review.** <one concise sentence: what changed for the user>`

For a root in `<data-root>/workspaces/ticket-execution/repos.md` "Test logins", ready means the screen came back right after the documented sign-in in that fresh context. Then the opening is:

```markdown
**<KEY> — Ready for review (sign in first).** <one concise sentence: what changed for the user>
Sign in: [http://localhost:<port><login path>](http://localhost:<port><login path>) (`<ID key>` / `<OTP key>` in `~/.config/ticket-execution/test-logins.env`)<only when Session is sessionStorage: — same tab only>
```

Do not print the credential values.

Otherwise the first line is `**<KEY> — Not ready for review.** [http://localhost:<port><path>](http://localhost:<port><path>) returned <what came back> (<short reason>).` Do not say ready. Only the documented sign-in can come before the screen; any other login step does not make it ready.

When verify-report.md says PASS but this fresh request does not show the screen, the checklist count treats that row as not verified for you. On a `sessionStorage` root, the fresh request for each page and width is that pair's signed-in tab or verify's reused shot of that pair. A new tab that did not run the steps file, including one that lands on the login page, does not count as not showing the screen.

Before any URL is posted as live, stage 06 step 1 has run `dev_server.py status` unsandboxed in this stage, even after an idle pause. If the server did not answer and a restart did not bring it back, mark each URL as stopped and use the server-stopped opening (see "Server stopped" below). A dead URL is never posted as live.

## URLs

In this order, without duplicates, each as `http://localhost:<port><path>`. Keep a URL only when the fresh request shows the change there.

1. The plan's "Review URLs".
2. `urls` from `review_urls.py` that the plan did not list.
3. For `section` and `template` files: the repo's test route, or the page the plan named. When neither exists, put `- No known review route (<short reason>).` under **Preview**. Do not stop to ask.
4. For `dynamic` routes: fill the `[param]` with a real value from the plan, the ticket, or the app (a link on a listing page). When no value is known, show the pattern and name the missing value.
5. `all-pages` (root layout): the home page, plus one page the plan names.

Drop mapped routes that do not render the change (including pages that only share a translation or layout file) silently — do not list omitted routes in chat.

Next to each kept URL: a terse cue only (what to look at, width, on-page step if needed; e.g. `trim cards, 1440px & 375px`). Do not repeat login steps here.

When the fresh request did not show the acceptance screen, omit the **Preview** list (the opening line already names the URL and what it returned).

## Message in chat

Post this, filled in. Links clickable. No extra sections, no prose elaboration, no `git diff --stat` dump, no raw `shots/` or `verify-report.md` path walls (those live in `evidence.html` and `handoff.md`), and no embedded screenshots in chat. Use the not-ready or server-stopped opening when applicable.

```markdown
**<KEY> — Ready for review.** <one concise sentence: what changed for the user>

<Omit this entire block when none apply; otherwise one tight bullet per present item, in this order:>
- **Not passing:** row <N> — <short why>
- **Not verified:** row <N> — <short why>
- **Review:** <CHANGES_REQUESTED | open findings> — `<severity> <fileLine>`: <short problem>
- **Ticket conflict:** <Jira says X> vs <screenshot shows Y> → followed <X | Y>
- **Defaults taken:** <question> → <default>
- **Image diff (note):** row <N> (`<image file>`): ticket <n>, screen <m><other verify diffs, terse>
- **Local state:** <committed not pushed: <files>><; added after handoff: <files>>
- **PR feedback:** <questions: <items>><; proposed rules: <items>>

**Preview**
- [http://localhost:<port><path>](http://localhost:<port><path>) — <terse cue: what to check, width>

**Summary**
- **Checks:** <N>/<M> verified (<L> live, <K> mocked data) | <N>/<M> passed<only when harness pass ran: — **mock pass only** (normal live checks not verified; <H>/<M> passed in isolated mock harness)> · Review: <APPROVED | CHANGES_REQUESTED | not run> (`<reviewedTo>`)
- **Branch:** `<branch>` vs `<base ref>` · <X> files changed
- **Evidence:** [`evidence.html`](<wslPath>) · Windows: `<wslPath>` · Linux: `<html path>`<only when framingMismatch non-empty: · Framing differs: <stems>>

**Next:** `approve <KEY>[ on <base>][ as <label>]` (<PR note>) · `change <KEY>[ on <base>][ as <label>]: <what>` · `commit <KEY>[ on <base>][ as <label>]` · `stop <KEY>[ on <base>][ as <label>]`
```

The **Evidence** bullet is in every message (ready, not ready, and server stopped). Every path in the message is absolute (`<abs runs>` expanded, never relative `runs/<RUN>/...`). When `evidence.html` was not built, the **Evidence** bullet reads:
`- **Evidence:** not built (<short reason>) · Report: \`<abs runs>/<RUN>/05-verify/verify-report.md\` · Shots: \`<abs runs>/<RUN>/05-verify/shots/\``

**Checks:** N and M count the primary table only. `PASS` rows are live (L); `PASS (mocked data)` rows are verified proof on overridden data with a Mock Before and a Mock After (K), counted in N, never listed under **Not verified**, and never a waiver item. Write `<N>/<M> verified (<L> live, <K> mocked data)` when K > 0, and `<N>/<M> passed` when K = 0. A `FAIL (mocked data)` row goes under **Not passing** like a FAIL. When `verify-report.md` has a harness pass (its `- result:` line has `Mock pass below: <H> PASS (mock), ...`), append `(+<H> mock)` apart from N, and a `FAIL (mock)` row never lowers N. `handoff.md` keeps the full count on its `- checklist:` line.

**Mocked shots:** A mocked-data row is described as `PASS (mocked data)` wherever it is named. When the user later asks for PR screenshots or a per-bullet summary, give the Mock Before and Mock After of each mocked row with a subtle `(mocked data)` note so reviewers know the data was mocked while the app code is real. Never present a mock shot as live.

**Next / PR note:** Include `on <base>` when the run's base differs from the row's Base (or when multiple bases exist for the key), and `as <label>` when the run has a label. `<PR target>` is the root's PR target in `<data-root>/workspaces/ticket-execution/repos.md` when the run's base equals the row's Base, or the run's `<base>` when it is another branch. `<PR note>` is:
- `PR → \`<PR target>\`` normally;
- `push only; open PR → \`<PR target>\`` when the row's PR link is `none` (or cannot be rewritten for `<base>`);
- `push only; no PR: <short case reason>` when PR is skipped (`../../../shared/repo-rows.md` "Rules", PR skip, checked in `<work tree>` now: base is a commit, local `<base>` not on origin, local `<base>` has `<n>` commits not on `origin/<base>`, `<branch>` created from a commit with `<m>` commits not on `origin/<base>`, or branch point not recorded). Stage 07's own check at release decides; this states what 06 found.

**Image diffs:** Copy from `verify-report.md`. Do not open the image again to settle them. Match by number, never by model name. When verify did not record which number was on screen, write `screen: unrecorded`. Never print test identity values.

**Not ready:** Uses the not-ready opening line above, then the optional issues/notes block (with **Not verified** explaining why; on a `sessionStorage` root, note `same tab only`), omits **Preview**, and keeps **Summary** and **Next**.

## Evidence page

Run `python3 <ws>/tools/evidence_html.py <runs>/<RUN> --key <KEY>` once, after the screenshots exist. It writes `<runs>/<RUN>/06-handoff/evidence.html`, bundling Before (Baseline) shots from `03b-baseline/shots/`, Annotated After shots from `05-verify/shots/`, mocked-data Before/After shots, the full `verify-report.md`, and collapsed Ticket Reference images into one self-contained offline file. Only top-level `row<N>__<W>x<H>` files are paired. When its JSON `framingMismatch` is not empty, append `· Framing differs: <stems>` to the **Evidence** bullet and record it in `handoff.md`. Copy `html` (Linux path) and `wslPath` (`\\wsl.localhost\<distro>\...`) verbatim from the tool's JSON output — do not type them from memory.

## Behaviour defaults

List every plan "Questions" entry with `kind: behaviour` and no `answered:` marker in `handoff.md`, and as a concise **Defaults taken** bullet in the message. A plan without kind tags counts every question as `kind: behaviour` (`../../03-plan/references/plan-shape.md` "Rules", Kinds).

## Ticket conflicts

When the plan or intake flags that Jira text or comments disagree with a ticket screenshot (casing, copy, numbers), add one concise **Ticket conflict** bullet in the message and record it in `handoff.md` (both sides and which one the change followed). Do not hunt for unflagged conflicts, and do not change PASS, ready status, or checklist counts.

## Server stopped

When the dev server does not answer after the restart in stage 06 step 1:
- Opening: `**<KEY> — Not ready (server stopped).** Port <port> did not restart (<reason from log>). Start: \`cd <app root> && npm run dev\``
- Under **Preview**: list each URL as `- http://localhost:<port><path> (stopped, not answering)` (plain text, not a link).
- Keep **Summary** (with **Evidence**) and **Next**.

When the dev server could not start at all (environment failure in 05), use the same opening with the reason and `Start: \`cd <app root> && npm run dev\``, and omit **Preview**. A process that answers while the review screen does not come back uses the not-ready opening, not this one.

## handoff.md

`handoff.md` holds the full structured run record (read by stages 07 and 08) plus a final `## Message sent` block holding the exact chat message as posted. The orchestrator copies `## Message sent` to the user when the stage's return lacks the text.

```markdown
version: 1

- handed off: <date time>
- branch: <branch>
- base ref: <base ref>
- work tree: <work tree>
- app root: <app root>
- port: <port>, pid: <pid>, started by this run: <yes | no>, log: <log path>
- files: <full list from git status, without dev artifacts>
- committed, not pushed: <git -C <work tree> diff --name-only <start>..HEAD, or none>
- added after handoff: <paths | none>
- dev artifacts left out: <list or none>
- schema.prisma: <from dev-server.json "schema">
- server check: <alive | restarted, alive | stopped, not answering> at <date time>
- checklist: <N> of <M> verified (<L> live, <K> mocked data), or <N> of <M> passed when K is 0, plus `(+<H> PASS (mock))` when a harness pass ran
- review: <verdict at reviewedTo, then each open finding of `04b-review/review.json`, LOW included, one line each | not run (older run)>
- evidence: <wslPath> (Linux: <html path>) | not built: <why><only when framingMismatch: ; framing differs: <stems>>
- ticket conflicts: <one line each, both sides and the side the change followed | none flagged>
- behaviour defaults: <one line each, every `kind: behaviour` question in plan "Questions" without `answered:`, and the default the run took | none>

## Message sent
<exact chat message posted>
```

"committed, not pushed": `<start>` is the `- start:` line of `<runs>/<RUN>/07-release/release-record.md` when its current release (the lines above `## Earlier releases`) has a `- pushed: no` line; otherwise write `none` without running git. When it is not `none`, include it in the message's **Local state** bullet.

"added after handoff": on a re-verify after a stage 07 checkpoint, copy the paths of the `- added after handoff:` line of the current release of `release-record.md` when that release has no `- pushed: yes` line; otherwise (no record, no such line, or a pushed release) write `none`. When it is not `none`, include it in the message's **Local state** bullet.

Stage 07 releases only the version stage 05 verified and stages the paths in "files" and "committed, not pushed" (`../../07-release/references/release-steps.md` "Release range and record").
