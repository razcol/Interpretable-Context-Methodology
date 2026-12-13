---
name: next-dev-loop-fast
description: "Make every local page load of a Next.js app that fetches CMS data over GraphQL fast during checking, without serving stale CMS data: pre-flight machine health and stale-process cleanup, then start or reuse the dev server with the fresh-only GraphQL plan prefetch, then the freshness rules. Use before a baseline or verify stage needs a dev server or screenshots (ora-next, smart-next, jaecoo-next, omoda-next and their worktrees), or when the machine is slow. Not for production builds or CMS schema questions."
---

# Next Dev Loop Fast

Main job: every page load during checking is fast and fresh. Pre-flight first, then the dev server with the prefetch on, then the freshness rules below.

## Status

Built: pre-flight (`scripts/preflight.py`), the GraphQL plan prefetch (`scripts/gql-prefetch.cjs`, summary in `scripts/prefetch_report.py`) and the lockfile-keyed `node_modules` template (`scripts/nm_template.py`). `browser-cdp` captures all rows of a URL from one render per width (step 4).

Measured on ora (Next 16). Next 14 (jaecoo, omoda) and smart are untested: the preload passes every call through when it cannot see the page request. Per project: `references/project-matrix.md`.

## 1. Pre-flight

Once per run, before the first spawn or server start. Read only:

```bash
python3 <checkout>/_core/skills/next-dev-loop-fast/scripts/preflight.py check
```

It prints load, memory and swap warnings, `protected` groups, `candidates`, `staleClaims` and a `summary` line. Exit 4 means `run_claim.py list` failed: nothing is listed and nothing may be stopped.

Add `--apply` only when the user asked to clean up, and only for the candidates it printed. Rules, scope and the PPID 1 caveat: `references/stale-process-rules.md`.

## 2. Start or reuse the server

- In ticket-execution: `dev_server.py up --preload` (the only start and stop tool; flags and state files in that workspace's `shared/tools.md`). It is opt-in per repo.
- Anywhere else, in the environment of that one server process:

```bash
NODE_OPTIONS="--require <checkout>/_core/skills/next-dev-loop-fast/scripts/gql-prefetch.cjs" \
NDLF_PREFETCH=on NDLF_PREFETCH_LOG=<absolute log path> NEXT_LIFECYCLE=dev ./node_modules/.bin/next dev -p <port>
```

- Never export `NODE_OPTIONS` in the agent's shell: it would load the preload into every `node` and `npx` call.
- A reused server started without the preload keeps working. Say so in the record. Never restart a server another run owns.
- Kill switches: `NDLF_PREFETCH=off` (installs nothing), or the request header `x-devloop-mode: off` (one page request, observe only).

## 2b. Fresh worktree: node_modules template

A worktree without `node_modules` copies a verified template instead of running `npm ci` (trial on ora: `npm ci` 24 to 54 s, copy about 3 s, so about 20 to 50 s saved per new worktree). Opt-in, never automatic:

- Once per new lockfile, by hand: `python3 <checkout>/_core/skills/next-dev-loop-fast/scripts/nm_template.py build --app-root <dir>`. It needs the registry token env var and about 1 to 1.4 GB (ora).
- In ticket-execution: `dev_server.py install|up --nm-template`. Elsewhere: `nm_template.py copy --app-root <dir>` before `npm run dev`.
- A copy is used only when the template's lockfile matches. Otherwise `npm ci` runs as before. Say which one ran in the record.
- Cache size and cleanup (`list`, `prune`), the match rules and the `.prisma` note: `references/nm-template.md`.

## 3. Warm and wait

Load each URL once and wait for HTTP 200 before any screenshot. The first compile is slow, so give the first browser call `--timeout 60000`. The first load of a path after a server start learns its plan and is not faster.

## 4. Capture

Use `browser-cdp` (`../browser-cdp/SKILL.md`, "One render per row"). Capture each URL with one `screenshot.js` call that names all its viewports and all its rows on that URL, so each width loads once (sequential by default; pass `--concurrency 2..6` to load the widths in parallel). Options, file names and output: `../browser-cdp/references/one-render.md`.

## 5. Freshness rules

Detail and guarantees: `references/freshness-contract.md`.
- No GraphQL response is reused across page requests. A prefetched response serves one call, in the page request that started it.
- After a CMS edit, load the page again from scratch. An HMR refresh can serve a Server Components cache.
- Every `curl` against a dev server sends `-H 'Cache-Control: no-cache'` (Next 14 serves `fetch-cache` entries otherwise).
- The production build with the project's own script stays the final gate. The prefetch is a dev-only aid.

## 6. Read the summary

```bash
python3 <checkout>/_core/skills/next-dev-loop-fast/scripts/prefetch_report.py --log <log> [--path /route] [--compare]
```

Report `rejected` and `unused` counts as found, never hide them. `--compare` checks that prefetched response digests equal the off-mode loads; exit 1 is reported, not retried away.

## Related skills and tools (pointers, not copies)

- `../browser-cdp/SKILL.md`: all browser scripts, ports and profiles.
- `../wp-graphql/SKILL.md`: schema questions and its 15-minute schema cache. The prefetch caches no data and does not replace it.
- `../subagent-orchestration/SKILL.md`: pre-flight once per run before spawning; verify units stay at least `mid`.
- `workspaces/ticket-execution/tools/dev_server.py`: the start and stop tool.
- `_core/data-root/run_claim.py`: the only source of liveness for ports and work trees.

## Secrets

The preload sees auth headers (JWT). It keeps them in memory for one page request, hashes them for matching, and never writes or logs them. Logs hold no header, cookie, query string, request body, response body or CMS host. Never read `.env` or `/proc/<pid>/environ`; name secrets by env var only.

## Files and tests

- `scripts/`: `preflight.py`, `gql-prefetch.cjs`, `prefetch_report.py`, `nm_template.py`, and their tests. `fixtures/`: a local fixture CMS and page app (no real CMS is used in tests).
- `references/`: `freshness-contract.md`, `stale-process-rules.md`, `project-matrix.md`, `nm-template.md`.
- Tests, from the checkout root:

```bash
node --test _core/skills/next-dev-loop-fast/scripts/gql-prefetch.test.cjs
python3 -m unittest discover -s _core/skills/next-dev-loop-fast/scripts -p 'test_*.py'
```
