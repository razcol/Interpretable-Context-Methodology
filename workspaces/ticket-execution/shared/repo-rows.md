# Repo rows

How every stage reads `<data-root>/workspaces/ticket-execution/repos.md`. That table is your data: one row per repo, with how that repo works. This file holds only the generic rules. A repo's own rules are its row and its lines under "Notes" in the table. When a note and a rule here differ, the note wins for that repo. A note never opts a repo in or out of a rule; only "Opted-in rules" does.

## Columns

| Column | Meaning | Read by |
|--------|---------|---------|
| Key | Jira project key. Two rows may share a key (one project, two roots) | 01 |
| Repo | Short name. The "Lint", "Format", "Opted-in rules", "Test logins" and "Notes" sections use it, never the root folder name | All |
| Root | Absolute path of the repo's main checkout | 01 |
| Branch | Branch name pattern | 03 |
| Work tree | `main tree`, or where the worktree goes | 03, 04 |
| Commit subject | Subject pattern | 07 |
| Base | The branch new work starts from on `origin` (the row's Base). A run may also be given a local branch or a commit ("Base forms"). Every diff is measured against the run's `<base ref>` | 01 copies it into `intake.md`; 02 to 07 |
| PR target | The branch the PR goes into | 06 message, 07 |
| PR link | The create-PR link, with `<branch>` where the branch name goes, or `none` | 07 |
| Test route | A page on the dev server where CMS sections under work are placed, or `none yet` | 03, 06 |

Patterns fill in `<id>` (the ticket number), `<kebab>`, `<Sentence>` (from plan "Change", one line), `<root>`, `<branch>`, `<KEY>` (the full ticket key), and `<RUN>` (the run id).

## Rules

- Stage 01 resolves the key to one row. When more than one row has the key, pick one only as that key's line under "Notes" says. Otherwise stop and ask which root.
- A key not in the table: stop and ask for the root and the other columns, then add the row.
- `<kebab>` is three to six English words from the summary, lowercase, hyphens. A bare ticket key (`<KEY>`) is not a branch name. When the run id is `<KEY>--<tail>`, append `--<tail>` to the branch name built from the row pattern.
- "main tree" means the branch is checked out in the root folder. A labeled run (`as <label>`) always uses a worktree. An unlabeled run uses a worktree instead when the root has uncommitted work, is on a branch with unpushed commits, or is claimed by another run (`stages/04-implement/references/work-tree.md` "Claim"). Worktrees go where the row says, or `<root>/.worktrees/<RUN>` when it says main tree. When the run id is `<KEY>--<tail>`, append `--<tail>` to the last path component unless it already ends with `--<tail>` (for example when formed from `<branch>` or `<RUN>`).
- `<base>` is the run's `Base` from the brief, or the row's Base when none was passed. Stage 01 writes it into `intake.md`, stage 03 copies it into `plan.md`, and stages 04 to 07 take it from `plan.md`. A record without a `base:` line (an older run) means the row's Base. Stage 02 resolves `<base ref>` ("Base forms"), stage 03 copies it into `plan.md`, and every git command from 03b on uses it.
- Stage 06 adds a test route to the row the first time you give one.
- PR skip: when the run's `<base ref>` is a commit, a local branch with no `origin/<base>`, a local branch with commits that are not on `origin/<base>` (`git rev-list --count "refs/remotes/origin/<base>..refs/heads/<base>"` above 0), or a local branch on `origin` whose branch point (`created from` in `implement-record.md`, else in `03b-baseline/baseline-record.md`) has commits that are not on `origin/<base>` or is not recorded, there is no PR target and no PR link: stage 06 says no PR in the `approve` line and stage 07 pushes and reports `PR skipped` with the base, the pushed branch and why. The stage (06 for its `approve` line, 07 when it releases) runs these checks in `<wt>` when it writes its line, and the first case that holds is the reason:
  1. Commit: `<base ref>` is a commit.
  2. Local-only: `<base ref>` is `refs/heads/<base>` and `git -C <wt> rev-parse --verify --quiet "refs/remotes/origin/<base>^{commit}"` prints nothing.
  3. Local ahead: `<base ref>` is `refs/heads/<base>`, `origin/<base>` exists, and `git -C <wt> rev-list --count "refs/remotes/origin/<base>..refs/heads/<base>"` prints `<n>` above 0.
  4. Branch point ahead: `<base ref>` is `refs/heads/<base>`, `origin/<base>` exists, case 3 does not hold, and `git -C <wt> rev-list --count "refs/remotes/origin/<base>..<branch point>"` prints `<m>` above 0. `<branch point>` is the hash after `created from <base ref>` on `implement-record.md`'s `- branch:` line, else on `03b-baseline/baseline-record.md`'s `- branch:` line. When neither names one, the case holds with reason "branch point not recorded".

  A remote `<base ref>`, and a `refs/heads/<base>` that is on `origin` with both counts `0`, keep the PR target and PR link rule below.
- PR target and PR link: when the run's `<base>` equals the row's Base, the PR target and PR link stay the row's (replacing `<branch>` with the branch name, URL-encoded, except that `/` stays as `/`). When the run's `<base>` is another branch, the PR target is the run's `<base>`, and the link's `dest=` value or compare base is replaced with that branch; a link containing neither form has no URL and stage 07 reports the pushed branch and the run's `<base>` instead. A row whose PR link is `none` has no link: stage 07 reports the pushed branch and its PR target instead.
- A line under "Notes" for the run's key or repo applies to every stage whose Inputs load "Notes".
- A Notes line `<repo> re-verify scope: global <globs>; dynamic <globs>` lets stage 05 carry rows whose files did not change (`tools/reverify_scope.py`); no such line means every row re-runs.
- A Notes line `<repo or KEY> dev prefetch: on` makes stages 03b, 05 and 06 start the dev server with `dev_server.py up --preload` (`../../../_core/skills/next-dev-loop-fast/SKILL.md`); no such line means no `--preload`.
- A Notes line `<repo or KEY> nm template: on` makes stages 03b, 04 and 05 pass `--nm-template` to `dev_server.py up` and `install` (`../../../_core/skills/next-dev-loop-fast/references/nm-template.md`); no such line means no flag.

## Base forms

Input check: `<base>` must match `^[A-Za-z0-9][A-Za-z0-9._/-]{0,99}$`, contain no `..`, and not end with `/` or `.lock`; a value that is not 7 to 40 hex characters must also pass `git check-ref-format --branch "<base>"`. Otherwise stop and name the value. The orchestrator applies the character rule before the first `C claim` that carries `--base`, stage 02 applies the whole rule before form 1, and `run_claim.py --base` applies the same regular expression (exit 2).

Stage 02 resolves the run's `<base>` (one leading `origin/` stripped) in `<root>`, after `git -C <root> fetch origin`. First match wins:

1. `git -C <root> rev-parse --verify --quiet "refs/remotes/origin/<base>^{commit}"` prints a hash: `<base ref>` is `origin/<base>` (remote).
2. Else `git -C <root> rev-parse --verify --quiet "refs/heads/<base>^{commit}"` prints a hash: `<base ref>` is `refs/heads/<base>` (local).
3. Else `<base>` matches `^[0-9a-fA-F]{7,40}$` and `git -C <root> rev-parse --verify --quiet "<base>^{commit}"` prints a hash: `<base ref>` is that full 40-character hash (commit).
4. Else stop: the base was found neither on `origin`, nor as a local branch, nor as a commit in `<root>`. When `<base>` is 7 to 40 hex characters, say "not found or ambiguous in `<root>`; give more characters of the hash".

`research.md` records `- base ref: <base ref> (<remote | local | commit>) <short hash>`, stage 03 copies `- base ref: <base ref>` into `plan.md`, and stages 03b to 07 read `<base ref>` from `plan.md`. A `plan.md` or `research.md` without a `base ref:` line (a run before this rule) means `origin/<base>`. A remote or local `<base ref>` moves when its branch moves; a commit never moves. A `<base ref>` starting with `origin/` is remote, one starting with `refs/heads/` is local, and 40 hex characters is a commit. 06 and 07 tell the form from `plan.md` "base ref" this way.

### Local instruction

The user types no new key, prefix or syntax.

1. The orchestrator reads the message that carries the trigger which runs stage 02 (`start`, including a `start` that continues an earlier pass). When it says in plain words that the base is the local branch (for example "use my local dev", "from my local branch, not origin"), the 02 brief gets `Base form: local (user: "<the user's words about the base, quoted>")` next to `Base`. Otherwise, and when the words do not make clear whether the local branch is meant, it gets `Base form: default`. A brief with no `Base form` line means `default`. This step applies only while the run has no `02-research/research.md`; once it has one, step 5 applies.
2. On `Base form: local`, stage 02 skips form 1 and runs forms 2, 3 and 4; form 4's stop then says the local branch `refs/heads/<base>` was not found (no fallback to `origin/<base>`). On `default` it runs forms 1 to 4.
3. `research.md` records the choice: `- base ref: refs/heads/<base> (local, asked: "<words>") <short hash>`. Stage 03 copies only `<base ref>` into `plan.md`, so later passes use the recorded ref and never re-read the instruction.
4. The user's words go into the brief and the record as quoted text only, never into a shell command. Commands take only `<base>`, after the input check, double-quoted as above.
5. Fixed at run start. The run's first `research.md` fixes the base and its form for the life of the run. Before the claim, the orchestrator finds the run folder by `CLAUDE.md` "Triggers" (the `on <base>` and `as <label>` rules), reading `<runs>/<KEY>*/run.json` (`base` compared by the slug rule of `../../../_core/CONVENTIONS.md` "Run claims", and `label`). No match: no `research.md`, so step 1 applies. More than one: ask. When `<runs>/<RUN>/02-research/research.md` exists:
   - When the orchestrator spawns 02 on that run, the brief has `Base form: recorded`.
   - Stage 02 keeps that file's base line and runs none of the forms: its `- base ref:` line, or, for a `research.md` without one, `- base ref: origin/<base> (remote) <short hash>`. Stage 02 checks the file itself too, so a brief without `Base form: recorded` cannot re-resolve a recorded base.
   - On a trigger that acts on the base (today `start`, `plan`, `implement`, `change`, `answer`, `approve`, `commit`, and any later trigger that runs a stage from 02 to 07), when its message asks in plain words for the other base form, the orchestrator does not run the trigger (no claim, no spawn, no record) and replies: "The base of `<RUN>` stays `<recorded base ref>`; it was fixed when the run started. Send the trigger again without those words to continue on that base, or start a separate run with a label: `start <KEY> on <base> as <label>` with the words for that form (for example `, use my local <base>`)." A message without such words runs as usual. `stop` runs as usual and its reply adds the same line.
   - That labeled run gets its own run id, folder, branch and work tree through the label rule ("Rules" above). It has no `research.md` yet, so its 02 resolves the form from that message (steps 1 and 2).
   - A run whose 02 stopped at form 4 has no `research.md`, so its next `start` resolves the base again from that message's words.

### Code read at the base

When `git -C <root> rev-parse HEAD` differs from `git -C <root> rev-parse "<base ref>^{commit}"`, for every base form, stages 02 and 03 read code only at the base. `<app>` is the app root from `intake.md` relative to `<root>` (`code` for `<root>/code`); when the app root is the root, leave out `-- <app>` and read the whole tree:

- `git -C <root> grep -n <pattern> <base ref> -- <app>`
- `git -C <root> show <base ref>:<path>`
- `git -C <root> ls-tree -r --name-only <base ref> -- <app>`
- `git -C <root> log <base ref> -- <files>`

`research.md` gets `- code read at: <base ref>`, else `- code read at: working tree` (HEAD at the base: read the working tree). When `research.md` says `code read at: <base ref>`, stage 03 reads existing files with `git -C <root> show <base ref>:<path>` and checks each `plan.md` "Files" path not marked `(new)` with `git -C <root> cat-file -e "<base ref>:<path>"`. This keeps research on the code stage 04 branches from, when the root is checked out on another branch or is behind or ahead of the base.

## Lint

The command in the table's "Lint" for the run's repo, from the app folder, on the changed files only. Do not search for another config. A repo whose command is `none` has no lint step: the record's "Lint" says `none for this repo`, and the Lint audit row reads `n/a`.

## Format

The table's "Format" row for the run's repo: `| <repo> | <Files> | <Write> | <Check> |`. Files are the globs the repo's pre-commit hook (lint-staged) formats, relative to the app folder; Write is the command the hook runs, from the app folder; Check is a command that exits 0 only when Write would change nothing. The three values must match what the repo's pre-commit hook runs. `none` means no Format step. Stage 04 runs it (`stages/04-implement/references/work-tree.md` "Format").

04 passes only the changed files that match Files; when none match, the record says `format: no matching files` and the Format audit row passes. A repo with no Format row reads as `none`; the record says `format: no Format row for <repo> (read as none)`.

## Opted-in rules

A rule defined outside a repo's own code has a rule id and applies to a repo only when that repo's row in the table's `## Opted-in rules` lists the id. A row reads `| <repo name> | <rule id>, <rule id> |`, or `| <repo name> | none |`. `<repo name>` is the table's Repo value (the name `intake.md` "repo" holds), never the root folder name. A missing `## Opted-in rules` table, no row for the repo, or `none` means no rule is opted in. Nothing else opts a repo in: not a line under "Notes", not a rules file under `review-rules/`, not a setup default. A rule whose id is not in the repo's row does not apply to that repo, in any stage.

Each rule id has one home, and ids are unique across homes:

| Rule id | Home |
|---------|------|
| `code-comments` | `stages/04-implement/references/work-tree.md` "Code comments" |
| each `id` in a lint file | `<data-root>/workspaces/ticket-execution/review-rules/global.lint.json` and `review-rules/<repo>.lint.json` |
| `review-callers`, `review-scope`, `review-reuse`, `review-remote-calls`, `review-a11y` | `../../../_core/skills/code-review/SKILL.md` |
| `repo-review-rules` | the file `<data-root>/workspaces/ticket-execution/review-rules/<repo>.md` |

An id in a row whose home does not define it, or does not exist, does nothing.

A rule here is a check on the code a change contains. The workflow's own steps (git rules, lint, verify, release) and the repo's own files (`.rovodev/.review-agent.md`, its lint config through "Lint") are not opted-in rules and run for every repo.

## Review rules

The folder `<data-root>/workspaces/ticket-execution/review-rules/` holds `global.lint.json` and `<repo>.lint.json` (lint rules for `extra_lint.py`, `shared/tools.md` "extra_lint.py") and `<repo>.md` (prose rules for the reviewer). All are user data, never in the repo. `<repo>` is the table's Repo value (the name `intake.md` "repo" holds), never the root folder name. A rule in any of them applies only when its id is opted in ("Opted-in rules").

`<repo>.md` is read only when the repo's "Opted-in rules" row lists `repo-review-rules`; otherwise no stage opens it. `setup` creates it per repo from `../../../_core/skills/code-review/references/repo-rules-template.md` when it is missing (`setup/questionnaire.md` Q5), and a Notes line `<repo> review rules: review-rules/<repo>.md` points to it. A missing file, or a file that holds only the template's `<...>` placeholders, counts as no rules: `repo-review-rules` defines no rule for that repo, and the review names it under `- not defined:`.

## Test logins

A repo in the table's "Test logins" has pages behind a login on the local dev server. Stages 05 and 06 sign in with the row's steps file and the secrets file the table names (mode 600, outside every repo). Agents never open, print or copy that file, and never put its values in a prompt, a record or chat; `interact.js --secrets-file` reads it.

- Session `sessionStorage` means the sign-in and the page check run in one tab: one `interact.js --fresh-context` call with the steps file first, then the check (`stages/05-verify/references/verify-steps.md` "Pages behind a login").
- Form submits: `yes` means the dev backend is a test one and stage 05 may send forms; `no` means every row that sends a form is NOT VERIFIED and the browser stays closed for it; `ask` means the orchestrator asks once before stage 05 and writes the answer into the row. When the answer is `no` and every checklist row sends a form, stage 05 writes every row NOT VERIFIED without a server.
- Check that the keys exist with `grep -cE '^(KEY_A|KEY_B)=' <secrets file>`. It prints a count, never the values.
