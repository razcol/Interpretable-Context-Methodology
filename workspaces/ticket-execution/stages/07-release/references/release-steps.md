# Release steps

`<wt>` is the work tree from `handoff.md`. Run git outside the sandbox. Push needs network access.

## Commit

```bash
git -C <wt> add -- <each staged path>
git -C <wt> diff --cached --name-only      # must equal the staged paths
git -C <wt> commit -m "<subject>"
git -C <wt> rev-parse HEAD                 # the full hash for the record's "- commit:" line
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

When the waiver gate stops (`../CONTEXT.md` "Process", waiver gate step), the reply is the verdict, then the list as in `## Waivers needed`, then how to answer:

```markdown
**<KEY> not released: waivers needed.** Nothing was committed.
W1: <row or question>: <result>
WA: <rows>: <results>
Reply `approve <KEY>[ on <base>][ as <label>]: W1: <your words>; WA: <your words>` (or `commit ...`), one text per id.
```

## Release range and record

`V` and `A` are the `version_snapshot.py` commands of `../../../shared/tools.md` (`A` is `--work-tree <wt> --run <RUN> --run-dir <runs>/<RUN>`). `<verified tree>` is the tree on the `- version: v<M> (tree <id>)` line of `verify-report.md`.

- **Current release**: the lines of `release-record.md` above its `## Earlier releases` section (the whole file when that section is absent). Every rule here that reads `- start:`, `- commit:`, `- pushed:`, `- left out:`, `- added after handoff:` or `## Waivers` reads the current release only.
- **Nothing to release**: all three hold: the current release has a `- pushed: yes` line; `git -C <wt> status --porcelain -- <staged paths>` prints nothing; and `git -C <wt> rev-parse --verify --quiet "<hash>^{commit}"`, where `<hash>` is the first word after `- commit:` on the current release's last `- commit:` line, prints the same value as `git -C <wt> rev-parse HEAD`. Older records hold 7-, 8- or 40-character hashes, so resolve the hash this way and never compare it as a string; a hash that does not resolve means there is something to release. When all three hold, 07 returns `nothing to release: <KEY> was pushed at <hash>` and writes nothing (no move, no compare, no waiver gate, no commit, no change to `release-record.md`), so `status` still shows the run's 07 as COMPLETE. A post-release `change` pass leaves edits in the released paths, and a local commit after the push moves HEAD, so neither is caught here.
- **Earlier-release move**: when the current release has a `- pushed: yes` line and there is something to release (a post-release `change` pass, `../../../CLAUDE.md` "Triggers"), 07 first moves the current release's lines below the `# <KEY> release` title under `## Earlier releases` at the end of the file (created when absent; the newest earlier release goes first). `- PR:` and `- PR opened:` lines move with the rest, and the moved block keeps its `- status: released`. This runs before the snapshot compare and the waiver gate, so every line this pass writes lands in the new current release. Moving, not dropping, keeps the release audit trail; `status` reads only the current release's `- status:` line.
- **Range start** (`<start>`): when `release-record.md` does not exist, or its current release has no `- pushed: no` line, compute it before the commit: `git -C <wt> rev-parse origin/<branch>` when that remote-tracking ref exists, else `git -C <wt> merge-base <base ref> HEAD` (`<base ref>` from `plan.md` "base ref"; `origin/<base>` when the plan has no such line). Write `- start: <hash>` into the current release and start a new `- commit:` list there; lines this pass already wrote there (a checkpoint before any commit) stay. When the current release has a `- pushed: no` line, read `<start>` from its `- start:` line; with no `- start:` line (a `commit` record from before this rule), compute it as above, which gives the same range because that commit was never pushed.
- **Released paths**: the files in `handoff.md` "files" plus its "committed, not pushed" line.
- **Staged paths**: the released paths minus every path under `../../../shared/git-rules.md` "Never staged" and minus `handoff.md` "dev artifacts left out". 07 stages and compares only these. A released path that is not a staged path stays in the work tree and goes on one `- left out: <paths>` line in the current release (or `none`), never on an `unverified change` list.

Snapshot compare (before the waiver gate): `V take $A --compare-tree <verified tree>` (no `--record`) must print `"equals": true`. When it prints false, exits 3, or `verify-report.md` is missing or has no `- version:` line (an older run), it is an unverified change: the files are what `V diff $A --from-tree <verified tree> --to worktree` lists, or, with no verified tree or on exit 3, what `V diff $A --from-tree "$(git -C <wt> rev-parse 'HEAD^{tree}')" --to worktree` lists. Write the record (keep rule) with `- status: checkpoint waiting (unverified change)`, those files under `## Unverified change`, and one `- added after handoff:` line: the paths of this and every earlier such line of the current release that are not in `handoff.md` "files" (or `none`), replacing the earlier line. Return `checkpoint waiting: unverified change` with the files. A hand edit is handled the same way; no question is asked.

