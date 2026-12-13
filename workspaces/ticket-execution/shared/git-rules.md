# Git rules

What may happen to a repo, and when. This file is the only home for these rules. Stages point here.

## The stop

The run stops after stage 03 when the plan has an unanswered behaviour question; only `answer <KEY>: ...` crosses that stop. After stage 06 the run stops for your review of the running app; only `approve <KEY>`, `commit <KEY>`, `change <KEY>: ...`, or `feedback <KEY>: ...` (the PR comments you pasted) crosses it. "Prepare", "review", "assist", "looks good", and "continue" cross neither stop. Apart from the stop after 03, stages 01 to 05 do not stop for review. A question without `kind: behaviour` names a default, and the run takes it. The branch and the edits happen in stage 04, before you look. Nothing is staged, committed, or pushed before the stop.

## Allowed per stage

| Stage | Allowed | Never |
|-------|---------|-------|
| 01 to 03 | Read files, `git log`, `git show`, `git diff`, `git fetch`, and the read-only `git grep`, `git ls-tree`, `git cat-file -e` and `git rev-parse` (`shared/repo-rows.md` "Base forms"). Stage 02 may also run the wp-graphql commands named in its rules. Those commands write nothing under the root | Any edit under the root, branch, checkout, worktree |
| 04 | `git fetch`, create the branch and work tree named in `plan.md`, edit files, the package install from `dev_server.py install`, `tools/version_snapshot.py take --record` (a temporary index and a private ref; your index, stash and branch are untouched, and no commit lands on the branch) | `git add`, `stash`, `commit`, `amend`, `reset`, `rebase`, `push`, PR API calls |
| 04b | Read files, `git log`, `git show`, `git diff`, `git grep`, the repo's lint command and its Format Check value, `tools/extra_lint.py`, `tools/version_snapshot.py` `diff` and `list` | Same as 04, and no code edits, no dev server, no browser, no temporary override, no `take --record` (a fix is a new stage 04 assignment) |
| 05 | Run lint, the dev server and the browser; a temporary override under `stages/05-verify/references/verify-steps.md` "Temporary override", reverted before the stage returns; a temporary harness route under `stages/05-verify/references/mock-harness.md`, removed with `tools/harness_guard.py` before the stage returns; `tools/version_snapshot.py take` (no `--record`) and `diff` | Same as 04, and no other code edit (a fix is a new stage 04 assignment) |
| 06 | Run the dev server and the browser; `tools/version_snapshot.py take` (no `--record`) and `diff`; `tools/harness_guard.py remove` (a leftover harness only) | Same as 04, and no code edits (a fix is a new stage 04 assignment) |
| 07 | `git add` of the reviewed files, `commit`, `push -u origin <branch>`, `tools/version_snapshot.py take`, `diff` and `clean`; `tools/harness_guard.py remove` (a leftover harness only) | `--force`, `amend`, PR API calls, Jira writes |
| 08 | Read files, `git log`, `git show`, `git diff` | Same as 04, and no code edits, no dev server, no browser |

Force-push and amend run only when you type those words for that key. Amend means the file is gone from the commit as if it was never there.

## Never staged

- Workspace records: anything under this workspace, report or summary markdown, `field-report.md`.
- Dev server output: `code/prisma/schema.prisma` unless `plan.md` lists it, `code/AGENTS.md` or `CLAUDE.md` blocks between `nextjs-agent-rules` markers, `code/.env*`, `.next/`, logs.
- The mock harness route (`code/pages/...`) is not on this list on purpose: it is deleted by `harness_guard.py` before any stage returns, never excluded. It is never added to the exclusion list or to `dev-artifacts.txt`; a leftover blocks the run (`blocked: harness not removed`).
- A file changed after the last verified version is never released unverified: stage 07 stops and the run re-verifies it (`stages/07-release/references/release-steps.md` "Release range and record").
- Unused assets the code does not import.

## Your work comes first

- Never stash, reset, checkout over or delete changes that were in the tree before the run. If the root is dirty, the plan uses a worktree.
- Never delete a branch or a worktree. Stage 07 leaves both in place.
- Version refs `refs/ticket-execution/<RUN>/*` are private to the run. They are never pushed: no `git push --mirror`, no `git push origin 'refs/*'`, no push of any `refs/ticket-execution/` ref. Stage 07 or `stop` deletes them when the run ends. They are not branches; the rule "never delete a branch" does not cover them.
- Merging an ai-system maintenance branch into `my-changes` runs the main checkout's `run_claim.py list --fail-if-live && git merge --ff-only <branch>`, never a worktree's `run_claim.py` (it reads the paired data worktree).
- A bundle of tickets is one branch only when `plan.md` says so, and then one commit per key.

## Commit and PR

- Subject: the repo's pattern in `<data-root>/workspaces/ticket-execution/repos.md`, one line, what changed for the user.
- Body: none, unless the plan lists follow-ups or `implement-record.md` lists comments kept, whose reasons form the body (`stages/04-implement/references/work-tree.md` "Code comments").
- PR URL: the row's PR link (`shared/repo-rows.md`), or none when the row has none or the PR is skipped (`shared/repo-rows.md` "Rules"). You open the PR. The agent never calls the PR service's API and never reads a credential file.
