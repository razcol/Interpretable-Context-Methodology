# Project matrix

Per project: what the dev loop depends on and the prefetch status. Numbers are not copied here. They are in `<data-root>/archive/dev-loop-speed/01-projects-inventory.md` (facts and measurements per project) and `REPORT.md` (spot-checks). Roots and keys are in `<data-root>/workspaces/ticket-execution/repos.md`.

## Status words

- **measured**: the prefetch ran on a real server and its effect and correctness were checked (`REPORT.md` spot-checks 1 to 3).
- **expected**: same stack as a measured project, never run with the preload.
- **untested, fails open**: not run. The preload passes every call through when it cannot see the page request, so the worst case is no gain.
- **not checked**: the project's data layer was not looked at.

## Table

Next versions are from each project's `package.json` (`"next"`, read 2026-12-06).

| Project (root) | Next | Bundler | MCP compile tools | `dev` script pre-steps | `fetch-cache` in dev | Prefetch |
|----------------|------|---------|-------------------|------------------------|----------------------|----------|
| ora (`ora-next`) | 16.4.3 | Turbopack | yes | `loadenv`, `prisma db pull`, `prisma generate` | not served | measured |
| smart (`smart-next`) | 16.4.3 | Turbopack | yes | `loadenv` only | not served | expected, same stack as ora |
| jaecoo (`jaecoo-next`) | 14.2.26 | webpack | no | `loadenv`, `prisma db pull`, `prisma generate` | served unless the request has `Cache-Control: no-cache` | untested, fails open |
| omoda (`omoda-next`) | 14.2.26 | webpack | no | same as jaecoo | same as jaecoo | untested, fails open |
| colmobil (`colmobilnext`), hyundai | 16.4.3 | Turbopack | yes (by Next version) | `loadenv`, `prisma db pull`, `prisma generate` | not served | not checked |
| dms | 16.4.3 | Turbopack | yes (by Next version) | `prisma db pull` only | not served | not checked |
| luxury-trade | 14.2.26 | webpack | no | `loadenv`, `prisma db pull`, `prisma generate` | served unless `no-cache` | not checked |
| self-service (`self-service-cfs-next`) | 16.4.3 | Turbopack | yes (by Next version) | `loadenv` only | not served | not checked |

"Served" and "not served" for `fetch-cache` follow the Next major (REPORT section B), not a measurement of each project.

## node_modules template

Same mechanism for every project with a `package-lock.json` (`references/nm-template.md`). ora: trialed (`nm_template.py build`, then `dev_server.py install --nm-template`, then the dev server reached Ready). Every other project: untested, same mechanism, and `copy` falls back to `npm ci` whenever its check fails. A project with no `package-lock.json` is never copied (`build` and `copy` exit 2).

## What each column means for the loop

- **Next 16 (Turbopack).** Compile is small once warm. The wait is the CMS: one GraphQL round trip is seconds even for a trivial query, and a page makes about a dozen in a few dependent waves. That is what the prefetch shortens.
- **Next 14 (webpack).** Compile can dominate on a loaded host, which is why pre-flight comes first. Whether the page context reaches `fetch` on Next 14 is unverified. The log shows it: page lines with `calls: 0` mean the preload saw nothing.
- **`curl` checks.** Every `curl` against a dev server sends `-H 'Cache-Control: no-cache'`. It only matters on Next 14, and it costs nothing on Next 16.
- **Start costs outside the prefetch.** `next.config` does remote work while loading (an SSM read and a redirects query), and `npm run dev` runs `prisma db pull`, which rewrites a tracked file. `dev_server.py` restores `prisma/schema.prisma` when it was clean before the start. Start `next dev` directly only for a manual spot-check, never in a run.
- **MCP compile tools.** Next 16.4.3 ships `compile_route`, `get_compilation_issues` and `get_errors` (`REPORT.md`, dropped candidates). Next 14 has none. They are not part of this skill's flow.

## Opting a repo in

In ticket-execution a repo or key is opted in with one Notes line in `repos.md`, read as `workspaces/ticket-execution/shared/repo-rows.md` says. Without the line, `dev_server.py up` runs exactly as before. Add the line for a project only after the status above says measured or expected, or after one verified run on it.
