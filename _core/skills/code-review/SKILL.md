---
name: code-review
description: "Review a change's diff against a repo's own review file, its lint and format rules, and the review checks the caller enables by id, then write review.json and review.md with a verdict. Use when a fresh reviewer must check a diff before it is verified or released, in a workflow stage or ad hoc. Not for fixing code: the reviewer never edits the change."
---

# Code review

A fresh reviewer reads one change, applies the checks that are enabled for its repo, and writes a verdict with findings. The reviewer never edits code, never stages, never commits and never takes the fixer's results as evidence: every claim is checked again in the code under review.

## The brief

This skill holds no workflow paths. The caller's brief names:

- The work tree `<wt>` and `<base ref>`: the ref or commit the change is measured against.
- The version under review `v<M>`, when the caller keeps numbered versions, and the version tool that resolves it: `list` prints each version with its commit, `diff --from v<N> --to v<M>` prints the paths that differ, and exit 3 means a named version is not available. No version named means the review covers the work tree.
- The previous `review.json`, when an earlier pass wrote one.
- The plan text the change follows ("Change", "Files", "Not doing") and the acceptance lines.
- The enabled check ids for the repo, or none.
- The rule-text paths: where the comment rule and the Format rule are written, and the repo's rules file when its id is enabled.
- The repo's lint command, its Format command, the extra lint command (if any) and repo notes.
- Where to write `review.json` and `review.md`.

Outside a workflow, the caller writes this brief itself and names the base, the ids and the rules files. With none named, only lint, Format and the repo's `.rovodev/.review-agent.md` apply.

## Reviewer

A fresh session that did not write the change, at least `mid` and at least the implementer's tier (`../subagent-orchestration/SKILL.md` "Verifier integrity"). A reviewer spawns no nested reviewer.

## Inputs

- The diff under review (see "Scope"), with untracked files when the review covers the work tree.
- The plan "Change", "Files" and "Not doing", and the acceptance lines.
- The enabled check ids from the brief.
- The rules files the brief names, and `git -C <wt> show <base ref>:.rovodev/.review-agent.md` when it exists. That file is part of the repo's code and is always read.
- The repo notes the brief passes.
- The extra lint output, from the extra lint command the brief names, re-run by the reviewer.

## Scope

1. Read the previous `review.json` before anything replaces it. When it cannot be read, review the whole diff (step 3) and carry nothing.
2. Scoped pass: when the previous `reviewedTo` is a version other than `"worktree"`, and both it and `v<M>` resolve (`list`), review `git -C <wt> diff <commit of previous reviewedTo> <commit of v<M>>`, plus the direct importers (`git -C <wt> grep`) of every path `diff --from <previous reviewedTo> --to v<M>` prints. Do not review the whole diff again.
3. Whole pass: otherwise (a first review, no previous `review.json`, or the version tool exits 3 for the previous version), review `git -C <wt> diff <base ref> <commit of v<M>>`. When no `v<M>` is named, or `v<M>` does not resolve, review `git -C <wt> diff <base ref>` plus the untracked files, and `reviewedTo` is `"worktree"`.
4. Re-check every finding of the previous `review.json` at its `fileLine` in `v<M>` (in the work tree when there is no `v<M>`):
   - Fixed: it leaves `findings`. When it has `behaviourChange: true`, add it to `behaviourChanges` with `fixedIn` set to `v<M>`.
   - Not fixed: copy it into the new `findings` with its severity, rule and current `fileLine`. It counts for the verdict as if it lay in the reviewed diff.
5. Copy every entry of the previous `behaviourChanges` into the new one.

Each pass starts where the previous `reviewedTo` ended, so every hunk from the base to the released version is reviewed at least once, and a scoped pass never drops an open finding outside its diff.

## Checks

### Applied only when the brief enables the id

| Id | Check |
|----|-------|
| `review-callers` | Every other caller and variant of each changed shared module still works with the change. |
| `review-scope` | The change stays inside the plan's "Change" and "Files", does nothing the plan lists under "Not doing", and covers each acceptance line. |
| `review-reuse` | New code does not rebuild a helper that already exists: in the repo, in its installed shared packages, or in the sibling repos the notes name. |
| `review-remote-calls` | No remote call runs in a loop, or as a full scan or full listing, where a filtered or batched call exists. |
| `review-a11y` | New interactive elements have a role, an accessible name, keyboard access and visible focus. |
| `code-comments` | Added comments follow the comment rule, read at the path the brief names. |
| `repo-review-rules` | The change follows the conventions in the repo's rules file the brief names. A file that holds only `<...>` placeholders defines no rule. |

An id the brief does not enable is not applied. An enabled id that names no rule here, in the extra lint output or in a rules file is not applied either; `review.md` names it under `- not defined:`.

### Always applied

These come from the repo itself or from the workflow, so they need no id:

1. The repo's `.rovodev/.review-agent.md`, when it exists at `<base ref>`. `rule`: `repo-review-agent`.
2. The Format rule, read at the path the brief names: run its check command on the changed files that match its globs. `rule`: `format`.
3. Lint: re-run the repo's lint command on the changed files, and re-run the extra lint command the brief names with the same enabled ids. `rule`: `lint`, or the extra lint rule id of the hit. A lint config that cannot run (it errors before linting any file) is one LOW finding with `rule` `lint-config`. Never edit the repo's lint config to make it run.

Never take the implementer's or fixer's lint, format or test output as evidence. Run it again or read the code.

### Review discipline

Apply these four rules to every review:

1. **Inspect the output and require hard real cases.** Open sample outputs (PNGs, HTML, JSON, or rendered artifacts) directly; exit codes, file names, and sizes alone are not evidence. Check that the test set includes hard real cases (such as small, dark, white-background, high single-color share, fractional-rect, or tight adjacent-glyph inputs), not only happy-path fixtures.
2. **Shared-tool behavior changes start opt-in.** New behavior in a shared tool goes behind an opt-in flag or option so existing callers remain backward-compatible. Exception: workflow callers that explicitly pass the flag may enable the new behavior on their side.
3. **Fix or mechanically test every risk.** A risk found in review must be fixed or guarded by a mechanical test or check. Prose warnings alone do not clear a risk.
4. **Approval names what was opened.** An `APPROVED` verdict must name the concrete files, outputs, and artifacts the reviewer opened under `## Scope read`. A numbers-only or exit-code-only sign-off is not `APPROVED`.

## Severity and verdict

- HIGH: the change breaks behaviour, data or security, or misses an acceptance line.
- MEDIUM: a broken enabled rule, a hit of an always-applied check in the reviewed diff (`repo-review-agent`, `lint`, `format`), a caller the change breaks in a path not covered by acceptance, or a fix the plan needs that is missing.
- LOW: style or naming that no rule or check backs, a lint config that cannot run (`lint-config`), and any new finding on lines outside the reviewed diff.

`CHANGES_REQUESTED` exactly when a HIGH or MEDIUM finding lies in the reviewed diff, or is an unfixed finding carried from the previous pass (Scope step 4). Otherwise `APPROVED`. LOW findings never block; the caller lists them for the user.

Set `behaviourChange: true` on a finding whose fix would change what a user sees or what the system does, so the caller can ask the user about it before release.

## Output

`review.json`:

```json
{
  "version": 1,
  "verdict": "APPROVED",
  "reviewedFrom": "<base ref>",
  "reviewedTo": "v<M>",
  "rulesApplied": ["review-scope"],
  "findings": [
    {"severity": "MEDIUM", "rule": "review-scope", "fileLine": "src/a.js:12", "problem": "<what is wrong>", "fix": "<what to change>", "behaviourChange": false}
  ],
  "behaviourChanges": [
    {"finding": "<the fixed finding's problem>", "fileLine": "src/b.js:40", "change": "<what the user or system now does differently>", "fixedIn": "v<N>"}
  ]
}
```

- `verdict`: `"APPROVED"` or `"CHANGES_REQUESTED"`.
- `reviewedFrom`: `"<base ref>"` on a whole pass, `"v<N>"` (the previous `reviewedTo`) on a scoped pass.
- `reviewedTo`: `"v<M>"`, or `"worktree"` when no version was reviewed.
- `rulesApplied`: the enabled ids this pass applied (the first table, plus the extra lint ids the extra lint command reports it applied). `[]` when none is enabled or none is defined. The always-applied checks are not listed.
- `findings[].severity`: `"HIGH"`, `"MEDIUM"` or `"LOW"`. `rule`: an id from `rulesApplied`, or `repo-review-agent`, `lint`, `lint-config`, `format`.
- `behaviourChanges`: carried forward by every pass (Scope step 5) and grown by each fixed `behaviourChange: true` finding.

`review.md`, next to it:

```markdown
# <run or change> review

Verdict: <APPROVED | CHANGES_REQUESTED>.

- reviewed: <reviewedFrom>..<reviewedTo> (<whole | scoped>)
- rules applied: <ids, comma-separated | none opted in | none defined>
- not defined: <enabled ids with no rule | none>

## Scope read

- <the diff commands run, the importers read, the files read outside the diff, and the concrete outputs/artifacts opened>

## Lint

<the lint and extra lint commands and their output, quoted>

## Format

<the check command and its result>

## Earlier findings

- <each previous finding: fixed in v<M> | still open at <fileLine>>, or "none (first pass)"

## Findings

- <severity> <rule> <fileLine>: <problem>. Fix: <fix>. <behaviour change, when true>
```

With nothing enabled and no `.rovodev/.review-agent.md`, the review covers lint and Format only, and the `- rules applied:` line says `none opted in`.

## Repo rules file

A repo's prose rules start from `references/repo-rules-template.md`. The user fills it in per repo; the brief names the filled file.