Post-commit compare (after the commit and its hook, before any push): the files `V diff $A --from-tree <verified tree> --to HEAD` lists that are staged paths must be none. Otherwise do not push: write the record (keep rule) with the new `- commit:` line, `- pushed: no (checkpoint: hook changed <files>)`, `- status: checkpoint waiting (hook changed)` and the files under `## Hook changed`, and return `checkpoint waiting: hook changed <files>`, saying the repo's Format row missed them. Exit 3 returns `unverified change` as above. The commit stays local.

Catch-up commit (a current release with a `- pushed: no` line; after the snapshot compare and the waiver gate passed): when `V diff $A --from-tree <verified tree> --to HEAD` lists staged paths (the re-verify recorded a version the local commit does not hold), stage those by path and make one new commit with the same subject (never `--amend`; the hook runs), and append its `- commit:` line. Listed files that are not staged paths go on the `- left out:` line. When no listed file is a staged path, no commit is made. Exit 3 returns `unverified change`. This is the only place a catch-up commit is recorded.

Cleanup (after a successful push and an empty post-commit compare): before the final write, `V list $A` gives the record's `- version:` lines; then `V clean $A`, and `git -C <wt> for-each-ref refs/ticket-execution/<RUN>/` must print nothing. On `commit` (no push) the refs stay until `approve` pushes.

Record keep rule: a checkpoint rewrite of `release-record.md` keeps every earlier `- start:`, `- commit:`, `- pushed: no (...)`, `- added after handoff:`, `- left out:` and `- PR opened:` line and the whole `## Waivers` section, and replaces only `- status:` and the checkpoint section (`## Waivers needed`, `## Unverified change` or `## Hook changed`). The waiver gate's checkpoint writes the record by this rule. The final write after a push keeps `- start:`, every `- commit:` line (oldest first), `- added after handoff:`, `- left out:`, `- PR opened:` and `## Waivers`, replaces every `- pushed: no (...)` line of the current release with one `- pushed: yes, origin/<branch>` line, writes the `- version:` lines, drops `## Unverified change` and `## Hook changed`, writes the current waiver list under `## Waivers needed` (step 4) and sets `- status: released`. So a pushed release never keeps a `- pushed: no` line, and the next release starts fresh by the Range start rule. Both rewrites leave `## Earlier releases` as it is.

An older `release-record.md` (no `version:` line, no `- status:` line, no `## Waivers`) reads as released, with no waivers given.

## release-record.md

```markdown
version: 1

# <KEY> release

- status: <released | checkpoint waiting (<reason>)>
- start: <hash>
- commit: <full hash from git -C <wt> rev-parse HEAD> <subject>
- files: <list>
- left out: <released paths that are not staged paths, or none>
- added after handoff: <paths, or none>
- pushed: <yes, origin/<branch> | no (commit only) | no (checkpoint: hook changed <files>)>
- mock: <each row `#` with `PASS (mocked data)`, `FAIL (mocked data)`, `PASS (mock)` or `FAIL (mock)` from `verify-report.md`, with `override` or `harness`, or none>
- version: v<N> (tree <id>, commit <id>)
- PR: <link | no PR link for this repo, target <PR target> | not pushed | skipped (base <base ref>: <commit | local branch not on origin | local branch has <n> commits not on origin/<base> | branch created from <short hash>, <m> commits not on origin/<base> | branch point not recorded>)>
- PR opened: <number or URL | none yet>
- date: <date time>

## Waivers needed
<One line per id: `W<n>: <row or question>: <result>`, and `WA: <rows>: <results>`. Or none.>

## Waivers
<One line per id the user waived: `- waiver: W<n> (v<N>) <row or question>: <the user's words>`, and `- waiver: WA (v<N>) <rows>: <the user's words>`. Or none.>

## Earlier releases
<Optional. The earlier releases' lines, newest first, moved here by the Earlier-release move. No rule reads them.>
```

`- mock:` is a record only, rewritten from `verify-report.md` on every write of the record (the keep rule does not carry it): a `PASS (mock)` row is not a waiver. `- commit:` repeats once per commit of the current release, oldest first; the reply keeps the short `%h` form. `- version:` repeats once per version `V list` printed before `clean` (none on a checkpoint or on `commit`). `## Unverified change` or `## Hook changed` (one path per line) replaces `## Waivers needed` on those checkpoints.
