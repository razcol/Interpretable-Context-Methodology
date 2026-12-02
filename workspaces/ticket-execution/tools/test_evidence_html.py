"""Tests for evidence_html.py. Run: python3 -m pytest workspaces/ticket-execution/tools/test_evidence_html.py"""

import base64
import contextlib
import io
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import evidence_html  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 24
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 16

HEADER = "| # | Line | Check | Result | Evidence |\n|---|------|-------|--------|----------|\n"

REPORT = """# ABC-1 verify

version: 1

- server: http://localhost:3000 from code (started)
- lint: passed, 0 FAIL in changed files
- sign-ins: 1
- result: 2 PASS, 1 FAIL, 1 NOT VERIFIED

""" + HEADER + """| 1 | Hero title shows | screenshot 1440 | PASS | `shots/row1.png` |
| 2 | Button <b>links</b> | click | FAIL | goes to /404 |
| 3 | Mobile layout | screenshot 375 | NOT VERIFIED | no device |
| 4 | Footer | screenshot 1440 | PASS | `shots/row4.png` |

## Console and page errors
none

## Not verified
- Row 3: needs a real device. Some prose with PASS in it is not a row.
"""

CONSOLE_REPORT = """# ABC-1 verify

version: 1

- result: 1 PASS, 0 FAIL, 0 NOT VERIFIED

""" + HEADER + """| 1 | Title | screenshot | PASS | ok |

## Console and page errors
- /deals: TypeError: Failed to parse URL from /api/deals (also before the change)
"""

NOT_VERIFIED_REPORT = """# ABC-1 verify

- result: 1 PASS, 0 FAIL, 1 NOT VERIFIED

""" + HEADER + """| 1 | Title | screenshot | PASS | ok |
| 2 | Login flow | click | NOT VERIFIED | no test login |

## Not verified
- Row 2: NOT VERIFIED, no test login. Check it by signing in.
- The 375 shot passed by eye but is not a row.
"""

TWO_PRIMARY_REPORT = """# ABC-1 verify

- result: 2 PASS, 0 FAIL, 1 NOT VERIFIED

## Acceptance checklist

""" + HEADER + """| 1 | A | screenshot | PASS | ok |

## Affected parts

""" + HEADER + """| 2 | B | screenshot | PASS | ok |
| 3 | C | screenshot | NOT VERIFIED | no data |
"""

LATER_PASS_REPORT = """# ABC-1 verify

- result: 3 PASS, 0 FAIL, 1 NOT VERIFIED (first pass, real data). Mock pass below: 2 PASS (mock), 0 FAIL

""" + HEADER + """| 1 | A | screenshot | PASS | ok |
| 2 | B | screenshot | PASS | ok |
| 3 | C | screenshot | PASS | ok |
| 4 | D | screenshot | NOT VERIFIED | no data |

## Not verified
- Row 4: no data.

## Supplementary Pass (temporary mock deals)

### Rows re-checked

| # | Check | Result | Evidence |
|---|-------|--------|----------|
| 4 | D with mock data | PASS (mock) | ok |
| 5 | E with mock data | PASS (mock) | ok |

### Rows still open

""" + HEADER + """| 6 | F | screenshot | NOT VERIFIED | none |
"""

EXTRA_COLUMN_REPORT = """# ABC-1 verify

- result: 2 PASS, 1 FAIL, 0 NOT VERIFIED

| # | Kind | Line | Check | Override | Result | Evidence |
|---|------|------|-------|----------|--------|----------|
| 1 | behaviour | A | click | FAIL text forced | PASS | ok |
| 2 | look | B | screenshot | none | PASS | ok |
| 3 | look | C | screenshot | none | FAIL | wrong colour |

| Check | Result |
|-------|--------|
| Prisma schema | FAIL |
"""

DISAGREE_REPORT = """# ABC-1 verify

- result: 3 PASS, 0 FAIL, 0 NOT VERIFIED

""" + HEADER + """| 1 | A | screenshot | PASS | ok |
| 2 | B | screenshot | FAIL | wrong |
"""

MOCK_HEADER = ("| # | Kind | Line | Check | Result | Verified at | Evidence |\n"
               "|---|------|------|-------|--------|-------------|----------|\n")

