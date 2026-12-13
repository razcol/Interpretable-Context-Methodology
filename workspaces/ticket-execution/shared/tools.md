# Tools

Eight scripts in `tools/`, plus the shared run claim helper `_core/data-root/run_claim.py` ("run_claim.py" below). Python 3 standard library only. Each prints one JSON object. `<ws>` is this workspace folder in the ai-system checkout the run is in, `<checkout>/workspaces/ticket-execution`. `<checkout>` is the path `python3 ../../_core/data-root/data_root.py checkout` prints from the workspace folder; the brief gives both as real paths (`CLAUDE.md`). Never type another checkout's path. Tests: `python3 <ws>/tools/test_tools.py`.

## Permissions

The chat is often rooted in the app repo, so the records, the browser and the other repos are outside its sandbox. Ask for these on the first call, not after a failure:

| Command | `required_permissions` |
|---------|------------------------|
| `intake.py` | `full_network` |
| `git fetch`, `git worktree add`, any git that writes in a root outside the chat's folder | `all` |
| `dev_server.py status`, `up`, `down` and `install` | `all` (`up` as a background command; `install` needs the network) |
| `preflight.py check` and `prefetch_report.py` of the next-dev-loop-fast skill | `all` (`check` reads the process table and runs `run_claim.py list`; the report reads a log in the data root) |
| browser-cdp `browser.js` and every script that connects to it | `all` |
| `curl` to `localhost` | `all` |
| `npm run lint` or `npx eslint` in an app root | `all` |
| `write_record.py` | `all` (it writes outside the app-repo sandbox) |
| `run_claim.py` (every command) | `all` (it writes claims and commits in the data root) |
| `freeze_check.py` | `all` (`journalctl` needs read access to the system journal) |
| `version_snapshot.py` (every command) | `all` (it writes refs in a root outside the chat's folder) |
| `reverify_scope.py` | `all` (it runs `version_snapshot.py diff` in a root outside the chat's folder) |
| `harness_guard.py` (every command) | `all` (it deletes files in a work tree outside the chat's folder and probes `localhost`) |
| wp-graphql `python3 scripts/wp_graphql.py` (every command, run from the skill folder) | `all` |
| figma-cli (every call) | `all` (it needs the network and reads the token file outside the chat's folder) |

`git status`, `git diff` and reads need none. `dev_server.py status` needs `all`: a sandboxed status reports "not answering" when the server is up. Never restart on that result.

A sandboxed wp-graphql call can come back as `AUTH_FAILED` or `HTTP_FAILED` when WordPress is fine. That result is not a schema fact. Rerun it with `all` before recording it.

## Writing records

Write records with the Write or StrReplace tool. When a write is refused, read the reason. For a security-policy denial, fix what it names and write again with the same tool. For any other refusal, retry once.

When the chat's root is outside this workspace (usually the app repo), the Write tool cannot reach the data root. Write the record with `tools/write_record.py` instead:

```bash
python3 <ws>/tools/write_record.py --stage <01..08|04b> --key <KEY> [--run <RUN>] [--record review.json] <<'RECORD'
<full record text>
RECORD
```

`--record review.json` (stage 04b) takes JSON with a top-level `"version": 1`:

```bash
python3 <ws>/tools/write_record.py --stage 04b --key <KEY> --run <RUN> --record review.json <<'RECORD'
{"version": 1, "verdict": "APPROVED", "reviewedFrom": "<base ref>", "reviewedTo": "v<M>", "rulesApplied": [], "findings": [], "behaviourChanges": []}
RECORD
```

It is the only shell exception in this section: no other heredoc, `python -c`, `tee`, `cat >` or redirect writes a record. The script writes only the stage's own record under `<runs>/<RUN>/<n>/` (it resolves the data root itself; `--run` defaults to `--key` and when suffixed with `--` its prefix must equal `--key`) and refuses every other path. The record name is the stage's default (`shared/run-records.md`) or the one `--record` names from that stage's list; exit 2 for any other name. The whole file is replaced. A `.md` record needs `version: N` in its first five lines; a `.json` record needs valid JSON with an integer top-level `version`. Exit 3 otherwise or on empty input. For a small edit, read the current file and pass the full new text. Exit 0 written, 2 refused (unknown stage, a record name not in the stage's list, bad key or run, no data root, a path outside that folder), 3 empty input, a `.md` record without `version: N` in its first five lines, or a `.json` record that is not valid JSON with an integer top-level `version`.

When the script also refuses, put the record's full content in your return with the path it belongs at; the orchestrator reports it. The orchestrator never runs this script and never writes the record.

## intake.py (stage 01)

```bash
python3 <ws>/tools/intake.py '<KEY or browse URL>' --out <runs>/<RUN>/01-intake --env-file ~/.config/jira/jira.env
```

- Reads the item with ACLI (`acli jira workitem view <KEY> --fields '*all' --json`). ACLI needs the network: run with full network access.
- Writes `issue.json`, `ticket.md` and, when `JIRA_EMAIL` and `JIRA_API_TOKEN` are in the env file, `attachments/`. Images in the description and comments link to the downloaded files.
- Custom field names need the same token. Without it they show as `customfield_<id>`.
- Sends credentials only to `switchil.atlassian.net`, and follows a redirect only to `api.media.atlassian.com`.
- Exit 0 done, 2 no key in the argument, 3 ACLI missing, failed or signed out (`acli jira auth status`), 4 no such item or no access.
- Read `attachmentsMissing` and `commentsTruncated` in the JSON. Either one non-empty or true is a gap stage 01 reports.

## run_claim.py (orchestrator, stages 03b to 06)

`C` is `python3 <ws>/../../_core/data-root/run_claim.py`. Each command prints one JSON object. Exit 0 ok, 2 bad arguments, mixed primary folder, or no live claim for the run id (claim first), 3 a live run holds it (the JSON names that run in `heldBy`; stop and report it, never wait in a loop).

```bash
C claim   --ws ticket-execution --key <KEY> --base <base> [--label <label>] --note <trigger>   # orchestrator, before the first spawn; prints claimId and runId (<RUN>)
C target  --ws ticket-execution --key <RUN> --path <work tree> --root <root> --branch <branch> # stage 03b / 04, before any switch or worktree add
C port    --ws ticket-execution --key <RUN> --kind dev                                         # stage 03b / 05 (and 06): the run's dev-server port
C port    --ws ticket-execution --key <RUN> --kind cdp                                         # stage 03b / 05 (and 06): the run's browser (CDP) port
C commit  --ws ticket-execution --key <RUN> --stage <0N-name>                                  # orchestrator, after each stage
C end     --ws ticket-execution --key <RUN> --claim-id <claimId>                               # orchestrator, when the run stops
C list    --ws ticket-execution                                                                # status
C list    [--ws <ws>] [--checkout <path>] --fail-if-live                                      # merge gate (main checkout's run_claim.py; exit 3 if held)
```

- `commit` and `end` are always two separate shell calls. Never chain them (`commit ... && end ...`): run `commit`, read its JSON, then run `end`.
- `release --token` is the deprecated name of `end --claim-id`, and `claim` still prints `token` next to `claimId`. Use `end` and `claimId` in every new call.

- `port` gives the same port to every call of the same run, and a different one to every other live run. Ports are machine-wide, so a run in a maintenance worktree never gets a port a normal run has.
- `target` on a work tree or branch another live run holds exits 3. On the main tree that means: use a worktree (`stages/04-implement/references/work-tree.md`).
- The run's browser profile is the run id in lowercase (`ond-123` or `ond-123--dev--try-a`). Start it on the run's cdp port and pass `--profile` to every browser-cdp script; never the default profile or port.
- A claim whose process is gone, whose ai-system checkout is gone, or that nothing touched for 2 hours is stale; the next `claim` on that run replaces it and reports `staleCleared`.
- `commit` revives an age-stale claim whose PID is still alive. `list --fail-if-live` checks all workspaces by default and exits 3 on `live`, `possibly-live` (age-stale up to 24 hours with a live PID; the error prints `end --force`) or a corrupt `claim.lock`, and exits 2 on an invalid or unknown `--ws`. Plain `list` always exits 0.

## freeze_check.py (orchestrator, any stage)

```bash
python3 <checkout>/_core/data-root/freeze_check.py --since '<ts>' [--until '<ts>'] [--min-gap <minutes>]
```

- Shared helper next to `run_claim.py`, not a `tools/` script. Run it with `required_permissions: all`. It reads `journalctl -o short-unix` and nothing else.
- `--since` is a local time (`2026-12-07 10:00`) or an epoch (`@1796625253`); `--min-gap` defaults to 20 minutes and a gap must exceed it.
- Prints a JSON list, `[]` when none: `[{"start", "end", "startEpoch", "endEpoch", "minutes"}]`. Each item is a silence in the journal longer than `--min-gap` that ends with a `Clock change detected` line (the VM was frozen and resumed), unless it starts inside a burst of clock changes (more than 3 in the 10 minutes before it).
- Exit 0 always. When `journalctl` is missing or fails it prints `freeze check: not run (<error>)`: report that line, it is not a finding. Tests: `python3 <checkout>/_core/data-root/test_freeze_check.py`.

## dev_server.py (stages 03b, 04, 05 and 06)

```bash
python3 <ws>/tools/dev_server.py status --app-root <app root>
python3 <ws>/tools/dev_server.py up --app-root <app root> --state <runs>/<RUN>/05-verify/dev-server.json --port <run's dev port> --path <first review path> [--preload] [--nm-template]
python3 <ws>/tools/dev_server.py down --state <runs>/<RUN>/05-verify/dev-server.json
python3 <ws>/tools/dev_server.py install --app-root <app root> --log <runs>/<RUN>/04-implement/install.log [--nm-template]
```

- `status` and `up` must run unsandboxed (`required_permissions: all`). A sandboxed `status` reports "not answering" falsely. Never restart on that result. Confirm with an unsandboxed `status` before `up`.
- `<app root>` is the work tree's `code/` folder, never the main root when the run uses a worktree.
- `--port` is the run's dev port from `run_claim.py port --kind dev`, so two runs never race for one port. `up` reuses a server whose working directory is the app root (on whatever port it has); use the `port` the JSON returns. A server from another folder (another run's worktree or the main tree) is listed under `others` and left alone.
- On reuse, `up` writes the state file too. When the server is the one this key's earlier `up` started, `startedByUs` stays true. Any other server is recorded with its live pid and `startedByUs: false`, and `down` leaves it running. Do not edit `dev-server.json` by hand. `up` probes `--path` on a reused server until it answers below 500 or `--timeout` runs out, and exits 7 otherwise, like a fresh start. The state file records `listenerPid`, the process on the port, next to `pid`, the npm process group that `down` stops.
- Run `up` as a background shell command (do not block on it), then wait for its JSON. A foreground call that ends can take the server down with it. `up` needs full network access (AWS for `loadenv`, the database for `prisma db pull`) and no sandbox.
- First start in a fresh worktree runs `npm ci` and can take several minutes. First page compile takes about 30 seconds.
- `schema` says whether `prisma db pull` rewrote `prisma/schema.prisma` and whether it was restored. `devArtifacts` lists files the start created (Next 16 writes `AGENTS.md`); `up` also appends them to `dev-artifacts.txt` next to the state file, which `down` keeps. Neither is part of the work.
- Exit 0 ok, 2 bad arguments or no free port, 5 install failed, 6 the server exited (read `tail`), 7 no answer before the timeout.
- Exit 0 means the starter returned. `httpStatus` in that JSON is the startup request. A later notice that this command finished is the starter ending. It does not mean the server stopped, and it does not mean a new browser still gets the review screen. Check with `status`, then request the review path again.
- `down` stops only a server `up` started for this key (`startedByUs` true). `harness_guard.py` (`prepare`, `remove`, `verify-gone`, `status`) creates no file; it records, deletes and checks the stage 05 mock harness route: `stages/05-verify/references/mock-harness.md`.
- `--preload` (opt-in) starts the server with the GraphQL plan prefetch of `../../../_core/skills/next-dev-loop-fast/SKILL.md` in the environment of that server's process group only, and nowhere else. Pass it when `repos.md` Notes has `<repo or KEY> dev prefetch: on` (`repo-rows.md` "Rules"); a restart in stage 06 repeats it when the state file has a `preload` entry. The JSON then has `preload` and `prefetchLog`, the file `<state folder>/gql-prefetch.jsonl`. `preload` is `on` after a fresh start; for a reused server it is `on`, `off` (this run started it without the flag) or `unknown` (another server's). A reused server is never restarted for the flag. Exit 2 when the preload script is missing. What the prefetch guarantees is in that skill's `references/freshness-contract.md`.
- `--nm-template` (opt-in, `up` and `install`) tries a copy of the lockfile-keyed `node_modules` template (`../../../_core/skills/next-dev-loop-fast/references/nm-template.md`) before `npm ci`, only when `node_modules` is missing. Pass it when `repos.md` Notes has `<repo or KEY> nm template: on` (`repo-rows.md` "Rules"). A copy is used only when the template's hidden lockfile matches `package-lock.json`; any other outcome is logged and runs `npm ci` as without the flag. `installed` is then `nm_template copy <sha12>`, and the JSON has `nmTemplate` (`result` `copied`, `fallback` with a `reason`, or `not needed`). Without the flag the JSON has no `nmTemplate`. Templates are built by hand, once per lockfile, with `nm_template.py build` of that skill.
- `curl` against the dev server always sends `-H 'Cache-Control: no-cache'`.
- Pre-flight and the log summary come from that skill too: `python3 <checkout>/_core/skills/next-dev-loop-fast/scripts/preflight.py check` and `python3 <checkout>/_core/skills/next-dev-loop-fast/scripts/prefetch_report.py --log <prefetchLog>`. `check` without `--apply` and the report only read; `cleanup apply` runs `check --apply`, which stops processes.
- `install` (stage 04, before Format) runs the same install as `up` only when `<app root>/node_modules` is missing and prints `installed`: the command, or `null` when nothing ran. Exit 2 without `package.json`, 5 when the install fails (with `log` and `tail`).

## version_snapshot.py (stages 04, 05, 07, and stop)

```bash
V="python3 <ws>/tools/version_snapshot.py"; A="--work-tree <work tree> --run <RUN> --run-dir <runs>/<RUN>"
V take  $A [--record] [--compare-tree <tree id>] [--exclude <pathspec>...]   # tree of the work tree; --record keeps it as a version
V diff  $A (--from v<N> | --from-tree <tree id>) (--to v<M>|HEAD|worktree | --to-tree <tree id>) [--exclude <pathspec>...]
V list  $A                                                                     # every version with its tree and commit id
V clean $A                                                                     # deletes every ref under refs/ticket-execution/<RUN>/
```

- `take` builds the tree on a temporary index outside the work tree (`read-tree HEAD`, `add -A`, the exclusion list reset to `HEAD`'s entries, `write-tree`). Your index, stash and branch are untouched. It prints `tree`, `latest` (`v<N>` or `null`), `equalsLatest` and `excluded`; with `--compare-tree`, also `equals`. Compare by the tree id a record holds, never by a ref name.
- `take --record` with a tree no version of this run has commits it (parent: the latest version, or `HEAD` when none) and points `refs/ticket-execution/<RUN>/v<N+1>` at it (`"new": true`). A tree that a version of this run already has prints that version with `"new": false`.
- Version number: N is the highest `v<K>` among the run's refs and every `- version:` line of `04-implement/implement-record.md`, `05-verify/verify-report.md`, every file in `05-verify/history/` and `07-release/release-record.md` (`## Earlier releases` included); 0 when there is none. A number is never reused, also after `clean` or `stop`. The tool reads those `05-verify/` and `07-release/` files itself; the stage agent does not.
- Exclusion list (every `take` and `diff`; the rule's home is `shared/git-rules.md` "Never staged"): the dev-server paths of that section's second bullet (`code/AGENTS.md`, `code/.env*`, `.next/`, logs), every `devArtifacts` entry of `03b-baseline/dev-server.json` and `05-verify/dev-server.json`, every line of `03b-baseline/dev-artifacts.txt` and `05-verify/dev-artifacts.txt` in the run folder, and every `--exclude`. An excluded tracked file keeps `HEAD`'s content; an excluded untracked file is left out. `diff` never lists an excluded path.
- `clean` prints `removed`; afterwards `git for-each-ref refs/ticket-execution/<RUN>/` is empty.
- Exit 0 ok, 2 bad arguments (including a `<RUN>` that is not a valid run id or ref name), 3 a named `v<N>` has no ref or a named tree is not in the repo (the caller treats this as "previous version not available"), 4 any other git failure (git's `stderr` is in the JSON).

## reverify_scope.py (stage 05)

```bash
python3 <ws>/tools/reverify_scope.py $A (--from v<N> | --from-tree <tree id>) (--to v<M>|HEAD|worktree | --to-tree <tree id>) \
  --plan <runs>/<RUN>/03-plan/plan.md --report <the file stage 05 moved to 05-verify/history/ at its start> --repo <repo> --notes <data-root>/workspaces/ticket-execution/repos.md
```

- `$A` as in "version_snapshot.py". Stage 05 passes `--from-tree` (the previous report's `- version:` tree) and `--to-tree` (`implement-record.md` "tree"; `stages/05-verify/references/verify-steps.md` "Version and scope"). Changed files come from `version_snapshot.py diff` with the same exclusion list.
- The scope comes from the repo's Notes line `- <repo> re-verify scope: global <globs>; dynamic <globs>` (`<repo>` is the table's Repo value; globs are repo-root relative as `git diff --name-only` prints them, comma-separated, `none` for an empty list; `**/`, `*` and `{a,b}` as in "extra_lint.py").
- Prints `rerun` and `new` (row numbers), `carried` (`{"row", "from"}`, `from` being the previous row's `Verified at` value, not always `v<N>`), `fullReason` (`null` when scoped), and `files` (the changed files). Each checklist row is in one list: `new` when the previous report has no row with its number (always run); `carried` when that row passed, has a `Verified at` value, and no changed file is in its scope; else `rerun`.
- `fullReason` puts every row that is not `new` in `rerun`: no Notes line; a previous report with no `Verified at` column; `diff` exit 3 (`previous version not available`); a changed package or lock file, or a file matching a global or dynamic glob; or a closure it cannot prove (no app router folder, a pages router, a URL that maps to no route or to more than one, an import that does not resolve, `import()` or `require()` of a non-literal, an unreadable tsconfig or jsconfig).
- A row's scope is the import closure, read from the `--to` tree, of every URL in its plan "Where" cell, plus the "Test logins" login path when the repo has a row there. Seeds: the app router page, every layout, template, loading, error, not-found, global-error and default file on its folder path (route groups included), and the app root's middleware, proxy and instrumentation files. Imports resolve relative, then by tsconfig or jsconfig `paths`, then `baseUrl`; a package in `package.json`, a Node built-in, `next`, `react`, `react-dom` and `server-only` are external.
- Exit 0 ok (a full re-run is still 0), 2 bad arguments (a missing file, a plan with no "Acceptance checklist" table, a bad `<RUN>`), 4 a git failure.

## review_urls.py (stage 06)

```bash
python3 <ws>/tools/review_urls.py --app-root <app root> --base <base ref> --port <port> [--test-route <route>]
```

- Changed files are all differences from the merge base with `--base` (required; the run's `<base ref>` from `plan.md`: `origin/<base>`, a local branch or a commit; `origin/<base>` when the plan has no `base ref` line), committed or not, plus untracked files.
- Follows imports backwards (relative, jsconfig `paths`, `baseUrl`) to `page.*` and `layout.*` under `app/`.
- `kind` per file: `static`, `dynamic` (route keeps `[param]`), `wordpress` (only through the catch-all CMS page), `section` (`components/Sections/<Name>/`), `template` (`components/Templates/<Name>/`), `all-pages` (root layout), `unmapped`.
- `sharedStringsOnly` lists routes reached only through a changed locale file whose changed keys that route does not use. They are not in `urls`. When the script cannot tell, the route stays in `urls`. Each locale file's entry has `changedKeys` (`null` when it cannot tell).
- `urls` are ready to open. `needsAnswer` lists files whose page the code cannot tell: the plan's review URLs, the test route, or you fill those in.

## extra_lint.py (stages 04, 04b)

```bash
python3 <ws>/tools/extra_lint.py --work-tree <work tree> --base <base ref> --repo <repo> --enable <the repo's "Opted-in rules" ids, or none>
```

- Checks only added lines: `git diff -U0 <base ref>` of the work tree (committed or not) plus every line of untracked files. `<base ref>` is the run's, from `plan.md` (`origin/<base>` when the plan has no `base ref` line). `<repo>` is the table's Repo value (`shared/repo-rows.md` "Review rules").
- Rules come from `<data-root>/workspaces/ticket-execution/review-rules/global.lint.json` and `<repo>.lint.json` (`--rules-dir` overrides the folder, for tests and replays). A missing file means zero rules. A rule applies only when its id is in `--enable`; no `--enable`, or `none`, applies nothing; an id no file defines (for example `code-comments`) is ignored.
- A rules file is `{"version": 1, "_example": {...}, "rules": [...]}`; only `rules` is read. A rule is `{"id", "files": [globs], "pattern": regex on an added line, "message", "level": "block" | "flag"}`. Globs match the repo-relative path git prints: `**/` is zero or more folders, `*` stays in one folder, `{a,b}` expands. An id may be in only one of the two files.
- Prints `{"ok", "enabled": [ids applied], "hits": [{"id", "file", "line", "text", "level"}], "blocking": N}`.
- Exit 0 no `block` hit, 1 any `block` hit, 2 bad input: a rules file that is not valid JSON or has no `rules` list, a rule missing a field, a `level` other than `block` or `flag`, a `pattern` that does not compile, an id in both files, a `--work-tree` that is not a git work tree, or a `--base` that is not a commit. The error names the file and the rule.

## Figma (stage 03)

Figma is read with `figma-cli`, a shell binary of the figma-section-fields workspace, through `execute_bash`. No harness here (Cursor, Claude Code, Kiro) has a Figma MCP server, and no Figma skill exists. "No Figma tool in my tool list" does not mean Figma is unreadable: run the command below before telling anyone a design cannot be read.

```bash
FIGMA="node --env-file=<figma env> <checkout>/workspaces/figma-section-fields/tools/figma-cli"
$FIGMA inspect '<Figma URL>'
$FIGMA export '<Figma URL>' --dump <runs>/<RUN>/03-plan/figma/node.json
```

- `<figma env>` is the path on the "Figma token file" line of `<data-root>/workspaces/figma-section-fields/repos.md`, with `~` expanded. The token is `FIGMA_ACCESS_TOKEN` in that file. Never `cat`, `echo` or `source` the file, never paste the token into a command or a record. Setup, the runtime and exit codes: `../../figma-section-fields/shared/figma-cli-setup.md` and `../../figma-section-fields/shared/export-contract.md`.
- Use this checkout's binary (`<checkout>`, not another checkout's path). Put the URL in single quotes, because it contains `&`.
- `inspect` prints layout, size, fills, strokes and fonts. It does not print effects. Shadows and blurs come from the `effects` of each node in the `--dump` JSON (`offset`, `radius`, `color`).
- `render '<Figma URL>' --out <file>.png --scale 1` writes Figma's own PNG.
- The Figma URL is the "Current design" line of `intake.md`. Write outputs under `<runs>/<RUN>/03-plan/figma/`, and copy the node id and every value the plan uses from there.
- Exit 3 (token rejected) and 4 (no such node) mean stop and say which. Only a non-zero exit, or a node that is not in the file, means the design could not be read.
