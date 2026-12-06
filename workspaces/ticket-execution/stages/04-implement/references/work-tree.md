# Work tree

`<root>`, `<branch>` and `<path>` come from `plan.md`. `<ws>` is the workspace folder `../../../shared/tools.md` names. `<base>` is the plan's `base` line (the row's Base, from `intake.md`). `<base ref>` is the plan's `base ref` line, `origin/<base>` when it has none (`../../../shared/repo-rows.md` "Base forms"). Run git outside the sandbox when the root is outside this workspace.

The sections run in this order: Claim, Branch in the main tree, Worktree, Lint, Extra lint, Code comments, Format, Version, Record-only pass, Record. Format runs after every lint fix and comment removal, so the formatted files are the ones the commit hook sees, and Version records the formatted tree.

## Claim

Other runs may edit the same repo at the same time. Before any `switch` or `worktree add`, claim the work tree and the branch for this run (`../../../shared/tools.md` "run_claim.py"):

```bash
python3 <ws>/../../_core/data-root/run_claim.py target --ws ticket-execution --key <RUN> --path <work tree> --root <root> --branch <branch>
```

`<work tree>` is `<root>` for the main tree, or the worktree `<path>`. Exit 3 on the main tree means another run is editing it: use a worktree as the row or "main tree" in `../../../shared/repo-rows.md` says, claim that path, and say so in the record. Exit 3 on a worktree path or on the branch: stop and return the run it names. Never edit a work tree this run has not claimed.

## Branch in the main tree

Only when `git -C <root> status --short` is empty and this run holds the claim on `<root>`.

```bash
git -C <root> fetch origin
git -C <root> switch -c <branch> <base ref>     # new branch
git -C <root> switch <branch>                   # existing branch
```

If the tree is dirty or the current branch has unpushed commits (`git -C <root> log origin/<current>..HEAD`), stop and use a worktree instead. Say so in the record.

## Worktree

```bash
git -C <root> fetch origin
git -C <root> worktree add -b <branch> <path> <base ref>     # new branch
git -C <root> worktree add <path> <branch>                  # existing branch, not checked out elsewhere
```

When `git worktree list` already shows `<path>` on `<branch>`, reuse it.

When the row's "Notes" line names the command that makes this repo's worktree, use that command instead of `git worktree add` (with the same path, branch and base).

Only when `<path>` is inside the root (`<root>/.worktrees/<RUN>`), make sure git ignores that folder, once:

```bash
git -C <root> check-ignore -q .worktrees/x || printf '.worktrees/\n' >> <root>/.git/info/exclude
```

A worktree outside the root (a sibling folder such as `<root>-<KEY>`) needs no exclude line. Do not touch `.git/info/exclude` then.

A fresh worktree has no `node_modules` and no `.env`. When the repo's Format (`repos.md` "Format") is not `none` and `code/node_modules` is missing, run `dev_server.py install` before Lint (`../../../shared/tools.md` "dev_server.py"). Otherwise stage 05 installs through `dev_server.py up`. `.env` stays with stage 05. Only a repo whose Format is not `none` installs here, so a failed install never blocks a repo that has no Format step. A failed install fails this stage ("Format").

```bash
python3 <ws>/tools/dev_server.py install --app-root <work tree>/code --log <runs>/<RUN>/04-implement/install.log [--nm-template]
```

Add `--nm-template` when `repos.md` Notes has `<repo or KEY> nm template: on` (`../../../shared/repo-rows.md`). It copies a verified `node_modules` when one exists for the lockfile and runs `npm ci` otherwise.

## Lint

Use the command in `<data-root>/workspaces/ticket-execution/repos.md` "Lint" for this root, from `code/`, and the repo's lint line under "Notes". Do not search the repo for another eslint or prettier setup. A command of `none` follows `../../../shared/repo-rows.md` "Lint".

When `node_modules` is missing in a fresh worktree, lint runs in stage 05 after the install. Record "lint deferred to 05", and report the Lint audit row as `deferred`, not pass.

## Extra lint

Lint rules kept in the data root, outside the repo (`../../../shared/repo-rows.md` "Review rules"). After lint, run `extra_lint.py` (`../../../shared/tools.md` "extra_lint.py") on the work tree:

```bash
python3 <ws>/tools/extra_lint.py --work-tree <work tree> --base <base ref> --repo <repo> --enable <the repo's "Opted-in rules" ids, or none>
```

- With `none` it applies nothing; the record's "Lint" says `extra lint: no rule opted in`.
- It scans only added lines, so every hit comes from the change. Fix every `block` hit and run it again until it exits 0. A `block` hit that cannot be fixed stops the stage: report the rule id and the file and line.
- List each `flag` hit in the record's "Lint" as `<id> <file>:<line>` for the reviewer. Judge `comment-added` hits against "Code comments" below.
- Exit 2 is bad input (a rules file or the base). Report the error; do not edit the rules files.

## Code comments

Rule id `code-comments`. It applies only when the run's repo lists `code-comments` in `<data-root>/workspaces/ticket-execution/repos.md` "Opted-in rules" (`../../../shared/repo-rows.md` "Opted-in rules"). Otherwise skip this section: the record's `- rules:` line says `none opted in` (or the ids the row lists), and "Comments kept" and "Comments removed" say `none`.

