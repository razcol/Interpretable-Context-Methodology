# Handoff message

The goal: you open the first link and see the change. No setup, no searching for the page, no guessing what changed.

## Ready

Ready only when a fresh browser context shows the acceptance screen at the first URL. Then the first line is `**<KEY> is ready for your review.**`

For a root in `<data-root>/workspaces/ticket-execution/repos.md` "Test logins", ready means the screen came back right after the documented sign-in in that fresh context. Then the first line and the line under it are:

```markdown
**<KEY> is ready for your review after you sign in.**
Sign in at [http://localhost:<port><login path>](http://localhost:<port><login path>) with the test identity (`<ID key>` and `<OTP key>` in `~/.config/ticket-execution/test-logins.env`), then open the link below in that same tab.
```

Add "The session does not carry to a new tab." when the row's Session is `sessionStorage`. Do not print the values.

Otherwise the first line is `**<KEY> is not ready for you to review the change.**` Name the URL and what came back (a login page, a different page, or no answer). One more sentence on why that is not the acceptance screen. Do not say ready. Only the documented sign-in can come before the screen; any other login step does not make it ready.

When verify-report.md says PASS but this fresh request does not show the screen, the checklist line counts that row as not verified for you. On a `sessionStorage` root, the fresh request for each page and width is that pair's signed-in tab or verify's reused shot of that pair. A new tab that did not run the steps file, including one that lands on the login page, does not count as not showing the screen.

Before any URL is posted as live, stage 06 step 1 has run `dev_server.py status` unsandboxed in this stage, even after an idle pause. If the server did not answer and a restart did not bring it back, mark each URL as stopped and use the not-ready line (see "Server stopped" below). A dead URL is never posted as live.

## URLs

In this order, without duplicates, each as `http://localhost:<port><path>`. Keep a URL only when the fresh request shows the change there.

1. The plan's "Review URLs".
2. `urls` from `review_urls.py` that the plan did not list.
3. For `section` and `template` files: the repo's test route, or the page the plan named. When neither exists, say in the message that no page is known. Do not stop to ask.
4. For `dynamic` routes: fill the `[param]` with a real value from the plan, the ticket, or the app (a link on a listing page). When no value is known, show the pattern and say which value is missing.
5. `all-pages` (root layout): the home page, plus one page the plan names.

Drop a mapped route that does not render the change, including a page that only shares a translation or layout file. One sentence may say how many were omitted and why. Do not give each omitted route its own bullet.

Next to each kept URL: what to look at, at which width, and any step that stays on that page (scroll to the section, hover a card, open a modal). When the change only shows on mobile, say "open DevTools device mode at 375" or the width. Do not list logging in beyond the one sign-in line above.

When the fresh request did not show the acceptance screen, the message has that one URL and what it showed. No other routes.

## Message in chat

Post this, filled in. Links clickable. No extra sections. Use the not-ready first line when "Ready" above says so.

```markdown
**<KEY> is ready for your review.** <one sentence: what changed for the user>

<Only when present: **Not passing:** row N <line>: <why>. **Not verified:** row N: <why, and how you can check it>.>

<Only when stage 05 listed image differences: **Image differences (a note, not a failure):** row N, `<image file>`: the image shows number <n>; the screen showed number <m>. <Each other difference verify listed for that row, one clause.>>

Open:
- [http://localhost:<port><path>](http://localhost:<port><path>): <what to look at, width, steps on that page>

Running from `<app root>` on port <port> (<started for this run | your server, reused>). Log: `<log path>`.

Branch `<branch>` in `<work tree>`, nothing staged or committed. Diff against `<base ref>` in Source Control, or:
<git diff --stat lines, at most 15; then "and N more">

<Only when "committed, not pushed" in `handoff.md` is not `none`: **Committed, not pushed:** <those files>. They sit in a local commit from an earlier `commit` or a stopped release; `approve` pushes them with the rest.>

<Only when "added after handoff" in `handoff.md` is not `none`: **Added after handoff:** <those files>. They were added or changed after the earlier handoff, then verified in this pass; `approve` releases them with the rest.>

<Only when the plan or intake flagged a conflict between Jira text or comments and a ticket screenshot: **Ticket conflict (a note):** <Jira text or comment says X; the screenshot shows Y>. The change follows <X | Y>. Confirm which is right.>

<Only when plan "Questions" has a `kind: behaviour` question without `answered:`: **Defaults taken (behaviour):** one line each, the question and the default this run took.>

<Only on a feedback pass, when `08-pr-feedback/feedback-record.md` "Questions" or "Proposed review rules" is not `none`: **PR feedback:** questions: <each `- <n>: <question>`, or none>; proposed review rules (copy one into `review-rules/<repo>.md` to keep it): <each bullet, or none>.>

Review: <APPROVED | CHANGES_REQUESTED> at <reviewedTo><only when findings are open: ; open: one line each, `<severity> <fileLine>: <problem>`> | Review: not run (older run)

Checklist: <N> of <M> verified (<L> live, <K> mocked data) | <N> of <M> passed (when K is 0)<only when a harness pass ran: (+<H> PASS (mock))>. Report: `<abs runs>/<RUN>/05-verify/verify-report.md`.
Before (Baseline) vs. Annotated After, one click: [`evidence.html`](<wslPath>) (Windows: `<wslPath>`; Linux: `<html path>`). Raw files: `<abs runs>/<RUN>/05-verify/shots/` (after) and `<abs runs>/<RUN>/03b-baseline/shots/` (before, when present).<only when K is above 0: Mocked data (real app code, data overridden), Before and After: `<abs runs>/<RUN>/05-verify/shots/mock/before/`, `<abs runs>/<RUN>/05-verify/shots/mock/after/`; the data: `<abs runs>/<RUN>/05-verify/mock-data/`.>

Next:
- `approve <KEY>[ on <base>][ as <label>]`: commit, push, and give you the PR link against `<PR target>`
- `change <KEY>[ on <base>][ as <label>]: <what>`: I change it, recheck, and hand it back on the same server
- `commit <KEY>[ on <base>][ as <label>]`: commit only, no push
- `stop <KEY>[ on <base>][ as <label>]`: stop the server I started
```

