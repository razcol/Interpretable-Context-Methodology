# Stage 07: Release

version: 1

After you approve: stage the reviewed files, commit with the key, push the branch, and give you the create-PR link against the PR target (the row's PR target when the run's base equals the row's Base, or the run's base when it is another branch; the pushed branch when there is no PR link; when the PR is skipped (`../../shared/repo-rows.md` "Rules"), the reply says why instead of giving a link). Runs only on `approve <KEY> [on <base>] [as <label>]` (commit and push), `commit <KEY> [on <base>] [as <label>]` (commit only), or `pr <KEY> [on <base>] [as <label>]: <number or URL>` (pr record).

## Inputs

| Source | File/Location | Section/Scope | Why |
|--------|--------------|---------------|-----|
| Stage 06 | `<runs>/<RUN>/06-handoff/handoff.md` | "files", "committed, not pushed", "dev artifacts left out", branch, work tree | What you reviewed |
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | "base", "base ref", "Change" | Diff/PR base and commit subject source |
| Stage 05 | `<runs>/<RUN>/05-verify/verify-report.md` | Full file | The rows and the version the waiver gate reads; the verified tree |
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | "Questions", "Acceptance checklist" | `kind: behaviour` defaults and `not checkable locally` rows for the waiver gate |
| Stage 04 | `<runs>/<RUN>/04-implement/implement-record.md` | "branch", "Comments kept" | The branch point for PR skip case 4; the commit body |
| Stage 04b | `<runs>/<RUN>/04b-review/review.json`, when it exists | "verdict", "behaviourChanges", open "findings" with "behaviourChange" | Behaviour changes from review fixes for the waiver gate; no file adds nothing |
| Stage 03b | `<runs>/<RUN>/03b-baseline/baseline-record.md`, when it exists | "branch" | The same, when 03b made the branch |
| Stage 07 | `<runs>/<RUN>/07-release/release-record.md`, when it exists | "start", "commit", "pushed", "left out", "added after handoff", "Waivers" of the current release | Re-entry and range start |
| Steps | `references/release-steps.md` | Full file | Commands, record, the release terms ("Release range and record") |
| Tools | `../../shared/tools.md` | "version_snapshot.py", "dev_server.py" (the `harness_guard.py` line) | Snapshot compare, diff, cleanup, harness leftover removal |
| Git | `../../shared/git-rules.md` | "Allowed per stage", "Never staged", "Commit and PR" | Limits, subject, PR URL |
| Repos | `<data-root>/workspaces/ticket-execution/repos.md` | The root's row, and "Notes" lines for the run's key and repo | Commit subject pattern, PR target, PR link |
| Repo rows | `../../shared/repo-rows.md` | "Columns", "Rules", "Base forms" | How to fill the patterns and the PR link, the PR skip |

## Process

The release terms and the compare commands used below are defined in `references/release-steps.md` "Release range and record".

1. The record's first line is `version: 1`. The assignment says `approve` (commit and push), `commit` (commit only) or `pr record`. If it says none of these words, stop and name the three.
   On `pr record`: the text must be a number (`^[0-9]+$`) or an `https://` URL with no whitespace; otherwise stop and name both forms. When `release-record.md` does not exist, stop and say the run has not been released. Otherwise add or replace one `- PR opened: <number or URL>` line, written as given, in the current release (below its `- PR:` line, or, with none, below its last `- ` line above its first `##` heading; always above `## Earlier releases`), change no other line, run no git command, skip every later step, and reply with that line.
