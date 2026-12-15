# Mock harness

Stage 05 step 3a fallback for a row whose page cannot render locally (no record, no CMS page, no purchase flow) and that has no mock point. The harness is one temporary Next `pages/` route that renders only the changed component inside the repo's real theme. It is deleted before the stage returns, by `tools/harness_guard.py`, which also cleans up after a crash.

`<ws>`, `R`, `<app>`, `V`, `A` are as in `verify-steps.md`. `<wt>` is the work tree. `G` is `python3 <ws>/tools/harness_guard.py` (run unsandboxed, `required_permissions: all`, like `dev_server.py`).

## Eligible rows

All of these hold, read from the plan row, never decided here:

- Its Check ends with `; mockable: yes` (`../../03-plan/references/plan-shape.md` "Mockable"). No tag, or `no`, means never.
- The row is still NOT VERIFIED for lack of data after "Before NOT VERIFIED", and its page does not render. Before falling back to a mock harness for a CMS template (`components/Templates/<Name>/`) or flexible section (`components/Sections/<Name>/`) whose route was "none known", or when you need to know which `{section}` blocks sit on a live page so the harness props reflect reality, run `python3 <checkout>/_core/skills/wp-graphql/scripts/wp_graphql.py find-pages --template <Name> | --section <Name> | --uri </path/> --repo <root>` (`required_permissions: all`) instead of brute-forcing `curl`, sitemaps, or rendered HTML. If `find-pages` returns a live URI that renders locally, note it in the report (and verify against it if in scope) rather than assuming no live page exists.
- It names no mock point. When the page is reachable and a mock point is named (plan Check `; mock point: <file>` or a Notes line), use "Temporary override" (`verify-steps.md`) instead; that route is closer to real code.
- The root's `repos.md` has a row under `## Mock harness` (pages dir, route, wrapper). No row means no harness: the row stays NOT VERIFIED, naming `no mock harness config for <repo>`.

## Safety rules

- Never touch a server you did not start. When `$R/dev-server.json` says `startedByUs: false`: if `<app>/<pages dir>` already existed before that server started, a file added there hot-reloads (create it with `prepare`, probe the route, remove it, probe 404). If it did not exist, a Next dev server ignores a new `pages/` dir (it is read once at start) and holds the `distDir` lock, so a second server cannot run. Create nothing, and mark the rows NOT VERIFIED with `harness requires a ticket-execution-managed server (reused server has no pages/ dir and holds the distDir lock; stop your server or run in a worktree)`.
- The harness is deleted, never excluded: its paths never go into `NEVER_STAGED` or `dev-artifacts.txt`.
- Nothing of the harness is ever staged, committed or left in `<wt>`. `G remove` is the only way it is deleted, and it never uses `rmtree`.

## Steps (`startedByUs: true`)

1. Stop the run's server: `dev_server.py down --state $R/dev-server.json`. Next 16 allows one dev server per `distDir`, and a new `pages/` dir is only seen at start.
2. Record before creating: `G prepare --work-tree <wt> --app-root <app> --run-dir <runs>/<RUN> --route <route from repos.md> --file <app-relative-to-wt path of the harness file>`. It writes `$R/harness-manifest.json` first. Exit 2 is a refusal (file exists, tracked, bad route): these rows are NOT VERIFIED (quote `error`) and you go to step 8.
3. Create the harness file (see "Harness file"). Then start its server on the same port, with its own state file: `dev_server.py up --app-root <app> --state $R/harness-dev-server.json --port <DEV> --path <route>` (same `--nm-template` and `--preload` flags as "Server"). When `up` exits non-zero, mark the rows NOT VERIFIED with its `tail` and go to step 6. Next 16 can end the server right after `up` returned 200 (its upgrade nudge), so request the route once more (`curl -H 'Cache-Control: no-cache'`) before the control; when it does not answer, run `up` once more with the same arguments. The file exists before `up`, so the start never lists it as a dev artifact.
4. Control check, always first: render a control case in the same harness whose reading is known (a value you can read from real code or a baseline shot: a padding, a color token, a text). It must reproduce that reading in the opened screenshot or DOM measure (for example one read-only `eval` step of `interact.js`: the body's `direction` is `rtl` and its `background-color` is the theme's white). When it does not, the harness is not trustworthy: every row served by it is NOT VERIFIED with `mock control failed: <what was read vs expected>`, and none gets `PASS (mock)` or `FAIL (mock)`.
5. Capture paired **Before** and **After** screenshots for every eligible row so `evidence.html` pairs them with a 1:1 Before/After slider (never After-only flat shots when a base version exists):
   - **Backup:** before touching any changed file, copy each changed file from the diff into `$R/harness-backup/<its path in work tree>`.
   - **Mock Before (`$R/shots/mock/before/row<N>__<W>x<H>.png`):** restore only the changed files from `<base ref>` (`git -C <wt> show <base ref>:<path>` over each; if a changed file is brand new in the diff and did not exist on `<base ref>`, skip Mock Before for rows that only render that new file and record `new file, no base version`). Wait for HMR (or reload `<route>`), then capture each eligible row with filler data at its widths into `$R/shots/mock/before/row<N>__<W>x<H>.png` (same selectors, framing, and annotations as Mock After).
   - **Mock After (`$R/shots/mock/after/row<N>__<W>x<H>.png`):** copy every backed-up changed file from `$R/harness-backup/` back over its work tree path, verify `cmp <file> <backup>` matches for every file, and delete `$R/harness-backup/`. (If `cmp` fails, retry once; if it still fails, stop and return `blocked: harness backup not reverted`.) Reload `<route>` and capture the exact same rows, widths, selectors, framing, and annotations into `$R/shots/mock/after/row<N>__<W>x<H>.png` (never `$R/shots/` top level). Open each Before and After pair and verify the bug shows in Before and the fix shows in After. Mock sign-in calls are counted apart from the report's `- sign-ins:`.