MOCK_REPORT = """# ABC-1 verify

version: 1

- server: http://localhost:3000 from /app (reused)
- lint: exit 0
- sign-ins: 2
- result: 1 PASS, 0 FAIL, 2 NOT VERIFIED. Mock pass below: 1 PASS (mock), 1 FAIL
- version: v1 (tree abc)

""" + MOCK_HEADER + """| 1 | change | A | screenshot 1440 | PASS | v1 | ok |
| 2 | change | B | screenshot 1440 | NOT VERIFIED | v1 | no data |
| 3 | change | C | screenshot 1440 | NOT VERIFIED | v1 | no data |

## Mock pass (temporary override, reverted)

- override: code/a.ts:4-5, backup 05-verify/override-backup/a.ts
- result of the mock pass: 1 PASS (mock), 1 FAIL (mock)

""" + MOCK_HEADER + """| 2 | change | B | screenshot 1440 | PASS (mock) | v1 | ok |
| 3 | change | C | screenshot 1440 | FAIL (mock) | v1 | wrong |
"""

NSS28_RESULT = ("- result: 3 PASS, 0 FAIL, 4 NOT VERIFIED (first pass, real data). "
                "Mock pass below: 7 PASS (mock), 0 FAIL")
NSS9_RESULT = ('- result: 4 PASS, 0 FAIL, 0 NOT VERIFIED (row 4 PASS covers the screenshot half only; '
               'see "Not verified")')


def make_run(tmp, before=(), after=(), report=None, baseline=()):
    run = Path(tmp, "runs", "ABC-1")
    for name, data in baseline:
        p = run / "03b-baseline" / "shots" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    for name, data in before:
        p = run / "01-intake" / "attachments" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    for name, data in after:
        p = run / "05-verify" / "shots" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    run.mkdir(parents=True, exist_ok=True)
    if report is not None:
        (run / "05-verify").mkdir(parents=True, exist_ok=True)
        (run / "05-verify" / "verify-report.md").write_text(report)
    return run


def run_main(argv, env=None):
    buf = io.StringIO()
    with mock.patch.dict("os.environ", env or {}, clear=False), contextlib.redirect_stdout(buf):
        try:
            evidence_html.main(argv)
            code = 0
        except SystemExit as e:
            code = e.code
    return code, json.loads(buf.getvalue())


class WslPath(unittest.TestCase):
    def test_default_distro(self):
        with mock.patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop("WSL_DISTRO_NAME", None)
            self.assertEqual(evidence_html.wsl_path("/srv/work/a.html"), "\\\\wsl.localhost\\Ubuntu\\srv\\work\\a.html")

    def test_env_distro(self):
        with mock.patch.dict("os.environ", {"WSL_DISTRO_NAME": "Debian"}):
            self.assertEqual(evidence_html.wsl_path("/x/y.html"), "\\\\wsl.localhost\\Debian\\x\\y.html")


def write_report(tmp, text):
    p = Path(tmp, "r.md")
    p.write_text(text)
    return p


