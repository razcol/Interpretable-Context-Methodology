# Stage 04: Implement

version: 1

Make the planned change on the planned branch and work tree. Nothing is staged, committed or pushed. Runs when this stage is assigned, including a change pass. The record's first line is `version: 1`.

## Inputs

| Source | File/Location | Section/Scope | Why |
|--------|--------------|---------------|-----|
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | Full file, as written | What to build, where, including defaults |
| Stage 01 | `<runs>/<RUN>/01-intake/intake.md` | "Acceptance", "Images" | The lines to satisfy |
| Stage 01 | `<runs>/<RUN>/01-intake/attachments/` | Images the plan names | Visual target |
| Stage 02 | `<runs>/<RUN>/02-research/research.md` | "Per acceptance line" | Paths and sibling patterns |
| Stage 04 | `<runs>/<RUN>/04-implement/implement-record.md`, when it exists | "branch", "tree" | The branch point kept across passes; the tree a record-only pass diffs from |
| Stage 03b | `<runs>/<RUN>/03b-baseline/baseline-record.md`, when it exists | "branch" | The branch point when 03b made the branch |
| Work tree | `references/work-tree.md` | Full file | Branch and worktree commands, install, lint, extra lint, code comments, format, version, record-only pass, record |
| Git | `../../shared/git-rules.md` | "Allowed per stage", "Never staged", "Your work comes first" | Limits |
| Repos | `<data-root>/workspaces/ticket-execution/repos.md` | "Lint", "Format", "Notes" and "Opted-in rules" | The lint and format commands for this root, the rule ids it opted in to |
| Repo rows | `../../shared/repo-rows.md` | "Lint", "Format", "Opted-in rules", "Review rules" | Lint and format rules, `none`; how a repo opts in; where the lint files live |
| Review rules | `<data-root>/workspaces/ticket-execution/review-rules/` | `global.lint.json`, `<repo>.lint.json` | Extra lint rules |
| You | `change <KEY> [on <base>] [as <label>]: <text>` | The text | What to change in a change pass |
| Stage 08 | `<runs>/<RUN>/08-pr-feedback/feedback-record.md` | "Accepted" (on a feedback pass) | The change text |
| Records | `../../shared/tools.md` | "Writing records", "run_claim.py", "extra_lint.py", "dev_server.py", "version_snapshot.py" | How to write this stage's record when the chat is rooted in the app repo; the work-tree claim; the extra lint, install and version commands |

Do not read stage 05, 06 or 07 records, contexts or references. This stage's inputs are the rows above; the Stage 08 row is its one later-stage read.

## Process

1. Read `plan.md` as written, including each default under "Questions". On a change pass, also read the change text in the assignment; on a feedback pass it is `feedback-record.md` "Accepted" (the Stage 08 row). Do not ask which word started the run.
2. Claim the work tree and branch for this run, then set them up as `plan.md` says, with the commands in `references/work-tree.md` ("Claim" first). Write the branch and path into `implement-record.md` first. When stage `03b-baseline` already claimed and created the work tree and branch (`<runs>/<RUN>/03b-baseline/baseline-record.md` exists and its `status` is `captured`), reuse them: read that record for the branch, work tree and app root, confirm the claim still holds with `run_claim.py target --key <RUN>` (same path, root and branch), and do not create them again. A `skipped` record changes nothing here. Its dev server may already run on this app root; stage 05 reuses it.
   On a `record only` assignment, after this step run only `references/work-tree.md` "Record-only pass", then step 7.