A comment can bias a later agent or make a wrong decision look backed up. So:

- The change adds no comment, except one that explains code that would otherwise be misread at first look (for example logic that looks like a mistake but is not). Each such comment has the same reason in the commit message: list it under `## Comments kept` as `<file:line>: <reason>`, or `none`. Stage 07 copies those reasons into the commit body.
- Edited team comments: when the change edits a line that a comment already on `<base ref>` sits on or directly above, and that comment breaks this rule, remove the comment. List it under `## Comments removed` as `<file:line>: <first words of the comment>`, or `none`.
- Both lists cover the whole branch. On every pass, read `git -C <work tree> diff <base ref>` and list every comment the branch adds or removes under this rule, not only this pass's, because a change pass replaces `implement-record.md` (`../../../shared/run-records.md`, change pass).

## Format

The repo's row in `<data-root>/workspaces/ticket-execution/repos.md` "Format" (`../../../shared/repo-rows.md` "Format"). From `code/`, run its Write value on the changed files that match its Files globs, then its Check value on the same files, and record the Check exit code. Paths are app-relative, as in "Lint", and match the way lint-staged matches them from `code/`: `**/` is zero or more folders, `*` stays within one folder, `{a,b}` is either. Leave out deleted files: a path that does not exist makes both commands fail.

- No changed file matches: neither command runs; the record says `format: no matching files`.
- `none`: skip both; the record says `none for this repo`. No row for the repo: the record says `no Format row for <repo> (read as none)`.
- The install failed: Format cannot run. The record says `format: not run (install failed)`, no version is taken, and the Format and Version audit rows fail, so the stage fails its check and the retry and blocked rules apply (`../../../CLAUDE.md` "Orchestrator").

This runs at the end of every code-editing pass: the first 04, `change` passes, the fix after a 05 FAIL, fixes from the 04b review, and the record-only pass.

## Version

After Format, keep the work tree as a version (`../../../shared/tools.md` "version_snapshot.py") and record its output's `version`, `tree` and `commit` as the record's `- version:`, `- tree:` and `- version commit:` lines:

```bash
python3 <ws>/tools/version_snapshot.py take --record --work-tree <work tree> --run <RUN> --run-dir <runs>/<RUN>
```

## Record-only pass

The assignment says `record only` (sent after stage 07 found a change that was not verified). Run Format on the files that `version_snapshot.py diff --from-tree <implement-record.md "tree"> --to worktree` lists; when the record has no `- tree:` line, use `--from-tree "$(git -C <work tree> rev-parse 'HEAD^{tree}')"`. Then run Version. Edit nothing else, and add `<date> record-only: version v<N>` to "Changes". Audit rows Format, Version and Nothing staged apply; Lint reads `n/a (record-only pass)`, and Plan, Extra lint, Comments and Change read `n/a`.

## Record

`<runs>/<RUN>/04-implement/implement-record.md`:

The `- branch:` line keeps the branch point, which `../../../shared/repo-rows.md` "Rules" (PR skip case 4) reads. On a branch this run creates, write `created from <base ref> <hash>`. On an existing branch, write `existing at <hash>` and keep the `created from <base ref> <hash>` part of this run's earlier `implement-record.md`, or take it from `03b-baseline/baseline-record.md` when 03b created the branch. Leave it out only when neither record has one.

The `- install:`, `- format:`, `- version:`, `- tree:` and `- version commit:` lines come from "Worktree", "Format" and "Version". A record without a `- version:` line (a run from before these lines) means no version recorded: stage 05 then re-verifies every row and stage 07 takes a fresh version.

```markdown
# <KEY> implement

version: 1

- branch: <name> (created from <base ref> <hash> | existing at <hash>; created from <base ref> <hash>)
- work tree: <main tree at root | worktree path>
- app root: <path>/code
- before: <clean | dirty files that were there before, untouched>
- rules: <none opted in | the repo's "Opted-in rules" ids>
- install: <command | not needed | failed: <log>>
- format: <write and check commands, check exit code | no matching files | none for this repo | no Format row for <repo> (read as none) | not run (install failed)>
- version: v<N>
- tree: <id>
- version commit: <id>

## Diagnosis
<cause, file:line, when `../CONTEXT.md` step 4 asks for it, or n/a>

## Files changed
- `<path>`: <one line>

## Deviations
<Changes outside the plan, with the reason. Or none.>

## Lint
<command and result, or "deferred to 05">
- extra lint: <exit code and enabled ids, or "no rule opted in">; flag hits: <id file:line, one per line, or none>

## Comments kept
- `<file:line>`: <reason>, or none

## Comments removed
- `<file:line>`: <first words of the comment>, or none

## Change
- goal: <one line from the change text, or "not a change pass">
- diff vs <base ref>: before <+a/-b> after <+c/-d>
- smaller option rejected: <one line and the reason, on a simplify, reduce or remove pass; otherwise "n/a">
- added surface: <item: removed | kept: reason, one per line; "none"; or "n/a" when not a simplify, reduce or remove pass>

## Changes
- <date> implement: <one line>
- <date> change: <your text, one line> (open FAIL rows: <n,...> | none)
```
