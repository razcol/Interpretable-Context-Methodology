# Stage 03: Plan

version: 1

Write the plan stage 04 will follow: scope, files, branch, work tree, the acceptance checklist with how each line is checked, and the review URLs. Do not stop for review; the orchestrator stops the run after 03 when a `kind: behaviour` question has no `answered:`.

## Inputs

| Source | File/Location | Section/Scope | Why |
|--------|--------------|---------------|-----|
| You | `answer <KEY> ...: <text>` | The text | Answers to the plan's behaviour questions |
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | Full file (on answer) | The plan the answers apply to |
| Stage 01 | `<runs>/<RUN>/01-intake/intake.md` | Full file | Acceptance, root, gaps |
| Stage 02 | `<runs>/<RUN>/02-research/research.md` | Full file | Paths, siblings, tree state |
| Shape | `references/plan-shape.md` | Full file | `plan.md` sections and rules |
| Repos | `<data-root>/workspaces/ticket-execution/repos.md` | The root's row, its "Notes" and "Test logins" | Branch pattern, work tree, test route |
| Repo rows | `../../shared/repo-rows.md` | "Columns", "Rules", "Base forms" | How to read the row; code read at the base |
| Git | `../../shared/git-rules.md` | "The stop", "Your work comes first" | What the plan may promise |
| Records | `../../shared/tools.md` | "Writing records" | How to write this stage's record when the chat is rooted in the app repo |
| Figma | `../../shared/tools.md` | "Figma" | How to read the "Current design" link of `intake.md` (figma-cli through `execute_bash`; there is no Figma MCP tool) |

## Process

1. The record's first line is `version: 1`. Pick the branch name and the work tree from the repo row, the tree state in `research.md`, and "Rules" in `../../shared/repo-rows.md`. When `<RUN>` is `<KEY>--<tail>`, append `--<tail>` to the branch name built from the row pattern, and append `--<tail>` to the worktree's last path component unless it already ends with `--<tail>`. A labeled run (`as <label>`) always uses a worktree. A re-run keeps the branch already written in this run's `plan.md`; never reuse a branch recorded in another run of the same ticket.
2. When `intake.md` has a Figma link ("Current design" or the ticket's), read that node as `../../shared/tools.md` "Figma" says before you write any design value. Never write "could not read Figma" before that command has run and failed; put the exit code in the plan if it did. Write `plan.md` as `references/plan-shape.md` says, copying `research.md` "base ref" (`origin/<base>` when it has none). When `research.md` says `code read at: <base ref>`, read existing files at the base as `../../shared/repo-rows.md` "Code read at the base" says. Only what the acceptance lines need. Every question includes the default this run will take. When the Jira text or a comment disagrees with a ticket screenshot (casing, copy, numbers), flag it in the plan: a "conflict" line under "Questions" naming both sides and the default this run follows. Do not settle it silently. Stage 06 reads that line and surfaces it in `handoff.md`. On `answer`, start from the existing `plan.md`: apply each answer (Change, Files, Not doing, checklist), mark its question `answered:` (`references/plan-shape.md` "Questions"), change nothing else, and keep the order of "Questions".
3. Run the audit. Fix and rewrite until it passes.
4. Return the path to `plan.md` and each audit row. Do not create the branch. Do not open stage 04. Do not wait for an edit.

## Audit

| Check | Pass Condition |
|-------|---------------|
| Every line | Each acceptance line from `intake.md` is in the checklist, or under "Not doing" with a reason |
| Checkable | Each checklist row names a check method and a URL with widths, or says "not checkable locally" and why |
| Files | Every file to change is a real path, or marked `new`; when `research.md` says `code read at: <base ref>`, every path not marked `new` passes `git -C <root> cat-file -e "<base ref>:<path>"` |
| Branch | Name follows the repo pattern, includes the key, and appends `--<tail>` when `<RUN>` is `<KEY>--<tail>` |
| No edits | `git status` of the root is the same as in `research.md` |
| Small | No file or change that no checklist row needs |
| WordPress | Every WordPress name in "Change", "Files", "Risks", "Not doing", "Questions" or the checklist matches a live block in `research.md`. "create", "missing" or "does not exist" only for a name under `absent` on `ok: true` for the run's root. A new `.gql` selection only for a name under `present` on that root. A name under "Unconfirmed live", or with no live block, appears only as unconfirmed, and its checklist row says `not checkable locally: live schema unconfirmed for <name> (<code>)` |
| Defaults | Every question states the default this run will take, or the section says none |
| Kinds | Every checklist row has Kind change or keep, and every question has kind cosmetic or behaviour |
| Mockable | Every `mockable: yes` row is Kind `change`, has no 03b baseline (its page cannot render, so nothing was captured), tests a property local to its rendered subtree (layout, styling, behavior with filler data), and is not integration, real-data, `live schema unconfirmed` or `keep`. A row with no `mockable:` tag counts as `no` |

## Outputs

| Artifact | Location | Format |
|----------|----------|--------|
| Plan | `<runs>/<RUN>/03-plan/plan.md` | See `references/plan-shape.md` |