3. Make the change file by file in the plan's order. Follow the repo's own patterns (the sibling and nearby files in `research.md`), not general habits. Do not add a `.gql` selection for a WordPress name that `research.md` does not list under `present` in an `ok: true` live block on the run's root, even when the plan names it; list it under "Deviations".
4. In a change pass, change only what your text asks, on the same branch. Before editing, read the brief's `Open FAIL rows` line. When it is not `none` and "Changes" has an earlier change line whose `open FAIL rows` share a row with it (that pass got the row and did not fix it; an earlier change line without that part, from an older run, counts as sharing), write `## Diagnosis` in the record: the cause, with `file:line`. Otherwise `## Diagnosis` reads `n/a`. This pass's "Changes" line names the brief's rows. Record the diff size against the base before the edit and after it (`git diff --stat <base ref>`, `<base ref>` from the plan's `base ref` line, `origin/<base>` when it has none). When the text says to simplify, reduce or remove, the after diff must be smaller, or the record explains why not. Name one smaller option you considered and rejected, with the reason. On a simplify, reduce or remove pass, read `git diff <base ref>` after the edit, which covers the whole branch and not only this pass. List each added item of these three kinds:
   - a new field in an `interface` or `type`
   - a new helper: a function, an arrow-function const, or a hook that does not exist on `<base ref>`
   - a display string that falls back to an error code, for example `ErrorMessage || ErrorCode`, `?? code`, or a code placed in rendered text.

   Remove each one, or say in one line why it stays.
5. Install when needed (`references/work-tree.md` "Worktree"). Then run lint on the changed files with the command in `<data-root>/workspaces/ticket-execution/repos.md` "Lint" (`references/work-tree.md` "Lint"). Fix what the change caused. Do not look for another eslint or prettier config. When a changed file is not JS or TS (a JSON or config file such as `He.json`), `eslint` ignoring it or printing nothing for it is an expected no-op, not a failure: leave it out of the lint count and do not retry with another config. Then run extra lint (`references/work-tree.md` "Extra lint") with the repo's "Opted-in rules" ids. When the repo opted in to `code-comments`, follow `references/work-tree.md` "Code comments".
6. Format, then Version (`references/work-tree.md` "Format" and "Version"), at the end of every code-editing pass.
7. Finish `implement-record.md`. Return its path and each audit row. Do not open stage 05.

## Audit

| Check | Pass Condition |
|-------|---------------|
| Plan | Every file changed is in `plan.md` "Files", or listed under "Deviations" with a reason |
| Nothing staged | `git diff --cached --name-only` is empty, and HEAD is the same at the end of this stage as at its start |
| Branch | The `- branch:` line reads `(created from <base ref> <hash>)` on a branch this run created, or `(existing at <hash>; created from <base ref> <hash>)` with the part copied from this run's earlier `implement-record.md` or `baseline-record.md`, or `(existing at <hash>)` only when neither record has a hash |
| Your work | Files that were dirty before the run are unchanged |
| Comments | When code-comments is opted in: no comment added by this run except those under "Comments kept", each with a reason, and every edited team comment that breaks the rule is under "Comments removed"; both lists cover `git diff <base ref>` of the whole branch. Otherwise n/a |
| No records | No report, summary or plan markdown inside the root |
| Lint | No new lint errors in changed files. When lint was deferred to 05, the row reads `deferred`, never pass |
| Extra lint | The last extra_lint.py run exits 0 (no block hit); flag hits are listed under "Lint" |
| Format | The Format check exited 0 on the changed files that match Files, or none matched, or the repo's value is none (or it has no Format row) |
| Version | implement-record.md names the version the tree is at now |
| Diagnosis | Present, with a cause and `file:line`, when step 4 asks for it (the brief names open FAIL rows that an earlier change pass also had); otherwise `n/a` |
| Change | On a change pass, the record states the goal of the change text in one line and the diff size against the base before and after. When the text says to simplify, reduce or remove, the after diff is smaller, or the record explains why not. A simplify pass names one smaller option considered and rejected. On a simplify, reduce or remove pass, `added surface` lists every new interface field, new helper, and display string falling back to an error code in the branch diff. Each is marked `removed` or `kept: <reason>`, or the line reads `none` |

## Outputs

| Artifact | Location | Format |
|----------|----------|--------|
| Code | The work tree in `plan.md` | Unstaged changes |
| Record | `<runs>/<RUN>/04-implement/implement-record.md` | See `references/work-tree.md` "Record" |