6. Stop the harness server: `dev_server.py down --state $R/harness-dev-server.json`.
7. Remove and verify the tree: `G remove --work-tree <wt> --run <RUN> --run-dir <runs>/<RUN> --compare-tree <the tree from "Version and scope" step 1>`. Exit 0 with `"treeEquals": true` is clean. Any other exit prints `blocked: harness not removed`: retry `G remove` once, and when it still exits 3 write `- harness: NOT REMOVED: <remainingFiles, failedDirs>` and `- status: blocked (harness not removed)`, turn every `PASS (mock)` row into NOT VERIFIED with `harness not removed`, and return `blocked: harness not removed`.
8. Start the clean server again for stage 06: `dev_server.py up --app-root <app> --state $R/dev-server.json --port <DEV> --path <first review path>` (the same flags as the first start).
9. Prove the route is gone: `G verify-gone --port <port> --route <route> --log $R/dev-server.log --file <harness file> --timeout 90` must exit 0 (HTTP 404, no compile error naming the harness). The App Router fallback can take up to a minute to answer 404 on a WordPress-backed repo, hence the long timeout. Exit 3 is `blocked: harness not removed` as in step 7.

Crash recovery: at the very start of stage 05 (step 0, before 0a), when `$R/harness-backup/` exists copy every backed-up file back over its work tree path, verify `cmp`, and delete `$R/harness-backup/` first. Then when `$R/harness-dev-server.json` exists run `dev_server.py down --state` on it, then run `G remove --work-tree <wt> --run <RUN> --run-dir <runs>/<RUN> --compare-tree <implement-record.md "tree">`, so a leftover is gone before any row is sorted (a leftover must never make the tree compare route the run to `04 record only`). It is a no-op without a manifest. When it exits 3 return `blocked: harness not removed`. The run's own server may be down after a crash: "Server" starts it.

## Harness file

The route and the pages dir come from `repos.md` `## Mock harness`; the harness file is `<app>/<pages dir>/<route slug>.js` (for example `code/pages/zz-harness.js`). A lowercase route outside any `_` or `@` segment, with a trailing slash (every repo uses `trailingSlash: true`; a request without it answers 308).

It imports the real wrapper from the repo's Wrapper cell (read each import's real export with `grep -n "export" <file>`; do not guess default or named), renders `dir="rtl"`, and renders only the changed component with filler props:

```js
import { ThemeProvider } from 'styled-components';
import GlobalStyle from 'styles/GlobalStyle';
import theme from 'styles/theme';
import Target from '<path of the changed component>';

export default function Harness() {
  return (
    <ThemeProvider theme={theme}>
      <GlobalStyle />
      <div dir="rtl"><Target {...filler} /></div>
    </ThemeProvider>
  );
}
```

A component that throws `must be used within a <Name>Provider` gets that provider around it with an empty filler value (`<GeneralDataProvider initialState={{}}>`); one that needs more than filler stays NOT VERIFIED. Hide the Next dev overlay (`<style>{'nextjs-portal{display:none !important}'}</style>`), and give each row a bordered container (`padding: 24`, `minHeight: 96`) with its own id as the screenshot `--selector`, so the blank-capture guard sees ink and the overlay never covers the shot (`allowBlank` only for a legitimately solid element such as a 1px divider).

Keep it minimal: no new dependency, no network call, no file other than the one named in `prepare`. A control case is one more element in the same file (for example the same component at the unchanged prop, or a heading whose font size is a known theme token).

## Report

In `verify-report.md`, the mock pass section (heading `## Mock pass (temporary harness, removed)`) has, besides the table, these lines:

- `- harness: <file>, route <route>, removed (treeEquals true, route 404)` or `NOT REMOVED: <files>`
- `- control: <what was rendered and read> passed` or `FAILED: <read vs expected>`
- `- result of the mock pass: N PASS (mock), N FAIL (mock)`

A `FAIL (mock)` row from a harness whose control passed starts the FAIL loop like a FAIL row (`../../../CLAUDE.md` "Orchestrator"); with a failed control there are no mock verdicts at all. `PASS (mock)` is counted apart (`+K PASS (mock)` in the handoff), is never a primary PASS, and is not a release waiver (stage 07). `evidence_html.py` embeds `shots/mock/*` in that section.
