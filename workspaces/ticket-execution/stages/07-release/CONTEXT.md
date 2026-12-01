# Stage 07: Release

version: 1

After you approve: stage the reviewed files, commit with the key, push the branch, and give you the create-PR link against the PR target (the row's PR target when the run's base equals the row's Base, or the run's base when it is another branch; the pushed branch when there is no PR link; when the PR is skipped (`../../shared/repo-rows.md` "Rules"), the reply says why instead of giving a link). Runs only on `approve <KEY> [on <base>] [as <label>]` (commit and push) or `commit <KEY> [on <base>] [as <label>]` (commit only).

## Inputs

| Source | File/Location | Section/Scope | Why |
|--------|--------------|---------------|-----|
| Stage 06 | `<runs>/<RUN>/06-handoff/handoff.md` | "files", "dev artifacts left out", branch, work tree | What you reviewed |
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | "base", "base ref", "Change" | Diff/PR base and commit subject source |
| Stage 05 | `<runs>/<RUN>/05-verify/verify-report.md` | Full file | The rows and the version the waiver gate reads |
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | "Questions", "Acceptance checklist" | `kind: behaviour` defaults and `not checkable locally` rows for the waiver gate |
| Stage 04 | `<runs>/<RUN>/04-implement/implement-record.md` | "branch", "Comments kept" | The branch point for PR skip case 4; the commit body |
| Stage 03b | `<runs>/<RUN>/03b-baseline/baseline-record.md`, when it exists | "branch" | The same, when 03b made the branch |
| Steps | `references/release-steps.md` | Full file | Commands, record |
| Git | `../../shared/git-rules.md` | "Allowed per stage", "Never staged", "Commit and PR" | Limits, subject, PR URL |
| Repos | `<data-root>/workspaces/ticket-execution/repos.md` | The root's row, and "Notes" lines for the run's key and repo | Commit subject pattern, PR target, PR link |
| Repo rows | `../../shared/repo-rows.md` | "Columns", "Rules", "Base forms" | How to fill the patterns and the PR link, the PR skip |

## Process

1. The record's first line is `version: 1`. The assignment says `approve` (commit and push) or `commit` (commit only). If it says neither, stop and name the two words.
2. Waiver gate, on `approve` and on `commit`. Build the list from `verify-report.md` and `plan.md`. `W1` to `Wn`, numbered in this order: the report rows, in report order (every results table, a "Mock pass" section too), whose Result is FAIL, `FAIL (mock)`, `PASS (mock)`, or NOT VERIFIED and not pre-declared; then every plan "Questions" entry with `kind: behaviour` (an untagged one reads as `kind: behaviour`, `../03-plan/references/plan-shape.md` "Rules", Kinds) and no `answered:` marker, in "Questions" order. `WA` is one id for every pre-declared row: a NOT VERIFIED row whose Check starts with `not checkable locally` both in the report and in the plan checklist row with the same `#`, or whose evidence says `submit not allowed`.
   - The assignment's waiver text has the form `W<n>: <words>; W<m>: <words>; WA: <words>`. Each `W<n>` needs its own text; `WA` is one text for all its rows. A `- waiver:` line already under `## Waivers` in `release-record.md` counts for its id when its `v<N>` equals the report's `- version:` value (a `commit` with waivers, then `approve`, does not stop again); a line for another version, or `(v none)`, counts for nothing.
   - When the list is empty, or every id has text and no text names an id outside the list: write one `- waiver: <id> (v<N>) <row or question>: <the user's words>` line per id that the assignment gave text for, under `## Waivers`, where `v<N>` is the report's `- version:` value (`v none` for a report without that line), and continue.
   - Otherwise (an id with no text, text for an id not in the list, or a text with no ids such as `approve <KEY>: all fine`): commit nothing; write `release-record.md` by the record keep rule (`references/release-steps.md` "Release range and record") with `- status: checkpoint waiting (waivers needed)` and the list under `## Waivers needed`, and return "checkpoint waiting" with the list. A waiver never covers an unverified change.
3. Compare `git status` in the work tree with "files" in `handoff.md`. Files changed since the handoff that are not dev artifacts: list them and ask once whether they go in. Do not guess.
4. Stage exactly the reviewed files by path, commit, and on `approve` push, with the commands in `references/release-steps.md`. When `release-record.md` already shows a commit that was not pushed, `approve` only pushes.
5. Write `release-record.md` (`- status: released`, the step 2 list under `## Waivers needed`, every waiver line under `## Waivers`) and reply with the commit, the push result and the PR link.
6. Leave the branch, the work tree and the dev server as they are. Say `stop <KEY>` stops the server.

## Checkpoints

| After Step | Agent Presents | Human Decides |
|------------|---------------|---------------|
| Waiver gate | The W1 to Wn and WA list with each result | A text per id |
| 3 | Files changed after the handoff | Include them, or leave them out of the commit |

## Audit

| Check | Pass Condition |
|-------|---------------|
| Exact | `git show --stat HEAD` lists the reviewed files and nothing else |
| Excluded | No file from "Never staged" in the commit |
| Subject | Follows the repo pattern and has the key |
| Push | On `approve`: `git status -sb` shows the branch tracking `origin/<branch>` with nothing ahead |
| No API | No PR service or Jira API call was made |
| Waivers | Every id under "Waivers needed" has a waiver line, or the list was empty |

## Outputs

| Artifact | Location | Format |
|----------|----------|--------|
| Record | `<runs>/<RUN>/07-release/release-record.md` | Status, commit hash and subject, files, push result, PR URL, waivers needed and given |
