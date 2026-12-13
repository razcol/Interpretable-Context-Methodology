# Stale process rules

What `scripts/preflight.py` treats as stale, what it never touches, and how `--apply` stops things. The code is the source of truth; `scripts/test_preflight.py` runs every rule against a fake process list and fake claims, and never signals a real process.

## Commands

```bash
python3 <checkout>/_core/skills/next-dev-loop-fast/scripts/preflight.py check
python3 <checkout>/_core/skills/next-dev-loop-fast/scripts/preflight.py check --apply [--grace 10] [--min-age 600]
```

`check` is read only. `--root <dir>` (repeatable) adds a project root. `--run-claim <path>` replaces the `run_claim.py` it calls.

| Exit | Meaning |
|------|---------|
| 0 | Done (also when it listed candidates) |
| 2 | Bad arguments |
| 4 | Liveness unavailable: `run_claim.py list` failed, printed `ok: false` or printed no JSON. No candidates are listed and `--apply` is refused |

## Liveness

Only `python3 <main checkout>/_core/data-root/run_claim.py list`. The main checkout is the parent of this checkout's git common dir, so the script works from a maintenance worktree and from the main checkout alike. It runs no other `run_claim.py` command. It reads, from the printed `dataRoot`, `repos.md` and the `dev-server.json` files below.

## Protected (never stale)

Protection covers the whole process group. PPID never overrides any of these. The first reason found is printed.

| Reason | Meaning |
|--------|---------|
| `live port claim <kind> <port>` | A group member listens on a port a live run holds (dev 3000-3049, cdp 9340-9399). An age-stale claim whose owner PID is still alive (`pidAlive` and `ageOnly` both true) counts as live, so a VM freeze never stops an active run's server |
| `live target claim <path>` | A member's working directory is under the work tree of a live target claim (same `pidAlive` and `ageOnly` rule) |
| `review hold <file>` | A ticket-execution state file `<runs>/<RUN>/<stage>/dev-server.json` (`startedBy: ticket-execution`) names this server: its port is listened on by a process in the record's group (or its `pid` or `listenerPid`) with a working directory under the record's `appRoot`. A finished run keeps its server up for review, and `stop <KEY>` (`dev_server.py down`) deletes the file and ends the hold |
| `controlling terminal` | The process has a terminal, so a person started it by hand |
| `own process tree` | This script, its ancestors, their process groups and sessions |

The PPID 1 case: a live OND-84 Chrome had PPID 1 and a live cdp port claim. A rule "PPID 1 means stale" would have killed a live run's browser, so a live claim always wins.

Data read from files can only add protection or narrow the scope. Candidates come only from the live process table.

## Scope (what is considered at all)

A process is considered only when both hold. Everything else is counted in `ignored` and never printed or signaled.

- **Path.** Its working directory is under an allowed root, or its command line has `--user-data-dir=<BCDP_HOME>/profiles/...`, or an argument is a path under `<checkout>/_core/skills/browser-cdp/`.
  - Allowed roots: the Root column of `<data-root>/workspaces/ticket-execution/repos.md`, plus `--root`. A folder `<root>-*` next to a root and a folder under `<root>.worktrees/` count as inside it.
  - A root is dropped when it is not an existing absolute directory, is `/` or the home folder, or equals, contains or is inside an ai-system checkout. A working directory inside an ai-system checkout never counts as a project path.
- **Kind.** `node`, `npm`, `npx`, `next` or `next-*` (`next-server`), `sh`, `bash` or `dash` running a command line with `next`, or Chrome or Chromium (only for the browser-cdp profile case).

## Candidates

An in-scope, unprotected process older than `--min-age` seconds (default 600) is a candidate when:

- it listens on a dev port (3000-3049) or a cdp port (9340-9399) that no live claim holds: `unclaimed dev port <n>`, `unclaimed cdp port <n>`; or
- its PPID is 1: `orphan (PPID 1)`.

Candidates are grouped by process group.

## `--apply`

1. Scan again right before acting, and again before each group.
2. A group gets `TERM` to the whole group only when every member is in scope or a descendant of an in-scope member, and the group is not 0, 1 or this script's own. Otherwise only the candidate pids get signals.
3. Before each signal, each pid's start time (`/proc/<pid>/stat` field 22) must equal the scan's. A changed pid is skipped.
4. Wait up to `--grace` seconds (default 10). Survivors get `KILL` the same way.
5. Each group's result is printed under `applied`: `stopped`, `still running`, or `skipped: <why>`.

It never signals pid 1, itself, its ancestors or a protected group.

## Stale claims

Every run, port or target claim that `run_claim.py list` marks `stale` is printed under `staleClaims` with its reason. They are left alone: clearing a stale claim is `run_claim.py`'s job (the next `claim` on that run replaces it). An age-stale claim with a live owner PID is still listed there, but its processes stay protected.

## Output

One JSON object: `ok`, `summary` (one line), `health` (`load1`, `cpus`, `memAvailableGB`, `swapUsedPct`, `warnings`, `top`), `protected` and `candidates` (per group: `pgid`, `reason`, `processes` with `pid`, `ppid`, `comm`, `cwd`, `ports`, `ageS`, `cmd`), `ignored`, `staleClaims`, and `applied` with `--apply`.

- Health warnings: 1-minute load above half the CPU count, under 2 GB of memory available, swap over 50% used.
- `cmd` is cut to 160 characters. Values of secret-looking flags and environment-style arguments, user and password in URLs, and runs of 32 or more token-like characters become `<redacted>`.
- The script never reads `/proc/<pid>/environ`.
