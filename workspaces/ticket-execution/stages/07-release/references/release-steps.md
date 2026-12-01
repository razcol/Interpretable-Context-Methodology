# Release steps

`<wt>` is the work tree from `handoff.md`. Run git outside the sandbox. Push needs network access.

## Commit

```bash
git -C <wt> add -- <each reviewed file by path>
git -C <wt> diff --cached --name-only      # must equal the reviewed list
git -C <wt> commit -m "<subject>"
git -C <wt> show --stat --format='%h %s' HEAD
```

Never `git add -A`, `git add .` or `git commit -a`. A deleted file is staged with `git add -- <path>` like any other.

Body: when `implement-record.md` "Comments kept" lists comments (not `none`), commit with `git -C <wt> commit -m "<subject>" -m "<reasons>"`, one `<file:line>: <reason>` line per kept comment (`../../04-implement/references/work-tree.md` "Code comments"). A record without "Comments kept" (an older run) reads as `none`.

Subject: the repo's pattern from `<data-root>/workspaces/ticket-execution/repos.md`, from plan "Change", one line. A bundle plan makes one commit per key with that key's files.

A pre-commit hook that fails: show its output, fix what the change caused, and run the commit again. Never `--no-verify` unless you type it.

## Push (approve only)

```bash
git -C <wt> push -u origin <branch>
```

Rejected because the remote moved: stop and show the message. No force push, no rebase, unless you type it.

## PR link

First run the PR skip checks in `<wt>` (`../../../shared/repo-rows.md` "Rules", PR skip: the `rev-parse` and `rev-list --count` commands of its four cases, `<base ref>` from `plan.md` "base ref", the branch point from `implement-record.md`, else `baseline-record.md`). When a case holds, there is no PR target and no PR link: `approve` still pushes, and the reply and the record say `PR skipped` with the reason. Otherwise: when the run's `<base>` (from `plan.md`) equals the row's Base, use the row's PR target and PR link with `<branch>` replaced as `../../../shared/repo-rows.md` "Rules" says (URL-encoded; a `/` in the branch stays as `/`). When the run's `<base>` is some other branch, the PR target is `<base>`, and replace the link's `dest=` value or compare base with `<base>`. When the row's PR link is `none`, or when `<base>` differs from the row's Base and the link contains neither `dest=` nor a compare base, there is no link: report the pushed branch and the PR target instead.

## Reply

```markdown
**<KEY> committed and pushed.** `<hash> <subject>`
Create the PR: [<root folder name>: <branch> into <PR target>](<PR link>)
The server is still running on http://localhost:<port>. `stop <KEY>[ on <base>][ as <label>]` stops it.
```

When there is no PR link, the PR line is "Pushed `<branch>` to origin. Open the PR into `<PR target>` there."

When the PR is skipped, the PR line is "PR skipped: <reason>. Pushed `<branch>` to origin." The reason, by case:
1. "the base `<base ref>` is the commit `<short hash>`, so there is no branch on origin to open a PR into"
2. "the base `<base ref>` is a local branch that is not on origin, so there is no branch on origin to open a PR into"
3. "the base `<base ref>` is your local `<base>`, which has <n> commits that are not on `origin/<base>`, so a PR into `<base>` would carry them too"
4. "`<branch>` was created from `<short hash>`, which has <m> commits that are not on `origin/<base>` (your local `<base>` was ahead then), so a PR into `<base>` would carry them too", or, with no recorded branch point, "the commit `<branch>` was created from is not recorded, so 07 cannot rule out local `<base>` commits in a PR"

On `commit`, the first line says "committed, not pushed" and the PR line is replaced with "`approve <KEY>[ on <base>][ as <label>]` pushes it."

When the waiver gate stops (`../CONTEXT.md` "Process" step 2), the reply is the verdict, then the list as in `## Waivers needed`, then how to answer:

```markdown
**<KEY> not released: waivers needed.** Nothing was committed.
W1: <row or question>: <result>
WA: <rows>: <results>
Reply `approve <KEY>[ on <base>][ as <label>]: W1: <your words>; WA: <your words>` (or `commit ...`), one text per id.
```

## Release range and record

Record keep rule: a checkpoint rewrite of `release-record.md` keeps every earlier `- commit:` and `- pushed: no` line and the whole `## Waivers` section, and replaces only `- status:` and the checkpoint section (`## Waivers needed`). The waiver gate's checkpoint writes the record by this rule.

An older `release-record.md` (no `version:` line, no `- status:` line, no `## Waivers`) reads as released, with no waivers given.

## release-record.md

```markdown
version: 1

# <KEY> release

- status: <released | checkpoint waiting (<reason>)>
- commit: <hash> <subject>
- files: <list>
- pushed: <yes, origin/<branch> | no>
- PR: <link | no PR link for this repo, target <PR target> | not pushed | skipped (base <base ref>: <commit | local branch not on origin | local branch has <n> commits not on origin/<base> | branch created from <short hash>, <m> commits not on origin/<base> | branch point not recorded>)>
- date: <date time>

## Waivers needed
<One line per id: `W<n>: <row or question>: <result>`, and `WA: <rows>: <results>`. Or none.>

## Waivers
<One line per id the user waived: `- waiver: W<n> (v<N>) <row or question>: <the user's words>`, and `- waiver: WA (v<N>) <rows>: <the user's words>`. Or none.>
```
