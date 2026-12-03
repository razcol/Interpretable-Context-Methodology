# Review steps

The stage 04b subagent is the reviewer of `../../../../../_core/skills/code-review/SKILL.md`. This file is its brief for that skill: the skill holds no workspace paths, so every path, id and command it needs comes from here. The orchestrator's spawn brief stays the standard one (`../../../CLAUDE.md` "Orchestrator"), and the reviewer spawns no nested reviewer.

## Brief

Fill each item of the skill's "The brief" with:

- Work tree `<wt>`: the `- work tree:` line of `<runs>/<RUN>/04-implement/implement-record.md` (the main tree at the root, or the worktree path). The app root is its `- app root:` line.
- `<base ref>`: the `- base ref:` line of `<runs>/<RUN>/03-plan/plan.md`; `origin/<base>` when the plan has none.
- `v<M>`: the `- version:` line of `implement-record.md` (stage 04 "Version"). With no such line (a run from before versions), no version is named and `reviewedTo` is `"worktree"`. The version tool is `tools/version_snapshot.py` (`../../../shared/tools.md` "version_snapshot.py"): `V list $A` and `V diff $A --from v<N> --to v<M>`, with `$A` = `--work-tree <wt> --run <RUN> --run-dir <runs>/<RUN>`. Exit 3 means a named version is not available.
- Previous `review.json`: `<runs>/<RUN>/04b-review/review.json` ("Previous pass" below).
- Plan text and acceptance: plan "Change", "Files" and "Not doing"; `intake.md` "Acceptance".
- Enabled ids: the ids in the run's repo row of `<data-root>/workspaces/ticket-execution/repos.md` "Opted-in rules", read as `../../../shared/repo-rows.md` "Opted-in rules" says (`<repo>` is `intake.md` "repo", never the root folder name). No row, no table or `none`: no id is enabled, and `rulesApplied` is `[]`.
- Rule-text paths:
  - The comment rule (id `code-comments`): `../../04-implement/references/work-tree.md` "Code comments".
  - The Format rule: `../../04-implement/references/work-tree.md` "Format", with the repo's "Format" row (`../../../shared/repo-rows.md` "Format"). The reviewer runs only the row's Check value, never its Write value.
  - The rules file (id `repo-review-rules`): `<data-root>/workspaces/ticket-execution/review-rules/<repo>.md` (`../../../shared/repo-rows.md` "Review rules"), only when `repo-review-rules` is enabled. Otherwise do not read it.
- Commands:
  - Lint: the repo's "Lint" command from `repos.md`, from the app root, on the changed files (`../../../shared/repo-rows.md` "Lint").
  - Extra lint: `python3 <ws>/tools/extra_lint.py --work-tree <wt> --base <base ref> --repo <repo> --enable <the enabled ids, or none>` (`../../../shared/tools.md` "extra_lint.py"), the same `--enable` ids as stage 04.
  - Repo notes: the "Notes" lines of `repos.md` for the run's repo and key.
- Output: `<runs>/<RUN>/04b-review/review.json` and `<runs>/<RUN>/04b-review/review.md`.

## Previous pass

- Load the previous `review.json` first, before anything replaces it. Writing the new one replaces the whole file, so what this pass does not copy is gone.
- Re-check each of its findings at its `fileLine` in `v<M>`, and carry the open ones and every `behaviourChanges` entry forward (the skill's "Scope" steps 4 and 5). A fixed finding with `behaviourChange: true` gets a new `behaviourChanges` entry with `fixedIn` set to `v<M>`, the `- version:` value of `implement-record.md`.
- No previous file: the first pass. A file that cannot be read: a whole pass that carries nothing (the skill's "Scope" step 1).
- A finding with `behaviourChange: true`, open or fixed, is a `kind: behaviour` item of the stage 07 waiver list (`../../07-release/CONTEXT.md` "Process", waiver gate step). Stage 07 reads it from `review.json`, so each one is in `findings` or `behaviourChanges` of the latest pass.

## Fix passes

After `CHANGES_REQUESTED` the orchestrator may spawn a stage 04 fix pass with the open findings as its change text, then this stage again. How many fix passes a trigger gets, how they count, and what happens when they are used up are in `../../../CLAUDE.md` "Orchestrator", the only home of that limit. The next pass reviews the new version from the previous `reviewedTo` (the skill's "Scope", scoped pass), not the whole diff again.

## Records

- `review.json`: the skill's "Output" shape, with the top-level `"version": 1`.
- `review.md`: first line `version: 1`, then the skill's "Output" `review.md` shape. Quote the lint and extra lint output under "Lint".
- When the Write tool cannot reach the data root (`../../../shared/tools.md` "Writing records"), write `review.json` with `python3 <ws>/tools/write_record.py --stage 04b --key <KEY> --run <RUN> --record review.json` and `review.md` with `--stage 04b` (its default name).
- Write nothing else, anywhere. What git may run in this stage: `../../../shared/git-rules.md` "Allowed per stage", row 04b.
