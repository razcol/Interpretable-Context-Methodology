"""Tests for evidence_html.py. Run: python3 -m pytest workspaces/ticket-execution/tools/test_evidence_html.py"""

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


def make_run(tmp, before=(), after=(), report=None, baseline=(), extra=()):
    run = Path(tmp, "runs", "ABC-1")
    for name, data in extra:  # files anywhere in the run folder, for example 05-verify/raw/row1__1440x900__tight.png
        p = run / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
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


class BaselineCli(unittest.TestCase):
    def render_run(self, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, **kw)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0)
            return out, Path(out["html"]).read_text()

    def test_filename_matched_pairing(self):
        out, text = self.render_run(baseline=[("row1__1440x900.png", png(1440, 900, b"b1")), ("row2__375x812.png", png(375, 812, b"b2"))],
                                    after=[("row1__1440x900.png", png(1440, 900, b"a1")), ("ROW2__375x812.png", png(375, 812, b"a2"))])
        self.assertIn("<h2>Before vs. After</h2>", text)
        self.assertNotIn("<h2>Screenshots</h2>", text)
        self.assertEqual(re.findall(r"<h3>([^<]*)</h3>", text), ["Row 1 · 1440x900", "Row 2 · 375x812"])
        self.assertEqual(text.count("Before <span>"), 2)
        self.assertEqual(text.count("After <span>"), 2)
        self.assertNotIn("No after-shot", text)
        self.assertNotIn("After only", text)
        self.assertNotIn("Framing differs", text)
        self.assertEqual(out["framingMismatch"], [])
        # Before sits left of After inside each card.
        card = text.split("Row 1 · 1440x900", 1)[1].split("</section>", 1)[0]
        self.assertLess(card.index("Before <span>"), card.index("After <span>"))
        self.assertIn("1440x900</span>", card)
        self.assertIn("Baseline screenshots: 2", text)
        self.assertIn("Verified screenshots: 2", text)
        self.assertIn("Ticket images: 0", text)
        self.assertNotIn("Ticket Reference", text)

    def test_card_heading_has_status_and_checklist_line(self):
        out, text = self.render_run(report=REPORT,
                                    baseline=[("row1__1440x900.png", png(10, 10, b"b1")), ("row2__1440x900.png", png(10, 10, b"b2"))],
                                    after=[("row1__1440x900.png", png(10, 10, b"a1")), ("row2__1440x900.png", png(10, 10, b"a2"))])
        heads = re.findall(r"<h3>(.*?)</h3>", text)
        self.assertEqual(heads[0], 'Row 1 · 1440x900 · <span class="PASS">PASS</span> · Hero title shows')
        self.assertEqual(heads[1], 'Row 2 · 1440x900 · <span class="FAIL">FAIL</span> · Button &lt;b&gt;links&lt;/b&gt;')
        self.assertNotIn("<b>links</b>", text)
        # The checklist count leads the page, above the cards.
        self.assertLess(text.index("2 of 4 passed, 1 failed, 1 not verified."), text.index("<h2>Before vs. After</h2>"))
        self.assertEqual(text.count("2 of 4 passed"), 1)

    def test_scoped_shot_pairs_and_full_page_is_not_compared(self):
        """OND-56: shots/full/row1 sorts first and used to take the pair."""
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(1440, 1418, b"b"))],
            after=[("row1__1440x900.png", png(1440, 1418, b"scoped")), ("full/row1__1440x900.png", png(1440, 14407, b"full"))])
        self.assertEqual(out["framingMismatch"], [])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        self.assertEqual(text.count("<img "), 2)
        self.assertEqual(len(re.findall(r"<h3>", text)), 1)
        card = text.split("<h3>", 1)[1].split("</section>", 1)[0]
        self.assertIn("03b-baseline/shots/row1__1440x900.png", card)
        self.assertIn("05-verify/shots/row1__1440x900.png", card)
        self.assertNotIn("full/", card)
        self.assertNotIn("After only", text)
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
        self.assertEqual(re.findall(r"<h3>([^<]*)</h3>", text), ["Row 1 · 1440x900"])
        self.assertEqual(text.count("<img "), 2)
        self.assertNotIn("After only", text)
        self.assertNotIn("No after-shot", text)
        self.assertIn("Other files (not compared): 1", text)

    def test_raw_tight_twins_ignored_and_reviewer_shots_paired(self):
        """W8: shots/ holds the reviewer image, raw/ the tight twin; only the reviewer images are paired and embedded."""
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(520, 180, b"b"))],
            after=[("row1__1440x900.png", png(520, 180, b"a"))],
            extra=[("03b-baseline/raw/row1__1440x900__tight.png", png(40, 24, b"bt")), ("05-verify/raw/row1__1440x900__tight.png", png(40, 24, b"at"))])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        self.assertEqual(out["framingMismatch"], [])
        self.assertEqual(text.count("<img "), 2)
        self.assertNotIn("__tight", "".join(re.findall(r"<img [^>]*>", text)))
        self.assertNotIn("Framing differs", text)
        self.assertNotIn("raw/", text)

    def test_tight_twin_accidentally_in_shots_goes_to_other_files(self):
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(520, 180, b"b"))],
            after=[("row1__1440x900.png", png(520, 180, b"a")), ("row1__1440x900__tight.png", png(40, 24, b"t"))])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        self.assertEqual(out["framingMismatch"], [])
        self.assertEqual(text.count("<img "), 2)
        other = text.split("Other files (not compared): 1", 1)[1].split("</details>", 1)[0]
        self.assertIn("05-verify/shots/row1__1440x900__tight.png", other)

    def test_canonical_stem_wins_over_sel_suffix_no_sort_accident(self):
        """A __sel-a duplicate sorts before nothing, but must never be paired instead of (or besides) the canonical file."""
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(400, 200, b"b"))],
            after=[("row1__1440x900.png", png(400, 200, b"a")), ("row1__1440x900__sel-a.png", png(100, 50, b"s"))])
        self.assertEqual(out["framingMismatch"], [])
        self.assertEqual((out["baselineCount"], out["afterCount"]), (1, 1))
        self.assertEqual(len(re.findall(r"<h3>", text)), 1)
        self.assertEqual(text.count("<img "), 2)
        other = text.split("Other files (not compared): 1", 1)[1].split("</details>", 1)[0]
        self.assertIn("05-verify/shots/row1__1440x900__sel-a.png", other)
        # Direct callers of pair_by_stem get the same preference.
        pairs = evidence_html.pair_by_stem([Path("row1__1440x900.png")], [Path("row1__1440x900__sel-a.png"), Path("row1__1440x900.png")])
        self.assertEqual(pairs[0][2].name, "row1__1440x900.png")

    def test_framing_mismatch_is_flagged(self):
        out, text = self.render_run(
            baseline=[("row1__1440x900.png", png(1440, 1418, b"b")), ("row3__375x812.png", png(375, 1060, b"b3"))],
            after=[("row1__1440x900.png", png(1440, 14407, b"a")), ("row3__375x812.png", png(375, 1060, b"a3"))])
        self.assertEqual(out["framingMismatch"], ["row1__1440x900"])
        self.assertEqual(text.count("Framing differs"), 1)
        self.assertIn("Framing differs: before 1440x1418, after 1440x14407 (Row 1).", text)

    def test_unmatched_shots(self):
        out, text = self.render_run(report=REPORT,
                                    baseline=[("row1__1440x900.png", png(5, 5, b"b1")), ("row2__1440x900.png", png(5, 5, b"b2")),
                                              ("row7__1440x900.png", png(5, 5, b"b7"))],
                                    after=[("row1__1440x900.png", png(5, 5, b"a1")), ("row3-open__375x812.png", png(5, 5, b"a3")),
                                           ("row1__1920x1080.png", png(5, 5, b"a1w"))])
        self.assertEqual(len(re.findall(r"<h3>Row ", text)), 1)
        gone = text.split("<h3>No after-shot</h3>", 1)[1].split("</section>", 1)[0]
        self.assertIn("03b-baseline/shots/row2__1440x900.png (row 2 is in the verify table but has no verified shot)", gone)
        self.assertIn("03b-baseline/shots/row7__1440x900.png (row 7 is not in the verify table)", gone)
        extra = text.split("<h3>After only (no matching Before)</h3>", 1)[1].split("</section>", 1)[0]
        self.assertIn("After only · Row 1 <span>", extra)
        self.assertIn("After only · Row 3 (open) <span>", extra)
        self.assertNotIn("Before only", text)
        self.assertNotIn("Ticket vs verified", text)

    def test_identical_baselines_show_once(self):
        same = png(1440, 900, b"same")
        out, text = self.render_run(
            report=REPORT, baseline=[("row1__1440x900.png", same), ("row2__1440x900.png", same), ("row4__1440x900.png", same)],
            after=[("row1__1440x900.png", png(1440, 900, b"a1")), ("row2__1440x900.png", png(1440, 900, b"a2"))])
        self.assertEqual(text.count("<img "), 3)  # one Before, two Afters
        self.assertEqual(text.count("Before <span>"), 1)
        self.assertEqual(len(re.findall(r"<h3>Row", text)), 1)
        self.assertIn("<h3>Row 1, Row 2 · 1440x900 · same Before file</h3>", text)
        self.assertIn("After · Row 1", text)
        self.assertIn("After · Row 2", text)
        self.assertIn("(row 4 is in the verify table but has no verified shot; same file as 03b-baseline/shots/row1__1440x900.png)", text)

    def test_identical_before_and_after_show_once(self):
        same = png(100, 100, b"s")
        out, text = self.render_run(baseline=[("row1__1440x900.png", same), ("row2__1440x900.png", same)],
                                    after=[("row1__1440x900.png", same), ("row2__1440x900.png", same)])
        self.assertEqual(text.count("<img "), 2)
        self.assertIn("Row 1, Row 2", text)

    def test_natural_row_and_width_order(self):
        names = ["row10__375x812.png", "row2__1440x900.png", "row2__375x812.png", "row1__1440x900.png"]
        out, text = self.render_run(baseline=[(n, png(5, 5, n.encode())) for n in names],
                                    after=[(n, png(5, 5, b"a" + n.encode())) for n in names])
        self.assertEqual(re.findall(r"<h3>([^<]*)</h3>", text),
                         ["Row 1 · 1440x900", "Row 2 · 375x812", "Row 2 · 1440x900", "Row 10 · 375x812"])

    def test_ticket_reference_is_collapsed(self):
        out, text = self.render_run(before=[("ticket.png", PNG)], baseline=[("row1__1440x900.png", PNG)],
                                    after=[("row1__1440x900.png", png(5, 5, b"a"))])
        self.assertIn("<h2>Before vs. After</h2>", text)
        self.assertLess(text.index("<h2>Before vs. After</h2>"), text.index("<details><summary>Ticket Reference (1 images)"))
        self.assertLess(text.index("<h2>Checklist</h2>"), text.index("Ticket Reference"))
        ref = text.split("<summary>Ticket Reference", 1)[1].split("</details>", 1)[0]
        self.assertIn("ticket.png", ref)
        self.assertNotIn("row1__1440x900.png", ref)
        self.assertIn("Ticket images: 1", text)
        self.assertEqual((out["beforeCount"], out["afterCount"], out["baselineCount"]), (1, 1, 1))

    def test_report_is_collapsed(self):
        out, text = self.render_run(report=REPORT, baseline=[("row1__1440x900.png", PNG)])
        self.assertIn("<details><summary>verify-report.md</summary>", text)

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
        self.assertEqual(text.count("<img "), 2)

    def test_other_files_escaped_and_capped(self):
        names = [f"full/row{i}__1440x900.png" for i in range(70)] + ["full/<b>.png"]
        out, text = self.render_run(baseline=[("row1__1440x900.png", PNG)], after=[(n, PNG) for n in names])
        self.assertIn("Other files (not compared): 71", text)
        self.assertIn("and 11 more", text)
        self.assertNotIn("<b>", text)

    def test_baseline_only_run(self):
        out, text = self.render_run(baseline=[("row1__1440x900.png", PNG)])
        self.assertIn("No after-shot", text)
        self.assertIn("03b-baseline/shots/row1__1440x900.png", text)
        self.assertEqual((out["beforeCount"], out["afterCount"], out["baselineCount"]), (0, 0, 1))
        self.assertIn("Content-Security-Policy", text)
        self.assertNotIn("<script", text)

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
    """W7: shots/mock images are embedded in the mock pass, with PASS (mock) and FAIL (mock) badges of their own."""

    def render_run(self, report=MOCK_REPORT, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            run = make_run(tmp, report=report, **kw)
            code, out = run_main([str(run)])
            self.assertEqual(code, 0)
            return out, Path(out["html"]).read_text()

    def test_mock_shots_embedded_and_not_in_other(self):
        shot = png(1440, 900, b"mock10")
        out, text = self.render_run(MOCK_SHOT_REPORT, after=[("row1__1440x900.png", PNG), ("mock/row10__1440x900.png", shot),
                                                              ("mock/row11__375x812.png", png(375, 812, b"m11"))])
        self.assertEqual(out["mockCount"], 2)
        self.assertEqual(out["afterCount"], 1)
        self.assertIn("data:image/png;base64," + base64.b64encode(shot).decode(), text)
        mock_part = text.split("Mock pass (temporary override", 1)[1]
        self.assertIn("Mock screenshots (2)", mock_part)
        self.assertIn("05-verify/shots/mock/row10__1440x900.png", mock_part)
        self.assertIn('<span class="PASS-MOCK">PASS (mock)</span> <span>1440x900</span>', mock_part)
        self.assertIn('<span class="FAIL-MOCK">FAIL (mock)</span> <span>375x812</span>', mock_part)
        self.assertNotIn("Other files (not compared)", text)
        self.assertEqual(text.count("<img "), 3)

    def test_mock_shot_order_and_skipped(self):
        out, text = self.render_run(MOCK_SHOT_REPORT, after=[
            ("mock/row11__1440x900.png", PNG), ("mock/row10__1440x900.png", PNG), ("mock/row2__1440x900.png", PNG),
            ("mock/bad.png", b"not an image")])
        self.assertEqual((out["mockCount"], out["skipped"]), (3, 1))
        names = re.findall(r"05-verify/shots/mock/(row\d+)__", text)
        self.assertEqual(names, ["row2", "row10", "row11"])
        self.assertIn("no mock row", text)

    def test_nested_below_mock_still_listed_as_other(self):
        out, text = self.render_run(MOCK_SHOT_REPORT, after=[("mock/row10__1440x900.png", PNG), ("mock/full/row10__1440x900.png", PNG)])
        self.assertEqual(out["mockCount"], 1)
        self.assertIn("Other files (not compared): 1", text)
        self.assertIn("05-verify/shots/mock/full/row10__1440x900.png", text)

    def test_mock_shots_without_mock_table_still_shown(self):
        out, text = self.render_run(REPORT, after=[("mock/row10__1440x900.png", PNG)])
        self.assertEqual(out["mockCount"], 1)
        self.assertIn("Mock pass screenshots", text)
        self.assertNotIn("Other files (not compared)", text)

    def test_primary_table_strict_pass_ignores_pass_mock(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, counts = evidence_html.parse_checklist(write_report(tmp, PRIMARY_STRAY_MOCK_REPORT))
        self.assertEqual(counts, {"pass": 1, "fail": 0, "notVerified": 1})
        self.assertEqual([r["status"] for r in rows], ["PASS", "PASS (mock)", "NOT VERIFIED"])

    def test_mock_pass_distinct_badges(self):
        out, text = self.render_run(MOCK_REPORT)
        self.assertIn('<td class="s PASS-MOCK">PASS (mock)</td>', text)
        self.assertIn('<td class="s FAIL-MOCK">FAIL (mock)</td>', text)
        self.assertIn('<td class="s PASS">PASS</td>', text)
        self.assertIn(".PASS-MOCK{", text)
        self.assertEqual(out["checklist"]["pass"], 1)
        self.assertEqual(out["checklist"]["laterPasses"][0]["pass"], 1)
        self.assertEqual(out["checklist"]["laterPasses"][0]["fail"], 1)


if __name__ == "__main__":
    unittest.main()