class Checklist(unittest.TestCase):
    def parse(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            p = write_report(tmp, text)
            rows, counts = evidence_html.parse_checklist(p)
            summary = evidence_html.report_summary(p)
        return rows, counts, summary

    def test_counts_and_rows(self):
        rows, counts, summary = self.parse(REPORT)
        self.assertEqual(counts, {"pass": 2, "fail": 1, "notVerified": 1})
        self.assertEqual([r["status"] for r in rows], ["PASS", "FAIL", "NOT VERIFIED", "PASS"])
        self.assertEqual(summary["laterPasses"], [])
        self.assertFalse(summary["disagree"])

    def test_lint_and_result_lines_not_counted(self):
        rows, counts, summary = self.parse(REPORT)
        self.assertFalse(any("lint" in r["text"] or "result" in r["text"] for r in rows))
        self.assertEqual(summary["reported"],
                         {"pass": 2, "fail": 1, "notVerified": 1, "passMock": 0, "failMock": 0})

    def test_console_error_bullet_not_counted(self):
        rows, counts, _ = self.parse(CONSOLE_REPORT)
        self.assertEqual(counts, {"pass": 1, "fail": 0, "notVerified": 0})
        self.assertEqual(len(rows), 1)

    def test_not_verified_bullets_not_counted(self):
        _, counts, summary = self.parse(NOT_VERIFIED_REPORT)
        self.assertEqual(counts, {"pass": 1, "fail": 0, "notVerified": 1})
        self.assertFalse(summary["disagree"])

    def test_two_primary_tables(self):
        _, counts, summary = self.parse(TWO_PRIMARY_REPORT)
        self.assertEqual(counts, {"pass": 2, "fail": 0, "notVerified": 1})
        self.assertFalse(summary["disagree"])

    def test_later_pass(self):
        rows, counts, summary = self.parse(LATER_PASS_REPORT)
        self.assertEqual(counts, {"pass": 3, "fail": 0, "notVerified": 1})
        self.assertEqual(len(rows), 4)
        self.assertEqual(len(summary["laterPasses"]), 1)
        later = summary["laterPasses"][0]
        self.assertEqual(later["heading"], "Supplementary Pass (temporary mock deals)")
        self.assertFalse(later["mock"])
        self.assertEqual((later["pass"], later["fail"], later["notVerified"]), (2, 0, 1))
        self.assertEqual([r["status"] for r in later["rows"]], ["PASS", "PASS", "NOT VERIFIED"])
        self.assertEqual(summary["reported"]["passMock"], 2)
        self.assertFalse(summary["disagree"])

    def test_mock_pass_counted_apart(self):
        rows, counts, summary = self.parse(MOCK_REPORT)
        self.assertEqual(counts, {"pass": 1, "fail": 0, "notVerified": 2})
        self.assertEqual(len(rows), 3)
        later = summary["laterPasses"][0]
        self.assertEqual(later["heading"], "Mock pass (temporary override, reverted)")
        self.assertTrue(later["mock"])
        self.assertEqual((later["pass"], later["fail"], later["notVerified"]), (1, 1, 0))
        self.assertEqual(summary["reported"],
                         {"pass": 1, "fail": 0, "notVerified": 2, "passMock": 1, "failMock": 1})
        self.assertFalse(summary["disagree"])

    def test_extra_columns(self):
        rows, counts, _ = self.parse(EXTRA_COLUMN_REPORT)
        self.assertEqual(counts, {"pass": 2, "fail": 1, "notVerified": 0})
        self.assertEqual([r["status"] for r in rows], ["PASS", "PASS", "FAIL"])

    def test_result_line_disagrees(self):
        _, counts, summary = self.parse(DISAGREE_REPORT)
        self.assertEqual(counts, {"pass": 1, "fail": 1, "notVerified": 0})
        self.assertEqual(summary["reported"]["pass"], 3)
        self.assertTrue(summary["disagree"])

    def test_nss28_result_line(self):
        _, _, summary = self.parse(NSS28_RESULT + "\n")
        self.assertEqual(summary["reported"],
                         {"pass": 3, "fail": 0, "notVerified": 4, "passMock": 7, "failMock": 0})

    def test_nss9_result_line_first_match_only(self):
        _, _, summary = self.parse(NSS9_RESULT + "\n")
        self.assertEqual(summary["reported"]["pass"], 4)

    def test_no_result_line(self):
        _, _, summary = self.parse("# ABC-1 verify\n\n" + HEADER + "| 1 | A | b | PASS | ok |\n")
        self.assertIsNone(summary["reported"])
        self.assertFalse(summary["disagree"])

    def test_missing_report(self):
        rows, counts = evidence_html.parse_checklist("/nonexistent/report.md")
        self.assertEqual((rows, counts), ([], {"pass": 0, "fail": 0, "notVerified": 0}))


class Collect(unittest.TestCase):
    def test_skips_fake_and_other_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, before=[("a.png", PNG), ("fake.png", b"not an image"), ("notes.txt", b"x")],
                           after=[("s1.png", PNG), ("s2.jpg", JPG), ("s3.webp", WEBP)])
            run = run.resolve()
            before, sb = evidence_html.collect_before(run)
            after, sa = evidence_html.collect_after(run)
        self.assertEqual([p.name for p in before], ["a.png"])
        self.assertEqual(sb, 1)
        self.assertEqual([p.name for p in after], ["s1.png", "s2.jpg", "s3.webp"])
        self.assertEqual(sa, 0)

    def test_intake_root_images_included(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, before=[("a.png", PNG)]).resolve()
            (run / "01-intake" / "top.jpg").write_bytes(JPG)
            before, _ = evidence_html.collect_before(run)
        self.assertEqual([p.name for p in before], ["a.png", "top.jpg"])

    def test_symlink_outside_run_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp, "outside.png")
            outside.write_bytes(PNG)
            run = make_run(tmp, after=[("ok.png", PNG)]).resolve()
            (run / "05-verify" / "shots" / "link.png").symlink_to(outside)
            after, skipped = evidence_html.collect_after(run)
        self.assertEqual([p.name for p in after], ["ok.png"])
        self.assertEqual(skipped, 1)


