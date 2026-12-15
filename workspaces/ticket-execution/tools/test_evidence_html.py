"""Tests for evidence_html.py. Run: python3 -m unittest workspaces/ticket-execution/tools/test_evidence_html.py"""

import base64
import contextlib
import io
import json
import re
import struct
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

def png(width, height, tag=b""):
    """A PNG header with a real IHDR size, then tag bytes so each file differs."""
    return (b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", width, height)
            + b"\x08\x06\x00\x00\x00" + tag)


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


def make_run(tmp, before=(), after=(), report=None, baseline=(), extra=(), mock_before=(), mock_after=(), mock_base=()):
    run = Path(tmp, "runs", "ABC-1")
    for name, data in extra:  # files anywhere in the run folder, for example 05-verify/raw/row1__1440x900__tight.png
        p = run / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    for name, data in baseline:
        p = run / "03b-baseline" / "shots" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    for folder, items in ((("05-verify", "shots", "mock", "before"), mock_before),
                          (("05-verify", "shots", "mock", "after"), mock_after),
                          (("03b-baseline", "shots", "mock"), mock_base)):
        for name, data in items:  # paired mock layout: Mock Before / Mock After
            p = run.joinpath(*folder) / name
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
                         {"pass": 2, "fail": 1, "notVerified": 1, "passMock": 0, "failMock": 0,
                          "passMockData": 0, "failMockData": 0})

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
                         {"pass": 1, "fail": 0, "notVerified": 2, "passMock": 1, "failMock": 1,
                          "passMockData": 0, "failMockData": 0})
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
                         {"pass": 3, "fail": 0, "notVerified": 4, "passMock": 7, "failMock": 0,
                          "passMockData": 0, "failMockData": 0})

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
                                            "passMockData": 0, "failMockData": 0, "verified": 2, "failed": 1,
                                            "reported": {"pass": 2, "fail": 1, "notVerified": 1,
                                                         "passMock": 0, "failMock": 0,
                                                         "passMockData": 0, "failMockData": 0},
                                            "laterPasses": []})
        self.assertIn("&lt;b&gt;links&lt;/b&gt;", text)
        self.assertNotIn("<b>links</b>", text)
        self.assertIn("Content-Security-Policy", text)
        self.assertIn("default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'", text)
        self.assertIsNone(re.search(r'(src|href)="https?://', text))
        self.assertNotIn("http://", text.replace("http://localhost", ""))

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
    def test_collect_baseline_top_level_only_and_skips_fake(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, baseline=[("a.png", PNG), ("sub/b.jpg", JPG), ("fake.png", b"nope"), ("n.txt", b"x")])
            run = run.resolve()
            shots, skipped = evidence_html.collect_baseline(run)
            nested = evidence_html.collect_nested(run)
        self.assertEqual([p.name for p in shots], ["a.png"])
        self.assertEqual(skipped, 1)
        self.assertEqual(nested, ["03b-baseline/shots/sub/b.jpg"])

    def test_collect_after_top_level_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, after=[("row1__1440x900.png", PNG), ("full/row1__1440x900.png", PNG),
                                       ("raw.png", PNG)]).resolve()
            shots, skipped = evidence_html.collect_after(run)
            nested = evidence_html.collect_nested(run)
        self.assertEqual([p.name for p in shots], ["raw.png", "row1__1440x900.png"])
        self.assertEqual(nested, ["05-verify/shots/full/row1__1440x900.png"])

    def test_collect_baseline_missing_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp).resolve()
            self.assertEqual(evidence_html.collect_baseline(run), ([], 0))
            self.assertEqual(evidence_html.collect_nested(run), [])

    def test_shot_key_rejects_tight_twin(self):
        self.assertIsNone(evidence_html.shot_key(Path("row1__1440x900__tight.png")))
        self.assertIsNone(evidence_html.shot_key(Path("row1__1440x900__full.png")))
        self.assertIsNone(evidence_html.shot_key(Path("row1__1440x900__measure.png")))
        self.assertTrue(evidence_html.is_canonical_shot(Path("row1__1440x900.png")))
        self.assertFalse(evidence_html.is_canonical_shot(Path("row1__1440x900__sel-a.png")))

    def test_shot_key(self):
        self.assertEqual(evidence_html.shot_key(Path("x/Row12__1440x900.PNG")), (12, "", 1440, 900))
        self.assertEqual(evidence_html.shot_key(Path("row2-closed__375x812.png")), (2, "closed", 375, 812))
        self.assertEqual(evidence_html.shot_key(Path("row1__1440x900__sel-finish-level.png")), (1, "", 1440, 900))
        self.assertEqual(evidence_html.shot_key(Path("row2-closed__375x812__sel-a-b.png")), (2, "closed", 375, 812))
        for name in ("row1__1440x900__full.png", "row1__1440x900__measure.png", "measure1__1440x900.png", "a.png", "row1.png", "row1__1440.png"):
            self.assertIsNone(evidence_html.shot_key(Path(name)), name)

    def test_pair_by_stem_case_insensitive_natural_order_and_deterministic(self):
        b = [Path("x/Row1__1440x900.png"), Path("x/only_b.png"), Path("x/row10__375x812.png"), Path("x/row2__375x812.png")]
        a = [Path("y/row1__1440x900.PNG"), Path("y/only_a.png")]
        pairs = evidence_html.pair_by_stem(b, a)
        self.assertEqual([(s, bool(pb), bool(pa)) for s, pb, pa in pairs],
                         [("Row1__1440x900", True, True), ("row2__375x812", True, False),
                          ("row10__375x812", True, False), ("only_a", False, True), ("only_b", True, False)])
        self.assertEqual(pairs, evidence_html.pair_by_stem(list(reversed(b)), list(reversed(a))))

    def test_pair_by_stem_ignores_selector_suffix(self):
        b = [Path("x/row1__1440x900__sel-finish.png"), Path("x/row2__375x812__sel-box.png")]
        a = [Path("y/row1__1440x900__sel-finish.png"), Path("y/row2__375x812__sel-other.png"),
             Path("y/row3__375x812.png")]
        pairs = evidence_html.pair_by_stem(b, a)
        self.assertEqual([(pb and pb.name, pa and pa.name) for _, pb, pa in pairs],
                         [("row1__1440x900__sel-finish.png", "row1__1440x900__sel-finish.png"),
                          ("row2__375x812__sel-box.png", "row2__375x812__sel-other.png"),
                          (None, "row3__375x812.png")])
        mixed = evidence_html.pair_by_stem([Path("x/row1__1440x900__sel-finish.png")], [Path("y/row1__1440x900.png")])
        self.assertEqual([(bool(pb), bool(pa)) for _, pb, pa in mixed], [(True, True)])


