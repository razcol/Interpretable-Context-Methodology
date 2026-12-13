#!/usr/bin/env python3
"""Tests for freeze_check.py. journalctl is always faked, so no journal access is needed.
Run: python3 test_freeze_check.py"""
import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import freeze_check as fc  # noqa: E402

BASE = 1_800_000_000.0  # arbitrary epoch origin; tests only use offsets from it
MIN = 60.0
CLOCK = "systemd-resolved[223]: Clock change detected. Flushing caches."
OTHER = "kernel: hv_utils: TimeSync IC version 4.0"


def line(offset_min, clock=False, host="h"):
    return f"{BASE + offset_min * MIN:.6f} {host} {CLOCK if clock else OTHER}"


def fake_run(stdout="", returncode=0, stderr=""):
    return mock.patch.object(fc.subprocess, "run", return_value=subprocess.CompletedProcess(
        ["journalctl"], returncode, stdout, stderr))


def run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fc.main(argv)
    return rc, buf.getvalue()


class FindGaps(unittest.TestCase):
    def test_quiet_gap_ended_by_clock_change_is_reported(self):
        gaps = fc.find_gaps([line(0), line(30, clock=True)], 20)
        self.assertEqual(gaps, [(BASE, BASE + 30 * MIN)])

    def test_gap_not_ended_by_clock_change_is_ignored(self):
        self.assertEqual(fc.find_gaps([line(0), line(90)], 20), [])

    def test_short_gap_ended_by_clock_change_is_ignored(self):
        self.assertEqual(fc.find_gaps([line(0), line(5, clock=True)], 20), [])

    def test_clock_change_without_a_previous_entry_is_ignored(self):
        self.assertEqual(fc.find_gaps([line(0, clock=True), line(1)], 20), [])

    def test_threshold_boundary_is_strictly_greater(self):
        at = [line(0), line(20, clock=True)]
        self.assertEqual(fc.find_gaps(at, 20), [])
        just_over = [line(0), f"{BASE + 20 * MIN + 0.5:.6f} h {CLOCK}"]
        self.assertEqual(len(fc.find_gaps(just_over, 20)), 1)
        self.assertEqual(len(fc.find_gaps(at, 19.9)), 1)

    def test_min_gap_is_in_minutes_and_accepts_fractions(self):
        lines = [line(0), line(2.5, clock=True)]
        self.assertEqual(len(fc.find_gaps(lines, 2)), 1)
        self.assertEqual(fc.find_gaps(lines, 3), [])

    def test_burst_before_gap_start_filters_it(self):
        # 4 clock changes in the 10 min before the gap start: more than 3, a burst
        burst = [line(m, clock=True) for m in (-8, -6, -4, -2)]
        self.assertEqual(fc.find_gaps(burst + [line(0), line(40, clock=True)], 20), [])

    def test_exactly_three_prior_clock_changes_is_not_a_burst(self):
        prior = [line(m, clock=True) for m in (-6, -4, -2)]
        self.assertEqual(fc.find_gaps(prior + [line(0), line(40, clock=True)], 20),
                         [(BASE, BASE + 40 * MIN)])

    def test_clock_changes_older_than_ten_minutes_do_not_count(self):
        old = [line(m, clock=True) for m in (-30, -25, -20, -15, -12)]
        self.assertEqual(len(fc.find_gaps(old + [line(0), line(40, clock=True)], 20)), 1)

    def test_clock_change_ending_the_gap_is_not_counted_in_its_own_burst_window(self):
        # the closing clock change is after the gap start, so it never counts as prior
        self.assertEqual(len(fc.find_gaps([line(0), line(40, clock=True)], 20)), 1)

    def test_back_to_back_gaps_share_an_entry(self):
        # 10:36->11:04 then 11:04->11:39 on the real day: the second starts where the first ended
        lines = [line(0), line(28, clock=True), line(63, clock=True)]
        self.assertEqual(fc.find_gaps(lines, 20),
                         [(BASE, BASE + 28 * MIN), (BASE + 28 * MIN, BASE + 63 * MIN)])

    def test_ordinary_entries_between_do_not_hide_a_gap(self):
        lines = [line(0), line(1), line(2), line(60, clock=True), line(61)]
        self.assertEqual(fc.find_gaps(lines, 20), [(BASE + 2 * MIN, BASE + 60 * MIN)])

    def test_boot_marker_resets_the_gap_start(self):
        lines = [line(0), "-- Boot abc123 --", line(300, clock=True)]
        self.assertEqual(fc.find_gaps(lines, 20), [])

    def test_unparseable_and_blank_lines_are_skipped(self):
        lines = ["", "-- No entries --", "garbage", line(0), "", line(30, clock=True)]
        self.assertEqual(len(fc.find_gaps(lines, 20)), 1)

    def test_since_epoch_drops_gaps_that_start_before_it_but_keeps_burst_context(self):
        burst = [line(m, clock=True) for m in (-8, -6, -4, -2)]
        lines = burst + [line(0), line(40, clock=True), line(100), line(150, clock=True)]
        # the gap at 0 starts inside the burst: filtered. The gap at 100 is after since.
        self.assertEqual(fc.find_gaps(lines, 20, since_epoch=BASE - 10 * MIN),
                         [(BASE + 100 * MIN, BASE + 150 * MIN)])
        self.assertEqual(fc.find_gaps(lines, 20, since_epoch=BASE + 101 * MIN), [])

    def test_four_gap_day_shape(self):
        # the shape of the real 2026-12-07 journal: four freezes, exactly 3 clock changes
        # before the first one (not a burst), and a long silence not ended by a clock change
        lines = [line(0), line(3, clock=True), line(5, clock=True), line(7, clock=True)]
        lines += [line(10), line(38, clock=True), line(73, clock=True),     # 28 and 35 min
                  line(74), line(140), line(163, clock=True),                # 23 min
                  line(170), line(261, clock=True),                          # 91 min
                  line(262), line(290)]                                      # 28 min, no clock change
        got = [(round((b - a) / MIN), round((a - BASE) / MIN)) for a, b in fc.find_gaps(lines, 20)]
        self.assertEqual(got, [(28, 10), (35, 38), (23, 140), (91, 170)])


