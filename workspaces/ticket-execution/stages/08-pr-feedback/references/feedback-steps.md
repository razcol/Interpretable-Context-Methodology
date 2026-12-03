# Feedback steps

How stage 08 reads the pasted PR comments and what it writes. Stage 08 edits no code and runs no dev server or browser (`../../../shared/git-rules.md` "Allowed per stage", row 08).

## comments.md

The comments exactly as pasted, so a later reader sees what the verdicts answer:

```markdown
version: 1
- source: pasted in the feedback trigger

1. <first comment as pasted, with its file and line when the paste has them>
2. <next comment>
```

Number the comments in the pasted order, one number per comment. A reply in the same thread that adds nothing new to the comment above it stays inside that comment's item. Leave out author names. Do not reword or merge comments.

## Verdicts

One verdict per comment in `comments.md`:

- `accept`: the comment is right for this change. Give the fix in one line: the file and what changes.
- `reject`: the comment does not hold for this change. Say why, from the plan, the diff, the repo's notes or its rules, with the file and line.
- `question`: the answer needs you (a behaviour choice, a product decision, or a comment that is not clear). Write the question to ask.

Then the mechanism, in plain words: what the code does now, and why that makes the comment right or wrong. Read the code at `<work tree>` and `git -C <work tree> diff <base ref>` before a verdict; a verdict rests on the code, not on the comment's wording. A comment that asks for something under plan "Not doing" is `question`, never `accept`. The repo's rules count only as `../../../shared/repo-rows.md` "Opted-in rules" says: `review-rules/<repo>.md` only when `repo-review-rules` is opted in, and `.rovodev/.review-agent.md` at `<base ref>` when it exists.

## Record

`feedback-record.md`:

```markdown
version: 1

## Verdicts

| # | Verdict | Fix | Mechanism |
|---|---------|-----|-----------|
| 1 | accept | <file: what changes> | <plain words> |
| 2 | reject | none | <plain words, with file:line> |

## Accepted

- 1: <the fix in one line>

## Questions

- 3: <the question to ask you>

## Proposed review rules

- 1: <a convention the comment teaches, in one line>
```

- "Verdicts": one row per comment, numbered as in `comments.md`.
- "Accepted": `- <n>: <the fix in one line>` per accepted comment, or `none`. The orchestrator gives this list to stage 04 as the change text of the feedback pass.
- "Questions": each `question` comment, or `none`.
- "Proposed review rules": one bullet per convention a comment teaches, with its comment number, or `none`. A convention reaches `<data-root>/workspaces/ticket-execution/review-rules/<repo>.md` only when you copy a bullet there: that file stays yours (`../../../shared/repo-rows.md` "Review rules"). Stage 08 never edits it and never edits the repo's "Opted-in rules" row.
- When the Write tool cannot reach the data root (`../../../shared/tools.md` "Writing records"), write `feedback-record.md` with `python3 <ws>/tools/write_record.py --stage 08 --key <KEY> --run <RUN>` (its default name) and `comments.md` with `--record comments.md`.
- Write nothing outside `<runs>/<RUN>/08-pr-feedback/`.