class ImageSize(unittest.TestCase):
    def size(self, data, name="x.bin"):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, name)
            p.write_bytes(data)
            return evidence_html.image_size(p)

    def test_png(self):
        self.assertEqual(self.size(png(1440, 1418)), (1440, 1418))

    def test_gif(self):
        self.assertEqual(self.size(b"GIF89a" + struct.pack("<HH", 30, 20) + b"\x00" * 8), (30, 20))

    def test_jpeg_skips_other_segments(self):
        data = (b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 16) + b"\x00" * 14
                + b"\xff\xc0" + struct.pack(">H", 17) + b"\x08" + struct.pack(">HH", 600, 800) + b"\x00" * 40)
        self.assertEqual(self.size(data), (800, 600))

    def test_webp_vp8x_and_vp8l(self):
        vp8x = b"RIFF\x00\x00\x00\x00WEBPVP8X" + b"\x0a\x00\x00\x00" + b"\x00" * 4 \
            + (99).to_bytes(3, "little") + (49).to_bytes(3, "little")
        self.assertEqual(self.size(vp8x), (100, 50))
        bits = (639) | (479 << 14)
        vp8l = b"RIFF\x00\x00\x00\x00WEBPVP8L" + b"\x00" * 4 + b"\x2f" + struct.pack("<I", bits) + b"\x00" * 8
        self.assertEqual(self.size(vp8l), (640, 480))

    def test_unreadable_or_empty_is_none(self):
        self.assertIsNone(self.size(PNG))
        self.assertIsNone(self.size(JPG))
        self.assertIsNone(self.size(b"garbage"))
        self.assertIsNone(evidence_html.image_size("/nonexistent/x.png"))


class MockCollect(unittest.TestCase):
    def test_collect_mock_layouts(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, after=[("mock/row1__1440x900.png", PNG), ("mock/full/row1__1440x900.png", PNG)],
                           mock_before=[("row2__1440x900.png", PNG)], mock_after=[("row2__1440x900.png", PNG)],
                           mock_base=[("row3__375x812.png", PNG), ("bad.png", b"nope")]).resolve()
            before, after, skipped = evidence_html.collect_mock(run)
            nested = evidence_html.collect_nested(run)
        self.assertEqual(sorted(rel(p, run) for p in before),
                         ["03b-baseline/shots/mock/row3__375x812.png", "05-verify/shots/mock/before/row2__1440x900.png"])
        self.assertEqual(sorted(rel(p, run) for p in after),
                         ["05-verify/shots/mock/after/row2__1440x900.png", "05-verify/shots/mock/row1__1440x900.png"])
        self.assertEqual(skipped, 1)
        self.assertEqual(nested, ["05-verify/shots/mock/full/row1__1440x900.png"])


def rel(p, run):
    return str(p.relative_to(run))


def card(text, n):
    """The HTML of the card of checklist row n."""
    m = re.search(rf'<section class="card row" id="row-{n}"[^>]*>.*?</section>', text, re.S)
    assert m, f"no card for row {n}"
    return m.group(0)


def nav(text):
    return text.split('<aside class="side">', 1)[1].split("</aside>", 1)[0]


def table_report(rows, result="", kind=True):
    """A primary table. rows: (num, status, label)."""
    head = ("| # | Kind | Line | Check | Result | Evidence |\n|---|---|---|---|---|---|\n" if kind else HEADER)
    body = "".join((f"| {n} | change | {label} | screenshot | {st} | ev {n} |\n" if kind
                    else f"| {n} | {label} | screenshot | {st} | ev {n} |\n") for n, st, label in rows)
    return f"# ABC-1 verify\n\n{result}\n\n" + head + body


