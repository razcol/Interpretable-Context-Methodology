# Stage 07: Release

version: 1

After you approve: stage the reviewed files, commit with the key, push the branch, and give you the create-PR link against the PR target (the row's PR target when the run's base equals the row's Base, or the run's base when it is another branch; the pushed branch when there is no PR link; when the PR is skipped (`../../shared/repo-rows.md` "Rules"), the reply says why instead of giving a link). Runs only on `approve <KEY> [on <base>] [as <label>]` (commit and push) or `commit <KEY> [on <base>] [as <label>]` (commit only).

## Inputs

| Source | File/Location | Section/Scope | Why |
|--------|--------------|---------------|-----|
| Stage 06 | `<runs>/<RUN>/06-handoff/handoff.md` | "files", "dev artifacts left out", branch, work tree | What you reviewed |
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | "base", "base ref", "Change" | Diff/PR base and commit subject source |
| Stage 04 | `<runs>/<RUN>/04-implement/implement-record.md` | "branch", "Comments kept" | The branch point for PR skip case 4; the commit body |
| Stage 03b | `<runs>/<RUN>/03b-baseline/baseline-record.md`, when it exists | "branch" | The same, when 03b made the branch |
| Steps | `references/release-steps.md` | Full file | Commands, record |
| Git | `../../shared/git-rules.md` | "Allowed per stage", "Never staged", "Commit and PR" | Limits, subject, PR URL |
| Repos | `<data-root>/workspaces/ticket-execution/repos.md` | The root's row, and "Notes" lines for the run's key and repo | Commit subject pattern, PR target, PR link |
| Repo rows | `../../shared/repo-rows.md` | "Columns", "Rules", "Base forms" | How to fill the patterns and the PR link, the PR skip |

## Process

1. The record's first line is `version: 1`. The assignment says `approve` (commit and push) or `commit` (commit only). If it says neither, stop and name the two words.
2. Compare `git status` in the work tree with "files" in `handoff.md`. Files changed since the handoff that are not dev artifacts: list them and ask once whether they go in. Do not guess.
3. Stage exactly the reviewed files by path, commit, and on `approve` push, with the commands in `references/release-steps.md`. When `release-record.md` already shows a commit that was not pushed, `approve` only pushes.
4. Write `release-record.md` and reply with the commit, the push result and the PR link.
5. Leave the branch, the work tree and the dev server as they are. Say `stop <KEY>` stops the server.

## Checkpoints

| After Step | Agent Presents | Human Decides |
|------------|---------------|---------------|
| 2 | Files changed after the handoff | Include them, or leave them out of the commit |

## Audit

| Check | Pass Condition |
|-------|---------------|
| Exact | `git show --stat HEAD` lists the reviewed files and nothing else |
| Excluded | No file from "Never staged" in the commit |
| Subject | Follows the repo pattern and has the key |
| Push | On `approve`: `git status -sb` shows the branch tracking `origin/<branch>` with nothing ahead |
| No API | No PR service or Jira API call was made |

## Outputs

| Artifact | Location | Format |
|----------|----------|--------|
| Record | `<runs>/<RUN>/07-release/release-record.md` | Commit hash and subject, files, push result, PR URL |