The evidence line is in every message: ready, not ready, and "Server stopped" (the page is built from the shots that exist, or the line says it was not built). Every path in the message is absolute, with `<abs runs>` the full `<runs>` path expanded. Never write `runs/<RUN>/...` relative.

Checklist: N and M count the primary table only. `PASS` rows are live (L); `PASS (mocked data)` rows are verified proof on overridden data with a Mock Before and a Mock After (K), counted in N, never listed under **Not verified**, and never a waiver item. The line reads `Checklist: <N> of <M> verified (<L> live, <K> mocked data).` and `Checklist: <N> of <M> passed.` when K is 0. A `FAIL (mocked data)` row is listed under **Not passing** like a FAIL. When `verify-report.md` has a harness pass (its `- result:` line has `Mock pass below: <H> PASS (mock), ...`), the line ends `(+<H> PASS (mock))` apart from N, and a `FAIL (mock)` row never lowers N. `evidence.html` embeds `05-verify/shots/mock/*` inside its mock pass section (never under "Other files (not compared)"), so the harness `+H PASS (mock)` stays apart. `handoff.md` gives the same count on its `- checklist:` line; an older `handoff.md` has no such line, and no stage reads it.

Mocked shots. A mocked-data row is described as `PASS (mocked data)` wherever it is named, with what was mocked in a clause (for example "4 trims with 5/2/5/3 bullets") and its Mock Before and Mock After. When the user asks for PR screenshots or a per-bullet summary, give the Mock Before and Mock After of each mocked row, each with a subtle `(mocked data)` note next to it, so reviewers know the data was mocked while the app code is real. Never present a mock shot as live.

Include `on <base>` when the run's base differs from the row's Base (or when multiple bases exist for the key), and `as <label>` when the run has a label. `<PR target>` is the root's PR target in `<data-root>/workspaces/ticket-execution/repos.md` when the run's base equals the row's Base, or the run's `<base>` when it is another branch. When the row's PR link is `none` (or cannot be rewritten for the run's `<base>`), the `approve` line reads "commit and push; open the PR into `<PR target>` yourself". When the PR is skipped (`../../../shared/repo-rows.md` "Rules", PR skip, checked in `<work tree>` now), the `approve` line reads "commit and push; no PR, because <the case that holds, in one clause: the base is a commit, the local `<base>` is not on origin, the local `<base>` has <n> commits not on `origin/<base>`, `<branch>` was created from a commit with <m> commits not on `origin/<base>`, or the commit `<branch>` was created from is not recorded>", so the handoff does not promise a link. Stage 07's own check at release decides; this line states what 06 found.

Image differences: copy the differences from `verify-report.md`. Do not open the image again to settle them. Match by number, never by model name. When verify did not record which number was on screen, write "verify did not record which number was shown". Never print the test identity values.

Not ready uses the same rest, with this opening instead of the ready line and the Open list:

```markdown
**<KEY> is not ready for you to review the change.** Opening [http://localhost:<port><path>](http://localhost:<port><path>) shows <what came back>. <why that is not the acceptance screen>

**Not verified:** row N <line>: <why>.

<Only when stage 05 listed image differences: **Image differences (a note, not a failure):** row N, `<image file>`: the image shows number <n>; the screen showed number <m>. <Each other difference verify listed for that row, one clause.>>
```

On a `sessionStorage` root, add to the Not verified line that the session does not carry to a new tab.

## Evidence page