class BaselineCli(unittest.TestCase):
    def render_run(self, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, **kw)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0)
            return out, Path(out["html"]).read_text()

    def test_one_card_per_row_not_per_shared_image(self):
        same = png(1440, 900, b"same")
        out, text = self.render_run(
            report=REPORT, baseline=[("row1__1440x900.png", same), ("row2__1440x900.png", same), ("row4__1440x900.png", same)],
            after=[("row1__1440x900.png", png(1440, 900, b"a1")), ("row2__1440x900.png", png(1440, 900, b"a2"))])
        self.assertIn("<h2>Before vs. After</h2>", text)
        self.assertNotIn("<h2>Screenshots</h2>", text)
        self.assertEqual(re.findall(r'<section class="card row" id="(row-\d+)"', text), ["row-1", "row-2", "row-3", "row-4"])
        self.assertNotIn("same Before file", text)
        # The shared Before bytes are embedded once; the other rows reuse them.
        self.assertEqual(text.count('src="data:image/png;base64,'), 3)
        self.assertEqual(text.count("data-ref="), 2)
        c1, c2, c4 = card(text, 1), card(text, 2), card(text, 4)
        for c in (c1, c2):
            self.assertIn("Before <span>", c)
            self.assertIn("After <span>", c)
            self.assertLess(c.index("Before <span>"), c.index("After <span>"))
        self.assertIn("No After shot for this width.", c4)
        self.assertIn("03b-baseline/shots/row4__1440x900.png", c4)
        self.assertIn("Baseline screenshots: 3", text)
        self.assertIn("Verified screenshots: 2", text)
        self.assertEqual((out["baselineCount"], out["afterCount"]), (3, 2))

    def test_row_card_has_full_task_status_and_notes(self):
        long_label = "Cards in the same row have equal height, " + "and their price blocks line up " * 8 + "END-OF-TASK"
        self.assertGreater(len(long_label), 120)
        out, text = self.render_run(
            report=table_report([(1, "PASS", long_label), (2, "FAIL", "Button <b>links</b>"), (3, "NOT VERIFIED", "Mobile")]),
            baseline=[("row1__1440x900.png", png(10, 10, b"b1"))], after=[("row1__1440x900.png", png(10, 10, b"a1"))])
        c1 = card(text, 1)
        self.assertIn(long_label, c1)  # never truncated
        self.assertIn(long_label, nav(text))
        self.assertIn('<span class="badge PASS" title="PASS">PASS</span>', c1)
        self.assertIn("<dt>Evidence</dt><dd>ev 1</dd>", c1)
        self.assertIn("<dt>Check</dt><dd>screenshot</dd>", c1)
        c2 = card(text, 2)
        self.assertIn("Button &lt;b&gt;links&lt;/b&gt;", c2)
        self.assertNotIn("<b>links</b>", text)
        self.assertIn('badge FAIL', c2)
        self.assertIn("NOT VERIFIED", card(text, 3))
        self.assertIn("live screenshots below are context, not proof", card(text, 3))

    def test_sticky_nav_lists_every_row_with_anchor_and_badge(self):
        out, text = self.render_run(report=REPORT, baseline=[("row1__1440x900.png", PNG)])
        side = nav(text)
        for n, label, badge_text in ((1, "Hero title shows", "PASS"), (2, "Button &lt;b&gt;links&lt;/b&gt;", "FAIL"),
                                     (3, "Mobile layout", "NOT VERIFIED"), (4, "Footer", "PASS")):
            item = re.search(rf'<a class="navitem" href="#row-{n}"[^>]*>.*?</a>', side, re.S).group(0)
            self.assertIn(f'<span class="nn">{n}</span>', item)
            self.assertIn(label, item)
            self.assertIn(f">{badge_text}</span>", item)
        self.assertIn("position:sticky", text)
        self.assertLess(text.index('<aside class="side">'), text.index('id="row-1"'))
        # Section links point at the collapsed blocks below.
        for anchor in ("#checklist", "#verify-report"):
            self.assertIn(f'href="{anchor}"', side)
            self.assertIn(f'id="{anchor[1:]}"', text)

    def test_filter_pills(self):
        report = table_report([(1, "PASS", "A"), (2, "PASS (mocked data)", "B"), (3, "FAIL", "C"), (4, "NOT VERIFIED", "D")])
        out, text = self.render_run(report=report, baseline=[("row1__1440x900.png", PNG)])
        side = nav(text)
        for flt, label, n in (("all", "All", 4), ("verified", "Verified", 2), ("mocked", "Mocked data", 1),
                              ("issues", "Issues / Not verified", 2), ("kind-change", "Change", 4)):
            self.assertIn(f'data-filter="{flt}">{label} ({n})</button>', side)
        self.assertNotIn("kind-keep", side)
        self.assertIn('data-cats="verified kind-change"', card(text, 1))
        self.assertIn('data-cats="verified mocked kind-change"', card(text, 2))
        self.assertIn('data-cats="issues kind-change"', card(text, 3))
        # A table without a Kind column has no Keep / Change pills.
        out, text = self.render_run(report=REPORT, baseline=[("row1__1440x900.png", PNG)])
        self.assertNotIn("kind-", nav(text))

    def test_keep_and_change_pills(self):
        report = table_report([(1, "PASS", "A"), (2, "PASS", "B")]).replace("| 1 | change |", "| 1 | keep |")
        out, text = self.render_run(report=report, baseline=[("row1__1440x900.png", PNG)])
        self.assertIn('data-filter="kind-keep">Keep (1)</button>', text)
        self.assertIn('data-filter="kind-change">Change (1)</button>', text)

    def test_viewport_tabs_inside_one_row_card(self):
        names = ["row1__375x812.png", "row1__1920x1080.png", "row1__1440x900.png"]
        out, text = self.render_run(report=REPORT, baseline=[(n, png(5, 5, n.encode())) for n in names],
                                    after=[(n, png(5, 5, b"a" + n.encode())) for n in names])
        self.assertEqual(text.count('id="row-1"'), 1)
        c = card(text, 1)
        tabs = re.findall(r'<button type="button" class="tab( on)?" data-w="([^"]+)">', c)
        self.assertEqual([w for _, w in tabs], ["1920x1080", "1440x900", "375x812", "all"])
        self.assertEqual([on for on, _ in tabs], [" on", "", "", ""])
        self.assertIn(">All widths</button>", c)
        self.assertEqual(len(re.findall(r'<div class="vp( on)?" data-w=', c)), 3)
        self.assertEqual(len(re.findall(r'<div class="vp on" data-w=', c)), 1)
        self.assertIn('<div class="vp on" data-w="1920x1080"', c)
        self.assertEqual(c.count("<img "), 6)  # each image once: All widths only shows the panels together
        self.assertEqual(text.count("<h4 class=\"vph\">"), 3)

    def test_variants_share_the_width_panel(self):
        out, text = self.render_run(
            report=REPORT, baseline=[("row1__375x812.png", png(5, 5, b"b")), ("row1-leftmost__375x812.png", png(5, 5, b"b2"))],
            after=[("row1__375x812.png", png(5, 5, b"a")), ("row1-leftmost__375x812.png", png(5, 5, b"a2"))])
        c = card(text, 1)
        self.assertEqual(len(re.findall(r'<div class="vp', c)), 1)
        self.assertEqual(c.count('<div class="cmp"'), 2)
        self.assertIn('<span class="vname">Row 1 (leftmost)</span>', c)

    def test_lightbox_and_flip_markup(self):
        out, text = self.render_run(report=REPORT, baseline=[("row1__1440x900.png", png(5, 5, b"b"))],
                                    after=[("row1__1440x900.png", png(5, 5, b"a"))])
        self.assertIn('id="lb"', text)
        for want in ('data-lb="prev"', 'data-lb="next"', 'data-lb="swap"', 'data-lb="close"', "Esc"):
            self.assertIn(want, text)
        self.assertIn('data-mode="curtain" title="Drag 1:1 slider across Before and After">Slider</button>', text)
        self.assertIn('data-mode="side">Side by side</button>', text)
        self.assertIn("Flip Before↔After</button>", text)
        self.assertIn('<div class="cmp" data-mode="curtain">', text)
        self.assertIn('<figure class="fb">', text)
        self.assertIn('<figure class="fa on">', text)
        self.assertEqual(len(re.findall(r'<img class="zoom"', text)), 2)
        self.assertIn("'Escape'", text)
        self.assertIn("data-ref", text)  # the script fills reused images
        self.assertEqual(text.count("<script>"), 1)
        self.assertNotIn("<script src", text)
        self.assertIsNone(re.search(r"https?://", re.search(r"<script>.*?</script>", text, re.S).group(0)))

    def test_page_is_offline_with_scripts_allowed_inline_only(self):
        out, text = self.render_run(baseline=[("row1__1440x900.png", PNG)])
        self.assertIn("default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'", text)
        self.assertEqual(evidence_html.CSP, "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'")
        self.assertIsNone(re.search(r'(src|href)="https?://', text))
        self.assertNotIn("<link", text)
        self.assertNotIn(" onclick=", text)

    def test_filename_matched_pairing(self):
        out, text = self.render_run(baseline=[("row1__1440x900.png", png(1440, 900, b"b1")), ("row2__375x812.png", png(375, 812, b"b2"))],
                                    after=[("row1__1440x900.png", png(1440, 900, b"a1")), ("ROW2__375x812.png", png(375, 812, b"a2"))])
        self.assertEqual(re.findall(r'class="card row" id="(row-\d+)"', text), ["row-1", "row-2"])
        self.assertEqual(text.count("Before <span>"), 2)
        self.assertEqual(text.count("After <span>"), 2)
        self.assertNotIn("No After shot", text)
        self.assertNotIn("Framing differs", text)
        self.assertEqual(out["framingMismatch"], [])
        self.assertIn("1440x900</span>", card(text, 1))
        self.assertIn("Baseline screenshots: 2", text)
        self.assertIn("Verified screenshots: 2", text)
        self.assertIn("Ticket images: 0", text)
        self.assertNotIn("Ticket Reference", text)
        self.assertIn("(not in the verify table)", card(text, 1))
        self.assertIn("NOT IN CHECKLIST", card(text, 1))

    def test_count_line_leads_and_is_not_repeated(self):
        out, text = self.render_run(report=REPORT, baseline=[("row1__1440x900.png", png(10, 10, b"b1"))],
                                    after=[("row1__1440x900.png", png(10, 10, b"a1"))])
        self.assertLess(text.index("2 of 4 passed, 1 failed, 1 not verified."), text.index("<h2>Before vs. After</h2>"))
        self.assertEqual(text.count("2 of 4 passed"), 1)

    def test_scoped_shot_pairs_and_full_page_is_not_compared(self):
        """OND-56: shots/full/row1 sorts first and used to take the pair."""
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(1440, 1418, b"b"))],
            after=[("row1__1440x900.png", png(1440, 1418, b"scoped")), ("full/row1__1440x900.png", png(1440, 14407, b"full"))])
        self.assertEqual(out["framingMismatch"], [])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        self.assertEqual(text.count('<img class="zoom"'), 2)
        c = card(text, 1)
        self.assertIn("03b-baseline/shots/row1__1440x900.png", c)
        self.assertIn("05-verify/shots/row1__1440x900.png", c)
        self.assertNotIn("full/", c)
        other = text.split("Other files (not compared): 1", 1)[1].split("</details>", 1)[0]
        self.assertIn("05-verify/shots/full/row1__1440x900.png", other)
        self.assertEqual(text.count("full/row1__1440x900.png"), 1)

    def test_screenshot_js_selector_names_pair(self):
        """screenshot.js --selector writes row<N>__<W>x<H>__sel-<slug>.png; those files pair."""
        out, text = self.render_run(
            baseline=[("row1__1440x900__sel-finish.png", png(1440, 520, b"b"))],
            after=[("row1__1440x900__sel-finish.png", png(1440, 520, b"a")), ("row1__1440x900__full.png", png(1440, 9000, b"f"))])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        self.assertEqual(out["framingMismatch"], [])
        self.assertEqual(text.count('<img class="zoom"'), 2)
        self.assertNotIn("No After shot", text)
        self.assertIn("Other files (not compared): 1", text)

    def test_raw_tight_twins_ignored_and_reviewer_shots_paired(self):
        """W8: shots/ holds the reviewer image, raw/ the tight twin; only the reviewer images are paired and embedded."""
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(520, 180, b"b"))],
            after=[("row1__1440x900.png", png(520, 180, b"a"))],
            extra=[("03b-baseline/raw/row1__1440x900__tight.png", png(40, 24, b"bt")), ("05-verify/raw/row1__1440x900__tight.png", png(40, 24, b"at"))])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        self.assertEqual(out["framingMismatch"], [])
        self.assertEqual(text.count('<img class="zoom"'), 2)
        self.assertNotIn("__tight", "".join(re.findall(r"<img [^>]*>", text)))
        self.assertNotIn("Framing differs", text)
        self.assertNotIn("raw/", text)

    def test_tight_twin_accidentally_in_shots_goes_to_other_files(self):
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(520, 180, b"b"))],
            after=[("row1__1440x900.png", png(520, 180, b"a")), ("row1__1440x900__tight.png", png(40, 24, b"t"))])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        self.assertEqual(out["framingMismatch"], [])
        self.assertEqual(text.count('<img class="zoom"'), 2)
        other = text.split("Other files (not compared): 1", 1)[1].split("</details>", 1)[0]
        self.assertIn("05-verify/shots/row1__1440x900__tight.png", other)

    def test_canonical_stem_wins_over_sel_suffix_no_sort_accident(self):
        """A __sel-a duplicate must never be paired instead of (or besides) the canonical file."""
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(400, 200, b"b"))],
            after=[("row1__1440x900.png", png(400, 200, b"a")), ("row1__1440x900__sel-a.png", png(100, 50, b"s"))])
        self.assertEqual(out["framingMismatch"], [])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        self.assertEqual(text.count('class="card row"'), 1)
        self.assertEqual(text.count('<img class="zoom"'), 2)
        other = text.split("Other files (not compared): 1", 1)[1].split("</details>", 1)[0]
        self.assertIn("05-verify/shots/row1__1440x900__sel-a.png", other)
        pairs = evidence_html.pair_by_stem([Path("row1__1440x900.png")], [Path("row1__1440x900__sel-a.png"), Path("row1__1440x900.png")])
        self.assertEqual(pairs[0][2].name, "row1__1440x900.png")

    def test_framing_mismatch_is_flagged(self):
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(1440, 1418, b"b")), ("row3__375x812.png", png(375, 1060, b"b3"))],
            after=[("row1__1440x900.png", png(1440, 14407, b"a")), ("row3__375x812.png", png(375, 1060, b"a3"))])
        self.assertEqual(out["framingMismatch"], ["row1__1440x900"])
        self.assertEqual(text.count("Framing differs"), 1)
        self.assertIn("Framing differs: before 1440x1418, after 1440x14407 (Row 1).", card(text, 1))

    def test_unmatched_shots_stay_on_their_row(self):
        out, text = self.render_run(report=REPORT,
                                    baseline=[("row1__1440x900.png", png(5, 5, b"b1")), ("row2__1440x900.png", png(5, 5, b"b2")),
                                              ("row7__1440x900.png", png(5, 5, b"b7"))],
                                    after=[("row1__1440x900.png", png(5, 5, b"a1")), ("row3-open__375x812.png", png(5, 5, b"a3")),
                                           ("row1__1920x1080.png", png(5, 5, b"a1w"))])
        self.assertEqual(re.findall(r'class="card row" id="(row-\d+)"', text), ["row-1", "row-2", "row-3", "row-4", "row-7"])
        c1 = card(text, 1)
        self.assertEqual(len(re.findall(r'<div class="vp', c1)), 2)  # 1920x1080 is After only
        self.assertIn("No Before shot for this width.", c1)
        self.assertIn("No After shot for this width.", card(text, 2))
        self.assertIn("No Before shot", card(text, 3))
        self.assertIn('<span class="vname">Row 3 (open)</span>', card(text, 3))
        c7 = card(text, 7)
        self.assertIn("NOT IN CHECKLIST", c7)
        self.assertIn("This row number is not in the verify table.", c7)
        self.assertIn("No screenshots for this row.", card(text, 4))
        self.assertNotIn("After only (no matching Before)", text)

    def test_natural_row_and_width_order(self):
        names = ["row10__375x812.png", "row2__1440x900.png", "row2__375x812.png", "row1__1440x900.png"]
        out, text = self.render_run(baseline=[(n, png(5, 5, n.encode())) for n in names],
                                    after=[(n, png(5, 5, b"a" + n.encode())) for n in names])
        self.assertEqual(re.findall(r'class="card row" id="(row-\d+)"', text), ["row-1", "row-2", "row-10"])
        self.assertEqual(re.findall(r'class="tab( on)?" data-w="([^"]+)"', card(text, 2)),
                         [(" on", "1440x900"), ("", "375x812"), ("", "all")])

    def test_ticket_reference_is_collapsed(self):
        out, text = self.render_run(before=[("ticket.png", PNG)], baseline=[("row1__1440x900.png", PNG)],
                                    after=[("row1__1440x900.png", png(5, 5, b"a"))])
        self.assertIn("<h2>Before vs. After</h2>", text)
        self.assertLess(text.index("<h2>Before vs. After</h2>"), text.index("<summary>Ticket Reference (1 images)"))
        self.assertIn('<details id="ticket-ref"><summary>Ticket Reference (1 images)</summary>', text)
        ref = text.split("<summary>Ticket Reference", 1)[1].split("</details>", 1)[0]
        self.assertIn("ticket.png", ref)
        self.assertNotIn("row1__1440x900.png", ref)
        self.assertIn("Ticket images: 1", text)
        self.assertIn('href="#ticket-ref"', nav(text))
        self.assertEqual((out["beforeCount"], out["afterCount"], out["baselineCount"]), (1, 1, 1))

    def test_report_and_checklist_tables_are_collapsed_at_the_bottom(self):
        out, text = self.render_run(report=REPORT, baseline=[("row1__1440x900.png", PNG)])
        self.assertIn('<details id="verify-report"><summary>verify-report.md</summary>', text)
        self.assertIn('<details id="checklist"><summary>Checklist tables (4 rows)</summary>', text)
        self.assertGreater(text.index('id="verify-report"'), text.index('id="row-4"'))
        self.assertGreater(text.index('id="checklist"'), text.index('id="row-4"'))

    def test_baseline_count_and_skipped(self):
        out, text = self.render_run(before=[("t.png", PNG), ("tfake.png", b"bad")],
                                    baseline=[("row1__1440x900.png", PNG), ("fake.png", b"not an image"), ("fake2.jpg", b"")],
                                    after=[("row1__1440x900.png", PNG), ("afake.png", b"zzz")])
        self.assertEqual(out["baselineCount"], 1)
        self.assertEqual(out["beforeCount"], 1)
        self.assertEqual(out["afterCount"], 1)
        self.assertEqual(out["skipped"], 4)
        self.assertEqual(set(out), {"ok", "html", "wslPath", "beforeCount", "afterCount",
                                    "baselineCount", "mockCount", "skipped", "framingMismatch", "checklist"})

    def test_non_row_names_go_to_other_files(self):
        out, text = self.render_run(baseline=[("row1__1440x900.png", PNG), ("notes.png", PNG)],
                                    after=[("row1__1440x900.png", PNG), ("row1__1440x900__measure.png", PNG)])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        other = text.split("Other files (not compared): 2", 1)[1].split("</details>", 1)[0]
        self.assertIn("03b-baseline/shots/notes.png", other)
        self.assertIn("05-verify/shots/row1__1440x900__measure.png", other)
        self.assertEqual(text.count('<img class="zoom"'), 2)  # same bytes: one data URI, one data-ref
        self.assertEqual(text.count('src="data:'), 1)

    def test_other_files_escaped_and_capped(self):
        names = [f"full/row{i}__1440x900.png" for i in range(70)] + ["full/<b>.png"]
        out, text = self.render_run(baseline=[("row1__1440x900.png", PNG)], after=[(n, PNG) for n in names])
        self.assertIn("Other files (not compared): 71", text)
        self.assertIn("and 11 more", text)
        self.assertNotIn("<b>", text)

    def test_baseline_only_run(self):
        out, text = self.render_run(baseline=[("row1__1440x900.png", PNG)])
        self.assertIn("No After shot for this width.", text)
        self.assertIn("03b-baseline/shots/row1__1440x900.png", text)
        self.assertEqual((out["beforeCount"], out["afterCount"], out["baselineCount"]), (0, 0, 1))
        self.assertIn("Content-Security-Policy", text)

    def test_baseline_without_row_names_falls_back_to_legacy(self):
        out, text = self.render_run(baseline=[("a.png", PNG)], after=[("a.png", PNG)])
        self.assertEqual(out["baselineCount"], 0)
        self.assertIn("<h2>Screenshots</h2>", text)
        self.assertIn("Other files (not compared): 1", text)
        self.assertIn("03b-baseline/shots/a.png", text)

    def test_page_stays_small_with_a_full_page_shot(self):
        big = png(1440, 14407, b"x" * (2 * 1024 * 1024))
        out, text = self.render_run(baseline=[("row1__1440x900.png", png(1440, 1418, b"b"))],
                                    after=[("row1__1440x900.png", png(1440, 1418, b"a")), ("full/row1__1440x900.png", big)])
        self.assertLess(len(text), 100_000)

    def test_legacy_run_unchanged(self):
        out, text = self.render_run(before=[("t.png", PNG)], after=[("a.png", PNG), ("b.png", PNG)])
        self.assertEqual(out["baselineCount"], 0)
        self.assertEqual(out["framingMismatch"], [])
        self.assertIn("<h2>Screenshots</h2>", text)
        self.assertIn("Ticket vs verified #1", text)
        self.assertIn("Verified only #2", text)
        self.assertNotIn("Before vs. After", text)
        self.assertNotIn("Ticket Reference", text)
        self.assertNotIn("Baseline screenshots", text)

    def test_legacy_run_with_report_still_gets_row_navigation(self):
        out, text = self.render_run(before=[("t.png", PNG)], after=[("a.png", PNG)], report=REPORT)
        self.assertIn("Ticket vs verified #1", text)
        self.assertEqual(re.findall(r'class="card row" id="(row-\d+)"', text), ["row-1", "row-2", "row-3", "row-4"])
        self.assertIn('href="#row-3"', nav(text))
        self.assertNotIn("No screenshots for this row.", text)

    def test_suffixed_folder_title_uses_jira_prefix_when_key_omitted(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp, "runs", "ABC-1--dev--try-a")
            run.mkdir(parents=True)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0, out)
            text = Path(out["html"]).read_text(encoding="utf-8")
            self.assertIn("<title>ABC-1 evidence</title>", text)
            self.assertIn("<h1>ABC-1: evidence</h1>", text)