class Cli(unittest.TestCase):
    def test_full_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, before=[("ticket.png", PNG)],
                           after=[("a.png", PNG), ("b.jpg", JPG)], report=REPORT)
            code, out = run_main([str(run)], env={"WSL_DISTRO_NAME": "Ubuntu-22.04"})
            self.assertEqual(code, 0)
            self.assertTrue(out["ok"])
            self.assertEqual((out["beforeCount"], out["afterCount"]), (1, 2))
            html_path = Path(out["html"])
            self.assertEqual(html_path, run.resolve() / "06-handoff" / "evidence.html")
            self.assertTrue(out["wslPath"].startswith("\\\\wsl.localhost\\Ubuntu-22.04\\"))
            self.assertTrue(out["wslPath"].endswith("\\06-handoff\\evidence.html"))
            text = html_path.read_text()
        self.assertIn("data:image/png;base64," + base64.b64encode(PNG).decode(), text)
        self.assertIn("data:image/jpeg;base64,", text)
        self.assertIn("Ticket vs verified #1", text)
        self.assertIn("Verified only #2", text)
        self.assertIn("ticket.png", text)
        self.assertIn("2 of 4 passed, 1 failed, 1 not verified.", text)
        self.assertEqual(out["checklist"], {"pass": 2, "fail": 1, "notVerified": 1, "disagree": False,
                                            "reported": {"pass": 2, "fail": 1, "notVerified": 1,
                                                         "passMock": 0, "failMock": 0},
                                            "laterPasses": []})
        self.assertIn("&lt;b&gt;links&lt;/b&gt;", text)
        self.assertNotIn("<b>links</b>", text)
        self.assertIn("Content-Security-Policy", text)
        self.assertIsNone(re.search(r'(src|href)="https?://', text))
        self.assertNotIn("<script", text)

    def test_mock_pass_line_on_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, after=[("a.png", PNG)], report=MOCK_REPORT)
            code, out = run_main([str(run)])
            text = Path(out["html"]).read_text()
        self.assertEqual(code, 0)
        self.assertIn("1 of 3 passed, 0 failed, 2 not verified.", text)
        self.assertIn("Mock pass: 1 PASS (mock), 1 FAIL (mock), counted apart from the checklist above.", text)
        self.assertNotIn("The result line says", text)
        self.assertEqual(out["checklist"]["laterPasses"][0]["mock"], True)

    def test_out_and_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, after=[("a.png", PNG)])
            out_path = Path(tmp, "elsewhere", "e.html")
            code, out = run_main([str(run), "--out", str(out_path), "--key", "XYZ-<9>"])
            self.assertEqual(code, 0)
            self.assertEqual(out["html"], str(out_path.resolve()))
            text = out_path.read_text()
        self.assertIn("XYZ-&lt;9&gt;: evidence", text)
        self.assertEqual((out["beforeCount"], out["afterCount"]), (0, 1))

    def test_no_evidence_still_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0)
            text = Path(out["html"]).read_text()
        self.assertEqual((out["beforeCount"], out["afterCount"]), (0, 0))
        self.assertIn("No ticket images or verification screenshots", text)

    def test_missing_run_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = run_main([str(Path(tmp, "nope"))])
        self.assertEqual(code, 2)
        self.assertFalse(out["ok"])


class BaselineCollect(unittest.TestCase):
    def test_collect_baseline_recursive_and_skips_fake(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, baseline=[("a.png", PNG), ("sub/b.jpg", JPG), ("fake.png", b"nope"), ("n.txt", b"x")])
            run = run.resolve()
            shots, skipped = evidence_html.collect_baseline(run)
        self.assertEqual(sorted(p.name for p in shots), ["a.png", "b.jpg"])
        self.assertEqual(skipped, 1)

    def test_collect_baseline_missing_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp).resolve()
            self.assertEqual(evidence_html.collect_baseline(run), ([], 0))

    def test_pair_by_stem_case_insensitive_and_deterministic(self):
        b = [Path("x/Row1__1440x900.png"), Path("x/only_b.png")]
        a = [Path("y/row1__1440x900.PNG"), Path("y/only_a.png")]
        pairs = evidence_html.pair_by_stem(b, a)
        self.assertEqual([(s, bool(pb), bool(pa)) for s, pb, pa in pairs],
                         [("only_a", False, True), ("only_b", True, False), ("Row1__1440x900", True, True)])
        self.assertEqual(pairs, evidence_html.pair_by_stem(list(reversed(b)), list(reversed(a))))