class ParseTs(unittest.TestCase):
    def test_epoch_forms(self):
        self.assertEqual(fc.parse_ts("@1800000000"), 1800000000.0)
        self.assertEqual(fc.parse_ts("1800000000.5"), 1800000000.5)

    def test_local_time_forms(self):
        self.assertIsNotNone(fc.parse_ts("2026-12-07"))
        self.assertIsNotNone(fc.parse_ts("2026-12-07 10:36"))
        self.assertIsNotNone(fc.parse_ts("2026-12-07T10:36:38"))

    def test_relative_or_garbage_is_none(self):
        for text in ("2 hours ago", "yesterday", "", "not a time"):
            self.assertIsNone(fc.parse_ts(text))


class Main(unittest.TestCase):
    def journal(self):
        return "\n".join([line(0), line(30, clock=True), line(31)])

    def test_prints_fixed_json_list(self):
        with fake_run(self.journal()):
            rc, out = run_main(["--since", "@%d" % BASE])
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(len(data), 1)
        g = data[0]
        self.assertEqual(sorted(g), ["end", "endEpoch", "minutes", "start", "startEpoch"])
        self.assertEqual(g["minutes"], 30.0)
        self.assertEqual(g["startEpoch"], BASE)
        self.assertEqual(g["endEpoch"], BASE + 30 * MIN)
        for k in ("start", "end"):
            self.assertRegex(g[k], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
        self.assertEqual(out.count("\n"), 1)  # one line

    def test_no_gaps_prints_an_empty_list(self):
        with fake_run(line(0) + "\n" + line(1)):
            rc, out = run_main(["--since", "2026-12-07"])
        self.assertEqual((rc, json.loads(out)), (0, []))

    def test_empty_journal_prints_an_empty_list(self):
        with fake_run(""):
            rc, out = run_main(["--since", "2026-12-07"])
        self.assertEqual((rc, json.loads(out)), (0, []))

    def test_minutes_is_rounded_to_one_decimal(self):
        text = f"{BASE:.6f} h {OTHER}\n{BASE + 23.3 * MIN + 1:.6f} h {CLOCK}"
        with fake_run(text):
            _, out = run_main(["--since", "2026-12-07"])
        self.assertEqual(json.loads(out)[0]["minutes"], 23.3)

    def test_default_min_gap_is_twenty_minutes(self):
        with fake_run("\n".join([line(0), line(20, clock=True), line(21), line(42, clock=True)])):
            _, out = run_main(["--since", "2026-12-07"])
        self.assertEqual([g["minutes"] for g in json.loads(out)], [21.0])

    def test_min_gap_option(self):
        with fake_run("\n".join([line(0), line(10, clock=True)])):
            _, out = run_main(["--since", "2026-12-07", "--min-gap", "5"])
        self.assertEqual(len(json.loads(out)), 1)
        with fake_run("\n".join([line(0), line(10, clock=True)])):
            _, out = run_main(["--since", "2026-12-07", "--min-gap", "10"])
        self.assertEqual(json.loads(out), [])

    def test_journalctl_command_line(self):
        with fake_run("") as run:
            run_main(["--since", "2026-12-07", "--until", "2026-12-08"])
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[:3], ["journalctl", "-o", "short-unix"])
        self.assertIn("--no-pager", cmd)
        self.assertEqual(cmd[cmd.index("--until") + 1], "2026-12-08")
        # --since is moved 10 minutes earlier so the burst check sees what came before it
        self.assertEqual(cmd[cmd.index("--since") + 1], "2026-12-06 23:50:00")

    def test_no_until_leaves_it_off(self):
        with fake_run("") as run:
            run_main(["--since", "2026-12-07"])
        self.assertNotIn("--until", run.call_args.args[0])

    def test_unparseable_since_is_passed_through(self):
        with fake_run("") as run:
            run_main(["--since", "2 hours ago"])
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("--since") + 1], "2 hours ago")

    def test_gap_before_since_is_dropped_but_its_burst_context_is_used(self):
        # since = BASE; the journal also holds 4 earlier clock changes, so the gap at BASE is a burst
        burst = [line(m, clock=True) for m in (-8, -6, -4, -2)]
        with fake_run("\n".join(burst + [line(0), line(40, clock=True)])):
            _, out = run_main(["--since", "@%d" % BASE])
        self.assertEqual(json.loads(out), [])
        with fake_run("\n".join([line(-30), line(-5, clock=True), line(0), line(40, clock=True)])):
            _, out = run_main(["--since", "@%d" % BASE])
        self.assertEqual([g["startEpoch"] for g in json.loads(out)], [BASE])  # -30 -> -5 starts before since