2. When the current release of `release-record.md` has a `- pushed: yes` line: if there is nothing to release, return `nothing to release: <KEY> was pushed at <hash>` and write nothing; otherwise apply the Earlier-release move before anything else writes the record. With no record, or no `- pushed: yes` line, do nothing here.
3. First `python3 <ws>/tools/harness_guard.py remove --work-tree <work tree> --run <RUN> --run-dir <runs>/<RUN> --compare-tree <verified tree>` (a no-op without `05-verify/harness-manifest.json`; on exit 3 commit nothing and return `blocked: harness not removed`). Snapshot compare: the work tree must equal the verified tree. When it does not (or `verify-report.md` has no `- version:` line), commit nothing, write the `unverified change` checkpoint and return it. No question is asked; the run re-verifies.
4. Waiver gate, on `approve` and on `commit`. Build the list from `verify-report.md`, `plan.md` and `04b-review/review.json`. `W1` to `Wn`, numbered in this order: the report rows, in report order (every results table, a "Mock pass" section too), whose Result is FAIL, `FAIL (mocked data)`, `FAIL (mock)`, or NOT VERIFIED and not pre-declared (`PASS (mocked data)` is verified proof, with a Mock Before and a Mock After, and is never a waiver item; `PASS (mock)` is never one either, and a primary NOT VERIFIED row with a `PASS (mock)` row of the same `#` in the harness "Mock pass" section is dropped with it; an unmocked NOT VERIFIED row, a mocked-data row that stayed NOT VERIFIED (no Mock Before), every `FAIL (mocked data)` row and every `FAIL (mock)` row stay); then every plan "Questions" entry with `kind: behaviour` (an untagged one reads as `kind: behaviour`, `../03-plan/references/plan-shape.md` "Rules", Kinds) and no `answered:` marker, in "Questions" order; also every entry of `04b-review/review.json` `behaviourChanges` and every open finding with `behaviourChange: true`, numbered after the report and plan items, each as `review <fileLine>: <change or problem>`; a missing `review.json` adds nothing. `WA` is one id for every pre-declared row: a NOT VERIFIED row whose Check starts with `not checkable locally` both in the report and in the plan checklist row with the same `#`, or whose evidence says `submit not allowed`.
   - The assignment's waiver text has the form `W<n>: <words>; W<m>: <words>; WA: <words>`. Each `W<n>` needs its own text; `WA` is one text for all its rows. A `- waiver:` line already under `## Waivers` in `release-record.md` counts for its id when its `v<N>` equals the report's `- version:` value (a `commit` with waivers, then `approve`, does not stop again); a line for another version, or `(v none)`, counts for nothing.
   - When the list is empty, or every id has text and no text names an id outside the list: write one `- waiver: <id> (v<N>) <row or question>: <the user's words>` line per id that the assignment gave text for, under `## Waivers`, where `v<N>` is the report's `- version:` value (`v none` for a report without that line), and continue.
   - Otherwise (an id with no text, text for an id not in the list, or a text with no ids such as `approve <KEY>: all fine`): commit nothing; write `release-record.md` by the record keep rule with `- status: checkpoint waiting (waivers needed)` and the list under `## Waivers needed`, and return "checkpoint waiting" with the list. A waiver never covers an unverified change.
5. Commit. When the current release has no `- pushed: no` line: write `- start:` (range start), stage exactly the staged paths by path and commit (`references/release-steps.md` "Commit"), and write the full hash on a `- commit:` line and the other released paths on `- left out:`. When it has one (a local commit from `commit` or a `hook changed` checkpoint): make the catch-up commit only when the verified version holds staged paths the local commit does not.
6. Post-commit compare, before any push: the staged paths in HEAD must equal the verified tree. Otherwise do not push; write the `hook changed` checkpoint (the commit stays local) and return it.
7. On `approve`, push every local commit of the branch, then the PR link or PR skip (`references/release-steps.md`). On `commit`, no push: the record keeps `- pushed: no (commit only)` and the refs stay.
8. Cleanup, after a successful push: `version_snapshot.py list`, then `clean`.
9. Write `release-record.md` (the final write of the record keep rule, `- status: released`, a `- mock:` line (each `PASS (mocked data)` row as `row <N> mocked data`, each harness row as before), the step 4 list under `## Waivers needed`, every waiver line under `## Waivers`) and reply with the commit, the push result and the PR link. Any checklist count in the reply or a PR summary reads `N of M verified (L live, K mocked data)` (`N of M passed` when K is 0), and a mocked shot carries a subtle `(mocked data)` note.
10. Leave the branch, the work tree and the dev server as they are. Say `stop <KEY>` stops the server.

## Checkpoints

| After Step | Agent Presents | Human Decides |
|------------|---------------|---------------|
| Snapshot compare | Unverified change: the files that differ from the verified version | Nothing; the run re-verifies, then you say approve or commit again |
| Waiver gate | The W1 to Wn and WA list with each result | A text per id |
| Post-commit compare | Hook changed files; the commit stays local | Same |

## Audit

| Check | Pass Condition |
|-------|---------------|
| Exact | `git diff --name-only <start>..HEAD` (`<start>` from the record's `- start:`) lists the staged paths and nothing else, and every released path that is not a staged path is on the `- left out:` line |
| Excluded | No file from "Never staged" in `<start>..HEAD` |
| Subject | Follows the repo pattern and has the key |
| Push | On `approve`: `git status -sb` shows the branch tracking `origin/<branch>` with nothing ahead |
| No API | No PR service or Jira API call was made |
| Waivers | Every id under "Waivers needed" has a waiver line, or the list was empty. No `PASS (mocked data)` row is on the list. The reply and the record say a mocked row's `(mocked data)` badge wherever one is named |
| Refs | After a push: `git for-each-ref refs/ticket-execution/<RUN>/` is empty |
| PR opened | On `pr record`: the current release has one `- PR opened:` line with the given text and no other line changed; the rows above read `n/a (pr record)` |

## Outputs

| Artifact | Location | Format |
|----------|----------|--------|
| Record | `<runs>/<RUN>/07-release/release-record.md` | Status, range start, commit hashes and subjects, files, left out, push result, PR URL, versions, waivers needed and given |
