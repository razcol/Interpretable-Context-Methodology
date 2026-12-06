# Ticket Execution

One Jira ticket becomes reviewed, running work in its local repo, then a pushed branch and a PR link once you approve; `pr <KEY>: <number or URL>` records the PR you opened. Triggers are in `CLAUDE.md`.

## Task Routing

| Task Type | Go To | Description |
|-----------|-------|-------------|
| Read a ticket | `stages/01-intake/CONTEXT.md` | Ticket, images, comments into files; resolve the repo |
| Research | `stages/02-research/CONTEXT.md` | Where it lives, siblings, earlier decisions |
| Plan | `stages/03-plan/CONTEXT.md` | Checklist, files, branch, review URLs, defaults; stops after 03 only for a behaviour question |
| Implement or change | `stages/04-implement/CONTEXT.md` | Branch or worktree, the change, lint |
| Review the diff | `stages/04b-review/CONTEXT.md` | Fresh review against the plan and the repo's rules; read only |
| Check it | `stages/05-verify/CONTEXT.md` | Browser checks per checklist row |
| Hand it over | `stages/06-handoff/CONTEXT.md` | Running app, URLs, diff summary; stop |
| Release | `stages/07-release/CONTEXT.md` | Commit, push, PR link after approval |
| PR feedback | `stages/08-pr-feedback/CONTEXT.md` | One verdict per pasted PR comment; no code edits |

## Shared Resources

| Resource | Location | Contains |
|----------|----------|----------|
| Repos | `<data-root>/workspaces/ticket-execution/repos.md`, read as `shared/repo-rows.md` says | Key to root, branch and commit patterns, work tree, base, PR target and link, lint, test routes, logins |
| Git rules | `shared/git-rules.md` | The stop, what each stage may do, never staged, PR URL |
| Run records | `shared/run-records.md` | Per-key folders, files per stage, `status` |
| Tools | `shared/tools.md` | `intake.py`, `dev_server.py`, `review_urls.py`, `write_record.py`, `evidence_html.py`, `extra_lint.py`, `version_snapshot.py`, `reverify_scope.py` commands and exit codes |
| Jira | `../../_core/skills/jira-research/SKILL.md` | ACLI install, sign-in, REST fallback |
| Browser | `../../_core/skills/browser-cdp/SKILL.md` | Screenshots, measure, interact, capture |
| Dev loop | `../../_core/skills/next-dev-loop-fast/SKILL.md` | Pre-flight check, dev server with the prefetch, freshness rules |