Run `python3 <ws>/tools/evidence_html.py <runs>/<RUN> --key <KEY>` once, after the screenshots exist. It writes `<runs>/<RUN>/06-handoff/evidence.html`, which bundles the Before (Baseline) shots from `03b-baseline/shots/` and the Annotated After shots from `05-verify/shots/` side by side, as the proof of the change: one card per row and width, Before and After at the same scale, with no repeated content. Only top-level `row<N>__<W>x<H>` files count; anything in a `shots/` subfolder is listed, not shown. The ticket attachments sit in a collapsed "Ticket Reference" block when present. When the JSON `framingMismatch` is not empty, add one clause after the evidence line, in the message and `handoff.md`: "Before and After differ in size for <stems>." A run without baseline shots gets the older Ticket vs verified layout. Every image is embedded, so one file opens anywhere with no server and no copied paths, and prints JSON with `html` (Linux path) and `wslPath` (`\\wsl.localhost\<distro>\...`, distro from `WSL_DISTRO_NAME`, default `Ubuntu`). Put both paths in the message next to the raw `shots/` path, as in the Checklist line above. The `wslPath` pastes into the Windows Explorer or browser address bar; the Linux path is for a WSL shell or editor. Copy the paths from the tool's output. Do not type them. When the tool fails, give the raw `shots/` path alone and say in one clause that the page was not built.

## Behaviour defaults

List every plan "Questions" entry with `kind: behaviour` and no `answered:` marker, one line each with the default the run took, in the message and in `handoff.md`. A plan without kind tags counts every question as `kind: behaviour` (`../../03-plan/references/plan-shape.md` "Rules", Kinds).

## Ticket conflicts

When the plan or intake flags that the Jira text or a comment disagrees with a ticket screenshot (for example a label's casing or a different copy line), do not choose one side without saying so. Add the **Ticket conflict** note to the message and the same note to `handoff.md`: what each says, which one the change followed (the plan's choice), and that you can confirm. Conflicts nobody flagged are not hunted for here, and the note does not change a PASS, the ready line or the checklist count.

## Server stopped

When the dev server does not answer after the restart in stage 06 step 1, the first line is `**<KEY> is not ready for you to review the change.** The dev server on port <port> is stopped and did not restart: <reason from the log>.` List each URL as `http://localhost:<port><path> (stopped, not answering)`, not as a link to open, then the command `cd <app root> && npm run dev`. The `evidence.html` line and the rest of the message stay.

Embed one or two screenshots from `shots/` that show the change best, under the URL list. When the message is not ready, say that the shot is from this run's browser, not from the link.

When the dev server could not start (environment failure in 05), the first line says so with the reason, and the message gives the command that starts it (`cd <app root> && npm run dev`) instead of links. A process that answers while the review screen does not come back is the not-ready line, not this one.

## handoff.md

The same content as the message, plus the `version: 1` line first and the lines below, and a final `## Message sent` block that holds the message exactly as posted. The orchestrator copies that block to the user when the stage's return lacks the text.

```markdown
version: 1

- handed off: <date time>
- port: <port>, pid: <pid>, started by this run: <yes | no>
- files: <full list from git status, without dev artifacts>
- committed, not pushed: <git -C <work tree> diff --name-only <start>..HEAD, or none>
- added after handoff: <paths | none>
- dev artifacts left out: <list or none>
- schema.prisma: <from dev-server.json "schema">
- server check: <alive | restarted, alive | stopped, not answering> at <date time>
- checklist: <N> of <M> verified (<L> live, <K> mocked data), or <N> of <M> passed when K is 0, plus `(+<H> PASS (mock))` when a harness pass ran (same count as the message)
- review: <the message's Review line: verdict at reviewedTo, then each open finding of `04b-review/review.json`, LOW included, one line each | not run (older run)>
- evidence: <wslPath> (Linux: <html path>) | not built: <why>
- ticket conflicts: <one line each, both sides and the side the change followed | none flagged>
- behaviour defaults: <one line each, every `kind: behaviour` question in plan "Questions" without `answered:`, and the default the run took | none>
```

"committed, not pushed": `<start>` is the `- start:` line of `<runs>/<RUN>/07-release/release-record.md` when its current release (the lines above `## Earlier releases`) has a `- pushed: no` line; otherwise write `none` without running git. When it is not `none`, the message gets the **Committed, not pushed** line under the diff lines, so the handoff still shows files already sitting in a local commit.

"added after handoff": on a re-verify after a stage 07 checkpoint, copy the paths of the `- added after handoff:` line of the current release of `release-record.md` when that release has no `- pushed: yes` line; otherwise (no record, no such line, or a pushed release) write `none`. When it is not `none`, the message gets the **Added after handoff** line under the **Committed, not pushed** line.

Stage 07 releases only the version stage 05 verified and stages the paths in "files" and "committed, not pushed" (`../../07-release/references/release-steps.md` "Release range and record").
