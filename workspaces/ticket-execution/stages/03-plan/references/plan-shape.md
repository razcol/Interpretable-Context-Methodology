# plan.md

Stage 04 follows this file as written, including the default on each `kind: cosmetic` question and the answer on each `answered:` question; a `kind: behaviour` question without `answered:` stops the run after 03. Keep it short enough to read in two minutes.

```markdown
# <KEY> plan

- ticket: <browse URL>
- root: <root>
- base: <base from intake.md>
- base ref: <from research.md "base ref">
- branch: <name>  (new from <base ref> | existing)
- work tree: <main tree | path of the worktree to create or reuse>
- app root: <work tree>/code

## Change
<3 to 6 sentences: what changes for the user, and the approach.>

## Files
- `<path>`: <what changes>
- `<path>` (new): <what it holds>

## Acceptance checklist
| # | Kind | Line | Check | Where |
|---|------|------|-------|-------|
| 1 | <change or keep> | <acceptance line> | <screenshot / measure / interact / view source / lint> | <path on the dev server, widths> |

## Review URLs
- `<path>`: <what to look at there>

## Not doing
<Acceptance lines or nearby changes left out, each with a reason. Or none.>

## Risks
<What could break elsewhere, and which URL shows it. Or none.>

## Questions
- <question> kind: <cosmetic | behaviour>. Default: <the default this run will take>.[ answered: <yes | no: <text>> (user)]
<One line per question, as above. Or none.>
```

## Rules

- Check methods map to stage 05. `screenshot` and `measure` (horizontal overflow) take widths. `interact` names the click or input. `view source` is for markup asked in the ticket (heading levels, `alt`, lazy load), read from the server HTML. Lint never checks a line on its own.
- Widths: the ticket's widths, or 1920, 1440 and 375 when it shows desktop and mobile, or 1440 when it shows desktop only.
- Review URLs are paths on the local dev server (no host, no port; stage 06 adds them). A CMS template or section uses the live WordPress URI(s) found by Stage 02 (`wp_graphql.py find-pages`), a page named in the ticket, or the repo's test route from `<data-root>/workspaces/ticket-execution/repos.md`. Only write "none known" (and a question whose default is to hand off without a page) when Stage 02's `find-pages` returned zero matching pages (or was unconfirmed) and no route is known.
- A page behind a login says so, names the login path, and says whether the root has a "Test logins" row in `<data-root>/workspaces/ticket-execution/repos.md` ("no test login yet" when it does not).
- An `interact` row that has to send a form (the click that submits it) says `submits` in Check. Stage 05 sends it only when the root's "Form submits" is `yes`. Otherwise the row is NOT VERIFIED with "submit not allowed" and stage 05 does not open a browser for it.
- Schema or data changes (`prisma/`, WordPress fields) are listed in "Files" and called out in "Risks". The dev server never decides them. A WordPress field or group is a change only when `research.md` lists it under `absent` in an `ok: true` live block on the run's root. A name under "Unconfirmed live", or with no live block, is never "create", "missing" or "does not exist": "Risks" says `live schema unconfirmed for <name> (<code>)`, "Files" leaves out the selection that needs it, and that line's checklist row says `not checkable locally: live schema unconfirmed for <name> (<code>)`. A fragment selects only names under `present` on the run's root, never a name copied from a sibling's fragment.
- Kinds. A checklist row's Kind is `change` when the run changes code for its line, or `keep` when the line already holds and the row only checks it (for example "No change"). A row that mixes both is split into two rows. A question is `kind: behaviour` when its default changes behaviour, permissions, data or visible copy, otherwise `kind: cosmetic`. Once the user answers a question (`answer`, "Questions" below), stage 03 adds `answered: <yes | no: <text>> (user)` to it, and a question with `answered:` is no longer a default. A plan without these tags (every run before this change) reads as all rows `change` and all questions `kind: behaviour`, and a question without `answered:` is unanswered.
- A `change` row whose after-shot cannot look different from its baseline at the checked widths (for example a loading or performance change that looks the same in a still image) says `cannot discriminate: <reason>` in Check. Stage 05 then judges it on the acceptance line alone and does not fail it for matching the baseline (`../../05-verify/references/verify-steps.md` "Checks"). A row that cannot discriminate only because live data lacks the edge case is a mock row (Live data check below), not `cannot discriminate`.
- Mockable. A row's Check may end with `; mockable: yes` or `; mockable: no` (no tag reads as `no`). Tag `yes` only for a Kind `change` row whose page has no 03b baseline (it cannot render locally), whose property lives in its own rendered subtree (layout, styling or behavior with filler data), and that is never integration, real-data, `live schema unconfirmed` or `keep`. Stage 05 reads the tag and never decides on the fly (`../../05-verify/references/mock-harness.md`). A row that can reach its page with test data prefers `; mock point: <file>` (next rules) to the harness route, which only serves a `mockable: yes` row whose page does not render at all. A harness result is `PASS (mock)`, counted apart from the checklist (an isolated component, not the real page).
- Live data check. For each `change` row whose bug needs a data edge case (unequal bullet counts, more than 3 items for slider arrows, an empty or error state, long text), check whether the route's live data has it (`research.md`, the test route, the ticket image). When it lacks it, or you cannot tell, end the row's Check with `; mock point: <file>` now, in this plan. Never omit the tag when "Risks" already says the route lacks the data. The file is where the data enters the real page (a prop, a fetch, a client component's data entry).
- `; mock point: <file>` is a plan-time hint, not a permission. Stage 05 runs the data-override mock on its own whenever live data cannot reproduce or discriminate a row (the tag, a 03b `needs-mock-data` line, or what it sees), with or without the tag. The user is never asked. The mock runs the real app code on the real page, only data changed, on both the base code (Before) and the fixed code (After), and a proven row is `PASS (mocked data)`, counted as verified (`../../05-verify/references/verify-steps.md` "Temporary override").
- Annotate. A UI row's Check (screenshot, measure, align) — both `change` rows and `keep` rows that verify the change's domain — may end with `; annotate: <what to mark>`: the visual property the row tests and the relevant domain element(s) that carry it, for example `all .carousel-card + height + guide-y`, `all .asterisk`, `arrow disabled state`, `spacing gap between .item`. Name the compared domain elements, never unrelated text or lookalike components in unrelated files with no direct or indirect connection to the change. Stage 05 marks that on Before and After alike in mock passes, and on every `change` and domain-relevant `keep` row (`../../05-verify/references/verify-steps.md` "Semantic annotations"). A UI row with no hint is annotated by the same rules from its line, and the verifier does not box unrelated text.
- Questions. Questions are numbered by their order in "Questions", counting every question (`Q1` is the first bullet). The answer text is `Q<n>: yes` (take the default) or `Q<n>: no: <what to do instead>`, separated by `;`. A `Q<n>` that is not an unanswered `kind: behaviour` question, or text without a `Q<n>`, is ignored and named in the reply. On `answer`, stage 03 applies each answer to "Change", "Files", "Not doing" and the checklist, appends `answered: <yes | no: <text>> (user)` to its question, changes no other line and keeps the order of "Questions", so the numbers stay valid for a later `answer`. A re-run of 03 (`plan`, a second `start`) keeps each `answered:` marker, and the change it caused, for a question that still applies; it drops the marker only when the question is gone.
- No time estimates.
