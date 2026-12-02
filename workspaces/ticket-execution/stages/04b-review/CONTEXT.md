# Stage 04b: Review

version: 1

A fresh reviewer checks the change stage 04 made against the plan, the acceptance lines and the repo's own rules, and writes a verdict with findings. It edits no code; a fix is a new stage 04 assignment. Runs after every stage 04 pass. `review.md` starts with `version: 1`; `review.json` has the top-level `"version": 1`.

## Inputs

| Source | File/Location | Section/Scope | Why |
|--------|--------------|---------------|-----|
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | "Change", "Files", "Not doing", "- base ref:" | What the change may do, and the base it is measured against |
| Stage 01 | `<runs>/<RUN>/01-intake/intake.md` | "Acceptance" | The lines the change must cover |
| Stage 04 | `<runs>/<RUN>/04-implement/implement-record.md` | Full file (work tree, app root, version) | Where the change is, and the version under review |
| Stage 04b | `<runs>/<RUN>/04b-review/review.json` | The previous pass, read before it is replaced | Earlier findings to re-check, behaviour changes to carry |
| Reference | `references/review-steps.md` | Full file | The brief for the skill: paths, ids, commands, previous pass |
| Skill | `../../../../_core/skills/code-review/SKILL.md` | Full file | Scope, checks, severity, verdict, output shape |
| Repos | `<data-root>/workspaces/ticket-execution/repos.md` | "Lint", "Format", "Opted-in rules" and "Notes" | The repo's lint and format commands, its opted-in ids, its notes |
| Repo rows | `../../shared/repo-rows.md` | "Lint", "Format", "Opted-in rules" and "Review rules" | How to read those rows and where rules files live |
| Review rules | `<data-root>/workspaces/ticket-execution/review-rules/<repo>.md` | When `repo-review-rules` is opted in | The repo's prose conventions |
| Work tree | `../04-implement/references/work-tree.md` | "Code comments" and "Format" | The one home of the comment rule and the Format rule |
| Git | `../../shared/git-rules.md` | Full file | Limits |
| Tools | `../../shared/tools.md` | "Writing records", "extra_lint.py" and "version_snapshot.py" | Writing both records; extra lint; versions and their diffs |

Do not read stage 05, 06 or 07 records, contexts or references. This stage's inputs are the rows above.

## Process

1. Read the previous `04b-review/review.json`, when it exists, before anything replaces it (`references/review-steps.md` "Previous pass").
2. Fill the skill's brief from `references/review-steps.md` "Brief": work tree, `<base ref>`, `v<M>`, the opted-in ids, the rule-text paths and the commands.
3. Review as the skill says: its "Scope" (whole or scoped pass, and the re-check of earlier findings), the checks for the enabled ids, and the always-applied checks (the repo's `.rovodev/.review-agent.md`, the Format check, lint and extra lint, re-run here). Never take stage 04's lint, format or test output as evidence.
4. Write `review.json` and `review.md` in `<runs>/<RUN>/04b-review/` (`references/review-steps.md` "Records").
5. Return both paths, the verdict, each open finding (severity, rule, `fileLine`) and each audit row. Do not open stage 05 and do not start a fix: the orchestrator decides (`../../CLAUDE.md` "Orchestrator").

## Audit

| Check | Pass Condition |
|-------|---------------|
| Fresh | A fresh session, at the tier of the 04b row in `../../CLAUDE.md` "Subagent model" |
| Scope | reviewedFrom and reviewedTo set by the skill's Scope rule (reviewedTo "worktree" when implement-record.md has no version line), and every unfixed finding of the previous review.json is in findings |
| Rules | rulesApplied equals the opted-in ids with a defined rule; every other opted-in id is named in review.md as not defined |
| Lint | The lint output is quoted in review.md, and the extra lint output too |
| Nothing staged | `git diff --cached --name-only` is empty, and HEAD is the same at the end of this stage as at its start |
| Write scope | Every file written is under `<runs>/<RUN>/04b-review/` |

## Outputs

| Artifact | Location | Format |
|----------|----------|--------|
| Verdict | `<runs>/<RUN>/04b-review/review.json` | The skill's "Output" (`review.json`) |
| Review | `<runs>/<RUN>/04b-review/review.md` | `version: 1`, then the skill's "Output" (`review.md`) |