PRIMARY_STRAY_MOCK_REPORT = """# ABC-1 verify

""" + MOCK_HEADER + """| 1 | change | A | screenshot 1440 | PASS | v1 | ok |
| 2 | change | B | screenshot 1440 | PASS (mock) | v1 | stray |
| 3 | change | C | screenshot 1440 | NOT VERIFIED | v1 | no data |
"""

MOCK_SHOT_REPORT = MOCK_REPORT.replace("| 2 | change | B |", "| 10 | change | B |").replace(
    "| 3 | change | C | screenshot 1440 | FAIL (mock)", "| 11 | change | C | screenshot 1440 | FAIL (mock)")


class MockShots(unittest.TestCase):
    """Mock shots belong to their owning row card, never to a thumbnail grid."""

    def render_run(self, report=MOCK_REPORT, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, report=report, **kw)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0)
            return out, Path(out["html"]).read_text()

    def test_paired_mock_before_and_after_in_the_row_card(self):
        mb, ma = png(1440, 900, b"mb5"), png(1440, 900, b"ma5")
        out, text = self.render_run(
            MOCK_REPORT.replace("| 2 | change | B |", "| 5 | change | B |"),
            mock_before=[("row5__1440x900.png", mb), ("row5__375x812.png", png(375, 812, b"mb5s"))],
            mock_after=[("row5__1440x900.png", ma), ("row5__375x812.png", png(375, 812, b"ma5s"))])
        self.assertEqual((out["mockCount"], out["afterCount"], out["baselineCount"]), (4, 0, 0))
        c = card(text, 5)
        self.assertIn("Isolated mock harness (not the live page)", c)
        self.assertIn("data:image/png;base64," + base64.b64encode(mb).decode(), c)
        self.assertIn("data:image/png;base64," + base64.b64encode(ma).decode(), c)
        self.assertIn("05-verify/shots/mock/before/row5__1440x900.png", c)
        self.assertIn("05-verify/shots/mock/after/row5__1440x900.png", c)
        self.assertLess(c.index("Before <span>"), c.index("After <span>"))
        self.assertEqual(re.findall(r'class="tab( on)?" data-w="([^"]+)"', c), [(" on", "1440x900"), ("", "375x812"), ("", "all")])
        self.assertNotIn("No Before shot", c)
        self.assertNotIn("No After shot", c)
        self.assertNotIn("Unmatched mock", text)
        self.assertNotIn("Other files (not compared)", text)
        self.assertIn("Mock screenshots: 4", text)
        self.assertNotIn('class="grid"', text)
        self.assertEqual(text.count("data:image/png"), 4)

    def test_mock_is_primary_and_live_is_a_second_tab_in_the_same_card(self):
        out, text = self.render_run(
            REPORT, baseline=[("row1__1440x900.png", png(5, 5, b"lb"))], after=[("row1__1440x900.png", png(5, 5, b"la"))],
            mock_before=[("row1__1440x900.png", png(5, 5, b"mb"))], mock_after=[("row1__1440x900.png", png(5, 5, b"ma"))])
        self.assertEqual(text.count('id="row-1"'), 1)
        c = card(text, 1)
        stabs = re.findall(r'class="tab stab( on)?" data-s="(\w+)">([^<]*)<', c)
        self.assertEqual(stabs, [(" on", "mock", "Mocked data"), ("", "live", "Live data")])
        mock_src = c.index('<div class="src on" data-s="mock">')
        live_src = c.index('<div class="src" data-s="live">')
        self.assertLess(mock_src, live_src)
        self.assertIn("mock/before/row1__1440x900.png", c[mock_src:live_src])
        self.assertIn("03b-baseline/shots/row1__1440x900.png", c[live_src:])
        self.assertIn("Live data", c[live_src:])
        self.assertEqual((out["baselineCount"], out["afterCount"], out["mockCount"]), (1, 1, 2))
        self.assertIn('data-cats="verified mocked"', c)

    def test_mock_before_from_03b_baseline_mock_folder(self):
        out, text = self.render_run(REPORT, mock_base=[("row1__1440x900.png", png(5, 5, b"mb"))],
                                    mock_after=[("row1__1440x900.png", png(5, 5, b"ma"))])
        c = card(text, 1)
        self.assertIn("03b-baseline/shots/mock/row1__1440x900.png", c)
        self.assertIn("05-verify/shots/mock/after/row1__1440x900.png", c)
        self.assertNotIn("No Before shot", c)
        self.assertEqual(out["mockCount"], 2)
        self.assertNotIn("Other files (not compared)", text)

    def test_legacy_flat_mock_shots_attach_to_their_row(self):
        shot = png(1440, 900, b"mock10")
        out, text = self.render_run(MOCK_SHOT_REPORT, after=[("row1__1440x900.png", PNG), ("mock/row10__1440x900.png", shot),
                                                              ("mock/row11__375x812.png", png(375, 812, b"m11"))])
        self.assertEqual(out["mockCount"], 2)
        self.assertEqual(out["afterCount"], 1)
        self.assertIn("data:image/png;base64," + base64.b64encode(shot).decode(), text)
        c10, c11 = card(text, 10), card(text, 11)
        self.assertIn("05-verify/shots/mock/row10__1440x900.png", c10)
        self.assertIn("Isolated mock harness (not the live page)", c10)
        self.assertIn("No Before shot for this width.", c10)
        self.assertIn('badge PASS-MOCK', c10)
        self.assertIn('<span class="badge FAIL-MOCK" title="FAIL (mock)">FAIL (mock)</span>', c11)
        self.assertIn("05-verify/shots/mock/row11__375x812.png", c11)
        self.assertNotIn("Other files (not compared)", text)
        self.assertNotIn("Unmatched mock", text)
        self.assertNotIn('class="grid"', text)
        self.assertEqual(text.count('<img class="zoom"'), 3)
        # The legacy rows keep their mock-pass count line and their mock tables.
        self.assertIn("Mock pass: 1 PASS (mock), 1 FAIL (mock), counted apart from the checklist above.", text)

    def test_legacy_mock_shot_attaches_to_a_primary_row_with_its_mock_status(self):
        out, text = self.render_run(MOCK_REPORT, after=[("mock/row2__1440x900.png", PNG), ("mock/row3__1440x900.png", png(5, 5, b"m3"))])
        c2 = card(text, 2)
        self.assertIn("05-verify/shots/mock/row2__1440x900.png", c2)
        self.assertIn('<dt>Mock pass</dt><dd><span class="badge PASS-MOCK" title="PASS (mock)">PASS (mock)</span>', c2)
        self.assertIn("NOT VERIFIED", c2)
        self.assertIn("mock pass:", c2)
        self.assertIn('data-cats="issues mocked', c2)
        self.assertIn("See the Mocked data view for the proof.", c2)
        self.assertIn('badge FAIL-MOCK', card(text, 3))

    def test_mock_shot_order_skipped_and_unmatched(self):
        out, text = self.render_run(MOCK_SHOT_REPORT, after=[
            ("mock/row11__1440x900.png", PNG), ("mock/row10__1440x900.png", PNG), ("mock/row2__1440x900.png", PNG),
            ("mock/row99__1440x900.png", png(5, 5, b"x")), ("mock/bad.png", b"not an image"), ("mock/notes.png", png(5, 5, b"n"))])
        self.assertEqual((out["mockCount"], out["skipped"]), (5, 1))
        self.assertEqual(re.findall(r'class="card row" id="(row-\d+)"', text), ["row-1", "row-3", "row-10", "row-11"])
        unmatched = text.split('id="unmatched-mock"', 1)[1].split("</section>", 1)[0]
        self.assertIn("Unmatched mock screenshots (3)", unmatched)
        self.assertIn("05-verify/shots/mock/row2__1440x900.png", unmatched)  # MOCK_SHOT_REPORT has no row 2
        self.assertIn("05-verify/shots/mock/row99__1440x900.png", unmatched)
        self.assertIn("05-verify/shots/mock/notes.png", unmatched)
        self.assertNotIn("row10__", unmatched)
        self.assertIn('href="#unmatched-mock"', nav(text))

    def test_nested_below_mock_still_listed_as_other(self):
        out, text = self.render_run(MOCK_SHOT_REPORT, after=[("mock/row10__1440x900.png", PNG), ("mock/full/row10__1440x900.png", PNG)],
                                    mock_after=[("full/row10__1440x900.png", PNG)])
        self.assertEqual(out["mockCount"], 1)
        self.assertIn("Other files (not compared): 2", text)
        self.assertIn("05-verify/shots/mock/full/row10__1440x900.png", text)
        self.assertIn("05-verify/shots/mock/after/full/row10__1440x900.png", text)

    def test_mock_shots_without_a_matching_row_are_unmatched_not_dropped(self):
        out, text = self.render_run(REPORT, after=[("mock/row10__1440x900.png", PNG)])
        self.assertEqual(out["mockCount"], 1)
        self.assertIn("Unmatched mock screenshots (1)", text)
        self.assertIn("05-verify/shots/mock/row10__1440x900.png", text)
        self.assertNotIn("Other files (not compared)", text)

    def test_mock_framing_mismatch_is_flagged(self):
        out, text = self.render_run(REPORT, mock_before=[("row1__1440x900.png", png(1440, 900, b"b"))],
                                    mock_after=[("row1__1440x900.png", png(1440, 3000, b"a"))])
        self.assertEqual(out["framingMismatch"], ["mock/row1__1440x900"])
        self.assertIn("Framing differs: before 1440x900, after 1440x3000 (Row 1).", card(text, 1))

    def test_mock_duplicate_selector_files_go_to_other(self):
        out, text = self.render_run(REPORT, mock_after=[("row1__1440x900.png", png(5, 5, b"a")), ("row1__1440x900__sel-x.png", png(5, 5, b"s"))])
        self.assertEqual(out["mockCount"], 1)
        self.assertIn("05-verify/shots/mock/after/row1__1440x900__sel-x.png", text.split("Other files (not compared): 1", 1)[1])

    def test_primary_table_strict_pass_ignores_pass_mock(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, counts = evidence_html.parse_checklist(write_report(tmp, PRIMARY_STRAY_MOCK_REPORT))
        self.assertEqual(counts, {"pass": 1, "fail": 0, "notVerified": 1})
        self.assertEqual([r["status"] for r in rows], ["PASS", "PASS (mock)", "NOT VERIFIED"])
        self.assertEqual(evidence_html.count_mock_data(rows), {"passMockData": 0, "failMockData": 0})

    def test_mock_pass_distinct_badges(self):
        out, text = self.render_run(MOCK_REPORT)
        self.assertIn('<td class="s PASS-MOCK">PASS (mock)</td>', text)
        self.assertIn('<td class="s FAIL-MOCK">FAIL (mock)</td>', text)
        self.assertIn('<td class="s PASS">PASS</td>', text)
        self.assertIn(".PASS-MOCK{", text)
        self.assertEqual(out["checklist"]["pass"], 1)
        self.assertEqual(out["checklist"]["laterPasses"][0]["pass"], 1)
        self.assertEqual(out["checklist"]["laterPasses"][0]["fail"], 1)
        self.assertEqual(out["checklist"]["passMockData"], 0)


def mocked_report(live, mocked, nv, fail_md=0, result=None):
    rows = [(i, "PASS", f"live task {i}") for i in range(1, live + 1)]
    rows += [(live + i, "PASS (mocked data)", f"mocked task {live + i}") for i in range(1, mocked + 1)]
    n = live + mocked
    rows += [(n + i, "FAIL (mocked data)", f"failing mocked task {n + i}") for i in range(1, fail_md + 1)]
    n += fail_md
    rows += [(n + i, "NOT VERIFIED", f"open task {n + i}") for i in range(1, nv + 1)]
    return table_report(rows, result or "")


class MockedDataStatus(unittest.TestCase):
    def render_run(self, report, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, report=report, **kw)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0)
            return out, Path(out["html"]).read_text()

    def test_pass_mocked_data_counts_as_verified(self):
        out, text = self.render_run(mocked_report(5, 5, 1), mock_after=[("row6__1440x900.png", PNG)])
        self.assertIn("10 of 11 verified (5 live, 5 mocked data), 0 failed, 1 not verified.", text)
        self.assertEqual(text.count("10 of 11 verified"), 1)
        ck = out["checklist"]
        self.assertEqual((ck["pass"], ck["fail"], ck["notVerified"]), (5, 0, 1))
        self.assertEqual((ck["passMockData"], ck["failMockData"], ck["verified"], ck["failed"]), (5, 0, 10, 0))
        self.assertFalse(ck["disagree"])

    def test_mocked_data_badge_is_distinct_and_row_is_verified_proof(self):
        out, text = self.render_run(mocked_report(1, 1, 1), mock_before=[("row2__1440x900.png", PNG)],
                                    mock_after=[("row2__1440x900.png", png(5, 5, b"a"))])
        c = card(text, 2)
        self.assertIn('<span class="badge PASS-MD" title="PASS (mocked data)">PASS · mocked data</span>', c)
        self.assertIn('data-cats="verified mocked kind-change"', c)
        self.assertIn("Proof uses mocked data on the real app code", c)
        self.assertIn("Mocked data (real app code)", c)
        self.assertIn(">PASS · mocked data</span>", re.search(r'<a class="navitem" href="#row-2".*?</a>', nav(text), re.S).group(0))
        self.assertIn('data-filter="verified">Verified (2)</button>', text)
        self.assertIn('data-filter="mocked">Mocked data (1)</button>', text)
        self.assertIn('data-filter="issues">Issues / Not verified (1)</button>', text)
        self.assertIn(".PASS-MD{", text)
        self.assertIn('<td class="s PASS-MD">PASS (mocked data)</td>', text)

    def test_fail_mocked_data_counts_as_failed(self):
        out, text = self.render_run(mocked_report(2, 1, 1, fail_md=1))
        self.assertIn("3 of 5 verified (2 live, 1 mocked data), 1 failed, 1 not verified.", text)
        ck = out["checklist"]
        self.assertEqual((ck["fail"], ck["failMockData"], ck["failed"], ck["verified"]), (0, 1, 1, 3))
        self.assertIn('data-cats="issues mocked kind-change"', card(text, 4))
        self.assertIn(">FAIL · mocked data</span>", card(text, 4))

    def test_legacy_count_line_without_mocked_data(self):
        out, text = self.render_run(REPORT)
        self.assertIn("2 of 4 passed, 1 failed, 1 not verified.", text)
        self.assertNotIn("4 verified (", text)
        self.assertEqual((out["checklist"]["verified"], out["checklist"]["failed"]), (2, 1))

    def test_result_line_with_mocked_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = write_report(tmp, "- result: 5 PASS, 5 PASS (mocked data), 1 FAIL (mocked data), 1 NOT VERIFIED\n")
            self.assertEqual(evidence_html.parse_result_line(p),
                             {"pass": 5, "fail": 0, "notVerified": 1, "passMock": 0, "failMock": 0,
                              "passMockData": 5, "failMockData": 1})
            # Legacy lines are read as before.
            p = write_report(tmp, "- result: 5 PASS, 0 FAIL, 6 NOT VERIFIED. Mock pass below: 5 PASS (mock), 0 FAIL\n")
            self.assertEqual(evidence_html.parse_result_line(p)["passMock"], 5)
            self.assertEqual(evidence_html.parse_result_line(p)["passMockData"], 0)

    def test_result_line_agrees_and_disagrees(self):
        result = "- result: 1 PASS, 1 PASS (mocked data), 0 FAIL, 1 NOT VERIFIED"
        out, text = self.render_run(mocked_report(1, 1, 1, result=result))
        self.assertFalse(out["checklist"]["disagree"])
        self.assertNotIn("The report's result line says", text)
        out, text = self.render_run(mocked_report(1, 1, 1, result="- result: 2 PASS, 0 FAIL, 1 NOT VERIFIED"))
        self.assertTrue(out["checklist"]["disagree"])
        self.assertIn("The report's result line says 2 PASS, 0 FAIL, 1 NOT VERIFIED; the table rows count "
                      "1 PASS, 0 FAIL, 1 NOT VERIFIED, 1 PASS (mocked data), 0 FAIL (mocked data).", text)

    def test_mocked_data_in_a_mock_pass_table_folds_into_its_counts(self):
        report = MOCK_REPORT.replace("| 2 | change | B | screenshot 1440 | PASS (mock)", "| 2 | change | B | screenshot 1440 | PASS (mocked data)")
        with tempfile.TemporaryDirectory() as tmp:
            p = write_report(tmp, report)
            rows, counts = evidence_html.parse_checklist(p)
            later = evidence_html.report_summary(p)["laterPasses"][0]
        self.assertEqual(counts, {"pass": 1, "fail": 0, "notVerified": 2})
        self.assertEqual((later["pass"], later["fail"]), (1, 1))


