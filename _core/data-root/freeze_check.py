#!/usr/bin/env python3
"""Freeze detection: find stretches where the machine (a WSL VM) was suspended.

Reads `journalctl -o short-unix` only. A freeze shows up as a long silence in the journal
that ends with a `Clock change detected` line (systemd-resolved notices the clock jump on
resume). The tool prints a JSON list of such gaps and always exits 0.

  python3 freeze_check.py --since <ts> [--until <ts>] [--min-gap <minutes>]

A gap is kept when all of these hold:
  - the time between two consecutive journal entries is more than --min-gap minutes
    (default 20, strictly greater);
  - the later entry is a `Clock change detected` line;
  - the gap's start is not inside a clock-change burst (more than 3 clock changes in the
    10 minutes before the gap start; a burst is time-sync noise, not a freeze).

Output (stdout), one of:
  [{"start": "<ISO local time>", "end": "<ISO local time>", "startEpoch": <float>,
    "endEpoch": <float>, "minutes": <float, 1 decimal>}, ...]   ("[]" when none)
  freeze check: not run (<error>)    (journalctl missing, failing, timed out, or bad arguments)

Python 3 standard library only. Needs read access to the journal: callers run it with
`required_permissions: all` (see workspaces/ticket-execution/shared/tools.md).
"""
import argparse
import datetime
import json
import re
import subprocess
import sys

CLOCK_MARK = "Clock change detected"
DEFAULT_MIN_GAP = 20.0
BURST_WINDOW_S = 600.0
BURST_MAX = 3  # more than this many clock changes in the window is a burst
JOURNAL_TIMEOUT_S = 120
LINE_RE = re.compile(r"^(\d+(?:\.\d+)?) ")
BOOT_RE = re.compile(r"^-- Boot ")


class NotRun(Exception):
    """The check could not run; the message is the reason."""


def find_gaps(lines, min_gap_minutes=DEFAULT_MIN_GAP, since_epoch=None):
    """Return [(start, end)] epoch pairs for freeze gaps in `short-unix` journal lines.

    `since_epoch`, when given, drops gaps that start before it (the lines before it are
    context for the burst check only)."""
    entries = []  # (epoch, is_clock_change), a reboot marker splits the list with None
    for raw in lines:
        if BOOT_RE.match(raw):
            entries.append(None)
            continue
        m = LINE_RE.match(raw)
        if m:
            entries.append((float(m.group(1)), CLOCK_MARK in raw))
    clock_times = [e[0] for e in entries if e and e[1]]
    limit = float(min_gap_minutes) * 60.0
    gaps = []
    prev = None
    for e in entries:
        if e is None:
            prev = None
            continue
        t, is_clock = e
        if prev is not None and is_clock and t - prev > limit:
            if since_epoch is None or prev >= since_epoch:
                burst = sum(1 for c in clock_times if prev - BURST_WINDOW_S <= c < prev)
                if burst <= BURST_MAX:
                    gaps.append((prev, t))
        prev = t
    return gaps


def parse_ts(text):
    """Epoch for `@<epoch>`, a bare epoch, or a local `YYYY-MM-DD[ HH:MM[:SS]]` time; else None."""
    s = text.strip()
    m = re.fullmatch(r"@?(\d+(?:\.\d+)?)", s)
    if m:
        return float(m.group(1))
    try:
        return datetime.datetime.fromisoformat(s).timestamp()
    except ValueError:
        return None


def _journal_arg(epoch):
    return datetime.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M:%S")


def read_journal(since, until):
    """Run journalctl and return (lines, since_epoch). Raises NotRun on any failure."""
    since_epoch = parse_ts(since)
    # fetch a little earlier than --since so the burst check sees the clock changes before it
    since_arg = _journal_arg(since_epoch - BURST_WINDOW_S) if since_epoch is not None else since
    cmd = ["journalctl", "-o", "short-unix", "--no-pager", "--since", since_arg]
    if until:
        cmd += ["--until", until]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace",
                           timeout=JOURNAL_TIMEOUT_S)
    except FileNotFoundError:
        raise NotRun("journalctl not found")
    except subprocess.TimeoutExpired:
        raise NotRun("journalctl timed out")
    except OSError as e:
        raise NotRun(f"journalctl failed to start: {e}")
    if r.returncode != 0:
        err = " ".join((r.stderr or "").split()) or f"exit {r.returncode}"
        raise NotRun(f"journalctl exit {r.returncode}: {err}"[:300])
    return r.stdout.splitlines(), since_epoch


def _iso(epoch):
    return datetime.datetime.fromtimestamp(epoch).astimezone().isoformat(timespec="seconds")


def format_gaps(gaps):
    return json.dumps([{"start": _iso(a), "end": _iso(b), "startEpoch": a, "endEpoch": b,
                        "minutes": round((b - a) / 60.0, 1)} for a, b in gaps])


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise NotRun(f"bad arguments: {message}")


def main(argv=None):
    p = _Parser(description="List VM freeze gaps found in the systemd journal.")
    p.add_argument("--since", required=True, help="journalctl --since value (local time, or epoch)")
    p.add_argument("--until", help="journalctl --until value")
    p.add_argument("--min-gap", type=float, default=DEFAULT_MIN_GAP, metavar="MINUTES",
                   help="smallest gap to report, in minutes (default 20; a gap must exceed it)")
    try:
        a = p.parse_args(argv)
        lines, since_epoch = read_journal(a.since, a.until)
        print(format_gaps(find_gaps(lines, a.min_gap, since_epoch)))
    except NotRun as e:
        print(f"freeze check: not run ({e})")
    except Exception as e:  # never fail the caller: the check is advisory
        print(f"freeze check: not run ({type(e).__name__}: {e})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
