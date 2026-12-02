# Stage 08: PR feedback

version: 1

Read the PR comments you pasted after `feedback <KEY>: ...`, and give each one a verdict with the fix and the reason, against the plan, the change and the repo's rules. It edits no code: an accepted comment becomes the change text of a stage 04 feedback pass, which the orchestrator starts (`../../CLAUDE.md` "Triggers", `feedback`). Runs only on a run whose `06-handoff/handoff.md` exists. Both records start with `version: 1`.

## Inputs

| Source | File/Location | Section/Scope | Why |
|--------|--------------|---------------|-----|
| You | `feedback <KEY> [on <base>] [as <label>]: <comments>` | The text | The PR comments |
| Stage 03 | `<runs>/<RUN>/03-plan/plan.md` | "Change", "Files", "Not doing", `- root:`, `- base ref:`, `- work tree:` | What the change may do, the repo row, the base and where the change is |
| Stage 06 | `<runs>/<RUN>/06-handoff/handoff.md` | "files" | The files you reviewed |
| Work tree | `git -C <work tree> diff <base ref>` | The whole diff | The code each comment is about |
| Repos | `<data-root>/workspaces/ticket-execution/repos.md` | "Opted-in rules" and "Notes" for the repo | The repo's opted-in ids and its notes |
| Review rules | `<data-root>/workspaces/ticket-execution/review-rules/<repo>.md` | Only when the repo's "Opted-in rules" row lists `repo-review-rules` | The repo's prose conventions |
| Repo rules file | `git -C <work tree> show <base ref>:.rovodev/.review-agent.md` | When it exists | The repo's own review rules |
| Reference | `references/feedback-steps.md` | Full file | Verdicts, `comments.md` and `feedback-record.md` shape |
| Git | `../../shared/git-rules.md` | "Allowed per stage", row 08 | Limits |
| Tools | `../../shared/tools.md` | "Writing records" | Writing both records |

`<base ref>` is the plan's `- base ref:` line, `origin/<base>` when it has none. `<repo>` is the Repo value of the `repos.md` row whose Root is the plan's `- root:`. Do not read stage 04 to 07 contexts or references. This stage's inputs are the rows above.

## Process

1. Run `git -C <work tree> status --short` and keep its output. Write `comments.md` as pasted (`references/feedback-steps.md` "comments.md"): `version: 1`, `- source: pasted in the feedback trigger`, then the comments numbered in the pasted order.
2. For each comment, in order: one verdict, `accept`, `reject` or `question`, then the fix (for `accept`), then the mechanism in plain words (`references/feedback-steps.md` "Verdicts").
3. Write `feedback-record.md` in `<runs>/<RUN>/08-pr-feedback/` (`references/feedback-steps.md` "Record").
4. Run `git -C <work tree> status --short` again; it must match step 1. Return both paths, the count of each verdict, the "Accepted" list (or `none`) and each audit row. Do not open stage 04: the orchestrator decides.

## Audit

| Check | Pass Condition |
|-------|---------------|
| Count | One verdict per comment in comments.md |
| No edits | `git -C <work tree> status --short` is the same at the end of this stage as at its start |
| Rules | The opted-in ids used, or none opted in |
| Write scope | Every file written is under `<runs>/<RUN>/08-pr-feedback/` |

## Outputs

| Artifact | Location | Format |
|----------|----------|--------|
| Comments | `<runs>/<RUN>/08-pr-feedback/comments.md` | `references/feedback-steps.md` "comments.md" |
| Feedback record | `<runs>/<RUN>/08-pr-feedback/feedback-record.md` | `references/feedback-steps.md` "Record" |