class BaselineCli(unittest.TestCase):
    def render_run(self, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, **kw)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0)
            return out, Path(out["html"]).read_text()

    def test_filename_matched_pairing(self):
        out, text = self.render_run(baseline=[("row1__1440x900.png", PNG), ("row2__375x812.png", PNG)],
                                    after=[("row1__1440x900.png", PNG), ("ROW2__375x812.png", PNG)])
        self.assertIn("<h2>Before vs. After</h2>", text)
        self.assertNotIn("<h2>Screenshots</h2>", text)
        self.assertIn("Before vs. After: row1__1440x900", text)
        self.assertIn("Before vs. After: row2__375x812", text)
        self.assertEqual(text.count("Before (Baseline)"), 2)
        self.assertEqual(text.count("After (Annotated)"), 2)
        self.assertNotIn("Before only", text)
        self.assertNotIn("After only", text)
        # Before sits left of After inside each card.
        card = text.split("Before vs. After: row1__1440x900", 1)[1].split("</section>", 1)[0]
        self.assertLess(card.index("Before (Baseline)"), card.index("After (Annotated)"))
        self.assertIn("Baseline screenshots: 2", text)
        self.assertIn("Verified screenshots: 2", text)
        self.assertIn("Ticket images: 0", text)
        self.assertNotIn("Ticket Reference", text)

    def test_unmatched_cards(self):
        out, text = self.render_run(baseline=[("both.png", PNG), ("gone.png", PNG)],
                                    after=[("both.png", PNG), ("new.jpg", JPG)])
        self.assertIn("Before vs. After: both", text)
        self.assertIn("Before only: gone", text)
        self.assertIn("After only: new", text)
        self.assertEqual(text.count("Before (Baseline)"), 2)
        self.assertEqual(text.count("After (Annotated)"), 2)
        self.assertNotIn("Ticket vs verified", text)

    def test_ticket_reference_coexists(self):
        out, text = self.render_run(before=[("ticket.png", PNG)], baseline=[("a.png", PNG)], after=[("a.png", PNG)])
        self.assertIn("<h2>Before vs. After</h2>", text)
        self.assertIn("<h2>Ticket Reference</h2>", text)
        self.assertLess(text.index("<h2>Before vs. After</h2>"), text.index("<h2>Ticket Reference</h2>"))
        self.assertLess(text.index("<h2>Ticket Reference</h2>"), text.index("<h2>Checklist</h2>"))
        ref = text.split("<h2>Ticket Reference</h2>", 1)[1].split("<h2>Checklist</h2>", 1)[0]
        self.assertIn("ticket.png", ref)
        self.assertNotIn("a.png", ref)
        self.assertIn("Ticket images: 1", text)
        self.assertEqual((out["beforeCount"], out["afterCount"], out["baselineCount"]), (1, 1, 1))

    def test_baseline_count_and_skipped(self):
        out, text = self.render_run(before=[("t.png", PNG), ("tfake.png", b"bad")],
                                    baseline=[("a.png", PNG), ("fake.png", b"not an image"), ("fake2.jpg", b"")],
                                    after=[("a.png", PNG), ("afake.png", b"zzz")])
        self.assertEqual(out["baselineCount"], 1)
        self.assertEqual(out["beforeCount"], 1)
        self.assertEqual(out["afterCount"], 1)
        self.assertEqual(out["skipped"], 4)
        self.assertEqual(set(out), {"ok", "html", "wslPath", "beforeCount", "afterCount",
                                    "baselineCount", "skipped", "checklist"})

    def test_titles_escaped(self):
        out, text = self.render_run(baseline=[("a<b>.png", PNG)], after=[("A<B>.png", PNG)])
        self.assertIn("Before vs. After: a&lt;b&gt;", text)
        self.assertNotIn("a<b>", text)

    def test_baseline_only_run(self):
        out, text = self.render_run(baseline=[("a.png", PNG)])
        self.assertIn("Before only: a", text)
        self.assertEqual((out["beforeCount"], out["afterCount"], out["baselineCount"]), (0, 0, 1))
        self.assertIn("Content-Security-Policy", text)
        self.assertNotIn("<script", text)

    def test_legacy_run_unchanged(self):
        out, text = self.render_run(before=[("t.png", PNG)], after=[("a.png", PNG), ("b.png", PNG)])
        self.assertEqual(out["baselineCount"], 0)
        self.assertIn("<h2>Screenshots</h2>", text)
        self.assertIn("Ticket vs verified #1", text)
        self.assertIn("Verified only #2", text)
        self.assertNotIn("Before vs. After", text)
        self.assertNotIn("Ticket Reference", text)
        self.assertNotIn("Baseline screenshots", text)

    def test_suffixed_folder_title_uses_jira_prefix_when_key_omitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp, "runs", "ABC-1--dev--try-a")
            run.mkdir(parents=True)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0, out)
            text = Path(out["html"]).read_text(encoding="utf-8")
            self.assertIn("<title>ABC-1 evidence</title>", text)
            self.assertIn("<h1>ABC-1: evidence</h1>", text)


if __name__ == "__main__":
    unittest.main()