class UiUxImprovements(unittest.TestCase):
    def render_run(self, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, **kw)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0)
            return out, Path(out["html"]).read_text()

    def test_verification_notes_collapsed_by_default(self):
        _, text = self.render_run(
            report=REPORT,
            baseline=[("row1__1440x900.png", png(1440, 900, b"b1"))],
            after=[("row1__1440x900.png", png(1440, 900, b"a1"))],
        )
        self.assertIn('<details class="notes">', text)
        self.assertNotIn('<details class="notes" open>', text)
        self.assertIn('data-notes="toggle"', text)

    def test_structured_evidence_splits_tags_and_escapes_html(self):
        dense = (
            "`shots/row1__1440x900.png` (annotations applied: true), `measure.js` `overflowPx: 0`. "
            "At 1440, differs from baseline `03b-baseline/shots/row1__1440x900.png`: `<script>x</script>` dimmed. "
            "Ticket image `image-20261210-115733.png` compared; missing CMS data for 4 trims."
        )
        report = "# ABC-1 verify\n\n" + HEADER + f"| 1 | Cards align | screenshot 1440 | PASS | {dense} |\n"
        _, text = self.render_run(
            report=report,
            baseline=[("row1__1440x900.png", png(1440, 900, b"b1"))],
            after=[("row1__1440x900.png", png(1440, 900, b"a1"))],
        )
        c1 = card(text, 1)
        self.assertIn('<ul class="ev-list">', c1)
        self.assertIn('<span class="ev-tag ev-tag-shots">Shots</span>', c1)
        self.assertIn('<span class="ev-tag ev-tag-baseline">Baseline</span>', c1)
        self.assertIn('<span class="ev-tag ev-tag-ticket">Ticket</span>', c1)
        self.assertIn('<span class="ev-tag ev-tag-caveat">Caveat</span>', c1)
        self.assertIn('<code class="ev-code">shots/row1__1440x900.png</code>', c1)
        self.assertIn('<code class="ev-code">&lt;script&gt;x&lt;/script&gt;</code>', c1)
        self.assertNotIn("<script>x</script>", c1)
        self.assertIn('<span class="notes-meta">4 points</span>', c1)

    def test_compact_image_controls_lightbox_preview_and_sidebar_search(self):
        _, text = self.render_run(
            report=REPORT,
            baseline=[("row1__1440x900.png", png(1440, 900, b"b1"))],
            after=[("row1__1440x900.png", png(1440, 900, b"a1"))],
        )
        self.assertIn('class="shot-wrap"', text)
        self.assertIn('data-imgmode="compact"', text)
        self.assertIn('data-imgmode="full"', text)
        self.assertIn('data-preview="1"', text)
        self.assertIn('data-lb="sbs"', text)
        self.assertIn('data-lb="zin"', text)
        self.assertIn('data-lb="zout"', text)
        self.assertIn('id="row-search"', text)
        self.assertIn('class="prog"', text)
        self.assertIn('id="btt"', text)
        script = re.search(r"<script>.*?</script>", text, re.S).group(0)
        self.assertNotIn("innerHTML", script)

    def test_cross_references_link_shots_tickets_and_rows_bidirectionally(self):
        report = (
            "# ABC-1 verify\n\n" + HEADER
            + "| 1 | First check | screenshot 1440 | PASS | `shots/row1__1440x900.png` matches `ref-bug.png` and baseline `03b-baseline/shots/row1__1440x900.png`. |\n"
            + "| 2 | Second check | screenshot 1440 | PASS | See row 1 and `shots/row1__1440x900.png` for the same fix. |\n"
        )
        _, text = self.render_run(
            report=report,
            before=[("ref-bug.png", png(800, 600, b"t1"))],
            baseline=[("row1__1440x900.png", png(1440, 900, b"b1"))],
            after=[
                ("row1__1440x900.png", png(1440, 900, b"a1")),
                ("row2__1440x900.png", png(1440, 900, b"a2")),
            ],
        )
        c1, c2 = card(text, 1), card(text, 2)
        # Inline clickable shot, ticket, and row references
        self.assertIn('class="xref xref-shot" data-open-shot="', c1)
        self.assertIn('class="xref xref-ticket" data-open-ticket="', c1)
        self.assertIn('data-jump-row="row-1"', c2)
        # Bidirectional cross-reference strips
        self.assertIn('class="xrefs-bar"', c1)
        self.assertIn('← Row 2', c1)
        self.assertIn('ref-bug.png', c1)
        self.assertIn('→ Row 1', c2)
        # Clickable checklist table rows
        self.assertIn('class="tbl-jump" data-jump-row="row-1"', text)

    def test_inline_curtain_and_visual_diff_studio_controls(self):
        _, text = self.render_run(
            report=REPORT,
            before=[("ref-bug.png", png(800, 600, b"t1"))],
            baseline=[("row1__1440x900.png", png(1440, 900, b"b1"))],
            after=[("row1__1440x900.png", png(1440, 900, b"a1"))],
        )
        c1 = card(text, 1)
        # Inline curtain mode with zero extra <img> tags
        self.assertIn('data-mode="curtain"', c1)
        self.assertIn('class="curtain-range"', c1)
        # Visual Diff Studio 5 modes & canvas pixel diff engine
        for m in ("sbs", "curtain", "onion", "diff", "single"):
            self.assertIn(f'data-lbmode="{m}"', text)
        self.assertIn('id="lbdiffcanvas"', text)
        self.assertIn('id="lbdiffstat"', text)
        self.assertIn('id="lbthreshrange"', text)
        self.assertIn('id="lbticketsel"', text)
        self.assertIn('id="lbstrip"', text)
        self.assertIn('data-lb="xhair"', text)
        self.assertIn('data-lb="pix"', text)
        self.assertIn('data-lb="matte"', text)

    def test_workbench_toolbar_triage_theme_and_shortcuts(self):
        _, text = self.render_run(
            report=REPORT,
            baseline=[
                ("row1__1440x900.png", png(1440, 900, b"b1")),
                ("row1__375x812.png", png(375, 812, b"b2")),
            ],
            after=[
                ("row1__1440x900.png", png(1440, 900, b"a1")),
                ("row1__375x812.png", png(375, 812, b"a2")),
            ],
        )
        self.assertIn('data-global-vp="1440x900"', text)
        self.assertIn('data-global-mode="curtain"', text)
        self.assertIn('data-triage="ok"', text)
        self.assertIn('data-triage="flag"', text)
        self.assertIn('id="export-review"', text)
        self.assertIn('id="theme-toggle"', text)
        self.assertIn('id="kbd-modal"', text)
        self.assertIn('id="toast"', text)

    def test_mock_pass_clarity_across_header_sidebar_and_cards(self):
        report = (
            "version: 1\n\n# OND-102 verify\n\n"
            "- result: 0 PASS, 0 FAIL, 2 NOT VERIFIED. Mock pass below: 1 PASS (mock), 0 FAIL\n\n"
            "| # | Kind | Line | Check | Result | Verified at | Evidence |\n"
            "|---|------|------|-------|--------|-------------|----------|\n"
            "| 1 | change | Hero banner flush | not checkable locally | NOT VERIFIED | v1 | harness only |\n"
            "| 2 | keep | Desktop layout | not checkable locally | NOT VERIFIED | v1 | no harness |\n\n"
            "## Mock pass (temporary harness, removed)\n\n"
            "| # | Kind | Line | Check | Result | Verified at | Evidence |\n"
            "|---|------|------|-------|--------|-------------|----------|\n"
            "| 1 | change | Hero banner flush | harness 375 | PASS (mock) | v1 | shots/mock/after/row1__375x812.png |\n"
        )
        _, text = self.render_run(
            report=report,
            mock_before=[("row1__375x812.png", png(375, 812, b"mb"))],
            mock_after=[("row1__375x812.png", png(375, 812, b"ma"))],
        )
        # Header banner & KPI clearly distinguish mock pass from normal live check
        self.assertIn("Mock pass only — normal live check did not pass", text)
        self.assertIn("Mock pass</button>", text)
        # Sidebar nav shows both live NOT VERIFIED and PASS (MOCK) with plain-language subline
        self.assertIn('data-mock="only"', text)
        self.assertIn("Live not verified · mock pass only", text)
        # Card callout & source banner distinguish isolated mock harness from real live check
        c1 = card(text, 1)
        self.assertIn("Mock pass only — normal live check did not pass (NOT VERIFIED).", c1)
        self.assertIn("Isolated mock harness (not the live page)", c1)
        self.assertIn('<div class="cmp" data-mode="curtain">', c1)