class NotRun(unittest.TestCase):
    def assert_not_run(self, rc, out, needle):
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("freeze check: not run ("), out)
        self.assertTrue(out.rstrip().endswith(")"), out)
        self.assertIn(needle, out)
        self.assertEqual(out.count("\n"), 1)

    def test_journalctl_missing(self):
        with mock.patch.object(fc.subprocess, "run", side_effect=FileNotFoundError("journalctl")):
            rc, out = run_main(["--since", "2026-12-07"])
        self.assert_not_run(rc, out, "journalctl not found")

    def test_journalctl_fails(self):
        with fake_run("", returncode=1, stderr="Failed to open journal:\n Permission denied\n"):
            rc, out = run_main(["--since", "2026-12-07"])
        self.assert_not_run(rc, out, "Permission denied")
        self.assertIn("exit 1", out)

    def test_journalctl_fails_with_no_message(self):
        with fake_run("", returncode=2):
            rc, out = run_main(["--since", "2026-12-07"])
        self.assert_not_run(rc, out, "exit 2")

    def test_journalctl_times_out(self):
        with mock.patch.object(fc.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("journalctl", 120)):
            rc, out = run_main(["--since", "2026-12-07"])
        self.assert_not_run(rc, out, "timed out")

    def test_journalctl_cannot_start(self):
        with mock.patch.object(fc.subprocess, "run", side_effect=PermissionError("denied")):
            rc, out = run_main(["--since", "2026-12-07"])
        self.assert_not_run(rc, out, "failed to start")

    def test_unexpected_error_still_exits_zero(self):
        with mock.patch.object(fc.subprocess, "run", side_effect=RuntimeError("boom")):
            rc, out = run_main(["--since", "2026-12-07"])
        self.assert_not_run(rc, out, "boom")

    def test_bad_arguments_exit_zero(self):
        for argv in ([], ["--since"], ["--since", "x", "--min-gap", "abc"], ["--nope"]):
            with self.subTest(argv=argv), mock.patch.object(fc.subprocess, "run") as run:
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    rc, out = run_main(argv)
                self.assert_not_run(rc, out, "bad arguments")
                run.assert_not_called()

    def test_error_text_is_one_line_and_bounded(self):
        with fake_run("", returncode=1, stderr="x\n" * 1000):
            _, out = run_main(["--since", "2026-12-07"])
        self.assertEqual(out.count("\n"), 1)
        self.assertLess(len(out), 400)


class Cli(unittest.TestCase):
    def test_script_exits_zero_without_journalctl(self):
        # real process, empty PATH: journalctl cannot be found
        r = subprocess.run([sys.executable, str(HERE / "freeze_check.py"), "--since", "2026-12-07"],
                           capture_output=True, text=True, env={"PATH": ""})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "freeze check: not run (journalctl not found)")

    def test_script_bad_arguments_exit_zero(self):
        r = subprocess.run([sys.executable, str(HERE / "freeze_check.py")],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("freeze check: not run (bad arguments"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
