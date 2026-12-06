#!/usr/bin/env python3
"""Tests for prefetch_report.py. Run: python3 test_prefetch_report.py"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "prefetch_report.py"

SHA_A = "a" * 64
SHA_B = "b" * 64
QK = "0123456789abcdef"
QK2 = "fedcba9876543210"


def page(ts, mode="on", path="/", ms=1000, planned=3, guarded=False, hits=2, misses=1, rejected=0,
         rej_by=None, unused=0, **extra):
    return {"v": 1, "ev": "page", "ts": ts, "pid": 1, "rid": 1, "path": path, "mode": mode, "q": False, "status": 200,
            "ms": ms, "calls": hits + misses, "planned": planned, "fired": planned - 1 if planned else 0,
            "guarded": guarded, "hits": hits, "misses": misses, "rejected": rejected,
            "rejBy": rej_by or {"status": 0, "errors": 0, "header": 0, "fetch": 0}, "unused": unused,
            "firstPrefetchMs": 5, **extra}


def gql(ts, src="network", mode="on", sha=SHA_A, qk=QK, path="/", op="Home", **extra):
    return {"v": 1, "ev": "gql", "ts": ts, "pid": 1, "rid": 1, "path": path, "mode": mode, "op": op, "qk": qk,
            "src": src, "trigger": False, "rej": None, "status": 200, "bytes": 10, "sha": sha, "ms": 4, **extra}


def run(lines, *args, raw=None):
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp, "gql-prefetch.jsonl")
        log.write_text(raw if raw is not None else "".join(json.dumps(x) + "\n" for x in lines))
        res = subprocess.run([sys.executable, str(SCRIPT), "--log", str(log), *args], capture_output=True, text=True)
    return res.returncode, json.loads(res.stdout)


class ReportTests(unittest.TestCase):
    def test_per_path_counts_and_means(self):
        lines = [page("2026-12-06T10:00:00Z", planned=0, ms=9000, hits=0, misses=3),
                 page("2026-12-06T10:00:10Z", ms=2000, hits=2, misses=1, rejected=1,
                      rej_by={"status": 1, "errors": 0, "header": 0, "fetch": 0}, unused=1),
                 page("2026-12-06T10:00:20Z", ms=4000, hits=2, misses=1),
                 page("2026-12-06T10:00:30Z", mode="off", ms=8000, hits=0, misses=3),
                 page("2026-12-06T10:00:40Z", mode="off", ms=10000, hits=0, misses=3),
                 page("2026-12-06T10:00:50Z", path="/model", ms=1500)]
        code, data = run(lines)
        self.assertEqual(code, 0)
        root = data["pages"]["/"]
        self.assertEqual(root["renders"], {"on": 3, "off": 2, "learn": 1, "guarded": 0, "preview": 0, "rsc": 0})
        self.assertEqual((root["hits"], root["misses"], root["rejected"], root["unused"]), (4, 5, 1, 1))
        self.assertEqual(root["rejBy"]["status"], 1)
        self.assertEqual(root["msOn"], {"n": 2, "mean": 3000.0, "min": 2000, "max": 4000})
        self.assertEqual(root["msOff"], {"n": 2, "mean": 9000.0, "min": 8000, "max": 10000})
        self.assertEqual(data["pages"]["/model"]["renders"]["on"], 1)
        self.assertEqual(data["totals"]["renders"]["on"], 4)
        self.assertIn("/ 3 on (1 learn), 2 off; hits 4, misses 5, rejected 1, unused 1; on 3.0 s vs off 9.0 s",
                      data["summary"])

    def test_learn_and_guarded_renders_are_left_out_of_ms_on(self):
        lines = [page("2026-12-06T10:00:00Z", planned=0, ms=50000),
                 page("2026-12-06T10:00:10Z", planned=3, guarded=True, ms=40000),
                 page("2026-12-06T10:00:20Z", planned=3, ms=2000)]
        _, data = run(lines)
        root = data["pages"]["/"]
        self.assertEqual(root["msOn"]["n"], 1)
        self.assertEqual(root["msOn"]["mean"], 2000.0)
        self.assertEqual(root["renders"]["guarded"], 1)
        self.assertEqual(root["renders"]["learn"], 1)

    def test_preview_and_rsc_renders_are_counted_apart(self):
        lines = [page("2026-12-06T10:00:00Z", mode="preview", planned=0, hits=0, misses=0),
                 page("2026-12-06T10:00:10Z", mode="rsc", planned=0, hits=0, misses=0)]
        _, data = run(lines)
        r = data["pages"]["/"]["renders"]
        self.assertEqual((r["preview"], r["rsc"], r["on"], r["off"]), (1, 1, 0, 0))

    def test_since_filters_lines(self):
        lines = [page("2026-12-06T09:00:00Z", ms=7000), page("2026-12-06T10:00:00Z", ms=2000)]
        _, data = run(lines, "--since", "2026-12-06T09:30:00Z")
        self.assertEqual(data["pages"]["/"]["renders"]["on"], 1)
        self.assertEqual(data["pages"]["/"]["msOn"]["mean"], 2000.0)

    def test_bad_since_exits_2(self):
        code, data = run([], "--since", "yesterday")
        self.assertEqual((code, data["ok"]), (2, False))

    def test_path_filter(self):
        lines = [page("2026-12-06T10:00:00Z", path="/"), page("2026-12-06T10:00:10Z", path="/model")]
        _, data = run(lines, "--path", "/model")
        self.assertEqual(list(data["pages"]), ["/model"])

    def test_path_filter_uses_the_same_redaction_as_the_log(self):
        token = "A1b2C3d4" * 6
        lines = [page("2026-12-06T10:00:00Z", path="<redacted>")]  # what the preload logs for /reset/<token>
        _, data = run(lines, "--path", f"/reset/{token}")
        self.assertEqual(list(data["pages"]), ["<redacted>"])

    def test_malformed_lines_are_counted_not_fatal(self):
        raw = "\n".join([json.dumps(page("2026-12-06T10:00:00Z")), "not json", "[1,2]", "{}",
                         json.dumps({"ev": "page", "mode": "weird", "ts": "2026-12-06T10:00:00Z"}), ""])
        code, data = run(None, raw=raw)
        self.assertEqual(code, 0)
        self.assertEqual(data["skipped"], 4)
        self.assertEqual(data["pages"]["/"]["renders"]["on"], 1)

    def test_start_lines_are_not_skipped(self):
        start = {"v": 1, "ev": "start", "ts": "2026-12-06T10:00:00Z", "pid": 1, "node": "v26.0.0", "als": True}
        _, data = run([start, page("2026-12-06T10:00:01Z")])
        self.assertEqual(data["skipped"], 0)

    def test_unknown_keys_never_reach_the_output(self):
        secret = "SECRET-BODY-DO-NOT-PRINT"
        lines = [page("2026-12-06T10:00:00Z", body=secret, authorization="Bearer " + secret),
                 gql("2026-12-06T10:00:01Z", src="prefetch", body=secret, cookie=secret),
                 gql("2026-12-06T10:00:02Z", mode="off", sha=SHA_B, headers={"x": secret})]
        res_code, data = run(lines, "--compare")
        text = json.dumps(data)
        self.assertNotIn(secret, text)
        self.assertNotIn("authorization", text.lower())
        self.assertNotIn("cookie", text.lower())

    def test_compare_equal(self):
        lines = [gql("2026-12-06T10:00:00Z", src="prefetch", sha=SHA_A),
                 gql("2026-12-06T10:00:01Z", src="prefetch", sha=SHA_B, qk=QK2),
                 gql("2026-12-06T10:00:02Z", mode="off", sha=SHA_A),
                 gql("2026-12-06T10:00:03Z", mode="off", sha=SHA_B, qk=QK2),
                 page("2026-12-06T10:00:04Z")]
        code, data = run(lines, "--compare")
        self.assertEqual(code, 0)
        self.assertEqual(data["sha"], {"compared": 2, "uncompared": 0, "equal": True, "mismatched": []})
        self.assertIn("sha equal 2/2", data["summary"])

    def test_compare_mismatch_exits_1(self):
        lines = [gql("2026-12-06T10:00:00Z", src="prefetch", sha=SHA_A, op="Menu"),
                 gql("2026-12-06T10:00:02Z", mode="off", sha=SHA_B)]
        code, data = run(lines, "--compare")
        self.assertEqual(code, 1)
        self.assertEqual(data["sha"]["equal"], False)
        self.assertEqual(data["sha"]["mismatched"], [{"path": "/", "op": "Menu", "qk": QK}])
        self.assertIn("NOT equal", data["summary"])

    def test_compare_with_nothing_to_compare_exits_1(self):
        lines = [gql("2026-12-06T10:00:00Z", src="prefetch", sha=SHA_A)]  # no off-mode load
        code, data = run(lines, "--compare")
        self.assertEqual(code, 1)
        self.assertEqual((data["sha"]["compared"], data["sha"]["uncompared"], data["sha"]["equal"]), (0, 1, False))

    def test_compare_ignores_lines_without_a_digest(self):
        lines = [gql("2026-12-06T10:00:00Z", src="prefetch", sha=None),
                 gql("2026-12-06T10:00:02Z", mode="off", sha=SHA_B)]
        code, data = run(lines, "--compare")
        self.assertEqual((code, data["sha"]["compared"]), (1, 0))

    def test_without_compare_exit_is_0_and_no_sha_key(self):
        code, data = run([gql("2026-12-06T10:00:00Z", src="prefetch")])
        self.assertEqual(code, 0)
        self.assertNotIn("sha", data)

    def test_unreadable_log_exits_2(self):
        res = subprocess.run([sys.executable, str(SCRIPT), "--log", "/nonexistent/none.jsonl"],
                             capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)
        self.assertFalse(json.loads(res.stdout)["ok"])

    def test_missing_log_argument_exits_2(self):
        res = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)

    def test_empty_log(self):
        code, data = run([])
        self.assertEqual(code, 0)
        self.assertEqual(data["pages"], {})
        self.assertEqual(data["summary"], "prefetch: no page lines in the log")

    def test_long_token_in_a_path_is_redacted_in_output(self):
        token = "Zx9" * 20
        _, data = run([page("2026-12-06T10:00:00Z", path=f"/a/{token}")])
        self.assertNotIn(token, json.dumps(data))


if __name__ == "__main__":
    unittest.main()
