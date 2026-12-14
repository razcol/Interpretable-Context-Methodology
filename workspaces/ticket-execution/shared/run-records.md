# Run records

A run is keyed by its run id `<RUN>` (`<KEY>` for the first unlabeled base, `<KEY>--<baseSlug>` for each further unlabeled base, `<KEY>--<baseSlug>--<labelSlug>` for a named approach; `CLAUDE.md`). Each stage writes into `<runs>/<RUN>/0N-*/` (`<runs>` is `<data-root>/workspaces/ticket-execution/runs`). `run.json` in `<runs>/<RUN>/` records `jira`, `base`, optional `label`, and `runId`, and is committed with the run folder. Later stages read earlier records of the same `<RUN>` only. Earlier stages never read later ones. Exceptions: (1) on a re-verify after a stage 07 checkpoint, stage 06 reads the `- start:`, `- pushed:` and `- added after handoff:` lines of `07-release/release-record.md` (`stages/06-handoff/references/handoff-message.md` "committed, not pushed" and "added after handoff"); (2) `tools/version_snapshot.py`, run by stages 04 and 05, reads `05-verify/` and `07-release/` files for version numbers and the exclusion list (`shared/tools.md` "version_snapshot.py"); the stage agent itself does not read them; (3) on a feedback pass (`feedback <KEY>: ...`), stage 04 reads `08-pr-feedback/feedback-record.md` "Accepted", and stage 06 its "Questions" and "Proposed review rules". Records are run history, not templates (do not copy another run's records). Run folders are in the data root, never in this repo. Records written before run folders moved to the data root name paths as `stages/0N-*/output/<KEY>/...`. Read such a path as `<runs>/<RUN>/0N-*/...`; never recreate it in the repo.

| Stage | Folder `<runs>/<RUN>/.../` | Files | Holds |
|-------|-----------------------------------|-------|-------|
| 01 | `01-intake/` | `issue.json`, `ticket.md`, `attachments/`, `intake.md` | Raw item, the readable ticket, the files, the working summary |
| 02 | `02-research/` | `research.md` | Where the behavior lives, siblings, prior decisions, with paths |
| 03 | `03-plan/` | `plan.md` | Scope, files, branch, work tree, acceptance checklist, review URLs |
| 03b | `03b-baseline/` | `baseline-record.md` (with `- capture:` rect lines and `- needs-mock-data: row <N> (<reason>)` lines), `shots/`, `raw/`, `dev-server.json`, `dev-server.log` | Clean pre-edit screenshots (`row<N>__<W>x<H>.png`, tight twins in `raw/row<N>__<W>x<H>__tight.png`) from the run's `<base ref>`, or `status: skipped (<reason>)`; the rows whose live data cannot discriminate; the server it started |
| 04 | `04-implement/` | `implement-record.md` | Branch, work tree path, base commit, files changed, plan deviations, lint |
| 04b | `04b-review/` | `review.md`, `review.json` | The review's verdict, findings, rules applied, behaviour changes fixed, the scope read |
| 05 | `05-verify/` | `verify-report.md`, `shots/`, `shots/mock/before/`, `shots/mock/after/`, `mock-data/`, `raw/`, `dev-server.json`, `dev-server.log` | One row per acceptance line with PASS, `PASS (mocked data)`, FAIL, `FAIL (mocked data)` or NOT VERIFIED (reviewer images in `shots/`, tight twins `raw/row<N>__<W>x<H>__tight.png` beside other raw captures); for a data-override mock, its Mock Before (`<base ref>` code plus the override) in `shots/mock/before/`, its Mock After (fixed code, same override) in `shots/mock/after/`, and the override itself (`override.patch` or `mock-payload.json`) in `mock-data/`; harness shots of a `PASS (mock)` pass in `shots/mock/`; the server the run started |
| 06 | `06-handoff/` | `handoff.md` | What you review, where, and on which server |
| 07 | `07-release/` | `release-record.md` | Status, commit, push, PR URL, waivers |
| 08 | `08-pr-feedback/` | `comments.md`, `feedback-record.md` | The PR comments you pasted, numbered; one verdict per comment, the accepted fixes, questions, proposed review rules |

A change pass (`change <KEY> [on <base>] [as <label>]: ...`, or the feedback pass after `feedback <KEY>: ...`, whose change text is `feedback-record.md` "Accepted"; every rule that names change passes covers it) rewrites 04, 04b, 05 and 06 for that run; 05 carries rows whose scope did not change, marked with the version they were verified at. The old files are replaced (stages 05 and 06 first move theirs, "Pass history" below), and `implement-record.md` keeps a "Changes" list with one line per pass. A change pass never touches `03b-baseline/`: baselines persist across retries and change passes, and stage 03b does not run again while `baseline-record.md` exists.

## Pass history

Whenever stage 05 or 06 starts and its main file exists (a change pass, the FAIL loop's second 05, a re-verify, or any other repeat), it first moves that file to `history/<version>-<file>` in its own folder: `05-verify/history/<version>-verify-report.md`, `06-handoff/history/<version>-handoff.md`. `<version>` is the moved file's `- version: v<M>` value (`v<M>` only), else `p<count+1>`, where `<count>` is the number of files already in that `history/` (so two unversioned moves never share a name). When `history/<version>-<file>` already exists (a second report at the same version), the name is `<version>-p<count+1>-<file>`. Stage 05's previous report is the file it moved at its start (that path is what `tools/reverify_scope.py --report` gets), never a sort of the folder; no move means no previous report. Only the main file moves: `shots/`, `dev-server.json` and `dev-server.log` stay. `status` and every other stage read the main file only. A `history/` folder grows by one file per pass and is committed with the run folder.

## Blocked

A stage that a rule, permission or missing access stops (blocked, not failed: `../../../_core/skills/subagent-orchestration/SKILL.md` section 6) writes `- blocked: <rule or access>` in its record, one line that names the rule or the access it lacks, and returns `blocked: <the same words>`. A stage whose steps already write a `- status: blocked (...)` line (05) keeps that line and adds the `- blocked:` line. A stage that failed twice may leave no record, and the orchestrator writes no files, so for a failed or missing record only the orchestrator's one-line reason carries why (`CLAUDE.md` "Orchestrator" step 3).

## Identities

Names, emails and phone numbers copied from tickets or images into run records are replaced with roles: `<customer>` (an end customer the ticket or an image shows), `<agent>` (staff who serve that customer, for example a dealer or call-centre agent) and `<reviewer>` (the reporter, a commenter, QA or anyone else on the team). A comment source tag reads `(comment <role> <date>)`. This holds for every record a stage writes from `intake.md` on; `issue.json` and `ticket.md` stay as `intake.py` writes them, so the raw ticket keeps the names when one is needed later.

## How `status` works

List each `<RUN>` folder under `<runs>/` that has `01-intake/`. Read `run.json` when present to show the label: Jira key, base, and approach label when present (for example `ABC-8 (dev, shared-checkbox)`). For each run, a stage is COMPLETE when its main file exists (never a file in `history/`; `intake.md`, `research.md`, `plan.md`, `baseline-record.md`, `implement-record.md`, `review.md`, `verify-report.md`, `handoff.md`, `release-record.md`, `feedback-record.md`), otherwise PENDING. Show the waiting state in words:

- `plan.md` with an unanswered `kind: behaviour` question and no `implement-record.md`: "03 waiting for your answers". This wins over the next line.
- `plan.md` and no `implement-record.md`: "04 not started" (an interrupted run, not waiting on you). `baseline-record.md` is optional for this line: a `skipped` baseline counts as COMPLETE, and a missing one on a run that came before stage 03b is not an error.
- `verify-report.md` and no `review.md`: 04b reads "not run (older run)".
- `handoff.md` newer than any `release-record.md`: "06 waiting for your review", followed by the URLs from `handoff.md` and whether the server still answers (`tools/dev_server.py status --app-root <app root>`). This wins over the next line, because a re-verify writes a newer `handoff.md` while the record still says checkpoint waiting.
- Otherwise, a `release-record.md` whose first `- status:` line says `checkpoint waiting (<reason>)`: 07 is PENDING, shown as "07 waiting: <reason>" (`stages/07-release/references/release-steps.md` "release-record.md"). A `release-record.md` with no `- status:` line (an older run) is COMPLETE, as before.

Then the runs that hold a claim now: `python3 ../../_core/data-root/run_claim.py list --ws ticket-execution` from this workspace folder. Each `live` run is "running since <startedAt> (pid <pid>, checkout <checkout>)" with its base/label (when present), ports and work tree; a `stale` one with `pidAlive: true` and `ageOnly: true` is "possibly still running after an idle period or freeze; clear it with `end --force` if not", and any other `stale` one is "stopped without release; the next `start` continues it". This `list` is the plain one and exits 0. A run folder may hold `claim.lock`: it is the claim, not a record, and the data repo never commits it.

```
Pipeline Status: ticket-execution

ABC-7  rich image grid section
  [01-intake] -> [02-research] -> [03-plan] -> [03b-baseline] -> [04-implement] -> [04b-review] -> [05-verify] -> [06-handoff] -> [07-release]
   COMPLETE       COMPLETE         COMPLETE      COMPLETE         COMPLETE          COMPLETE        COMPLETE       COMPLETE        PENDING
  06 waiting for your review: http://localhost:3001/<test route>/ (server answers)

Running now:
  XYZ-9  running since 2026-11-19T10:02 (pid 4242), dev 3002, browser 9341, work tree <root>/.worktrees/XYZ-9
```
