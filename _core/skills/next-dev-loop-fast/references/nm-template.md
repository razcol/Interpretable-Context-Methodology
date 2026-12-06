# node_modules template

A new worktree has no `node_modules`. `npm ci` on ora took 24 s (warm npm cache) to 54 s (empty cache) in the trial. `scripts/nm_template.py` keeps one verified `node_modules` per lockfile and copies it, so the worktree skips `npm ci` when the lockfile matches. The copy took about 3 s. Any other case runs `npm ci` as before.

## Layout and key

- Key: the sha256 of the worktree's `package-lock.json` bytes.
- Cache root: `$NDLF_NM_CACHE`, else `${XDG_CACHE_HOME:-~/.cache}/next-dev-loop-fast/node_modules`. `--cache-root` overrides both.
- Per key: `<cache>/<sha>/node_modules/`, `meta.json` (lock and `package.json` sha256, node, npm, platform, arch, build time and size, source path; no env values), `last-used` (touched on every copy), and `<cache>/<sha>.lock`.

## Commands

All print one JSON object. Exit 0 ok, 2 refused (bad arguments or precondition), 3 no usable template (fall back to `npm ci`), 5 `npm ci` or the build check failed.

```bash
S=<checkout>/_core/skills/next-dev-loop-fast/scripts/nm_template.py
python3 $S build --app-root <dir> [--log <file>] [--force]   # once per lockfile; needs the registry token env var
python3 $S copy  --app-root <dir> [--log <file>]            # what dev_server.py --nm-template runs
python3 $S check --app-root <dir>                           # the lockfile check on <dir>/node_modules
python3 $S list                                             # templates, sizes, total, free space
python3 $S prune [--keep 1] [--max-age-days 14] [--apply]   # dry run unless --apply
```

## Build

- `npm ci` runs in a scratch folder `<cache>/.build-<sha>-<pid>/code/`, from copies of `package.json`, `package-lock.json`, `.npmrc` and `prisma/schema.prisma` only. The source `<dir>` may be any checkout. Its `node_modules` and `.env` are never read.
- Never take a template from a project's main checkout: ora's main checkout had `@colmobil/next` 1.0.17 installed while `package.json` pinned 1.0.28.
- `.npmrc` points at a private registry with `${NPM_TOKEN}`. The env var must be set when you build. Its value is never read or printed.
- Refused (exit 2): the cache root is inside a git repository (the root `prepare` script, husky, would edit that repository's config), `NODE_ENV=production` or `npm_config_omit` (dev packages would be missing), or under 5 GB free.
- The scratch `node_modules` must pass the lockfile check, then moves into `<cache>/<sha>/` with `os.rename`. A failed build leaves nothing.
- A build is a full `npm ci` in the cache folder (`--force` briefly holds the old and the new template). It is by hand, not automatic, so a miss never costs a worktree two installs.

## Copy and the lockfile check

`copy` never overwrites an existing `node_modules`. It copies only when all hold, else exits 3 with a `reason` and leaves no `node_modules`:

1. A template for the key exists, and its node, npm, platform and arch equal the current ones.
2. The root dependency fields of `package.json` equal the lockfile's root entry (`npm ci` would fail otherwise).
3. `node_modules/.package-lock.json` of the template matches `package-lock.json`. The hidden file is not a byte copy: it has no root entry and omits optional packages that do not fit the platform (one ora worktree: 1219 of 1315 entries). So the rule is: `name`, `version`, `lockfileVersion` and `requires` equal; no root entry; every hidden entry equals the lockfile's entry with the same key; every lockfile entry missing from the hidden file is `optional: true`. Any other difference is a mismatch.

After `cp -a` into `.node_modules.nmtpl-<pid>` and a rename, the check runs again on the copy. Then `copy` runs the root lifecycle scripts that `npm ci` runs (`preinstall`, `install`, `postinstall`, `prepare` and their pre/post forms), through `npm run`. For ora that is `prepare`, which sets up husky (`.husky/_` and `core.hooksPath`), so the commit hook still runs. A failing script removes the copy and exits 3.

## Why `cp -a`

Hardlinks (`cp -al`) take about 1 s against 19 s for a cold 1.4 GB tree (REPORT D; the trial's warm 1 GB copy took 2.7 s), but worktrees would share inodes, and `prisma generate` writes into `node_modules/.prisma`. `cp -a` keeps modes, symlinks and mtimes, so npm still treats the hidden lockfile as current.

`node_modules/.prisma/client` holds the absolute path of the scratch build. The `dev` script runs `prisma generate`, which rewrites it. Run `npx prisma generate` before anything else that imports `@prisma/client` (a direct `next build`).

## Disk and cleanup

About 1 to 1.4 GB per ora template (trial: 998 MB apparent, 1.2 GB on disk, 58,405 files), plus the same per worktree copy (as with `npm ci`). Nothing is removed automatically. `list` shows sizes, total and free space. `prune` (dry run) lists templates unused for `--max-age-days` (default 14), except the `--keep` most recently used (default 1), and temp folders over an hour old whose process is gone. `prune --apply` removes them and skips a template a copy is reading (`busy`). It deletes only direct children of the cache root named like a sha256 or a temp folder. A copy that is hard-killed can leave `<dir>/.node_modules.nmtpl-<pid>` in the worktree (`prune` does not look there, and `git add -A` would stage it): delete it by hand. A node or npm upgrade makes every copy fall back until a rebuild; prune removes the old template after 14 days.

## In ticket-execution

`dev_server.py install|up --nm-template` runs `copy` when `node_modules` is missing, and `npm ci` on any exit other than 0. It is opt-in per repo with the Notes line `<repo or KEY> nm template: on` (`workspaces/ticket-execution/shared/repo-rows.md`). Without the flag nothing changes.
