#!/usr/bin/env python3
"""Bundle a run's ticket images and verification screenshots into one self-contained HTML proof page.

Usage:
  evidence_html.py <runs>/<RUN> [--out <path>] [--key <KEY>]

Reads from the run folder:
  01-intake/attachments/*     ticket images (also images directly in 01-intake/)
  03b-baseline/shots/         live Before (Baseline) screenshots, when present
  03b-baseline/shots/mock/    Mock Before screenshots (mocked data on the base code), when present
  05-verify/shots/            live verified screenshots, the Annotated After (png, jpg, jpeg, webp, gif)
  05-verify/shots/mock/before/  Mock Before (mocked data on the base code)      } paired layout
  05-verify/shots/mock/after/   Mock After (mocked data on the fixed code)      } (new standard)
  05-verify/shots/mock/*.png    legacy flat layout: Mock After only (older runs)
  05-verify/verify-report.md  checklist rows (PASS, PASS (mocked data), FAIL, NOT VERIFIED), when present

Only the files directly in those shots folders are evidence. A subfolder (for example
shots/full/) is never paired or embedded; its images are listed by path in one collapsed
"Other files (not compared)" block. Stage 05 keeps raw and full-page captures in 05-verify/raw/.

Two-image contract (browser-cdp context framing): shots/row<N>__<W>x<H>.png is the
reviewer image (context clip, annotated in stage 05) and the only file that is paired
and embedded. raw/row<N>__<W>x<H>__tight.png is the tight unannotated measured twin; the
raw/ folders are never scanned, and a __tight, __full or __measure file that lands in a
shots folder does not match the shot name, so it is listed under "Other files" and never
paired. When one side has two files for the same row, width and variant, the canonical
name row<N>__<W>x<H>.png is the evidence and the __sel-<slug> duplicate goes to "Other
files", so file name order never decides a pair.

The page (one offline file, scripts allowed only inline):
  - a sticky sidebar lists every checklist row (number, full task text, status badge) with a
    #row-<N> jump link, filter pills (All, Verified, Mocked data, Issues / Not verified,
    plus Keep / Change when the table has a Kind column) and links to the sections below
  - one card per checklist row (id="row-<N>"), never per shared image: the full task text, the
    status badge, the verification notes, and the row's Before vs. After
  - per row, viewport tabs (1920x1080, 1440x900, 375x812, ..., All widths) inside the one card
  - per Before/After pair: Side-by-side or Flip Before<->After (blink compare at the same place);
    click any image for a lightbox (Prev/Next, Before<->After swap, Esc or click outside closes)
  - a row with mock shots shows "Mocked data (real app code)" Before/After as the primary view
    and the live shots as a second "Live data" tab in the same card
  - Mock shots whose row number is in no checklist row go to one "Unmatched mock screenshots" card
  - the full verify report, the ticket images and "Other files" sit in collapsed blocks at the bottom

Shot names: row<N>[-<variant>]__<W>x<H>.<ext> (case-insensitive, for example row1__1440x900.png).
Pairs match on that stem. When the two sizes of a pair differ, the card says "Framing differs"
and the stem goes into "framingMismatch". Files with identical bytes are embedded once and
reused (a small script copies the image source), so a Before shared by several rows costs nothing.

Without baseline and without mock shots (older runs) the page keeps the row cards (notes only)
and pairs the Nth ticket image with the Nth verified screenshot (ticket vs verified).

Checklist counts come only from markdown tables whose header has a "#" and a "Result"
column, by the first status word of the Result cell; list items and prose never count.
Tables before the first heading that contains "supplementary", "mock" or "pass 2" are the
primary pass; each such heading starts a later pass with its own counts.
  - PASS / FAIL / NOT VERIFIED count as before.
  - PASS (mocked data) / FAIL (mocked data) in the primary table are real-code proof on
    synthetic data: PASS (mocked data) counts as verified ("10 of 11 verified (5 live,
    5 mocked data), 0 failed, 1 not verified."), keeps its own badge, and is tracked in
    passMockData / failMockData so nothing is hidden. FAIL (mocked data) counts as failed.
  - Legacy PASS (mock) / FAIL (mock) count only in a later pass whose heading contains
    "mock pass" (the page shows its own "Mock pass:" line); a stray one in the primary table
    is shown with its own badge and is never counted as PASS or FAIL.
The report's first "- result:" line is parsed too, and the page says so when it disagrees.

Only real images are embedded: the extension must be an image type, the first bytes
must match that type, the file must resolve inside the run folder, and it must be
under 15 MB. Anything else is counted under "skipped".

Writes one HTML file (default <runs>/<RUN>/06-handoff/evidence.html). Images are
embedded as base64 data: URIs, so the file needs no server, no network and no
sibling files. The page carries a Content-Security-Policy that allows only data: images,
inline style and inline script, and blocks every external request. On WSL, open it from
Windows through the wslPath below.

Prints one JSON object:
  {"ok": true, "html": "<linux path>", "wslPath": "\\\\wsl.localhost\\<distro>\\<path>",
   "beforeCount": N (ticket images), "afterCount": M (verified evidence shots),
   "baselineCount": B (baseline evidence shots), "mockCount": C (embedded mock images, all layouts),
   "skipped": K,
   "framingMismatch": [stem, ...] (pairs whose Before and After pixel sizes differ; mock stems start "mock/"),
   "checklist": {"pass", "fail", "notVerified" (primary table counts, live PASS and FAIL only),
                 "passMockData", "failMockData" (primary PASS/FAIL (mocked data) rows),
                 "verified" (pass + passMockData), "failed" (fail + failMockData),
                 "reported": {"pass", "fail", "notVerified", "passMock", "failMock",
                              "passMockData", "failMockData"} or null,
                 "laterPasses": [{"heading", "mock", "pass", "fail", "notVerified", "rows"}],
                 "disagree": true when reported differs from the primary counts}}
Exit codes: 0 done, 2 the run folder is missing or the file cannot be written.
"""

import argparse
import base64
import hashlib
import html
import json
import os
import re
import struct
import sys
from datetime import datetime
from pathlib import Path

IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
MAX_IMAGE_BYTES = 15 * 1024 * 1024
STATUS_RE = re.compile(
    r"\b((?:PASS|FAIL)\s*\((?:mocked\s+data|mock)\)|NOT[ _-]VERIFIED\b|PASS(?:ED)?\b|FAIL(?:ED)?\b)", re.I)
CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'"
# screenshot.js --selector appends __sel-<slug>; it is accepted and ignored for pairing.
SHOT_RE = re.compile(r"row(\d+)(?:-([a-z0-9]+(?:[-_][a-z0-9]+)*))?__(\d+)x(\d+)(?:__sel-[a-z0-9-]*)?", re.I)
OTHER_LIMIT = 60


def sniff_mime(head):
    """Image type from the first bytes of a file, or None."""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def is_embeddable(path, root):
    """True for a real image of allowed size that resolves inside the run folder."""
    try:
        real = path.resolve()
        if not real.is_relative_to(root) or not real.is_file():
            return False
        if real.stat().st_size > MAX_IMAGE_BYTES:
            return False
        with real.open("rb") as f:
            head = f.read(16)
    except OSError:
        return False
    return sniff_mime(head) == IMAGE_TYPES.get(path.suffix.lower())


def list_images(folder, root, recursive=False):
    """(images, skipped) for a folder, sorted by name. A missing folder gives ([], 0)."""
    folder = Path(folder)
    if not folder.is_dir():
        return [], 0
    walker = folder.rglob("*") if recursive else folder.iterdir()
    candidates = sorted(p for p in walker if p.suffix.lower() in IMAGE_TYPES and not p.is_dir())
    good = [p for p in candidates if is_embeddable(p, root)]
    return good, len(candidates) - len(good)


def collect_before(run_dir):
    """Ticket images: 01-intake/attachments first, then images directly in 01-intake."""
    intake = Path(run_dir, "01-intake")
    a, sa = list_images(intake / "attachments", run_dir, recursive=True)
    b, sb = list_images(intake, run_dir)
    return a + b, sa + sb


def collect_baseline(run_dir):
    """Before (Baseline) screenshots: the images directly in 03b-baseline/shots (no subfolders)."""
    return list_images(Path(run_dir, "03b-baseline", "shots"), run_dir)


def collect_after(run_dir):
    """Verified screenshots: the images directly in 05-verify/shots (no subfolders)."""
    return list_images(Path(run_dir, "05-verify", "shots"), run_dir)


def mock_dirs(run_dir):
    """The folders whose images are mock shots: (before folders, after folders, the flat legacy folder)."""
    shots = Path(run_dir, "05-verify", "shots", "mock")
    return ([Path(run_dir, "03b-baseline", "shots", "mock"), shots / "before"], [shots / "after"], shots)


def collect_mock_shots(run_dir):
    """(images, skipped) directly in 05-verify/shots/mock/ (the legacy flat layout), sorted by row, variant and size."""
    images, skipped = list_images(Path(run_dir, "05-verify", "shots", "mock"), run_dir)
    return sorted(images, key=lambda p: (stem_key(p.stem), p.name)), skipped


def collect_mock(run_dir):
    """(mock before, mock after, skipped).

    Mock Before: 03b-baseline/shots/mock/ and 05-verify/shots/mock/before/. Mock After:
    05-verify/shots/mock/after/ (paired layout) and the images directly in 05-verify/shots/mock/
    (legacy flat layout, After only). Pairing uses the same row<N>[-variant]__<W>x<H> names as live shots.
    """
    before_dirs, after_dirs, flat = mock_dirs(run_dir)
    before, after, skipped = [], [], 0
    for folder in before_dirs:
        imgs, s = list_images(folder, run_dir)
        before += imgs
        skipped += s
    for folder in after_dirs:
        imgs, s = list_images(folder, run_dir)
        after += imgs
        skipped += s
    imgs, s = list_images(flat, run_dir)
    after += imgs
    skipped += s
    key = lambda p: (stem_key(p.stem), p.name.lower(), str(p))  # noqa: E731
    return sorted(before, key=key), sorted(after, key=key), skipped


def shot_key(path):
    """(row, variant, width, height) from a name like row1__1440x900.png (or row1__1440x900__sel-<slug>.png), or None."""
    m = SHOT_RE.fullmatch(Path(path).stem)
    if not m:
        return None
    return int(m.group(1)), (m.group(2) or "").lower(), int(m.group(3)), int(m.group(4))


def is_canonical_shot(path):
    """True for exactly row<N>[-variant]__<W>x<H> (no __sel-<slug> suffix): the name stage 03b and 05 write with --context."""
    stem = Path(path).stem
    return bool(SHOT_RE.fullmatch(stem)) and "__sel-" not in stem.lower()


def dedupe_side(paths):
    """(kept, extras): one evidence file per row, width and variant on one side.

    The canonical name wins, then the name in lower case; the other files go to extras
    (listed under "Other files"), so no accidental extra pair comes from file name order.
    Files whose name is not a shot name stay in kept untouched.
    """
    groups = {}
    for p in paths:
        if shot_key(p):
            groups.setdefault(pair_key(Path(p).stem), []).append(p)
    best = {k: min(v, key=lambda p: (not is_canonical_shot(p), Path(p).name.lower(), str(p))) for k, v in groups.items()}
    kept, extras = [], []
    for p in paths:
        if shot_key(p) and best[pair_key(Path(p).stem)] is not p:
            extras.append(p)
        else:
            kept.append(p)
    return kept, extras


def rel(path, run_dir):
    """The path relative to the run folder, or as given when it is outside."""
    try:
        return str(Path(path).relative_to(run_dir))
    except ValueError:
        return str(path)


def collect_nested(run_dir):
    """Image paths below the two shots folders (shots/full/ and the like), sorted, run-relative.

    They are listed on the page and never paired or embedded. Images directly in the mock
    folders (05-verify/shots/mock/, mock/before/, mock/after/ and 03b-baseline/shots/mock/)
    are left out: they are embedded as Mock Before and Mock After.
    """
    found = []
    before_dirs, after_dirs, flat = mock_dirs(run_dir)
    mock = set(before_dirs + after_dirs + [flat])
    for sub in (("03b-baseline", "shots"), ("05-verify", "shots")):
        folder = Path(run_dir, *sub)
        if folder.is_dir():
            found += [p for p in sorted(folder.rglob("*"))
                      if p.suffix.lower() in IMAGE_TYPES and p.parent != folder and p.parent not in mock
                      and not p.is_dir()]
    return [rel(p, run_dir) for p in found]


def image_size(path):
    """(width, height) read from the file header, or None when it cannot be read."""
    try:
        with Path(path).open("rb") as f:
            head = f.read(262144)
    except OSError:
        return None
    try:
        w = h = 0
        if head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
            w, h = struct.unpack(">II", head[16:24])
        elif head[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", head[6:10])
        elif head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            kind = head[12:16]
            if kind == b"VP8 ":
                w, h = (struct.unpack("<H", head[26:28])[0] & 0x3FFF, struct.unpack("<H", head[28:30])[0] & 0x3FFF)
            elif kind == b"VP8L":
                bits = struct.unpack("<I", head[21:25])[0]
                w, h = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            elif kind == b"VP8X":
                w = int.from_bytes(head[24:27], "little") + 1
                h = int.from_bytes(head[27:30], "little") + 1
        elif head.startswith(b"\xff\xd8\xff"):
            i = 2
            while i + 9 < len(head):
                if head[i] != 0xFF:
                    i += 1
                    continue
                marker = head[i + 1]
                if marker in (0xFF, 0x01) or 0xD0 <= marker <= 0xD8:
                    i += 1 if marker == 0xFF else 2
                    continue
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", head[i + 5:i + 9])
                    break
                i += 2 + struct.unpack(">H", head[i + 2:i + 4])[0]
    except (struct.error, IndexError):
        return None
    return (w, h) if w > 0 and h > 0 else None


def file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def data_uri(path):
    mime = IMAGE_TYPES[Path(path).suffix.lower()]
    return f"data:{mime};base64," + base64.b64encode(Path(path).read_bytes()).decode("ascii")


def normalize_status(word):
    word = re.sub(r"\s+", " ", word.upper())
    if word.startswith("NOT"):
        return "NOT VERIFIED"
    base = "PASS" if word.startswith("PASS") else "FAIL"
    if "(MOCKED DATA)" in word:
        return f"{base} (mocked data)"
    return f"{base} (mock)" if "(MOCK)" in word else base


LATER_PASS_RE = re.compile(r"supplementary|mock|pass 2", re.I)
HEADING_RE = re.compile(r"#{1,6}\s+(.*?)\s*#*\s*$")
STATUS_KEYS = {"PASS": "pass", "FAIL": "fail", "NOT VERIFIED": "notVerified"}
MOCK_KEYS = {"PASS (mock)": "pass", "FAIL (mock)": "fail"}
# PASS/FAIL (mocked data): the real app code on synthetic data. Primary table: counted apart as
# passMockData/failMockData (PASS counts as verified). Mock pass table: folded into its pass/fail.
MD_KEYS = {"PASS (mocked data)": "passMockData", "FAIL (mocked data)": "failMockData"}
MD_FOLD = {"PASS (mocked data)": "pass", "FAIL (mocked data)": "fail"}
STATUS_CLASS = {"PASS": "PASS", "FAIL": "FAIL", "PASS (mock)": "PASS-MOCK", "FAIL (mock)": "FAIL-MOCK",
                "PASS (mocked data)": "PASS-MD", "FAIL (mocked data)": "FAIL-MD"}
BADGE_TEXT = {"PASS (mocked data)": "PASS · mocked data", "FAIL (mocked data)": "FAIL · mocked data"}


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _column(header, name):
    names = [c.replace("*", "").replace("`", "").strip().lower() for c in header]
    return names.index(name) if name in names else None


def _clean(text):
    return re.sub(r"\s+", " ", text.replace("**", "").replace("`", "")).strip()


def _scan(report_path):
    """(primary rows, later passes) of a verify-report.md.

    Status is read only from markdown tables whose header row has a "#" column and
    a "Result" column, by the first status word of the Result cell. List items and
    prose never count. Tables before the first later-pass heading (a heading that
    contains "supplementary", "mock" or "pass 2") are the primary pass; a table after
    it belongs to the most recent later-pass heading above it.

    A row is {"status", "text" (all cells), "num", "label" (Line or Check cell), "check",
    "evidence", "kind"}.
    """
    primary, passes = [], []
    path = Path(report_path)
    if not path.is_file():
        return primary, passes
    current, plain = primary, False
    header = result_col = num_col = label_col = kind_col = ev_col = check_col = None
    in_fence = False
    for raw in path.read_text(errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("```") or line.startswith("~~~"):
            in_fence = not in_fence
            header = None
            continue
        if in_fence:
            continue
        if not line.startswith("|"):
            header = None
            m = HEADING_RE.fullmatch(line)
            if m and LATER_PASS_RE.search(m.group(1)):
                passes.append({"heading": m.group(1), "rows": []})
                current = passes[-1]["rows"]
                plain = "mock pass" not in m.group(1).lower()
            continue
        if header is None:
            header = _cells(line)
            num_col = _column(header, "#")
            result_col = _column(header, "result") if num_col is not None else None
            label_col = _column(header, "line")
            check_col = _column(header, "check")
            if label_col is None:
                label_col = check_col
            kind_col = _column(header, "kind")
            ev_col = _column(header, "evidence")
            continue
        if result_col is None or re.fullmatch(r"[|\s:-]+", line):
            continue
        cells = _cells(line)
        m = STATUS_RE.search(cells[result_col]) if result_col < len(cells) else None
        if not m:
            continue
        text = " · ".join(cells).replace("**", "").replace("`", "")
        num = re.match(r"\d+", cells[num_col]) if num_col < len(cells) else None

        def cell(col):
            return _clean(cells[col]) if col is not None and col < len(cells) else ""

        def cell_raw(col):
            return re.sub(r"\s+", " ", cells[col].replace("**", "")).strip() if col is not None and col < len(cells) else ""

        status = normalize_status(m.group(1))
        if plain and status in MOCK_KEYS:
            status = status.split()[0]  # a supplementary pass keeps its PASS (mock) rows as plain PASS/FAIL
        current.append({"status": status, "text": re.sub(r"\s+", " ", text).strip(),
                        "num": int(num.group()) if num else None,
                        "label": cell(label_col),
                        "check": cell(check_col) if check_col != label_col else "",
                        "evidence": cell(ev_col), "evidence_raw": cell_raw(ev_col),
                        "kind": cell(kind_col)})
    return primary, passes


def count_rows(rows, mock=False):
    """Counts of PASS, FAIL and NOT VERIFIED rows.

    PASS (mock) and FAIL (mock) count only when mock is true. PASS/FAIL (mocked data) rows
    never count here unless mock is true (a mock pass table folds them into pass and fail);
    count_mock_data counts them for the primary pass.
    """
    counts = {"pass": 0, "fail": 0, "notVerified": 0}
    for r in rows:
        s = r["status"]
        if s in MOCK_KEYS:
            if mock:
                counts[MOCK_KEYS[s]] += 1
        elif s in MD_KEYS:
            if mock:
                counts[MD_FOLD[s]] += 1
        else:
            counts[STATUS_KEYS[s]] += 1
    return counts


def count_mock_data(rows):
    """{"passMockData", "failMockData"}: the PASS (mocked data) and FAIL (mocked data) rows."""
    return {"passMockData": sum(r["status"] == "PASS (mocked data)" for r in rows),
            "failMockData": sum(r["status"] == "FAIL (mocked data)" for r in rows)}


def parse_checklist(report_path):
    """Primary-pass rows of verify-report.md and their counts.

    Returns (rows, counts). A row is {"status", "text", ...}; see _scan for which rows count.
    counts has pass, fail and notVerified (live); count_mock_data(rows) has the mocked-data rows.
    """
    rows, _ = _scan(report_path)
    return rows, count_rows(rows)


def first_count(pattern, text):
    m = re.search(r"\b(\d+) " + pattern, text)
    return int(m.group(1)) if m else 0


def parse_result_line(report_path):
    """Counts the report's first "- result:" line states, or None when it has none.

    The line splits at the first "pass below" (any case): the head gives pass,
    passMock, passMockData, fail, failMockData and notVerified, the tail adds passMock and
    gives failMock. Only the first match of each label counts; later matches are prose.
    """
    path = Path(report_path)
    if not path.is_file():
        return None
    line = next((l.strip() for l in path.read_text(errors="replace").splitlines()
                 if l.strip().startswith("- result:")), None)
    if line is None:
        return None
    parts = re.split(r"pass below", line[len("- result:"):], maxsplit=1, flags=re.I)
    head, tail = parts[0], parts[1] if len(parts) > 1 else ""
    return {
        "pass": first_count(r"PASS\b(?! \(mock)", head),
        "fail": first_count(r"FAIL\b(?! \(mock)", head),
        "notVerified": first_count(r"NOT VERIFIED\b", head),
        "passMock": first_count(r"PASS \(mock\)", head) + first_count(r"PASS \(mock\)", tail),
        "failMock": first_count(r"FAIL\b", tail),
        "passMockData": first_count(r"PASS \(mocked data\)", head),
        "failMockData": first_count(r"FAIL \(mocked data\)", head),
    }


def report_summary(report_path, counts=None):
    """{"reported", "laterPasses", "disagree"} for verify-report.md.

    reported is parse_result_line's dict or None. laterPasses lists
    {heading, mock, pass, fail, notVerified, rows} per later-pass heading, mock true
    when the heading contains "mock pass". disagree is true
    when reported is not None and its pass, fail, notVerified, passMockData or failMockData
    differs from the primary table counts (counts, or parse_checklist's when not given).
    """
    primary, passes = _scan(report_path)
    counts = counts or count_rows(primary)
    reported = parse_result_line(report_path)
    later = [{"heading": p["heading"], "mock": "mock pass" in p["heading"].lower(),
              **count_rows(p["rows"], mock="mock pass" in p["heading"].lower()), "rows": p["rows"]} for p in passes]
    md = count_mock_data(primary)
    disagree = reported is not None and (any(reported[k] != counts[k] for k in STATUS_KEYS.values())
                                         or any(reported[k] != md[k] for k in md))
    return {"reported": reported, "laterPasses": later, "disagree": disagree}


def wsl_path(linux_path, distro=None):
    """Windows UNC path to a Linux file, for example \\\\wsl.localhost\\Ubuntu\\home\\me\\a.html."""
    distro = distro or os.environ.get("WSL_DISTRO_NAME") or "Ubuntu"
    rel = str(linux_path).lstrip("/").replace("/", "\\")
    return f"\\\\wsl.localhost\\{distro}\\{rel}"


def size_text(size):
    return f"{size[0]}x{size[1]}" if size else "size unknown"


class Images:
    """Embeds each distinct image once. A later image with the same bytes is an <img data-ref> the page script fills."""

    def __init__(self):
        self.seen = {}

    def tag(self, path, alt):
        digest = file_digest(path)
        alt = html.escape(alt)
        if digest in self.seen:
            return f'<img class="zoom" data-ref="{self.seen[digest]}" alt="{alt}">'
        iid = f"img-{len(self.seen) + 1}"
        self.seen[digest] = iid
        return f'<img class="zoom" id="{iid}" src="{data_uri(path)}" alt="{alt}">'


def figure(path, label, run_dir, images=None, cls="", ref_ctx=None, meta=None):
    """One image with its label, its pixel size and its run-relative path, each once."""
    esc = html.escape
    sz = image_size(path)
    rel_path = rel(path, run_dir)
    img = images.tag(path, f"{label}: {Path(path).name}") if images else (
        f'<img class="zoom" src="{data_uri(path)}" alt="{esc(label)}: {esc(Path(path).name)}">')
    attrs = ""
    if ref_ctx is not None:
        if meta and meta.get("ticket"):
            tid = ref_ctx.register_ticket(path, rel_path, sz)
            attrs = f' data-ticket-id="{tid}"'
        else:
            sid = ref_ctx.register_shot(path, rel_path, sz, meta or {})
            attrs = f' data-shot-id="{sid}"'
    size_attrs = f' data-w="{sz[0]}" data-h="{sz[1]}"' if sz else ""
    return (f'<figure{cls}>'
            f'<figcaption class="tag" title="Click to inspect">{esc(label)} <span>{esc(size_text(sz))}</span></figcaption>'
            f'<div class="shot-wrap"{attrs}{size_attrs} data-path="{esc(rel_path, quote=True)}">{img}'
            f'<span class="zoom-cue" aria-hidden="true">Inspect ⤢</span></div>'
            f'<figcaption class="name" title="Click to copy path">{esc(rel_path)}</figcaption></figure>')


def build_cards(before, after, run_dir):
    cards = []
    for i in range(max(len(before), len(after))):
        parts = []
        if i < len(before):
            parts.append(figure(before[i], "Ticket", run_dir))
        if i < len(after):
            parts.append(figure(after[i], "Verified", run_dir))
        title = "Ticket vs verified" if len(parts) == 2 else ("Ticket only" if i < len(before) else "Verified only")
        cards.append(f'<section class="card"><h3>{title} #{i + 1}</h3><div class="pair">{"".join(parts)}</div></section>')
    return cards


def stem_key(stem):
    """Natural sort key for a shot stem: row number, variant, width, height. Other names sort last."""
    m = SHOT_RE.fullmatch(stem)
    if not m:
        return (10 ** 9, "", 0, 0)
    return int(m.group(1)), (m.group(2) or "").lower(), int(m.group(3)), int(m.group(4))


def pair_key(stem):
    """Match key for a shot stem: row<N>[-variant]__<W>x<H> without any __sel-<slug> suffix, lower case.

    Other names keep their lower-cased stem.
    """
    m = SHOT_RE.fullmatch(stem)
    if not m:
        return stem.lower()
    return f"row{int(m.group(1))}" + (f"-{m.group(2).lower()}" if m.group(2) else "") + f"__{int(m.group(3))}x{int(m.group(4))}"


def pair_by_stem(baseline, after):
    """[(stem, baseline path or None, after path or None)] in row, then width order.

    Files match on the case-insensitive filename stem, ignoring a __sel-<slug> suffix
    (screenshot.js --selector writes row1__1440x900__sel-finish.png). Files that share a
    key pair in sorted order (canonical names before __sel-<slug> names), so the result
    is deterministic. Names that are not row<N>__<W>x<H> sort last, by stem.
    """
    groups = {}
    for side, paths in ((0, baseline), (1, after)):
        for p in sorted(paths, key=lambda q: (not is_canonical_shot(q), Path(q).name.lower(), str(q))):
            groups.setdefault(pair_key(p.stem), ([], []))[side].append(p)
    pairs = []
    for key in sorted(groups, key=lambda k: (stem_key(k), k)):
        bs, as_ = groups[key]
        for i in range(max(len(bs), len(as_))):
            b = bs[i] if i < len(bs) else None
            a = as_[i] if i < len(as_) else None
            pairs.append(((b or a).stem, b, a))
    return pairs


def row_name(stem):
    """"Row 1" or "Row 2 (closed)" for a shot stem; the stem itself for other names."""
    m = SHOT_RE.fullmatch(stem)
    if not m:
        return stem
    return f"Row {m.group(1)}" + (f" ({m.group(2)})" if m.group(2) else "")


def status_span(row):
    cls = STATUS_CLASS.get(row["status"], "NV")
    return f'<span class="{cls}">{html.escape(row["status"])}</span>'


def badge(status):
    """A status badge. status None means the row is not in the checklist."""
    if status is None:
        return '<span class="badge NIC" title="not in the verify table">NOT IN CHECKLIST</span>'
    cls = STATUS_CLASS.get(status, "NV")
    return f'<span class="badge {cls}" title="{html.escape(status)}">{html.escape(BADGE_TEXT.get(status, status))}</span>'


# ---------------------------------------------------------------------------- cross-reference index

ROW_REF_RE = re.compile(r"\b(rows?)\s+(\d+)(?:\s*([–—-])\s*(\d+))?", re.I)


class RefIndex:
    """Indexes every shot, ticket image, and row on the page so text references become clickable."""

    def __init__(self, row_id_by_num=None):
        self.row_id_by_num = dict(row_id_by_num or {})
        self.shot_by_rel = {}
        self.shot_lookup = {}
        self.ticket_by_rel = {}
        self.ticket_lookup = {}
        self.tickets = []
        self.row_refs_out = {}
        self.row_refs_in = {}
        self.row_ticket_refs = {}

    def _add_shot_keys(self, rel_path, sid):
        norm = rel_path.replace("\\", "/")
        low = norm.lower()
        self.shot_lookup.setdefault(low, sid)
        for prefix in ("05-verify/", "03b-baseline/"):
            if low.startswith(prefix):
                self.shot_lookup.setdefault(low[len(prefix):], sid)
        base = Path(norm).name.lower()
        # Keep basename lookup only if unambiguous; fuller paths always win.
        if base not in self.shot_lookup:
            self.shot_lookup[base] = sid

    def register_shot(self, path, rel_path, sz=None, meta=None):
        norm = rel_path.replace("\\", "/")
        if norm in self.shot_by_rel:
            return self.shot_by_rel[norm]
        sid = f"shot-{len(self.shot_by_rel) + 1}"
        self.shot_by_rel[norm] = sid
        self._add_shot_keys(norm, sid)
        return sid

    def register_ticket(self, path, rel_path, sz=None):
        norm = rel_path.replace("\\", "/")
        if norm in self.ticket_by_rel:
            return self.ticket_by_rel[norm]
        tid = f"ticket-{len(self.ticket_by_rel) + 1}"
        self.ticket_by_rel[norm] = tid
        name = Path(norm).name
        self.ticket_lookup.setdefault(norm.lower(), (tid, name))
        self.ticket_lookup.setdefault(name.lower(), (tid, name))
        self.tickets.append({"id": tid, "rel": norm, "name": name, "size": size_text(sz)})
        return tid

    def resolve_shot(self, token):
        t = token.strip().replace("\\", "/").lstrip("./").lower()
        return self.shot_lookup.get(t)

    def resolve_ticket(self, token):
        t = token.strip().replace("\\", "/").lstrip("./").lower()
        hit = self.ticket_lookup.get(t)
        return hit[0] if hit else None

    def record_row_ref(self, src_num, dst_num):
        if src_num is None or dst_num is None or src_num == dst_num:
            return
        self.row_refs_out.setdefault(src_num, set()).add(dst_num)
        self.row_refs_in.setdefault(dst_num, set()).add(src_num)

    def record_ticket_ref(self, src_num, tid):
        if src_num is None or not tid:
            return
        self.row_ticket_refs.setdefault(src_num, set()).add(tid)

    def ticket_name(self, tid):
        for t in self.tickets:
            if t["id"] == tid:
                return t["name"]
        return tid


# ---------------------------------------------------------------------------- row cards

def pair_block(stem, b, a, run_dir, images, mismatch, mock=False, ref_ctx=None, row_id=None, vp=None):
    """One Before vs. After comparison with Side-by-side, Curtain, Flip and Inspect controls."""
    esc = html.escape
    key = stem_key(stem)
    name = row_name(stem)
    warn = ""
    if b and a:
        bsize, asize = image_size(b), image_size(a)
        if bsize and asize and bsize != asize:
            warn = (f'<button type="button" class="warn warn-btn" data-preview="1" '
                    f'title="Open framing mismatch in inspector">Framing differs: before {esc(size_text(bsize))}, '
                    f'after {esc(size_text(asize))} ({esc(name)}).</button>')
            mismatch.append(("mock/" if mock else "") + stem)
    meta_b = {"row_id": row_id, "vp": vp, "src": "mock" if mock else "live", "side": "before"}
    meta_a = {"row_id": row_id, "vp": vp, "src": "mock" if mock else "live", "side": "after"}
    before = figure(b, "Before", run_dir, images, ' class="fb"', ref_ctx=ref_ctx, meta=meta_b) if b else (
        '<figure class="fb missing"><figcaption class="tag">Before</figcaption>'
        '<p class="empty">No Before shot for this width.</p></figure>')
    after = figure(a, "After", run_dir, images, ' class="fa on"', ref_ctx=ref_ctx, meta=meta_a) if a else (
        '<figure class="fa missing"><figcaption class="tag">After</figcaption>'
        '<p class="empty">No After shot for this width.</p></figure>')
    if not a:
        before = before.replace('class="fb', 'class="fb on', 1)
        after = after.replace('class="fa on', 'class="fa', 1)
    variant = f'<span class="vname">{esc(name)}</span>' if key[1] or key[0] == 10 ** 9 else ""
    has_pair = bool(b and a)
    default_mode = "curtain" if has_pair else "side"
    slider_btn = (f'<button type="button" class="mode{" on" if default_mode == "curtain" else ""}" data-mode="curtain" '
                  'title="Drag 1:1 slider across Before and After">Slider</button>') if has_pair else ""
    preview = ('<button type="button" class="mode preview-btn" data-preview="1" '
               'title="Open visual diff inspector (Side-by-side, Slider, Onion, Pixel diff)">Inspect ⤢</button>') if (b or a) else ""
    ctrl = (f'<span class="ctrl">{slider_btn}'
            f'<button type="button" class="mode{" on" if default_mode == "side" else ""}" data-mode="side">Side by side</button>'
            + '<button type="button" class="mode" data-mode="flip" title="Blink-compare Before and After at the same position">'
            'Flip Before↔After</button>' + preview + '<span class="now"></span></span>')
    curtain_ui = ('<div class="curtain-ui" aria-hidden="true">'
                  '<div class="curtain-line"><span>⇔</span></div>'
                  '<input type="range" class="curtain-range" min="0" max="100" value="50" aria-label="Before and After split position">'
                  '</div>') if has_pair else ""
    return (f'<div class="cmp" data-mode="{default_mode}"><div class="cmphead">{variant}{ctrl}</div>{warn}'
            f'<div class="pair">{before}{after}{curtain_ui}</div></div>')


def source_block(entries, rid, src, run_dir, images, mismatch, on, mock, ref_ctx=None, is_harness=False):
    """One data source (mock or live) of a row: viewport tabs, one panel per width, All widths."""
    widths = {}
    for stem, b, a in entries:
        k = stem_key(stem)
        widths.setdefault((k[2], k[3]), []).append((k[1], stem, b, a))
    order = sorted(widths, key=lambda k: (-k[0], -k[1]))
    tabs, panels = [], []
    for i, wk in enumerate(order):
        w = f"{wk[0]}x{wk[1]}"
        tabs.append(f'<button type="button" class="tab{" on" if i == 0 else ""}" data-w="{w}">{html.escape(w)}</button>')
        body = "".join(pair_block(stem, b, a, run_dir, images, mismatch, mock, ref_ctx=ref_ctx, row_id=rid, vp=w)
                       for _, stem, b, a in sorted(widths[wk], key=lambda t: (t[0], t[1])))
        panels.append(f'<div class="vp{" on" if i == 0 else ""}" data-w="{w}" id="{rid}-{src}-{w}">'
                      f'<h4 class="vph">{html.escape(w)}</h4>{body}</div>')
    if len(order) > 1:
        tabs.append('<button type="button" class="tab" data-w="all">All widths</button>')
    if mock and is_harness:
        banner = ('<p class="srcnote mockn harnessn"><span class="badge PASS-MOCK">Isolated mock harness (not the live page)</span> '
                  'Normal live check did not run. Component rendered in a temporary harness with filler props.</p>')
    elif mock:
        banner = ('<p class="srcnote mockn"><span class="badge MOCKED">Mocked data (real app code)</span> '
                  'The real fixed code on the real page with synthetic data (live data lacked this case). Before is the base code with the same mocked data.</p>')
    else:
        banner = '<p class="srcnote"><span class="badge LIVE">Live data</span></p>'
    return (f'<div class="src{" on" if on else ""}" data-s="{src}">{banner}'
            f'<div class="tabs wtabs">{"".join(tabs)}</div>{"".join(panels)}</div>')


EV_ABBREV_RE = re.compile(r"(?:\b(?:vs|e\.g|i\.e|etc|no|fig|approx|mr|dr|st)|\b[a-z])$", re.I)
EV_TAG_RULES = (
    ("Caveat", "caveat", re.compile(
        r"\b(?:mock cannot prove|not measured|not checkable|missing (?:live )?cms|cannot discriminate|"
        r"however,|no baseline|skipped|override not reverted)\b", re.I)),
    ("Baseline", "baseline", re.compile(
        r"\b(?:vs\.?\s+baseline|differs from baseline|matches baselines?|from baseline|baseline)\b", re.I)),
    ("Ticket", "ticket", re.compile(
        r"\b(?:vs\.?\s+ticket|ticket image|image-20\d{6})\b", re.I)),
    ("Mock", "mock", re.compile(
        r"\b(?:mock pass|mock before|mock after|mock override|mocked data|override)\b", re.I)),
    ("Shots", "shots", re.compile(
        r"(?:shots/|raw/|annotations?\s+applied|\bopened\s+)", re.I)),
    ("Measured", "measure", re.compile(
        r"\b(?:measure\.js|overflowpx|scrollwidth|computed style|boxes relative|dom confirms|"
        r"no clipping|offsettext|sizes:)\b", re.I)),
)


def _split_evidence_points(text):
    """Split a dense evidence paragraph into scannable points on top-level sentence and semicolon boundaries."""
    points = []
    buf = []
    depth = 0
    in_tick = False
    in_quote = False
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if ch == "`":
            in_tick = not in_tick
            buf.append(ch)
            i += 1
            continue
        if not in_tick:
            if ch == '"':
                in_quote = not in_quote
            elif not in_quote:
                if ch in "([":
                    depth += 1
                elif ch in ")]" and depth > 0:
                    depth -= 1
                elif depth == 0 and ch == ";" and i + 1 < n and text[i + 1].isspace():
                    seg = "".join(buf).strip()
                    if seg:
                        points.append(seg)
                    buf = []
                    i += 1
                    while i < n and text[i].isspace():
                        i += 1
                    continue
                elif depth == 0 and ch == "." and i + 1 < n and text[i + 1].isspace():
                    j = i + 1
                    while j < n and text[j].isspace():
                        j += 1
                    nxt = text[j:j + 4]
                    before = "".join(buf)
                    starts_new = bool(nxt) and (nxt[0].isupper() or nxt[0] == "`" or nxt.lower().startswith("vs "))
                    if starts_new and not EV_ABBREV_RE.search(before):
                        buf.append(ch)
                        seg = "".join(buf).strip()
                        if seg:
                            points.append(seg)
                        buf = []
                        i = j
                        continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        points.append(tail)
    merged = []
    for p in points:
        if merged and len(p) < 12:
            merged[-1] = merged[-1].rstrip(";") + " " + p
        else:
            merged.append(p)
    return merged


def _classify_evidence_point(text):
    plain = text.replace("`", "")
    for label, kind, rx in EV_TAG_RULES:
        if rx.search(plain):
            return label, kind
    return None, None


def _linkify_plain(text, ref_ctx=None, cur_num=None):
    """HTML-escape plain text while turning row references and known ticket filenames into clickable links."""
    esc = html.escape
    if ref_ctx is None:
        return esc(text)

    def repl_row(m):
        word, n1_s, dash, n2_s = m.group(1), m.group(2), m.group(3), m.group(4)
        n1 = int(n1_s)
        rid1 = ref_ctx.row_id_by_num.get(n1)
        if dash and n2_s:
            n2 = int(n2_s)
            rid2 = ref_ctx.row_id_by_num.get(n2)
            parts = [esc(word), " "]
            if rid1:
                ref_ctx.record_row_ref(cur_num, n1)
                parts.append(f'<a class="xref xref-row" href="#{rid1}" data-jump-row="{rid1}">{n1}</a>')
            else:
                parts.append(n1_s)
            parts.append(esc(dash))
            if rid2:
                ref_ctx.record_row_ref(cur_num, n2)
                parts.append(f'<a class="xref xref-row" href="#{rid2}" data-jump-row="{rid2}">{n2}</a>')
            else:
                parts.append(n2_s)
            return "".join(parts)
        if rid1:
            ref_ctx.record_row_ref(cur_num, n1)
            return f'<a class="xref xref-row" href="#{rid1}" data-jump-row="{rid1}">{esc(word)} {n1}</a>'
        return esc(m.group(0))

    # Build a combined regex for row refs + exact ticket filenames when present.
    t_names = sorted({t["name"] for t in ref_ctx.tickets if len(t["name"]) >= 4}, key=len, reverse=True)
    if not t_names:
        out, pos = [], 0
        for m in ROW_REF_RE.finditer(text):
            if m.start() > pos:
                out.append(esc(text[pos:m.start()]))
            out.append(repl_row(m))
            pos = m.end()
        if pos < len(text):
            out.append(esc(text[pos:]))
        return "".join(out)

    t_pat = "|".join(re.escape(n) for n in t_names)
    combo = re.compile(rf"(?P<row>{ROW_REF_RE.pattern})|(?P<ticket>(?<![\w/.-])(?:{t_pat})(?![\w.-]))", re.I)
    out, pos = [], 0
    for m in combo.finditer(text):
        if m.start() > pos:
            out.append(esc(text[pos:m.start()]))
        if m.group("ticket"):
            tok = m.group("ticket")
            tid = ref_ctx.resolve_ticket(tok)
            if tid:
                ref_ctx.record_ticket_ref(cur_num, tid)
                out.append(f'<button type="button" class="xref xref-ticket" data-open-ticket="{tid}" '
                           f'title="Inspect ticket image {esc(tok, quote=True)}">{esc(tok)}</button>')
            else:
                out.append(esc(tok))
        else:
            rm = ROW_REF_RE.fullmatch(m.group("row"))
            out.append(repl_row(rm) if rm else esc(m.group(0)))
        pos = m.end()
    if pos < len(text):
        out.append(esc(text[pos:]))
    return "".join(out)


def _format_ev_inline(text, ref_ctx=None, cur_num=None):
    """HTML-escape text while rendering backtick spans as crisp code chips and cross-refs as clickable links."""
    esc = html.escape
    out = []
    pos = 0
    for m in re.finditer(r"`([^`]+)`", text):
        if m.start() > pos:
            out.append(_linkify_plain(text[pos:m.start()], ref_ctx, cur_num))
        tok = m.group(1)
        code_el = f'<code class="ev-code">{esc(tok)}</code>'
        if ref_ctx is not None:
            sid = ref_ctx.resolve_shot(tok)
            tid = None if sid else ref_ctx.resolve_ticket(tok)
            if sid:
                out.append(f'<button type="button" class="xref xref-shot" data-open-shot="{sid}" '
                           f'title="Open screenshot in inspector">{code_el}</button>')
            elif tid:
                ref_ctx.record_ticket_ref(cur_num, tid)
                out.append(f'<button type="button" class="xref xref-ticket" data-open-ticket="{tid}" '
                           f'title="Inspect ticket image">{code_el}</button>')
            else:
                out.append(code_el)
        else:
            out.append(code_el)
        pos = m.end()
    if pos < len(text):
        out.append(_linkify_plain(text[pos:], ref_ctx, cur_num))
    return "".join(out)


def format_evidence(raw_text, ref_ctx=None, cur_num=None):
    """Return (html, point_count) for an evidence cell: structured scannable list when multi-part, inline when brief."""
    text = (raw_text or "").strip()
    if not text:
        return "", 0
    points = _split_evidence_points(text)
    if len(points) <= 1:
        return _format_ev_inline(text, ref_ctx, cur_num), 1
    items = []
    for pt in points:
        tag_label, tag_kind = _classify_evidence_point(pt)
        tag = f'<span class="ev-tag ev-tag-{tag_kind}">{html.escape(tag_label)}</span> ' if tag_label else ""
        items.append(f'<li>{tag}<span class="ev-text">{_format_ev_inline(pt, ref_ctx, cur_num)}</span></li>')
    return f'<ul class="ev-list">{"".join(items)}</ul>', len(points)


def row_notes(m, ref_ctx=None):
    esc = html.escape
    row, mock = m["primary"], m["mock"]
    cur_num = m["num"]
    parts = []
    n_points = 0
    if row and row["check"]:
        parts.append(f'<dt>Check</dt><dd>{esc(row["check"])}</dd>')
    if row and row["evidence"]:
        ev_html, ev_n = format_evidence(row.get("evidence_raw") or row["evidence"], ref_ctx, cur_num)
        n_points += ev_n
        parts.append(f'<dt>Evidence</dt><dd>{ev_html}</dd>')
    if row and not row["evidence"] and not row["check"] and row["text"]:
        parts.append(f'<dt>Report row</dt><dd>{_linkify_plain(row["text"], ref_ctx, cur_num)}</dd>')
    if mock:
        why_raw = mock.get("evidence_raw") or mock["evidence"] or mock["text"]
        why_html, mock_n = format_evidence(why_raw, ref_ctx, cur_num)
        n_points += mock_n
        parts.append(f'<dt>Mock pass</dt><dd>{badge(mock["status"])} {why_html}</dd>')
    if not parts:
        return "", 0
    meta = f' <span class="notes-meta">{n_points} {"point" if n_points == 1 else "points"}</span>' if n_points else ""
    return f'<details class="notes"><summary>Verification notes{meta}</summary><dl>{"".join(parts)}</dl></details>', n_points


def row_hint(m, has_live, has_mock):
    st = m["primary"]["status"] if m["primary"] else None
    if st == "NOT VERIFIED":
        extra = " See the Mocked data view for the proof." if has_mock else ""
        return f'<p class="hint">NOT VERIFIED on live data: live screenshots below are context, not proof.{extra}</p>'
    if st in ("PASS (mocked data)", "FAIL (mocked data)"):
        return '<p class="hint">Proof uses mocked data on the real app code; the live page could not show the difference.</p>'
    if st is None and m["primary"] is None:
        return '<p class="hint">This row number is not in the verify table.</p>'
    return ""


def row_xrefs_bar(num, ref_ctx):
    """Compact clickable cross-reference strip showing related rows and ticket images."""
    if ref_ctx is None or num is None:
        return ""
    esc = html.escape
    chips = []
    out_rows = sorted(ref_ctx.row_refs_out.get(num, ()))
    in_rows = sorted(ref_ctx.row_refs_in.get(num, set()) - set(out_rows))
    t_refs = sorted(ref_ctx.row_ticket_refs.get(num, ()))
    for n in out_rows:
        rid = ref_ctx.row_id_by_num.get(n)
        if rid:
            chips.append(f'<a class="xref-chip" href="#{rid}" data-jump-row="{rid}" title="Referenced in this row">→ Row {n}</a>')
    for n in in_rows:
        rid = ref_ctx.row_id_by_num.get(n)
        if rid:
            chips.append(f'<a class="xref-chip xref-in" href="#{rid}" data-jump-row="{rid}" title="References this row">← Row {n}</a>')
    for tid in t_refs:
        tname = ref_ctx.ticket_name(tid)
        chips.append(f'<button type="button" class="xref-chip xref-t" data-open-ticket="{tid}" '
                     f'title="Inspect referenced ticket image">📎 {esc(tname)}</button>')
    if not chips:
        return ""
    return f'<div class="xrefs-bar"><span class="xrefs-lbl">References</span>{"".join(chips)}</div>'


def row_mock_callout(m):
    """Plain-language callout on a card whenever a row relied on a mock harness or mocked data instead of a normal live pass."""
    row = m["primary"]
    status = row["status"] if row else None
    mock_row = m["mock"]
    if mock_row and status not in ("PASS", "PASS (mocked data)"):
        mst = mock_row["status"]
        live_lbl = html.escape(status or "NOT VERIFIED")
        if mst == "FAIL (mock)":
            return (f'<div class="mock-callout mock-callout-fail" role="note">'
                    f'<strong>Normal live check did not pass ({live_lbl}) — and FAILED in isolated mock harness.</strong> '
                    f'The real page was not verified locally, and the component check failed in the mock harness.</div>')
        return (f'<div class="mock-callout mock-callout-harness" role="note">'
                f'<strong>Mock pass only — normal live check did not pass ({live_lbl}).</strong> '
                f'Verified only in an isolated component harness with filler props; the real page still needs live verification.</div>')
    if status in ("PASS (mocked data)", "FAIL (mocked data)"):
        verb = "Failed" if status.startswith("FAIL") else "Verified"
        cls = "mock-callout-fail" if status.startswith("FAIL") else "mock-callout-data"
        return (f'<div class="mock-callout {cls}" role="note">'
                f'<strong>Normal live data did not reproduce this case.</strong> '
                f'{verb} on the real page using overridden synthetic data (real app code).</div>')
    return ""


def row_card(m, live, mock, run_dir, images, mismatch, legacy=False, ref_ctx=None):
    """One card for a checklist row: heading, full task, Before vs. After (mock first, live second), notes."""
    esc = html.escape
    row = m["primary"]
    status = row["status"] if row else None
    eff_status = status if (row or not m["mock"]) else m["mock"]["status"]
    st_cls = "NIC" if eff_status is None else STATUS_CLASS.get(eff_status, "NV")
    top = badge(eff_status)
    mock_chip = ""
    if m["mock"] and row:
        mock_chip = f' <span class="chip">mock pass: {badge(m["mock"]["status"])}</span>'
    kind = f' <span class="kind">{esc(row["kind"])}</span>' if row and row["kind"] else ""
    task = m["label"] or "(no task text in the report)"
    is_harness = bool(m["mock"] and status not in ("PASS (mocked data)", "FAIL (mocked data)"))
    blocks = []
    sources = []
    if mock:
        sources.append(("mock", mock))
    if live:
        sources.append(("live", live))
    for i, (src, entries) in enumerate(sources):
        blocks.append(source_block(entries, m["id"], src, run_dir, images, mismatch, i == 0, src == "mock",
                                   ref_ctx=ref_ctx, is_harness=(src == "mock" and is_harness)))
    if len(sources) > 1:
        stabs = "".join(
            f'<button type="button" class="tab stab{" on" if i == 0 else ""}" data-s="{src}">'
            f'{"Mock harness" if (src == "mock" and is_harness) else ("Mocked data" if src == "mock" else "Live data")}</button>'
            for i, (src, _) in enumerate(sources))
        shots = f'<div class="srcs"><div class="tabs stabs">{stabs}</div>{"".join(blocks)}</div>'
    elif blocks:
        shots = f'<div class="srcs">{blocks[0]}</div>'
    else:
        shots = "" if legacy else '<p class="meta noshots">No screenshots for this row.</p>'
    notes_html, _ = row_notes(m, ref_ctx=ref_ctx)
    row_lbl = f'Row {esc(str(m["num"])) if m["num"] is not None else "?"}'
    triage = (f'<div class="card-actions">'
              f'<button type="button" class="act-btn triage-btn" data-triage="ok" data-row="{m["id"]}" title="Mark row reviewed &amp; approved">✓ Approve</button>'
              f'<button type="button" class="act-btn triage-btn" data-triage="flag" data-row="{m["id"]}" title="Flag row for follow-up">⚑ Flag</button>'
              f'</div>')
    callout = row_mock_callout(m)
    return (f'<section class="card row" id="{m["id"]}" data-cats="{m["cats"]}" data-status="{st_cls}">'
            f'<div class="rowhead"><h3><a class="rn" href="#{m["id"]}" data-copy-link="#{m["id"]}" title="Copy link to {row_lbl}">{row_lbl}</a> '
            f'{top}{kind}{mock_chip}</h3>{triage}</div>'
            f'<p class="task">{_linkify_plain(task, ref_ctx, m["num"])}</p>'
            f'{callout}{row_hint(m, bool(live), bool(mock))}{shots}{{XREFS_PLACEHOLDER_{m["id"]}}}{notes_html}</section>')


def row_models(rows, summary, live_nums, mock_nums):
    """The cards and nav entries: every primary row, then rows only seen in a mock table or in shot names."""
    primary_by_num, mock_by_num = {}, {}
    for r in rows:
        if r["num"] is not None:
            primary_by_num.setdefault(r["num"], r)
    for later in (summary or {}).get("laterPasses", []):
        if later["mock"]:
            for r in later["rows"]:
                if r["num"] is not None:
                    mock_by_num.setdefault(r["num"], r)
    models = [{"num": r["num"], "primary": r, "mock": mock_by_num.get(r["num"]) if r is primary_by_num.get(r["num"]) else None}
              for r in rows]
    known = set(primary_by_num)
    for n in sorted((set(mock_by_num) | live_nums | mock_nums) - known):
        models.append({"num": n, "primary": None, "mock": mock_by_num.get(n)})
    models.sort(key=lambda m: (m["num"] is None, m["num"] or 0))
    used = set()
    for m in models:
        base = f"row-{m['num']}" if m["num"] is not None else "row-x"
        rid, k = base, 1
        while rid in used or (m["num"] is None and rid == "row-x"):
            k += 1
            rid = f"{base}-{k}"
        used.add(rid)
        m["id"] = rid
        label = (m["primary"] or m["mock"] or {}).get("label", "") or (m["primary"] or m["mock"] or {}).get("text", "")
        m["label"] = label if (m["primary"] or m["mock"]) else "(not in the verify table)"
    return models


def model_cats(m, has_mock_shots):
    st = m["primary"]["status"] if m["primary"] else None
    cats = ["verified"] if st in ("PASS", "PASS (mocked data)") else ["issues"]
    if (st and ("mocked data" in st or st in MOCK_KEYS)) or m["mock"] or has_mock_shots:
        cats.append("mocked")
    kind = (m["primary"]["kind"] if m["primary"] else "").lower()
    if kind in ("keep", "change"):
        cats.append(f"kind-{kind}")
    return " ".join(cats)


def nav_item(m):
    esc = html.escape
    primary_st = m["primary"]["status"] if m["primary"] else None
    mock_st = m["mock"]["status"] if m["mock"] else None
    status = primary_st if m["primary"] else mock_st
    mock_attr = ""
    sub = ""
    badges_html = badge(status)
    if mock_st and primary_st not in ("PASS", "PASS (mocked data)"):
        mock_attr = ' data-mock="only"'
        badges_html = f'{badge(status)} {badge(mock_st)}'
        sub_txt = "Live not verified · mock pass only" if mock_st == "PASS (mock)" else "Live not verified · mock failed"
        sub = f'<span class="nav-sub">{sub_txt}</span>'
    elif primary_st in ("PASS (mocked data)", "FAIL (mocked data)"):
        mock_attr = ' data-mock="data"'
        sub = '<span class="nav-sub">Mocked data · live lacked case</span>'
    return (f'<li><a class="navitem" href="#{m["id"]}" data-cats="{m["cats"]}"{mock_attr} title="{esc(m["label"])}">'
            f'<span class="nn">{esc(str(m["num"])) if m["num"] is not None else "?"}</span>'
            f'<span class="nt">{esc(m["label"])}</span>'
            f'<span class="nav-badges">{badges_html}</span>{sub}</a></li>')


def group_rows(pairs):
    """{row number: [(stem, before, after)]} from pair_by_stem's output; names that are not shot names are left out."""
    out = {}
    for stem, b, a in pairs:
        key = shot_key(Path(stem + ".png"))
        if key:
            out.setdefault(key[0], []).append((stem, b, a))
    return out


def build_unmatched_mock(pairs, run_dir, images, mismatch, ref_ctx=None):
    """One card for mock pairs whose row number is in no checklist row, at full readable width."""
    if not pairs:
        return ""
    blocks = "".join(f'<div class="um"><h4>{html.escape(row_name(stem))}</h4>'
                     f'{pair_block(stem, b, a, run_dir, images, mismatch, True, ref_ctx=ref_ctx)}</div>'
                     for stem, b, a in pairs)
    n = sum(bool(b) + bool(a) for _, b, a in pairs)
    return (f'<section class="card" id="unmatched-mock"><h3>Unmatched mock screenshots ({n})</h3>'
            f'<p class="srcnote mockn"><span class="badge MOCKED">Mocked data (real app code)</span> '
            f'These images match no checklist row number.</p>{blocks}</section>')


def build_ticket_cards(before, run_dir, ref_ctx=None):
    return [f'<section class="card"><h3>Ticket #{i}</h3><div class="pair">'
            f'{figure(p, "Ticket", run_dir, ref_ctx=ref_ctx, meta={"ticket": True})}</div></section>'
            for i, p in enumerate(before, 1)]


def progress_bar(counts, md):
    """Segmented visual progress bar for checklist counts."""
    p = counts["pass"]
    pmd = md["passMockData"]
    f = counts["fail"] + md["failMockData"]
    nv = counts["notVerified"]
    total = p + pmd + f + nv
    if not total:
        return ""
    segs = []
    for cls, n, label in (("seg-pass", p, "Passed (live)"),
                          ("seg-md", pmd, "Passed (mocked data)"),
                          ("seg-fail", f, "Failed"),
                          ("seg-nv", nv, "Not verified")):
        if n:
            pct = (n * 100.0) / total
            segs.append(f'<span class="seg {cls}" style="width:{pct:.2f}%" title="{label}: {n}"></span>')
    return f'<div class="prog" role="img" aria-label="Checklist breakdown">{"".join(segs)}</div>'


STYLE = """
:root{
  --bg:#f6f6f7;--surface:#ffffff;--subtle:#fafafa;--muted-bg:#f2f2f4;
  --border:#e4e4e7;--border-strong:#d4d4d8;
  --text:#111113;--text-2:#3f3f46;--muted:#71717a;
  --ink-btn:#18181b;--ink-btn-fg:#ffffff;
  --link:#0969da;--link-bg:rgba(9,105,218,.07);--link-border:rgba(9,105,218,.22);
  --pass-fg:#166534;--pass-bg:#f0fdf4;--pass-bd:#bbf7d0;--pass-dot:#16a34a;
  --fail-fg:#991b1b;--fail-bg:#fef2f2;--fail-bd:#fecaca;--fail-dot:#dc2626;
  --nv-fg:#92400e;--nv-bg:#fffbeb;--nv-bd:#fde68a;--nv-dot:#d97706;
  --md-fg:#075985;--md-bg:#f0f9ff;--md-bd:#bae6fd;--md-dot:#0284c7;
  --mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace;
  --sans:-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,system-ui,sans-serif;
  --radius:6px;
}
[data-theme="dark"]{
  --bg:#0b0b0d;--surface:#131316;--subtle:#18181c;--muted-bg:#202026;
  --border:#27272d;--border-strong:#383842;
  --text:#f4f4f6;--text-2:#c4c4cc;--muted:#8e8e99;
  --ink-btn:#f4f4f6;--ink-btn-fg:#111113;
  --link:#58a6ff;--link-bg:rgba(88,166,255,.12);--link-border:rgba(88,166,255,.28);
  --pass-fg:#86efac;--pass-bg:rgba(22,163,74,.14);--pass-bd:rgba(22,163,74,.32);--pass-dot:#22c55e;
  --fail-fg:#fca5a5;--fail-bg:rgba(220,38,38,.16);--fail-bd:rgba(220,38,38,.36);--fail-dot:#ef4444;
  --nv-fg:#fcd34d;--nv-bg:rgba(217,119,6,.15);--nv-bd:rgba(217,119,6,.34);--nv-dot:#f59e0b;
  --md-fg:#7dd3fc;--md-bg:rgba(2,132,199,.16);--md-bd:rgba(2,132,199,.36);--md-dot:#38bdf8;
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{font:13.5px/1.55 var(--sans);margin:0;background:var(--bg);color:var(--text);-webkit-font-smoothing:antialiased}
[hidden]{display:none!important}
:focus-visible{outline:2px solid var(--link);outline-offset:1px}
.layout{display:grid;grid-template-columns:296px minmax(0,1fr);align-items:start}
.side{position:sticky;top:0;height:100vh;display:flex;flex-direction:column;background:var(--surface);border-right:1px solid var(--border);overflow:hidden}
.side-top{padding:14px 14px 10px;border-bottom:1px solid var(--border);flex-shrink:0}
.side-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 10px}
.side h1{font-size:14px;font-weight:700;margin:0;letter-spacing:-.01em;font-family:var(--mono)}
.side-search{display:none;margin:0 0 8px}.js .side-search{display:block}
.side-search input{width:100%;padding:6px 9px;border:1px solid var(--border-strong);border-radius:var(--radius);font:inherit;font-size:12.5px;background:var(--subtle);color:var(--text)}
.side-search input:focus{background:var(--surface);border-color:var(--link);outline:none}
.side-nav{flex:1;overflow:auto;padding:6px 8px}
.sections{padding:8px 10px;border-top:1px solid var(--border);font-size:12px;flex-shrink:0;background:var(--subtle);display:flex;flex-direction:column;gap:1px}
.sections a{display:flex;align-items:center;justify-content:space-between;padding:4px 8px;border-radius:5px;color:var(--text-2);text-decoration:none;font-weight:500}
.sections a:hover{background:var(--muted-bg);color:var(--text)}
.content{min-width:0;padding:0 28px 72px;max-width:1620px}
@media(max-width:960px){.layout{display:block}.side{position:static;height:auto;max-height:60vh;border-right:0;border-bottom:1px solid var(--border)}.content{padding:0 14px 48px}}
header{padding:18px 0 14px;border-bottom:1px solid var(--border);margin-bottom:18px}
.head-top{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;flex-wrap:wrap}
h1{margin:0 0 4px;font-size:20px;font-weight:700;letter-spacing:-.02em}
h2{font-size:13px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;margin:22px 0 10px;color:var(--muted)}
h3{margin:0;font-size:13.5px;font-weight:600}
h4{margin:10px 0 6px;font-size:12.5px;color:var(--text-2);font-family:var(--mono)}
.meta{color:var(--muted);font-size:12px;font-family:var(--mono)}
.sum-row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-top:10px}
.sum{font-weight:600;font-size:14px;margin:0;color:var(--text)}
.kpis{display:none;flex-wrap:wrap;gap:6px;margin-top:10px}.js .kpis{display:flex}
.kpi{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border:1px solid var(--border);border-radius:var(--radius);background:var(--surface);color:var(--text-2);font:inherit;font-size:12px;font-weight:500;cursor:pointer;transition:border-color .12s,background .12s}
.kpi:hover{border-color:var(--border-strong);background:var(--subtle);color:var(--text)}
.kpi strong{font-family:var(--mono);font-size:12.5px;color:var(--text);font-variant-numeric:tabular-nums}
.kpi .dot{width:7px;height:7px;border-radius:50%;flex-shrink:0}
.dot-pass{background:var(--pass-dot)}.dot-md{background:var(--md-dot)}.dot-fail{background:var(--fail-dot)}.dot-nv{background:var(--nv-dot)}.dot-warn{background:var(--fail-dot)}
.prog{display:flex;height:4px;border-radius:2px;overflow:hidden;background:var(--border);margin:10px 0 0;max-width:480px;gap:1px}
.prog .seg{display:block;height:100%}
.seg-pass{background:var(--pass-dot)}.seg-md{background:var(--md-dot)}.seg-fail{background:var(--fail-dot)}.seg-nv{background:var(--nv-dot)}
.toolbar{display:none;flex-wrap:wrap;gap:6px 10px;align-items:center;margin-top:12px;padding-top:12px;border-top:1px solid var(--border)}.js .toolbar{display:flex}
.tgroup{display:inline-flex;align-items:center;gap:1px;background:var(--muted-bg);border:1px solid var(--border);border-radius:var(--radius);padding:2px}
.tgroup-lbl{font-size:11px;font-weight:600;color:var(--muted);padding:0 6px;text-transform:uppercase;letter-spacing:.04em}
.tbtn{border:0;background:transparent;border-radius:4px;padding:3px 8px;cursor:pointer;font:inherit;font-size:12px;font-weight:500;color:var(--text-2)}
.tbtn:hover{color:var(--text)}
.tbtn.on{background:var(--surface);color:var(--text);font-weight:600;box-shadow:0 1px 2px rgba(0,0,0,.07)}
.tbtn-out{border:1px solid var(--border-strong);background:var(--surface);border-radius:var(--radius);padding:4px 9px;cursor:pointer;font:inherit;font-size:12px;font-weight:500;color:var(--text-2);display:inline-flex;align-items:center;gap:5px}
.tbtn-out:hover{border-color:var(--text-2);color:var(--text);background:var(--subtle)}
.tbtn-out.accent{border-color:var(--link-border);color:var(--link);background:var(--link-bg)}
.tbtn-out.accent:hover{border-color:var(--link)}
.fstat{margin-left:auto;font-size:12px;color:var(--muted);display:inline-flex;align-items:center;gap:8px;font-family:var(--mono)}
.tbtn-link{border:0;background:none;color:var(--link);cursor:pointer;font:inherit;font-size:12px;font-weight:600;padding:0;text-decoration:underline}
.card{background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:14px 16px;margin:12px 0;scroll-margin-top:16px}
.card.row.kbd-focus{border-color:var(--link);box-shadow:0 0 0 2px var(--link-bg)}
.card.row.pulse{animation:rowPulse 1.1s ease}
@keyframes rowPulse{0%{box-shadow:0 0 0 3px var(--link)}100%{box-shadow:0 0 0 0 transparent}}
.card.row[data-triage="ok"]{border-color:var(--pass-bd)}
.card.row[data-triage="flag"]{border-color:var(--fail-bd)}
.rowhead{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding-bottom:10px;margin-bottom:10px;border-bottom:1px solid var(--border)}
.rowhead h3{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.rn{font-family:var(--mono);font-size:12px;font-weight:700;color:var(--text);background:var(--muted-bg);border:1px solid var(--border);border-radius:4px;padding:1px 7px;text-decoration:none}
.rn:hover{border-color:var(--link);color:var(--link)}
.card-actions{display:none;align-items:center;gap:4px}.js .card-actions{display:inline-flex}
.act-btn{border:1px solid var(--border);background:var(--surface);color:var(--muted);border-radius:5px;padding:2px 8px;font:inherit;font-size:11.5px;font-weight:500;cursor:pointer}
.act-btn:hover{border-color:var(--border-strong);color:var(--text);background:var(--subtle)}
.triage-btn.on[data-triage="ok"]{background:var(--pass-bg);border-color:var(--pass-bd);color:var(--pass-fg);font-weight:600}
.triage-btn.on[data-triage="flag"]{background:var(--fail-bg);border-color:var(--fail-bd);color:var(--fail-fg);font-weight:600}
.task{font-size:14px;font-weight:500;line-height:1.5;margin:0 0 12px;overflow-wrap:anywhere;color:var(--text)}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:12px;align-items:start;position:relative}
@media(max-width:760px){.pair{grid-template-columns:1fr}}
.cmp[data-mode=flip] .pair{grid-template-columns:1fr}
.cmp[data-mode=flip] .pair figure{display:none}.cmp[data-mode=flip] .pair figure.on{display:block}
.cmp[data-mode=curtain] .pair{grid-template-columns:1fr;width:fit-content;max-width:100%;margin:0 auto;overflow:hidden;border:1px solid var(--border);border-radius:var(--radius);background:var(--subtle)}
.cmp[data-mode=curtain] .pair figure{grid-area:1/1;position:relative}
.cmp[data-mode=curtain] .pair figure.fa{z-index:2;clip-path:inset(0 0 0 var(--split,50%))}
.cmp[data-mode=curtain] .pair figure .shot-wrap{border:0;border-radius:0;background:transparent}
.cmp[data-mode=curtain] .pair figure .name{display:none}
.cmp[data-mode=curtain] .pair figure .tag{position:absolute;top:8px;z-index:4;background:rgba(17,17,19,.8);color:#fff;padding:2px 8px;border-radius:4px;margin:0;pointer-events:none;font-size:10.5px}
.cmp[data-mode=curtain] .pair figure .tag span{color:#cbd5e1;margin-left:6px}
.cmp[data-mode=curtain] .pair figure.fb .tag{left:8px}
.cmp[data-mode=curtain] .pair figure.fa .tag{right:8px}
.curtain-ui{display:none}
.cmp[data-mode=curtain] .curtain-ui{display:block;position:absolute;inset:0;z-index:5;pointer-events:none}
.curtain-line{position:absolute;top:0;bottom:0;left:var(--split,50%);width:2px;background:#fff;box-shadow:0 0 0 1px rgba(0,0,0,.45);transform:translateX(-1px)}
.curtain-line span{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);width:28px;height:28px;border-radius:50%;background:#111113;color:#fff;border:2px solid #fff;display:flex;align-items:center;justify-content:center;font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.35)}
.curtain-range{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:ew-resize;pointer-events:auto}
.col{display:flex;flex-direction:column;gap:14px;min-width:0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px}
figure{margin:0;min-width:0;display:flex;flex-direction:column}
.shot-wrap{position:relative;background:var(--subtle);border:1px solid var(--border);border-radius:5px;overflow:hidden;display:flex;align-items:center;justify-content:center;min-height:84px}
.shot-wrap:hover{border-color:var(--border-strong)}
figure img{max-width:100%;max-height:360px;width:auto;height:auto;object-fit:contain;display:block;cursor:zoom-in}
.cmp[data-mode=flip] figure img,.cmp[data-mode=curtain] figure img{max-height:460px}
body.img-full figure img,body.img-full .cmp[data-mode=flip] figure img,body.img-full .cmp[data-mode=curtain] figure img{max-height:none;width:100%}
.zoom-cue{position:absolute;right:8px;bottom:8px;background:rgba(17,17,19,.84);color:#fff;font-size:11px;font-weight:500;padding:2px 7px;border-radius:4px;opacity:0;pointer-events:none;transition:opacity .12s;font-family:var(--mono)}
.shot-wrap:hover .zoom-cue{opacity:1}
.empty{color:var(--muted);border:1px dashed var(--border-strong);border-radius:5px;padding:26px 14px;text-align:center;margin:0;background:var(--subtle);font-size:12.5px}
.tag{display:flex;justify-content:space-between;align-items:baseline;font-weight:600;text-transform:uppercase;font-size:11px;letter-spacing:.05em;color:var(--text-2);margin-bottom:5px;cursor:pointer}
.tag:hover{color:var(--link)}
.tag span{text-transform:none;font-weight:500;letter-spacing:0;color:var(--muted);font-family:var(--mono);font-size:11px}
.name{font-size:11px;margin-top:4px;word-break:break-all;color:var(--muted);font-family:var(--mono);cursor:pointer;display:inline-block}
.name:hover{color:var(--link);text-decoration:underline}
.warn{color:var(--fail-fg);background:var(--fail-bg);border:1px solid var(--fail-bd);border-radius:5px;padding:5px 10px;font-weight:600;font-size:12px;margin:0 0 10px;display:block;width:100%;text-align:left;font-family:inherit}
.warn-btn{cursor:pointer}.warn-btn:hover{border-color:var(--fail-dot)}
.hint{color:var(--nv-fg);background:var(--nv-bg);border:1px solid var(--nv-bd);border-radius:5px;padding:5px 10px;margin:0 0 10px;font-size:12.5px}
.noshots{margin:4px 0 0;font-size:12.5px;font-style:italic}
.rows{margin:0 0 10px;padding-left:20px}
table{border-collapse:collapse;width:100%;background:var(--surface);font-size:12.5px}
td{border:1px solid var(--border);padding:6px 10px;vertical-align:top}
tr:nth-child(even) td{background:var(--subtle)}
tr.tbl-jump{cursor:pointer}
tr.tbl-jump:hover td{background:var(--link-bg)}
td.s{white-space:nowrap;font-weight:700;width:1%;font-family:var(--mono);font-size:11.5px}
.PASS{color:var(--pass-fg)}.FAIL{color:var(--fail-fg)}.NV{color:var(--nv-fg)}
.PASS-MOCK{color:var(--md-fg);font-style:italic}.FAIL-MOCK{color:var(--fail-fg);font-style:italic}
.PASS-MD{color:var(--md-fg)}.FAIL-MD{color:var(--fail-fg)}
.badge{display:inline-flex;align-items:center;border-radius:4px;padding:1px 7px;font-size:11px;font-weight:600;letter-spacing:.02em;white-space:nowrap;line-height:17px;border:1px solid transparent;font-family:var(--mono)}
.badge.PASS{background:var(--pass-bg);color:var(--pass-fg);border-color:var(--pass-bd)}
.badge.FAIL{background:var(--fail-bg);color:var(--fail-fg);border-color:var(--fail-bd)}
.badge.NV{background:var(--nv-bg);color:var(--nv-fg);border-color:var(--nv-bd)}
.badge.PASS-MD{background:var(--md-bg);color:var(--md-fg);border-color:var(--md-bd);font-style:normal}
.badge.FAIL-MD{background:var(--fail-bg);color:var(--fail-fg);border-color:var(--fail-bd);font-style:normal}
.badge.PASS-MOCK{background:var(--md-bg);color:var(--md-fg);border-color:var(--md-bd)}
.badge.FAIL-MOCK{background:var(--fail-bg);color:var(--fail-fg);border-color:var(--fail-bd)}
.badge.NIC{background:var(--muted-bg);color:var(--muted);border-color:var(--border)}
.badge.MOCKED{background:var(--md-bg);color:var(--md-fg);border-color:var(--md-bd)}
.badge.LIVE{background:var(--muted-bg);color:var(--text-2);border-color:var(--border)}
.chip{font-size:11.5px;font-weight:500;color:var(--muted);display:inline-flex;align-items:center;gap:4px}
.kind{font-size:10.5px;font-weight:600;color:var(--muted);text-transform:uppercase;background:var(--subtle);border:1px solid var(--border);border-radius:4px;padding:1px 5px;letter-spacing:.04em;font-family:var(--mono)}
.srcnote{margin:0 0 8px;font-size:12.5px;color:var(--text-2);display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.mock-banner{margin:10px 0 0;padding:10px 12px;border-radius:6px;border:1px solid var(--md-bd);border-left:4px solid var(--md-dot);background:var(--md-bg);color:var(--md-fg);font-size:12.5px;line-height:1.45;display:flex;flex-direction:column;gap:2px}
.mock-banner-harness{border-color:var(--nv-bd);border-left-color:var(--nv-dot);background:var(--nv-bg);color:var(--nv-fg)}
.mock-banner strong{font-size:13px;font-weight:700}
.mock-callout{margin:0 0 10px;padding:8px 11px;border-radius:5px;font-size:12.5px;line-height:1.45;border:1px solid var(--md-bd);border-left:3px solid var(--md-dot);background:var(--md-bg);color:var(--md-fg)}
.mock-callout-harness{border-color:var(--nv-bd);border-left-color:var(--nv-dot);background:var(--nv-bg);color:var(--nv-fg)}
.mock-callout-fail{border-color:var(--fail-bd);border-left-color:var(--fail-dot);background:var(--fail-bg);color:var(--fail-fg)}
.tabs{display:none;gap:4px;flex-wrap:wrap;margin:0 0 8px}.js .tabs{display:flex}
.tab,.mode,.pill{border:1px solid var(--border);background:var(--surface);border-radius:5px;padding:3px 9px;cursor:pointer;font:inherit;font-size:12px;font-weight:500;color:var(--text-2)}
.tab:hover,.mode:hover,.pill:hover{border-color:var(--border-strong);color:var(--text);background:var(--subtle)}
.tab.on,.mode.on{background:var(--ink-btn);border-color:var(--ink-btn);color:var(--ink-btn-fg);font-weight:600}
.stabs{border-bottom:1px solid var(--border);padding-bottom:8px;margin-bottom:10px}
.wtabs .tab{font-family:var(--mono);font-size:11.5px}
.preview-btn{margin-left:auto;border-color:var(--border-strong);color:var(--text)}
.js .src{display:none}.js .src.on{display:block}
.js .vp{display:none}.js .vp.on{display:block}
.vph{display:none}.src.allw .vph,html:not(.js) .vph{display:block}
.vp .cmp{margin-bottom:14px}.vp .cmp:last-child{margin-bottom:0}
.cmphead{display:flex;gap:8px;align-items:center;margin:0 0 8px;flex-wrap:wrap;min-height:26px}
.vname{font-weight:600;font-size:12.5px;color:var(--text);font-family:var(--mono)}
.ctrl{display:none;gap:4px;align-items:center;flex-wrap:wrap;flex:1}.js .ctrl{display:inline-flex}
.now{font-size:11.5px;font-weight:600;color:var(--link);margin-left:4px;font-family:var(--mono)}
.xrefs-bar{display:flex;flex-wrap:wrap;align-items:center;gap:5px;margin-top:10px;padding-top:8px;border-top:1px dashed var(--border);font-size:11.5px}
.xrefs-lbl{color:var(--muted);font-weight:600;text-transform:uppercase;font-size:10.5px;letter-spacing:.04em;margin-right:3px;font-family:var(--mono)}
.xref-chip{display:inline-flex;align-items:center;gap:3px;padding:1px 7px;border-radius:4px;border:1px solid var(--link-border);background:var(--link-bg);color:var(--link);text-decoration:none;font-family:var(--mono);font-size:11px;font-weight:500;cursor:pointer}
.xref-chip:hover{border-color:var(--link);text-decoration:underline}
.xref-chip.xref-in{border-color:var(--border);background:var(--subtle);color:var(--text-2)}
.xref-chip.xref-in:hover{border-color:var(--link);color:var(--link)}
.xref{display:inline;padding:0;border:0;background:none;font:inherit;color:var(--link);cursor:pointer;text-decoration:none;border-bottom:1px dotted var(--link-border)}
.xref:hover{border-bottom-style:solid}
.xref .ev-code{color:var(--link);border-color:var(--link-border);background:var(--link-bg)}
.xref:hover .ev-code{border-color:var(--link)}
.notes{margin-top:10px;border-top:1px solid var(--border);padding-top:8px}
.notes > summary{cursor:pointer;font-weight:600;font-size:12.5px;color:var(--text-2);list-style:none;display:inline-flex;align-items:center;gap:6px;user-select:none;padding:2px 6px;margin:-2px -6px;border-radius:4px}
.notes > summary::-webkit-details-marker{display:none}
.notes > summary::before{content:"▸";font-size:11px;color:var(--muted);transition:transform .12s;display:inline-block;width:11px}
.notes[open] > summary::before{transform:rotate(90deg)}
.notes > summary:hover{color:var(--text);background:var(--muted-bg)}
.notes-meta{font-weight:500;font-size:11px;color:var(--muted);font-family:var(--mono);background:var(--muted-bg);border:1px solid var(--border);border-radius:4px;padding:0 6px;line-height:17px}
.notes dl{margin:8px 0 0;display:grid;grid-template-columns:84px minmax(0,1fr);gap:8px 12px;background:var(--subtle);border:1px solid var(--border);border-radius:5px;padding:10px 12px;font-size:12.5px}
@media(max-width:640px){.notes dl{grid-template-columns:1fr;gap:4px}}
.notes dt{font-weight:600;color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.04em;padding-top:2px;font-family:var(--mono)}
.notes dd{margin:0;overflow-wrap:anywhere;color:var(--text)}
.notes dd > .badge{margin-bottom:6px}
.ev-list{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:5px}
.ev-list li{display:grid;grid-template-columns:72px minmax(0,1fr);align-items:baseline;gap:8px;line-height:1.5;padding:3px 0;border-bottom:1px solid var(--border)}
.ev-list li:last-child{border-bottom:0;padding-bottom:0}
.ev-list li:not(:has(.ev-tag)){grid-template-columns:minmax(0,1fr)}
.ev-tag{font-family:var(--mono);font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;padding:1px 5px;border-radius:3px;border:1px solid var(--border);background:var(--surface);color:var(--muted);text-align:center;white-space:nowrap}
.ev-tag-caveat{color:var(--nv-fg);border-color:var(--nv-bd);background:var(--nv-bg)}
.ev-tag-baseline{color:var(--text-2);border-color:var(--border-strong)}
.ev-tag-mock{color:var(--md-fg);border-color:var(--md-bd);background:var(--md-bg)}
.ev-tag-ticket{color:var(--link);border-color:var(--link-border);background:var(--link-bg)}
.ev-tag-shots{color:var(--text-2)}
.ev-tag-measure{color:var(--text-2)}
.ev-text{min-width:0}
.ev-code{font-family:var(--mono);font-size:11.5px;background:var(--muted-bg);color:var(--text);padding:0 4px;border-radius:3px;border:1px solid var(--border);word-break:break-word}
.um{margin:10px 0 18px}
.pills{display:none;flex-wrap:wrap;gap:4px;margin:0}.js .pills{display:flex}
.pill{font-size:11.5px;padding:2px 7px;border-radius:4px}
.pill.on{background:var(--ink-btn);color:var(--ink-btn-fg);border-color:var(--ink-btn)}
.nav{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:1px}
.navitem{display:grid;grid-template-columns:2em 1fr;gap:2px 6px;padding:6px 8px;border-radius:5px;text-decoration:none;color:inherit;font-size:12px;line-height:1.35;border:1px solid transparent}
.navitem:hover{background:var(--subtle);border-color:var(--border)}
.navitem.active{background:var(--muted-bg);border-color:var(--border-strong)}
.navitem .nn{font-weight:700;color:var(--muted);font-family:var(--mono);font-variant-numeric:tabular-nums}
.navitem.active .nn{color:var(--text)}
.navitem .nav-badges{grid-column:2;display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin-top:2px}
.navitem .badge{font-size:10px;line-height:15px;padding:0 5px}
.navitem .nav-sub{grid-column:2;font-size:10.5px;line-height:1.3;color:var(--muted);margin-top:1px}
.navitem[data-mock="only"]{border-left:2px solid var(--nv-dot)}
.navitem[data-mock="only"] .nav-sub{color:var(--nv-fg);font-weight:500}
.navitem[data-mock="data"]{border-left:2px solid var(--md-dot)}
.navitem[data-mock="data"] .nav-sub{color:var(--md-fg);font-weight:500}
.navitem[data-triage="ok"] .nn::after{content:"✓";color:var(--pass-dot);margin-left:2px}
.navitem[data-triage="flag"] .nn::after{content:"⚑";color:var(--fail-dot);margin-left:2px}
.nt{overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
main > details{margin-top:12px;background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);padding:10px 14px}
main > details > summary{cursor:pointer;font-weight:600;font-size:13px;color:var(--text);list-style:none;display:flex;align-items:center;gap:8px;user-select:none}
main > details > summary::-webkit-details-marker{display:none}
main > details > summary::before{content:"▸";font-size:11px;color:var(--muted);transition:transform .12s;display:inline-block;width:11px}
main > details[open] > summary::before{transform:rotate(90deg)}
main > details[open] > summary{margin-bottom:10px;padding-bottom:8px;border-bottom:1px solid var(--border)}
main > details ul{margin:0;padding-left:20px;font-family:var(--mono);font-size:12px;color:var(--text-2)}
pre{white-space:pre-wrap;background:var(--subtle);border:1px solid var(--border);padding:12px 14px;border-radius:5px;font-family:var(--mono);font-size:12px;line-height:1.5;max-height:70vh;overflow:auto;margin:0}
/* ---- Visual Diff Studio Lightbox ---- */
.lb{position:fixed;inset:0;z-index:100;background:#0b0b0e;color:#f4f4f6;display:flex;flex-direction:column;user-select:none}
.lb[data-matte="light"] .lb-body{background:#e4e4e7}
.lb[data-matte="check"] .lb-body{background-color:#1a1a1f;background-image:linear-gradient(45deg,#25252d 25%,transparent 25%),linear-gradient(-45deg,#25252d 25%,transparent 25%),linear-gradient(45deg,transparent 75%,#25252d 75%),linear-gradient(-45deg,transparent 75%,#25252d 75%);background-size:20px 20px;background-position:0 0,0 10px,10px -10px,-10px 0}
.lbbar{display:flex;gap:8px;justify-content:space-between;align-items:center;padding:8px 14px;background:#131318;border-bottom:1px solid #272730;flex-wrap:wrap;flex-shrink:0}
.lbmeta{display:flex;align-items:center;gap:8px;min-width:0;max-width:360px}
.lbcap{font-size:12px;font-family:var(--mono);color:#c4c4cc;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.lbmodes{display:inline-flex;gap:2px;background:#0b0b0e;border:1px solid #272730;border-radius:6px;padding:2px}
.lbmodes button{border:0;background:transparent;color:#a1a1aa;border-radius:4px;padding:4px 9px;cursor:pointer;font:inherit;font-size:12px;font-weight:500}
.lbmodes button:hover{color:#fff}
.lbmodes button.on{background:#272730;color:#fff;font-weight:600}
.lbbtns{display:flex;gap:4px;flex-wrap:wrap;align-items:center}
.lbbtns button,.lbsub button,.lbsub select{border:1px solid #2e2e38;background:#1b1b22;color:#e4e4e7;border-radius:5px;padding:4px 8px;cursor:pointer;font:inherit;font-size:12px;font-weight:500}
.lbbtns button:hover,.lbsub button:hover{background:#262630;border-color:#454554;color:#fff}
.lbbtns button.on,.lbsub button.on{background:#0969da;border-color:#0969da;color:#fff}
.lbsub{display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:6px 14px;background:#101014;border-bottom:1px solid #22222b;font-size:12px;color:#a1a1aa;flex-shrink:0}
.lbsub label{display:inline-flex;align-items:center;gap:6px;font-family:var(--mono);font-size:11.5px}
.lbsub input[type=range]{width:130px;accent-color:#58a6ff}
.lbstat{font-family:var(--mono);font-size:11.5px;color:#f4f4f6;background:#1c1c24;border:1px solid #2e2e38;padding:2px 8px;border-radius:4px}
.lb-body{flex:1;position:relative;overflow:hidden;background:#0e0e12;display:flex;flex-direction:column}
.stage{flex:1;overflow:auto;display:flex;padding:20px;position:relative}
.stage img,.lb-sbs img,.lb-overlay img,.lb-diff canvas{background:#fff;box-shadow:0 8px 32px rgba(0,0,0,.45);display:block}
.stage img{margin:auto;max-width:100%;max-height:calc(100vh - 170px);cursor:zoom-in}
.lb.full .stage img{max-width:none;max-height:none;cursor:grab}
.lb.dragging .stage,.lb.dragging .stage img,.lb.dragging .lb-sbs-pane{cursor:grabbing!important}
.lb.pixelated img,.lb.pixelated canvas{image-rendering:pixelated}
.lb-sbs{flex:1;overflow:hidden;display:grid;grid-template-columns:1fr 1fr;gap:1px;background:#272730}
@media(max-width:860px){.lb-sbs{grid-template-columns:1fr}}
.lb-sbs-pane{overflow:auto;background:inherit;display:flex;flex-direction:column;padding:12px;position:relative}
.lb-sbs-head{position:sticky;top:0;left:0;z-index:3;display:flex;justify-content:space-between;align-items:center;padding:4px 8px;margin-bottom:8px;background:rgba(19,19,24,.9);border:1px solid #272730;border-radius:4px;font-family:var(--mono);font-size:11.5px;color:#d4d4d8}
.lb-sbs-pane img{margin:auto;max-width:100%;height:auto}
.lb.full .lb-sbs-pane img{max-width:none}
.lb-overlay{flex:1;overflow:auto;display:flex;padding:20px;position:relative}
.lb-ov-frame{margin:auto;position:relative;display:inline-block;line-height:0}
.lb-ov-frame img{max-width:100%;max-height:calc(100vh - 180px);width:auto;height:auto}
.lb.full .lb-ov-frame img{max-width:none;max-height:none}
.lb-ov-top{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;pointer-events:none}
.lb-ov-curtain{position:absolute;inset:0;z-index:4;pointer-events:none}
.lb-ov-line{position:absolute;top:0;bottom:0;left:var(--lbsplit,50%);width:2px;background:#fff;box-shadow:0 0 0 1px rgba(0,0,0,.6);transform:translateX(-1px)}
.lb-ov-line span{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);width:30px;height:30px;border-radius:50%;background:#0969da;color:#fff;border:2px solid #fff;display:flex;align-items:center;justify-content:center;font-size:13px;box-shadow:0 2px 10px rgba(0,0,0,.5)}
.lb-ov-range{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;cursor:ew-resize;pointer-events:auto}
.lb-ov-badge{position:absolute;top:10px;z-index:5;background:rgba(11,11,14,.84);color:#fff;font-family:var(--mono);font-size:11px;line-height:1.4;padding:3px 8px;border-radius:4px;border:1px solid rgba(255,255,255,.18);pointer-events:none}
.lb-ov-badge.b{left:10px}.lb-ov-badge.a{right:10px}
.lb-diff{flex:1;overflow:auto;display:flex;padding:20px;position:relative}
.lb-diff canvas{margin:auto;max-width:100%;max-height:calc(100vh - 180px)}
.lb.full .lb-diff canvas{max-width:none;max-height:none}
.lb-xhair{position:absolute;inset:0;pointer-events:none;z-index:12;overflow:hidden}
.lb-xh-h{position:absolute;left:0;right:0;height:1px;background:rgba(56,189,248,.75)}
.lb-xh-v{position:absolute;top:0;bottom:0;width:1px;background:rgba(56,189,248,.75)}
.lb-xh-hud{position:absolute;background:rgba(11,11,14,.9);color:#38bdf8;border:1px solid rgba(56,189,248,.4);font-family:var(--mono);font-size:11px;padding:2px 6px;border-radius:4px;white-space:nowrap}
.lb-strip{display:flex;align-items:center;gap:6px;padding:6px 14px;background:#131318;border-top:1px solid #272730;overflow-x:auto;flex-shrink:0}
.lb-thumb{display:inline-flex;align-items:center;gap:6px;padding:3px 7px;border:1px solid #272730;background:#1b1b22;color:#a1a1aa;border-radius:4px;cursor:pointer;font-family:var(--mono);font-size:11px;flex-shrink:0}
.lb-thumb:hover{border-color:#52525b;color:#fff}
.lb-thumb.on{border-color:#58a6ff;background:#1e293b;color:#fff}
.lb-thumb img{width:28px;height:20px;object-fit:cover;border-radius:2px;background:#fff}
.lbfoot{padding:5px 14px;font-size:11px;font-family:var(--mono);color:#71717a;text-align:center;border-top:1px solid #1e1e26;background:#0e0e12;flex-shrink:0}
body.lbopen{overflow:hidden}
.btt{position:fixed;right:20px;bottom:20px;z-index:40;border:1px solid var(--border-strong);background:var(--surface);color:var(--text);border-radius:6px;padding:6px 11px;font:inherit;font-size:12px;font-weight:600;cursor:pointer;box-shadow:0 4px 12px rgba(0,0,0,.1)}
.btt:hover{border-color:var(--link);color:var(--link)}
.toast{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:200;background:#18181b;color:#f4f4f6;border:1px solid #3f3f46;padding:6px 14px;border-radius:6px;font-family:var(--mono);font-size:12px;box-shadow:0 8px 24px rgba(0,0,0,.28);pointer-events:none}
.modal-bg{position:fixed;inset:0;z-index:150;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;padding:20px}
.modal{background:var(--surface);color:var(--text);border:1px solid var(--border-strong);border-radius:8px;max-width:520px;width:100%;padding:16px 18px;box-shadow:0 16px 40px rgba(0,0,0,.3)}
.modal-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;padding-bottom:8px;border-bottom:1px solid var(--border)}
.modal-head h3{margin:0;font-size:14px}
.kbd-grid{display:grid;grid-template-columns:110px 1fr;gap:6px 12px;font-size:12.5px;align-items:center}
kbd{font-family:var(--mono);font-size:11px;background:var(--muted-bg);border:1px solid var(--border-strong);border-radius:4px;padding:1px 6px;color:var(--text)}
"""

SCRIPT = r"""
(function(){
var d=document;d.documentElement.className+=' js';
function all(r,s){return Array.prototype.slice.call(r.querySelectorAll(s));}
function kids(e,c){return Array.prototype.filter.call(e.children,function(x){return x.classList.contains(c);});}
all(d,'img[data-ref]').forEach(function(i){var s=d.getElementById(i.getAttribute('data-ref'));if(s){i.src=s.src;}});

var toastEl=d.getElementById('toast'),toastTimer=0;
function toast(msg){
  if(!toastEl){return;}
  toastEl.textContent=msg;toastEl.hidden=false;
  clearTimeout(toastTimer);toastTimer=setTimeout(function(){toastEl.hidden=true;},2000);
}
function copyText(txt,label){
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(txt).then(function(){toast(label||'Copied');}).catch(function(){toast('Copy failed');});
  }else{
    var ta=d.createElement('textarea');ta.value=txt;ta.style.position='fixed';ta.style.opacity='0';
    d.body.appendChild(ta);ta.select();try{d.execCommand('copy');toast(label||'Copied');}catch(e){}
    d.body.removeChild(ta);
  }
}

// ---- Theme ----
var themeKey='ev-theme';
try{if(localStorage.getItem(themeKey)==='dark'){d.documentElement.setAttribute('data-theme','dark');}}catch(e){}
var themeBtn=d.getElementById('theme-toggle');
function syncThemeBtn(){if(themeBtn){themeBtn.textContent=d.documentElement.getAttribute('data-theme')==='dark'?'☀ Light':'☾ Dark';}}
syncThemeBtn();

// ---- Filters & Search ----
var activeFilter='all',searchQuery='',searchInput=d.getElementById('row-search');
var fstat=d.getElementById('filter-status'),fcount=d.getElementById('filter-count');
function applyFilters(){
  var q=searchQuery.trim().toLowerCase(),total=0,shown=0;
  all(d,'.pill').forEach(function(p){p.classList.toggle('on',p.getAttribute('data-filter')===activeFilter);});
  all(d,'section.card.row[data-cats]').forEach(function(card){
    total++;
    var catOk=activeFilter==='all'||(' '+card.getAttribute('data-cats')+' ').indexOf(' '+activeFilter+' ')>-1;
    var txtOk=!q||card.textContent.toLowerCase().indexOf(q)>-1;
    var vis=catOk&&txtOk;
    card.hidden=!vis;
    if(vis){shown++;}
    var nav=d.querySelector('.navitem[href="#'+card.id+'"]');
    if(nav&&nav.parentNode){nav.parentNode.hidden=!vis;}
  });
  if(fstat&&fcount){
    var filtering=activeFilter!=='all'||!!q;
    fstat.hidden=!filtering;
    if(filtering){fcount.textContent='Showing '+shown+' of '+total+' rows';}
  }
}
function setFilter(f){activeFilter=f;applyFilters();}
if(searchInput){searchInput.addEventListener('input',function(){searchQuery=searchInput.value;applyFilters();});}

// ---- Jump & Highlight ----
function jumpToRow(id){
  var tgt=d.getElementById(id);if(!tgt){return;}
  if(tgt.hidden){activeFilter='all';searchQuery='';if(searchInput){searchInput.value='';}applyFilters();}
  if(tgt.tagName==='DETAILS'){tgt.open=true;}
  tgt.scrollIntoView({behavior:'smooth',block:'start'});
  tgt.classList.remove('pulse');void tgt.offsetWidth;tgt.classList.add('pulse');
  setFocusedCard(tgt);
}
var focusedCard=null;
function setFocusedCard(card){
  if(focusedCard){focusedCard.classList.remove('kbd-focus');}
  focusedCard=card&&card.classList&&card.classList.contains('row')?card:null;
  if(focusedCard){focusedCard.classList.add('kbd-focus');}
}

// ---- Reviewer Triage (localStorage) ----
var triageKey='ev-triage:'+(d.title||'run');
var triageState={};
try{triageState=JSON.parse(localStorage.getItem(triageKey)||'{}')||{};}catch(e){triageState={};}
var revStat=d.getElementById('rev-stat');
function applyTriageUI(){
  var cards=all(d,'section.card.row'),done=0,flagged=0;
  cards.forEach(function(c){
    var st=triageState[c.id]||'';
    if(st){c.setAttribute('data-triage',st);done++;if(st==='flag'){flagged++;}}
    else{c.removeAttribute('data-triage');}
    all(c,'.triage-btn').forEach(function(b){b.classList.toggle('on',b.getAttribute('data-triage')===st);});
    var nav=d.querySelector('.navitem[href="#'+c.id+'"]');
    if(nav){if(st){nav.setAttribute('data-triage',st);}else{nav.removeAttribute('data-triage');}}
  });
  if(revStat){revStat.textContent=done+'/'+cards.length+' reviewed'+(flagged?' · '+flagged+' flagged':'');}
}
applyTriageUI();
function toggleTriage(rowId,val){
  triageState[rowId]=(triageState[rowId]===val)?'':val;
  if(!triageState[rowId]){delete triageState[rowId];}
  try{localStorage.setItem(triageKey,JSON.stringify(triageState));}catch(e){}
  applyTriageUI();
}
function exportReview(){
  var lines=['# '+d.title+' — Review Summary',''];
  var cards=all(d,'section.card.row');
  var ok=[],fl=[],un=[];
  cards.forEach(function(c){
    var rn=c.querySelector('.rn'),tk=c.querySelector('.task'),bd=c.querySelector('.rowhead .badge');
    var item='- '+(rn?rn.textContent:'Row')+' ['+(bd?bd.textContent:'?')+']: '+(tk?tk.textContent.trim():'');
    var st=triageState[c.id];
    if(st==='ok'){ok.push(item);}else if(st==='flag'){fl.push(item);}else{un.push(item);}
  });
  if(fl.length){lines.push('## Flagged ('+fl.length+')');lines=lines.concat(fl,['']);}
  if(ok.length){lines.push('## Approved ('+ok.length+')');lines=lines.concat(ok,['']);}
  if(un.length){lines.push('## Unreviewed ('+un.length+')');lines=lines.concat(un,['']);}
  copyText(lines.join('\n'),'Copied Markdown review summary');
}

// ---- Card compare helpers ----
function now(cmp){
  var on=cmp.querySelector('figure.on'),n=cmp.querySelector('.now');
  if(n){n.textContent=cmp.getAttribute('data-mode')==='flip'&&on?'showing '+(on.classList.contains('fb')?'Before':'After'):'';}
}
all(d,'.cmp').forEach(now);
d.addEventListener('input',function(ev){
  var t=ev.target;
  if(t.classList&&t.classList.contains('curtain-range')){
    var cmp=t.closest('.cmp');if(cmp){cmp.style.setProperty('--split',t.value+'%');}
  }
});

// ---- Visual Diff Studio Lightbox ----
var lb=d.getElementById('lb'),lbbody=d.getElementById('lbbody');
var lbimg=d.getElementById('lbimg'),lbcap=d.getElementById('lbcap'),lbside=d.getElementById('lbside');
var lbstage=d.getElementById('lbstage'),lbsbsWrap=d.getElementById('lbsbswrap');
var lbsbs1=d.getElementById('lbsbs1'),lbsbs2=d.getElementById('lbsbs2'),lbsbs1cap=d.getElementById('lbsbs1cap'),lbsbs2cap=d.getElementById('lbsbs2cap');
var lbsbsP1=d.getElementById('lbsbsp1'),lbsbsP2=d.getElementById('lbsbsp2');
var lbovWrap=d.getElementById('lbovwrap'),lbovB=d.getElementById('lbovb'),lbovA=d.getElementById('lbova');
var lbovCurt=d.getElementById('lbovcurt'),lbovRange=d.getElementById('lbovrange');
var lbovLblB=d.getElementById('lbovlblb'),lbovLblA=d.getElementById('lbovlbla');
var lbdiffWrap=d.getElementById('lbdiffwrap'),lbdiffCanvas=d.getElementById('lbdiffcanvas'),lbdiffStat=d.getElementById('lbdiffstat');
var lbsub=d.getElementById('lbsub'),lbsubCurt=d.getElementById('lbsub-curt'),lbsubOnion=d.getElementById('lbsub-onion'),lbsubDiff=d.getElementById('lbsub-diff');
var lbcurtVal=d.getElementById('lbcurtval'),lbonionRange=d.getElementById('lbonionrange'),lbonionVal=d.getElementById('lbonionval');
var lbthreshRange=d.getElementById('lbthreshrange'),lbthreshVal=d.getElementById('lbthreshval'),lbdiffOnlyBtn=d.getElementById('lbdiffonly');
var lbticketSel=d.getElementById('lbticketsel'),lbticketWrap=d.getElementById('lbticketwrap');
var lbstrip=d.getElementById('lbstrip'),lbfit=d.getElementById('lbfit');
var lbxhair=d.getElementById('lbxhair'),lbxhH=d.getElementById('lbxhh'),lbxhV=d.getElementById('lbxhv'),lbxhHud=d.getElementById('lbxhhud');
var lbpixBtn=d.getElementById('lbpixbtn'),lbxhBtn=d.getElementById('lbxhbtn'),lbmatteBtn=d.getElementById('lbmattebtn');

var items=[],pairA=null,pairB=null,idx=0,zoom=0,mode='single';
var onionAlpha=0.5,diffThresh=16,diffOnly=false,matteIdx=0,mattes=['dark','light','check'];
var xhairOn=false,ticketOverrideFig=null;

function allTicketFigs(){return all(d,'.shot-wrap[data-ticket-id]').map(function(w){return w.closest('figure');}).filter(Boolean);}
function figPath(f){var w=f&&f.querySelector('.shot-wrap');return (w&&w.getAttribute('data-path'))||(f&&f.querySelector('.name')?f.querySelector('.name').textContent:'');}
function populateTicketPicker(){
  if(!lbticketSel||!lbticketWrap){return;}
  var tfigs=allTicketFigs();
  if(!tfigs.length){lbticketWrap.hidden=true;return;}
  lbticketWrap.hidden=false;
  while(lbticketSel.firstChild){lbticketSel.removeChild(lbticketSel.firstChild);}
  var o0=d.createElement('option');o0.value='';o0.textContent='Compare w/ Ticket…';lbticketSel.appendChild(o0);
  tfigs.forEach(function(f){
    var w=f.querySelector('.shot-wrap');
    var o=d.createElement('option');
    o.value=w?w.getAttribute('data-ticket-id'):'';
    var p=figPath(f)||o.value;
    o.textContent=p.split('/').pop();
    lbticketSel.appendChild(o);
  });
}
populateTicketPicker();

function figLabel(f){
  if(!f){return '';}
  var t=f.querySelector('.tag'),n=figPath(f);
  return (t?t.textContent.trim():'')+(n?' · '+n:'');
}
function figShort(f){
  if(!f){return '';}
  var side=f.classList.contains('fb')?'Before':(f.classList.contains('fa')?'After':'Ticket');
  var p=figPath(f)||'';
  var m=p.match(/(\d+x\d+)/);
  return side+(m?' '+m[1]:'');
}
function getPairFigs(){
  if(ticketOverrideFig&&items[idx]){
    return [ticketOverrideFig,items[idx]];
  }
  if(pairB&&pairA){return [pairB,pairA];}
  if(items.length>=2){return [items[0],items[1]];}
  return [items[0]||null,null];
}
function setLbMode(m){
  var pair=getPairFigs();
  var canCompare=!!(pair[0]&&pair[1]);
  if(!canCompare&&m!=='single'){m='single';}
  mode=m;
  all(lb,'[data-lbmode]').forEach(function(b){
    b.classList.toggle('on',b.getAttribute('data-lbmode')===mode);
    if(b.getAttribute('data-lbmode')!=='single'){b.disabled=!canCompare;}
  });
  var sbsBtn=d.getElementById('lbsbs');
  if(sbsBtn){sbsBtn.classList.toggle('on',mode==='sbs');}
  show();
}
function applyZoom(){
  var isFull=zoom>0;
  lb.classList.toggle('full',isFull);
  lbfit.textContent=isFull?Math.round(zoom*100)+'%':'Fit';
  function sizeImg(el){
    if(!el){return;}
    if(!isFull){el.style.width='';}
    else if(el.naturalWidth){el.style.width=Math.round(el.naturalWidth*zoom)+'px';}
  }
  sizeImg(lbimg);sizeImg(lbsbs1);sizeImg(lbsbs2);sizeImg(lbovB);
  if(lbovA){lbovA.style.width=isFull&&lbovB&&lbovB.naturalWidth?Math.round(lbovB.naturalWidth*zoom)+'px':'';}
  if(lbdiffCanvas){
    if(!isFull){lbdiffCanvas.style.width='';}
    else if(lbdiffCanvas.width){lbdiffCanvas.style.width=Math.round(lbdiffCanvas.width*zoom)+'px';}
  }
}
function computeDiff(src1,src2){
  if(!lbdiffCanvas||!lbdiffStat){return;}
  var i1=new Image(),i2=new Image(),loaded=0;
  function done(){
    loaded++;if(loaded<2){return;}
    var w=Math.max(i1.naturalWidth||0,i2.naturalWidth||0);
    var h=Math.max(i1.naturalHeight||0,i2.naturalHeight||0);
    if(!w||!h){lbdiffStat.textContent='Cannot compute diff';return;}
    var c1=d.createElement('canvas'),c2=d.createElement('canvas');
    c1.width=c2.width=lbdiffCanvas.width=w;c1.height=c2.height=lbdiffCanvas.height=h;
    var x1=c1.getContext('2d'),x2=c2.getContext('2d'),xo=lbdiffCanvas.getContext('2d');
    x1.fillStyle='#ffffff';x1.fillRect(0,0,w,h);x1.drawImage(i1,0,0);
    x2.fillStyle='#ffffff';x2.fillRect(0,0,w,h);x2.drawImage(i2,0,0);
    try{
      var d1=x1.getImageData(0,0,w,h).data,d2=x2.getImageData(0,0,w,h).data;
      var out=xo.createImageData(w,h),od=out.data;
      var changed=0,total=w*h,th=diffThresh;
      for(var p=0;p<od.length;p+=4){
        var dr=Math.abs(d1[p]-d2[p]),dg=Math.abs(d1[p+1]-d2[p+1]),db=Math.abs(d1[p+2]-d2[p+2]);
        var diff=Math.max(dr,dg,db);
        if(diff>th){
          changed++;
          od[p]=244;od[p+1]=63;od[p+2]=94;od[p+3]=255;
        }else if(diffOnly){
          od[p]=18;od[p+1]=18;od[p+2]=22;od[p+3]=255;
        }else{
          var g=Math.round((d2[p]*0.3+d2[p+1]*0.59+d2[p+2]*0.11)*0.45+20);
          od[p]=g;od[p+1]=g;od[p+2]=g;od[p+3]=255;
        }
      }
      xo.putImageData(out,0,0);
      var pct=((changed*100)/total).toFixed(2);
      var sizeNote=(i1.naturalWidth!==i2.naturalWidth||i1.naturalHeight!==i2.naturalHeight)?
        ' · size mismatch ('+i1.naturalWidth+'x'+i1.naturalHeight+' vs '+i2.naturalWidth+'x'+i2.naturalHeight+')':'';
      lbdiffStat.textContent=pct+'% changed ('+changed.toLocaleString()+' / '+total.toLocaleString()+' px)'+sizeNote;
      applyZoom();
    }catch(e){
      lbdiffStat.textContent='Pixel diff unavailable in this browser context';
    }
  }
  i1.onload=done;i2.onload=done;i1.src=src1;i2.src=src2;
}
function renderFilmstrip(){
  if(!lbstrip){return;}
  while(lbstrip.firstChild){lbstrip.removeChild(lbstrip.firstChild);}
  if(items.length<=1){lbstrip.hidden=true;return;}
  lbstrip.hidden=false;
  items.forEach(function(f,i){
    var img=f.querySelector('img');if(!img){return;}
    var btn=d.createElement('button');btn.type='button';btn.className='lb-thumb'+(i===idx?' on':'');
    var ti=d.createElement('img');ti.src=img.src;ti.alt='';
    var sp=d.createElement('span');sp.textContent=figShort(f);
    btn.appendChild(ti);btn.appendChild(sp);
    btn.addEventListener('click',function(){idx=i;if(mode!=='single'){mode='single';}show();});
    lbstrip.appendChild(btn);
  });
}
function show(){
  var f=items[idx];if(!f){return;}
  var img=f.querySelector('img');if(!img){return;}
  var pair=getPairFigs();
  var p1=pair[0]&&pair[0].querySelector('img'),p2=pair[1]&&pair[1].querySelector('img');
  lbstage.hidden=true;lbsbsWrap.hidden=true;lbovWrap.hidden=true;lbdiffWrap.hidden=true;
  lbsubCurt.hidden=true;lbsubOnion.hidden=true;lbsubDiff.hidden=true;
  if(mode==='sbs'&&p1&&p2){
    lbsbsWrap.hidden=false;
    lbsbs1.src=p1.src;lbsbs2.src=p2.src;
    lbsbs1cap.textContent=figLabel(pair[0]);lbsbs2cap.textContent=figLabel(pair[1]);
    lbside.textContent='Side by side';lbside.className='badge LIVE';
    lbcap.textContent='Synced zoom & pan · '+figShort(pair[0])+' vs '+figShort(pair[1]);
  }else if((mode==='curtain'||mode==='onion')&&p1&&p2){
    lbovWrap.hidden=false;
    lbovB.src=p1.src;lbovA.src=p2.src;
    lbovLblB.textContent=figShort(pair[0]);lbovLblA.textContent=figShort(pair[1]);
    if(mode==='curtain'){
      lbsubCurt.hidden=false;lbovCurt.hidden=false;
      lbovA.style.opacity='1';
      var sp=lbovRange.value+'%';
      lbovWrap.style.setProperty('--lbsplit',sp);
      lbovA.style.clipPath='inset(0 0 0 '+sp+')';
      lbcurtVal.textContent=sp;
      lbside.textContent='Curtain';lbside.className='badge LIVE';
      lbcap.textContent=figShort(pair[0])+' | '+figShort(pair[1]);
    }else{
      lbsubOnion.hidden=false;lbovCurt.hidden=true;
      lbovA.style.clipPath='none';
      lbovA.style.opacity=String(onionAlpha);
      lbonionVal.textContent=Math.round(onionAlpha*100)+'%';
      lbside.textContent='Onion';lbside.className='badge LIVE';
      lbcap.textContent=figShort(pair[0])+' + '+figShort(pair[1])+' ('+Math.round(onionAlpha*100)+'%)';
    }
  }else if(mode==='diff'&&p1&&p2){
    lbdiffWrap.hidden=false;lbsubDiff.hidden=false;
    lbside.textContent='Pixel diff';lbside.className='badge FAIL';
    lbcap.textContent=figShort(pair[0])+' vs '+figShort(pair[1]);
    computeDiff(p1.src,p2.src);
  }else{
    mode='single';
    lbstage.hidden=false;
    lbimg.src=img.src;
    var side=f.classList.contains('fb')?'Before':(f.classList.contains('fa')?'After':'Ticket');
    lbside.textContent=side;lbside.className='badge '+(side==='After'?'PASS':'LIVE');
    lbcap.textContent=figLabel(f)+(items.length>1?'  ('+(idx+1)+'/'+items.length+')':'');
  }
  all(lb,'[data-lbmode]').forEach(function(b){b.classList.toggle('on',b.getAttribute('data-lbmode')===mode);});
  lbsub.hidden=lbsubCurt.hidden&&lbsubOnion.hidden&&lbsubDiff.hidden&&lbticketWrap.hidden;
  applyZoom();
  renderFilmstrip();
}
function openLb(img,preferredMode){
  var cmp=img.closest('.cmp');
  var card=img.closest('.card');
  var scope=cmp||card||d.body;
  var cmpFigs=cmp?all(cmp,'figure').filter(function(f){return f.querySelector('img');}):[];
  pairB=cmpFigs.find(function(f){return f.classList.contains('fb');})||null;
  pairA=cmpFigs.find(function(f){return f.classList.contains('fa');})||null;
  // Filmstrip holds all images in the card (or ticket ref) so reviewer can hop viewports inside the inspector.
  items=all(card||scope,'figure').filter(function(f){return f.querySelector('img');});
  if(!items.length){items=cmpFigs;}
  var curFig=img.closest('figure');
  idx=Math.max(0,items.indexOf(curFig));
  ticketOverrideFig=null;
  if(lbticketSel){lbticketSel.value='';}
  var multi=items.length>=2;
  zoom=0;
  var canCompare=!!(pairB&&pairA);
  mode=preferredMode||(canCompare?'sbs':'single');
  if(!canCompare&&mode!=='single'){mode='single';}
  var sbsBtn=d.getElementById('lbsbs');if(sbsBtn){sbsBtn.hidden=!canCompare;}
  all(lb,'[data-lb="prev"],[data-lb="next"],[data-lb="swap"]').forEach(function(x){x.hidden=!multi;});
  all(lb,'[data-lbmode]').forEach(function(b){if(b.getAttribute('data-lbmode')!=='single'){b.disabled=!canCompare;}});
  lb.hidden=false;d.body.classList.add('lbopen');
  show();
}
function closeLb(){
  lb.hidden=true;lbimg.removeAttribute('src');lbsbs1.removeAttribute('src');lbsbs2.removeAttribute('src');
  lbovB.removeAttribute('src');lbovA.removeAttribute('src');
  zoom=0;mode='single';ticketOverrideFig=null;lb.classList.remove('full');lbimg.style.width='';d.body.classList.remove('lbopen');
}
function step(n){
  if(!items.length){return;}
  if(mode!=='single'){mode='single';}
  idx=(idx+n+items.length)%items.length;
  var f=items[idx],cmp=f.closest('.cmp');
  if(cmp){
    var cf=all(cmp,'figure').filter(function(x){return x.querySelector('img');});
    pairB=cf.find(function(x){return x.classList.contains('fb');})||null;
    pairA=cf.find(function(x){return x.classList.contains('fa');})||null;
  }
  show();
}
function swapBeforeAfter(){
  if(pairB&&pairA){
    var cur=items[idx];
    var target=(cur===pairB)?pairA:pairB;
    var ti=items.indexOf(target);
    if(ti>=0){idx=ti;mode='single';show();return;}
  }
  step(1);
}

// Lightbox sliders & controls
if(lbovRange){lbovRange.addEventListener('input',function(){
  var sp=lbovRange.value+'%';lbovWrap.style.setProperty('--lbsplit',sp);
  lbovA.style.clipPath='inset(0 0 0 '+sp+')';lbcurtVal.textContent=sp;
});}
if(lbonionRange){lbonionRange.addEventListener('input',function(){
  onionAlpha=Number(lbonionRange.value)/100;lbovA.style.opacity=String(onionAlpha);
  lbonionVal.textContent=lbonionRange.value+'%';
});}
if(lbthreshRange){lbthreshRange.addEventListener('input',function(){
  diffThresh=Number(lbthreshRange.value);lbthreshVal.textContent=String(diffThresh);
  if(mode==='diff'){show();}
});}
if(lbticketSel){lbticketSel.addEventListener('change',function(){
  var v=lbticketSel.value;
  var tw=v?d.querySelector('.shot-wrap[data-ticket-id="'+v+'"]'):null;
  ticketOverrideFig=tw?tw.closest('figure'):null;
  if(ticketOverrideFig&&mode==='single'){mode='sbs';}
  all(lb,'[data-lbmode]').forEach(function(b){
    if(b.getAttribute('data-lbmode')!=='single'){b.disabled=!(ticketOverrideFig||(pairB&&pairA));}
  });
  show();
});}

// Synced scroll in Side-by-side mode
var syncLock=false;
function syncScroll(src,dst){
  if(syncLock){return;}
  syncLock=true;dst.scrollLeft=src.scrollLeft;dst.scrollTop=src.scrollTop;
  requestAnimationFrame(function(){syncLock=false;});
}
if(lbsbsP1&&lbsbsP2){
  lbsbsP1.addEventListener('scroll',function(){syncScroll(lbsbsP1,lbsbsP2);},{passive:true});
  lbsbsP2.addEventListener('scroll',function(){syncScroll(lbsbsP2,lbsbsP1);},{passive:true});
}

// Wheel zoom & Drag-to-pan in Lightbox
if(lbbody){
  lbbody.addEventListener('wheel',function(ev){
    if(lb.hidden){return;}
    if(!ev.ctrlKey&&!ev.metaKey&&Math.abs(ev.deltaY)<4){return;}
    if(ev.ctrlKey||ev.metaKey||zoom>0){
      ev.preventDefault();
      var base=zoom||1;
      var next=ev.deltaY<0?Math.min(6,base*1.18):Math.max(0.25,base/1.18);
      zoom=(Math.abs(next-1)<0.05&&ev.deltaY>0&&base<=1)?0:next;
      applyZoom();
    }
  },{passive:false});
  var drag=null;
  lbbody.addEventListener('mousedown',function(ev){
    if(ev.button!==0||zoom===0){return;}
    if(ev.target.tagName==='INPUT'||ev.target.tagName==='BUTTON'){return;}
    var sc=ev.target.closest('.stage,.lb-sbs-pane,.lb-overlay,.lb-diff');
    if(!sc){return;}
    drag={sc:sc,x:ev.clientX,y:ev.clientY,sl:sc.scrollLeft,st:sc.scrollTop};
    lb.classList.add('dragging');ev.preventDefault();
  });
  window.addEventListener('mousemove',function(ev){
    if(drag){
      drag.sc.scrollLeft=drag.sl-(ev.clientX-drag.x);
      drag.sc.scrollTop=drag.st-(ev.clientY-drag.y);
    }
    if(xhairOn&&!lb.hidden&&lbxhair){
      var r=lbbody.getBoundingClientRect();
      var x=ev.clientX-r.left,y=ev.clientY-r.top;
      lbxhH.style.top=y+'px';lbxhV.style.left=x+'px';
      var t=ev.target;
      var coord='X:'+Math.round(x)+' Y:'+Math.round(y);
      if(t&&(t.tagName==='IMG'||t.tagName==='CANVAS')){
        var ir=t.getBoundingClientRect();
        var nw=t.naturalWidth||t.width||ir.width,nh=t.naturalHeight||t.height||ir.height;
        var ix=Math.round((ev.clientX-ir.left)*(nw/Math.max(1,ir.width)));
        var iy=Math.round((ev.clientY-ir.top)*(nh/Math.max(1,ir.height)));
        coord='px ('+ix+', '+iy+')';
      }
      lbxhHud.textContent=coord;
      lbxhHud.style.left=Math.min(r.width-130,x+12)+'px';
      lbxhHud.style.top=Math.max(8,y-26)+'px';
    }
  });
  window.addEventListener('mouseup',function(){if(drag){drag=null;lb.classList.remove('dragging');}});
}

// ---- Notes Toggle ----
var notesToggle=d.getElementById('notes-toggle');
function syncNotesBtn(){
  if(!notesToggle){return;}
  var ns=all(d,'details.notes');
  var anyClosed=ns.some(function(x){return !x.open;});
  notesToggle.textContent=anyClosed?'Expand all notes':'Collapse all notes';
}
syncNotesBtn();

// ---- Global Click Delegation ----
var kbdModal=d.getElementById('kbd-modal');
d.addEventListener('click',function(ev){
  var t=ev.target;
  if(kbdModal&&!kbdModal.hidden&&(t===kbdModal||t.closest('[data-close-kbd]'))){kbdModal.hidden=true;return;}
  if(t===lb||t===lbstage){closeLb();return;}
  if(t===lbimg){zoom=zoom===0?1:0;applyZoom();return;}
  if(t.tagName==='IMG'&&t.classList.contains('zoom')){openLb(t);return;}

  // Clickable figure path -> copy path; clickable tag -> inspect image
  var figName=t.closest('figcaption.name');
  if(figName){var fig=figName.closest('figure');copyText(figPath(fig)||figName.textContent.trim(),'Copied path');return;}
  var figTag=t.closest('figcaption.tag');
  if(figTag){var fi=figTag.closest('figure'),im=fi&&fi.querySelector('img');if(im){openLb(im);return;}}

  // Clickable shot/ticket inline cross-references
  var openShot=t.closest('[data-open-shot]');
  if(openShot){
    var sid=openShot.getAttribute('data-open-shot');
    var sw=d.querySelector('.shot-wrap[data-shot-id="'+sid+'"]');
    var fig=sw&&sw.closest('figure');
    if(fig){
      var src=fig.closest('.src'),srcs=fig.closest('.srcs'),vp=fig.closest('.vp');
      if(src&&srcs){
        var sn=src.getAttribute('data-s');
        all(srcs,'.stabs .tab').forEach(function(x){x.classList.toggle('on',x.getAttribute('data-s')===sn);});
        kids(srcs,'src').forEach(function(x){x.classList.toggle('on',x===src);});
      }
      if(vp&&src){
        var wn=vp.getAttribute('data-w');
        all(src,'.wtabs .tab').forEach(function(x){x.classList.toggle('on',x.getAttribute('data-w')===wn);});
        kids(src,'vp').forEach(function(x){x.classList.toggle('on',x===vp);});
      }
      var im=fig.querySelector('img');if(im){openLb(im);return;}
    }
  }
  var openTicket=t.closest('[data-open-ticket]');
  if(openTicket){
    var tid=openTicket.getAttribute('data-open-ticket');
    var tw=d.querySelector('.shot-wrap[data-ticket-id="'+tid+'"]');
    var tim=tw&&tw.querySelector('img');
    if(tim){openLb(tim,'single');return;}
  }

  // Clickable row jump (inline xref, xref chip, or checklist table row)
  var jumpEl=t.closest('[data-jump-row]');
  if(jumpEl){
    ev.preventDefault();
    jumpToRow(jumpEl.getAttribute('data-jump-row'));
    return;
  }

  // Copy row permalink
  var copyLink=t.closest('[data-copy-link]');
  if(copyLink){
    var h=copyLink.getAttribute('data-copy-link');
    try{history.replaceState(null,'',h);}catch(e){}
    copyText(location.href,'Copied row link');
    return;
  }

  var a=t.closest('a[href^="#"]');
  if(a){
    var tgt=d.getElementById(a.getAttribute('href').slice(1));
    if(tgt){
      if(tgt.hidden){activeFilter='all';searchQuery='';if(searchInput){searchInput.value='';}applyFilters();}
      if(tgt.tagName==='DETAILS'){tgt.open=true;}
    }
    return;
  }

  var b=t.closest('button');if(!b){return;}
  if(b.id==='btt'){window.scrollTo({top:0,behavior:'smooth'});return;}
  if(b.id==='theme-toggle'){
    var dark=d.documentElement.getAttribute('data-theme')==='dark';
    if(dark){d.documentElement.removeAttribute('data-theme');}else{d.documentElement.setAttribute('data-theme','dark');}
    try{localStorage.setItem(themeKey,dark?'light':'dark');}catch(e){}
    syncThemeBtn();return;
  }
  if(b.id==='kbd-btn'&&kbdModal){kbdModal.hidden=false;return;}
  if(b.id==='export-review'){exportReview();return;}
  if(b.hasAttribute('data-open-tickets')){
    var tf=allTicketFigs()[0],ti=tf&&tf.querySelector('img');
    if(ti){openLb(ti,'single');}return;
  }
  if(b.hasAttribute('data-triage')){
    toggleTriage(b.getAttribute('data-row'),b.getAttribute('data-triage'));return;
  }
  if(b.hasAttribute('data-reset-filter')){activeFilter='all';searchQuery='';if(searchInput){searchInput.value='';}applyFilters();return;}
  if(b.hasAttribute('data-imgmode')){
    var fm=b.getAttribute('data-imgmode')==='full';
    d.body.classList.toggle('img-full',fm);
    all(d,'[data-imgmode]').forEach(function(x){x.classList.toggle('on',x===b);});
    return;
  }
  if(b.hasAttribute('data-global-vp')){
    var gv=b.getAttribute('data-global-vp');
    all(d,'[data-global-vp]').forEach(function(x){x.classList.toggle('on',x===b);});
    all(d,'.src').forEach(function(src){
      var has=gv==='all'||!!src.querySelector('.vp[data-w="'+gv+'"]');
      if(!has){return;}
      all(src,'.wtabs .tab').forEach(function(x){x.classList.toggle('on',x.getAttribute('data-w')===gv);});
      src.classList.toggle('allw',gv==='all');
      kids(src,'vp').forEach(function(x){x.classList.toggle('on',gv==='all'||x.getAttribute('data-w')===gv);});
    });
    return;
  }
  if(b.hasAttribute('data-global-mode')){
    var gm=b.getAttribute('data-global-mode');
    all(d,'[data-global-mode]').forEach(function(x){x.classList.toggle('on',x===b);});
    all(d,'.cmp').forEach(function(cmp){
      if(gm==='curtain'&&!cmp.querySelector('.curtain-ui')){return;}
      cmp.setAttribute('data-mode',gm);
      all(cmp,'.mode[data-mode]').forEach(function(x){x.classList.toggle('on',x.getAttribute('data-mode')===gm);});
      now(cmp);
    });
    return;
  }
  if(b.hasAttribute('data-notes')){
    var ns=all(d,'details.notes');
    var openNext=ns.some(function(x){return !x.open;});
    ns.forEach(function(x){x.open=openNext;});
    syncNotesBtn();return;
  }
  if(b.hasAttribute('data-preview')){
    var cmp=b.closest('.cmp'),im=cmp&&(cmp.querySelector('figure.on img')||cmp.querySelector('figure img'));
    if(im){openLb(im,'sbs');}return;
  }
  if(b.hasAttribute('data-filter')){setFilter(b.getAttribute('data-filter'));return;}
  if(b.hasAttribute('data-lbmode')){setLbMode(b.getAttribute('data-lbmode'));return;}
  if(b.hasAttribute('data-lb')){
    var c=b.getAttribute('data-lb');
    if(c==='close'){closeLb();}
    else if(c==='next'){step(1);}
    else if(c==='prev'){step(-1);}
    else if(c==='swap'){swapBeforeAfter();}
    else if(c==='sbs'){setLbMode(mode==='sbs'?'single':'sbs');}
    else if(c==='fit'){zoom=zoom===0?1:(zoom===1?2:0);applyZoom();}
    else if(c==='zin'){zoom=Math.min(6,(zoom||1)*1.25);applyZoom();}
    else if(c==='zout'){zoom=Math.max(0.25,(zoom||1)/1.25);applyZoom();}
    else if(c==='pix'){lb.classList.toggle('pixelated');if(lbpixBtn){lbpixBtn.classList.toggle('on',lb.classList.contains('pixelated'));}}
    else if(c==='xhair'){xhairOn=!xhairOn;if(lbxhair){lbxhair.hidden=!xhairOn;}if(lbxhBtn){lbxhBtn.classList.toggle('on',xhairOn);}}
    else if(c==='matte'){matteIdx=(matteIdx+1)%mattes.length;lb.setAttribute('data-matte',mattes[matteIdx]);if(lbmatteBtn){lbmatteBtn.textContent='BG: '+mattes[matteIdx];}}
    else if(c==='curt50'){lbovRange.value='50';lbovRange.dispatchEvent(new Event('input'));}
    else if(c==='diffonly'){diffOnly=!diffOnly;if(lbdiffOnlyBtn){lbdiffOnlyBtn.classList.toggle('on',diffOnly);}if(mode==='diff'){show();}}
    return;
  }
  if(b.hasAttribute('data-s')&&b.classList.contains('tab')){
    var srcs=b.closest('.srcs'),s=b.getAttribute('data-s');
    kids(b.parentNode,'tab').forEach(function(x){x.classList.toggle('on',x===b);});
    kids(srcs,'src').forEach(function(x){x.classList.toggle('on',x.getAttribute('data-s')===s);});
    return;
  }
  if(b.hasAttribute('data-w')&&b.classList.contains('tab')){
    var src=b.closest('.src'),w=b.getAttribute('data-w');
    kids(b.parentNode,'tab').forEach(function(x){x.classList.toggle('on',x===b);});
    src.classList.toggle('allw',w==='all');
    kids(src,'vp').forEach(function(x){x.classList.toggle('on',w==='all'||x.getAttribute('data-w')===w);});
    return;
  }
  if(b.hasAttribute('data-mode')){
    var cmp=b.closest('.cmp'),m=b.getAttribute('data-mode');
    if(m==='flip'&&cmp.getAttribute('data-mode')==='flip'){
      all(cmp,'.pair > figure').forEach(function(f){f.classList.toggle('on');});
    }else{
      cmp.setAttribute('data-mode',m);
    }
    all(cmp,'.mode[data-mode]').forEach(function(x){x.classList.toggle('on',x.getAttribute('data-mode')===cmp.getAttribute('data-mode'));});
    now(cmp);
  }
});

d.addEventListener('toggle',function(ev){if(ev.target&&ev.target.classList&&ev.target.classList.contains('notes')){syncNotesBtn();}},true);

// ---- Keyboard Shortcuts ----
d.addEventListener('keydown',function(ev){
  var k=ev.key;
  if(kbdModal&&!kbdModal.hidden){if(k==='Escape'||k==='?'){kbdModal.hidden=true;}return;}
  if(!lb.hidden){
    if(k==='Escape'){closeLb();}
    else if(k==='ArrowRight'){step(1);ev.preventDefault();}
    else if(k==='ArrowLeft'){step(-1);ev.preventDefault();}
    else if(k===' '||k==='b'||k==='B'){swapBeforeAfter();ev.preventDefault();}
    else if(k==='1'||k==='s'||k==='S'){setLbMode('sbs');ev.preventDefault();}
    else if(k==='2'||k==='c'||k==='C'){setLbMode('curtain');ev.preventDefault();}
    else if(k==='3'||k==='o'||k==='O'){setLbMode('onion');ev.preventDefault();}
    else if(k==='4'||k==='d'||k==='D'){setLbMode('diff');ev.preventDefault();}
    else if(k==='5'){setLbMode('single');ev.preventDefault();}
    else if(k==='x'||k==='X'){xhairOn=!xhairOn;if(lbxhair){lbxhair.hidden=!xhairOn;}if(lbxhBtn){lbxhBtn.classList.toggle('on',xhairOn);}}
    else if(k==='p'||k==='P'){lb.classList.toggle('pixelated');if(lbpixBtn){lbpixBtn.classList.toggle('on',lb.classList.contains('pixelated'));}}
    else if(k==='m'||k==='M'){matteIdx=(matteIdx+1)%mattes.length;lb.setAttribute('data-matte',mattes[matteIdx]);if(lbmatteBtn){lbmatteBtn.textContent='BG: '+mattes[matteIdx];}}
    else if(k==='+'||k==='='){zoom=Math.min(6,(zoom||1)*1.25);applyZoom();ev.preventDefault();}
    else if(k==='-'){zoom=Math.max(0.25,(zoom||1)/1.25);applyZoom();ev.preventDefault();}
    else if(k==='0'){zoom=0;applyZoom();ev.preventDefault();}
    return;
  }
  var tag=(ev.target&&ev.target.tagName)||'';
  if(tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT'){return;}
  if(k==='/'&&searchInput){ev.preventDefault();searchInput.focus();return;}
  if(k==='?'&&kbdModal){ev.preventDefault();kbdModal.hidden=false;return;}
  if(k==='j'||k==='k'){
    var vis=all(d,'section.card.row').filter(function(c){return !c.hidden;});
    if(!vis.length){return;}
    var ci=focusedCard?vis.indexOf(focusedCard):-1;
    var ni=k==='j'?Math.min(vis.length-1,ci+1):Math.max(0,ci<=0?0:ci-1);
    setFocusedCard(vis[ni]);vis[ni].scrollIntoView({behavior:'smooth',block:'start'});
    ev.preventDefault();return;
  }
  if((k==='Enter'||k==='o')&&focusedCard){
    var im=focusedCard.querySelector('.src.on .vp.on figure.on img')||focusedCard.querySelector('img.zoom');
    if(im){ev.preventDefault();openLb(im,'sbs');}
  }
});

// ---- Scroll-spy & Back-to-top ----
if('IntersectionObserver' in window){
  var obs=new IntersectionObserver(function(entries){
    entries.forEach(function(e){
      if(e.isIntersecting){
        all(d,'.navitem.active').forEach(function(x){x.classList.remove('active');});
        var a=d.querySelector('.navitem[href="#'+e.target.id+'"]');
        if(a){a.classList.add('active');}
      }
    });
  },{rootMargin:'-10% 0px -75% 0px',threshold:0});
  all(d,'section.card.row').forEach(function(c){obs.observe(c);});
}
var btt=d.getElementById('btt');
if(btt){window.addEventListener('scroll',function(){btt.hidden=window.scrollY<450;},{passive:true});}
function hash(){
  var id=location.hash.slice(1),t=id&&d.getElementById(id);
  if(t){
    if(t.hidden){activeFilter='all';searchQuery='';if(searchInput){searchInput.value='';}applyFilters();}
    if(t.tagName==='DETAILS'){t.open=true;}
    t.scrollIntoView();
  }
}
window.addEventListener('hashchange',hash);hash();
})();
"""

LIGHTBOX = (
    '<div id="lb" class="lb" hidden data-matte="dark" role="dialog" aria-modal="true" aria-label="Visual diff inspector">'
    '<div class="lbbar">'
    '<span class="lbmeta"><span id="lbside" class="badge"></span><span id="lbcap" class="lbcap"></span></span>'
    '<div class="lbmodes" role="group" aria-label="Comparison mode">'
    '<button type="button" data-lbmode="sbs" data-lb="sbs" id="lbsbs" title="Side by side synced zoom &amp; pan (1)">Side by side</button>'
    '<button type="button" data-lbmode="curtain" title="Draggable 1:1 Before/After slider (2)">Slider</button>'
    '<button type="button" data-lbmode="onion" title="Onion-skin opacity blend (3)">Onion</button>'
    '<button type="button" data-lbmode="diff" title="Pixel-by-pixel diff heatmap (4)">Pixel diff</button>'
    '<button type="button" data-lbmode="single" title="Single image + blink swap (5)">Single</button>'
    '</div>'
    '<span class="lbbtns">'
    '<button type="button" data-lb="zout" title="Zoom out (-)">−</button>'
    '<button type="button" data-lb="fit" id="lbfit" title="Cycle Fit / 100% / 200% (0)">Fit</button>'
    '<button type="button" data-lb="zin" title="Zoom in (+)">+</button>'
    '<button type="button" data-lb="pix" id="lbpixbtn" title="Crisp pixel rendering (P)">1:1 px</button>'
    '<button type="button" data-lb="xhair" id="lbxhbtn" title="Alignment crosshair &amp; pixel coordinates (X)">Crosshair</button>'
    '<button type="button" data-lb="matte" id="lbmattebtn" title="Cycle backdrop matte (M)">BG: dark</button>'
    '<button type="button" data-lb="prev" title="Previous image (←)">‹ Prev</button>'
    '<button type="button" data-lb="swap" title="Blink swap Before↔After (Space / B)">Before↔After</button>'
    '<button type="button" data-lb="next" title="Next image (→)">Next ›</button>'
    '<button type="button" data-lb="close" title="Close (Esc)">Close ✕ (Esc)</button>'
    '</span></div>'
    '<div class="lbsub" id="lbsub" hidden>'
    '<span id="lbsub-curt" hidden><span class="lbstat">Split: <span id="lbcurtval">50%</span></span> '
    '<button type="button" data-lb="curt50">Reset 50%</button></span>'
    '<span id="lbsub-onion" hidden><label>After opacity <input type="range" id="lbonionrange" min="0" max="100" value="50"> '
    '<span id="lbonionval">50%</span></label></span>'
    '<span id="lbsub-diff" hidden><span class="lbstat" id="lbdiffstat">Computing…</span> '
    '<label>Threshold <input type="range" id="lbthreshrange" min="0" max="64" value="16"> <span id="lbthreshval">16</span></label> '
    '<button type="button" data-lb="diffonly" id="lbdiffonly">Diff only</button></span>'
    '<span id="lbticketwrap" hidden><label>Ticket ref <select id="lbticketsel" aria-label="Compare against ticket image"></select></label></span>'
    '</div>'
    '<div class="lb-body" id="lbbody">'
    '<div class="stage" id="lbstage"><img id="lbimg" alt=""></div>'
    '<div class="lb-sbs" id="lbsbswrap" hidden>'
    '<div class="lb-sbs-pane" id="lbsbsp1"><div class="lb-sbs-head"><span id="lbsbs1cap"></span></div><img id="lbsbs1" alt=""></div>'
    '<div class="lb-sbs-pane" id="lbsbsp2"><div class="lb-sbs-head"><span id="lbsbs2cap"></span></div><img id="lbsbs2" alt=""></div>'
    '</div>'
    '<div class="lb-overlay" id="lbovwrap" hidden style="--lbsplit:50%">'
    '<div class="lb-ov-frame"><span class="lb-ov-badge b" id="lbovlblb"></span><span class="lb-ov-badge a" id="lbovlbla"></span>'
    '<img id="lbovb" alt=""><img id="lbova" class="lb-ov-top" alt="">'
    '<div class="lb-ov-curtain" id="lbovcurt"><div class="lb-ov-line"><span>⇔</span></div>'
    '<input type="range" id="lbovrange" class="lb-ov-range" min="0" max="100" value="50" aria-label="Curtain split position"></div>'
    '</div></div>'
    '<div class="lb-diff" id="lbdiffwrap" hidden><canvas id="lbdiffcanvas"></canvas></div>'
    '<div class="lb-xhair" id="lbxhair" hidden><div class="lb-xh-h" id="lbxhh"></div><div class="lb-xh-v" id="lbxhv"></div>'
    '<div class="lb-xh-hud" id="lbxhhud"></div></div>'
    '</div>'
    '<div class="lb-strip" id="lbstrip" hidden></div>'
    '<div class="lbfoot">1 Side-by-side · 2 Curtain · 3 Onion · 4 Pixel diff · 5 Single · Space/B Swap · X Crosshair · P 1:1 px · M Matte · Ctrl+Wheel/+/- Zoom · Drag Pan · Esc Close</div>'
    '</div>'
    '<div id="kbd-modal" class="modal-bg" hidden role="dialog" aria-modal="true" aria-label="Keyboard shortcuts">'
    '<div class="modal"><div class="modal-head"><h3>Keyboard shortcuts</h3>'
    '<button type="button" class="act-btn" data-close-kbd="1">Close ✕</button></div>'
    '<div class="kbd-grid">'
    '<kbd>/</kbd><span>Focus row filter search</span>'
    '<kbd>J</kbd> / <kbd>K</kbd><span>Next / previous visible row</span>'
    '<kbd>Enter</kbd> / <kbd>O</kbd><span>Open visual diff inspector on focused row</span>'
    '<kbd>1</kbd>–<kbd>5</kbd><span>Inspector mode: Side-by-side, Curtain, Onion, Pixel diff, Single</span>'
    '<kbd>Space</kbd> / <kbd>B</kbd><span>Blink swap Before ↔ After</span>'
    '<kbd>X</kbd> / <kbd>P</kbd> / <kbd>M</kbd><span>Toggle Crosshair ruler / 1:1 crisp pixels / Matte background</span>'
    '<kbd>+</kbd> / <kbd>−</kbd> / <kbd>0</kbd><span>Zoom in / out / Fit (or Ctrl+Wheel, drag to pan)</span>'
    '<kbd>Esc</kbd><span>Close inspector or dialog</span>'
    '</div></div></div>'
    '<div id="toast" class="toast" hidden role="status" aria-live="polite"></div>'
)


def count_line(counts, md=None):
    """The primary count line. With PASS/FAIL (mocked data) rows: "10 of 11 verified (5 live, 5 mocked data), 0 failed, 1 not verified."."""
    pmd = (md or {}).get("passMockData", 0)
    fmd = (md or {}).get("failMockData", 0)
    nv = counts["notVerified"]
    if not pmd and not fmd:
        total = counts["pass"] + counts["fail"] + nv
        return f'{counts["pass"]} of {total} passed, {counts["fail"]} failed, {nv} not verified.'
    verified = counts["pass"] + pmd
    failed = counts["fail"] + fmd
    total = verified + failed + nv
    return f'{verified} of {total} verified ({counts["pass"]} live, {pmd} mocked data), {failed} failed, {nv} not verified.'


def mock_line(later, reported):
    """The mock pass count line; names the result line's mock counts when they differ."""
    line = (f'Mock pass: {later["pass"]} PASS (mock), {later["fail"]} FAIL (mock), '
            f'counted apart from the checklist above.')
    if reported and (reported["passMock"], reported["failMock"]) != (later["pass"], later["fail"]):
        line += (f' The result line says {reported["passMock"]} PASS (mock), '
                 f'{reported["failMock"]} FAIL (mock).')
    return line


def row_table(rows, ref_ctx=None):
    out = ["<table>"]
    for r in rows:
        cls = STATUS_CLASS.get(r["status"], "NV")
        rid = ref_ctx.row_id_by_num.get(r["num"]) if (ref_ctx and r.get("num") is not None) else None
        tr_attr = f' class="tbl-jump" data-jump-row="{rid}" title="Jump to Row {r["num"]}"' if rid else ""
        out.append(f'<tr{tr_attr}><td class="s {cls}">{html.escape(r["status"])}</td><td>{html.escape(r["text"])}</td></tr>')
    out.append("</table>")
    return out


def disagree_line(rep, counts, md):
    def fmt(c, mdd):
        s = f'{c["pass"]} PASS, {c["fail"]} FAIL, {c["notVerified"]} NOT VERIFIED'
        if mdd["passMockData"] or mdd["failMockData"]:
            s += f', {mdd["passMockData"]} PASS (mocked data), {mdd["failMockData"]} FAIL (mocked data)'
        return s
    return (f'<p class="FAIL">The report\'s result line says {fmt(rep, rep)}; the table rows count '
            f'{fmt(counts, md)}.</p>')


def render(key, before, after, rows, counts, report_text, run_dir, baseline=(), summary=None, other=(),
           mock_before=(), mock_after=()):
    """The page. Returns (html, framingMismatch stems).

    Row mode (baseline or mock shots exist): one card per checklist row with viewport tabs, Mocked
    data and Live data views, Side-by-side, Curtain or Flip, and a Visual Diff Studio inspector.
    Otherwise (older runs) the row cards hold notes only and the ticket images pair with the
    verified screenshots.
    """
    esc = html.escape
    summary = summary or {}
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    row_mode = bool(baseline or mock_before or mock_after)
    n_mock = len(mock_before) + len(mock_after)
    if row_mode:
        meta = (f'Generated {stamp}. Baseline screenshots: {len(baseline)}. '
                f'Verified screenshots: {len(after)}. Ticket images: {len(before)}.')
        if n_mock:
            meta += f' Mock screenshots: {n_mock}.'
    else:
        meta = f'Generated {stamp}. Ticket images: {len(before)}. Verified screenshots: {len(after)}.'
    md = count_mock_data(rows)
    images = Images()
    mismatch = []

    live = group_rows(pair_by_stem(baseline, after)) if row_mode else {}
    mock_pairs = pair_by_stem(mock_before, mock_after)
    mock = group_rows(mock_pairs)
    models = row_models(rows, summary, set(live), set())
    row_nums = {m["num"] for m in models if m["num"] is not None}
    # A mock shot belongs to a row when the number is in the checklist (either pass) or in a live shot name.
    unmatched = [(s, b, a) for s, b, a in mock_pairs if (shot_key(Path(s + ".png")) or (0,))[0] not in row_nums]
    for m in models:
        m["cats"] = model_cats(m, bool(mock.get(m["num"])))

    # Build cross-reference index before rendering any cards so all shots, tickets and rows resolve everywhere.
    ref_ctx = RefIndex({m["num"]: m["id"] for m in models if m["num"] is not None})
    for p in before:
        ref_ctx.register_ticket(p, rel(p, run_dir), image_size(p))
    all_vps = set()
    for grp in (live, mock):
        for entries in grp.values():
            for stem, b, a in entries:
                sk = stem_key(stem)
                if sk[2] and sk[3]:
                    all_vps.add((sk[2], sk[3]))
                if b:
                    ref_ctx.register_shot(b, rel(b, run_dir))
                if a:
                    ref_ctx.register_shot(a, rel(a, run_dir))
    for _, b, a in unmatched:
        if b:
            ref_ctx.register_shot(b, rel(b, run_dir))
        if a:
            ref_ctx.register_shot(a, rel(a, run_dir))

    pills = [("all", "All", len(models)),
             ("verified", "Verified", sum("verified" in m["cats"].split() for m in models)),
             ("mocked", "Mocked data", sum("mocked" in m["cats"].split() for m in models)),
             ("issues", "Issues / Not verified", sum("issues" in m["cats"].split() for m in models))]
    for kind in ("keep", "change"):
        n = sum(f"kind-{kind}" in m["cats"].split() for m in models)
        if n:
            pills.append((f"kind-{kind}", kind.capitalize(), n))
    pill_html = "".join(f'<button type="button" class="pill{" on" if f == "all" else ""}" data-filter="{f}">'
                        f'{esc(t)} ({n})</button>' for f, t, n in pills)

    links = []
    if unmatched:
        links.append('<a href="#unmatched-mock">Unmatched mock screenshots</a>')
    if any(l["rows"] for l in summary.get("laterPasses", [])) or rows:
        links.append('<a href="#checklist">Checklist tables</a>')
    if before and row_mode:
        links.append('<a href="#ticket-ref">Ticket Reference</a>')
    if other:
        links.append('<a href="#other-files">Other files</a>')
    if report_text:
        links.append('<a href="#verify-report">verify-report.md</a>')
    side_links = f'<div class="sections">{"".join(links)}</div>' if links else ""
    if models:
        side = (f'<aside class="side"><div class="side-top"><div class="side-head"><h1>{esc(key)}</h1>'
                f'<button type="button" class="act-btn" id="theme-toggle" title="Toggle light/dark theme">☾ Dark</button></div>'
                f'<div class="side-search"><input type="search" id="row-search" placeholder="Filter rows… (/)" aria-label="Filter rows"></div>'
                f'<div class="pills">{pill_html}</div></div>'
                f'<nav class="side-nav"><ul class="nav">{"".join(nav_item(m) for m in models)}</ul></nav>'
                f'{side_links}</aside>')
    else:
        side = (f'<aside class="side"><div class="side-top"><div class="side-head"><h1>{esc(key)}</h1>'
                f'<button type="button" class="act-btn" id="theme-toggle" title="Toggle light/dark theme">☾ Dark</button></div>'
                f'</div>{side_links}</aside>')

    # Global viewport switcher when multiple viewports exist across rows.
    vp_group = ""
    if len(all_vps) > 1:
        vp_btns = "".join(
            f'<button type="button" class="tbtn" data-global-vp="{w}x{h}">{w}x{h}</button>'
            for w, h in sorted(all_vps, key=lambda x: (-x[0], -x[1]))
        )
        vp_group = (f'<div class="tgroup" role="group" aria-label="Sync all viewports">'
                    f'<span class="tgroup-lbl">Width</span>{vp_btns}'
                    f'<button type="button" class="tbtn" data-global-vp="all">All</button></div>')

    cmp_group = (
        '<div class="tgroup" role="group" aria-label="Compare mode for all rows">'
        '<span class="tgroup-lbl">Compare</span>'
        '<button type="button" class="tbtn on" data-global-mode="curtain">Slider</button>'
        '<button type="button" class="tbtn" data-global-mode="side">Side</button>'
        '<button type="button" class="tbtn" data-global-mode="flip">Flip</button>'
        '</div>'
    ) if row_mode else ""

    ticket_btn = (f'<button type="button" class="tbtn-out accent" data-open-tickets="1">'
                  f'Ticket images ({len(before)})</button>') if (before and row_mode) else ""

    review_btns = (
        '<span class="meta" id="rev-stat"></span>'
        '<button type="button" class="tbtn-out" id="export-review" title="Copy Markdown review summary">Export review</button>'
    ) if models else ""

    toolbar = (
        '<div class="toolbar">'
        + vp_group + cmp_group
        + '<div class="tgroup" role="group" aria-label="Image height">'
        '<button type="button" class="tbtn on" data-imgmode="compact">Compact</button>'
        '<button type="button" class="tbtn" data-imgmode="full">Full height</button>'
        '</div>'
        '<button type="button" class="tbtn-out" data-notes="toggle" id="notes-toggle">Expand all notes</button>'
        + ticket_btn + review_btns
        + '<button type="button" class="tbtn-out" id="kbd-btn" title="Keyboard shortcuts (?)">?</button>'
        '<span class="fstat" id="filter-status" hidden><span id="filter-count"></span>'
        '<button type="button" class="tbtn-link" data-reset-filter="1">Reset</button></span>'
        '</div>'
    ) if (models or before or after) else ""

    # Clickable KPI filter strip
    kpis = ""
    mock_banner = ""
    harness_passes = [l for l in summary.get("laterPasses", []) if l.get("mock")]
    h_pass = sum(l["pass"] for l in harness_passes)
    h_fail = sum(l["fail"] for l in harness_passes)
    if rows:
        n_verified = counts["pass"] + md["passMockData"]
        n_mocked = sum("mocked" in m["cats"].split() for m in models)
        n_failed = counts["fail"] + md["failMockData"]
        n_nv = counts["notVerified"]
        kpi_items = [
            f'<button type="button" class="kpi" data-filter="verified"><span class="dot dot-pass"></span><strong>{n_verified}</strong> Verified</button>',
        ]
        if h_pass or h_fail:
            kpi_items.append(
                f'<button type="button" class="kpi" data-filter="mocked"><span class="dot dot-md"></span>'
                f'<strong>{h_pass}</strong> Mock pass{f" ({h_fail} failed)" if h_fail else ""}</button>'
            )
        elif n_mocked:
            kpi_items.append(f'<button type="button" class="kpi" data-filter="mocked"><span class="dot dot-md"></span><strong>{n_mocked}</strong> Mocked</button>')
        if n_failed:
            kpi_items.append(f'<button type="button" class="kpi" data-filter="issues"><span class="dot dot-fail"></span><strong>{n_failed}</strong> Failed</button>')
        if n_nv:
            kpi_items.append(f'<button type="button" class="kpi" data-filter="issues"><span class="dot dot-nv"></span><strong>{n_nv}</strong> Not verified (live)</button>')
        kpis = f'<div class="kpis">{"".join(kpi_items)}</div>'

        if h_pass or h_fail:
            all_unverified_live = (n_verified == 0)
            title = ("Mock pass only — normal live check did not pass"
                     if all_unverified_live else
                     "Partial mock pass — some rows did not pass the normal live check")
            mock_banner = (
                f'<div class="mock-banner mock-banner-harness" role="note">'
                f'<strong>{title}</strong>'
                f'<span>{h_pass} passed, {h_fail} failed in an isolated mock harness '
                f'({counts["pass"]} live passed, {n_nv} not verified on the real page).</span>'
                f'</div>'
            )
        elif md["passMockData"] or md["failMockData"]:
            n_md_rows = md["passMockData"] + md["failMockData"]
            mock_banner = (
                f'<div class="mock-banner mock-banner-data" role="note">'
                f'<strong>Mocked data used — live data did not reproduce {n_md_rows} row(s)</strong>'
                f'<span>Real app code verified on the real page with overridden synthetic data '
                f'({counts["pass"]} live, {md["passMockData"]} mocked data passed).</span>'
                f'</div>'
            )

    prog = progress_bar(counts, md) if rows else ""
    head = (f'<header><div class="head-top"><div><h1>{esc(key)}: evidence</h1><div class="meta">{meta}</div></div></div>'
            + (f'<div class="sum-row"><p class="sum">{count_line(counts, md)}</p></div>{prog}{kpis}{mock_banner}' if rows else "")
            + toolbar + '</header>')
    main = []
    if summary.get("disagree"):
        main.append(disagree_line(summary["reported"], counts, md))
    if row_mode:
        main.append("<h2>Before vs. After</h2>")
        cards_html = [row_card(m, live.get(m["num"], []), mock.get(m["num"], []), run_dir, images, mismatch, ref_ctx=ref_ctx)
                      for m in models]
        for m, ch in zip(models, cards_html):
            main.append(ch.replace(f"{{XREFS_PLACEHOLDER_{m['id']}}}", row_xrefs_bar(m["num"], ref_ctx)))
        if not models:
            main.append('<p class="meta">No checklist rows or row-named screenshots were found.</p>')
        main.append(build_unmatched_mock(unmatched, run_dir, images, mismatch, ref_ctx=ref_ctx))
    else:
        cards_html = [row_card(m, [], [], run_dir, images, mismatch, legacy=True, ref_ctx=ref_ctx) for m in models]
        for m, ch in zip(models, cards_html):
            main.append(ch.replace(f"{{XREFS_PLACEHOLDER_{m['id']}}}", row_xrefs_bar(m["num"], ref_ctx)))
        main.append("<h2>Screenshots</h2>")
        if before or after:
            main += build_cards(before, after, run_dir)
        else:
            main.append('<p class="meta">No ticket images or verification screenshots were found.</p>')
    if not rows and not row_mode:
        main.append('<p class="meta">No checklist rows found (05-verify/verify-report.md missing or without statuses).</p>')

    tables = []
    if rows:
        tables += row_table(rows, ref_ctx=ref_ctx)
    for later in summary.get("laterPasses", []):
        tables.append(f'<h3>{esc(later["heading"])}</h3>')
        if later["mock"]:
            tables.append(f'<p>{mock_line(later, summary.get("reported"))}</p>')
        if later["rows"]:
            tables.append(f"<p>{count_line(later)}</p>")
            tables += row_table(later["rows"], ref_ctx=ref_ctx)
        else:
            tables.append('<p class="meta">No checklist rows in this pass.</p>')
    if tables:
        main.append(f'<details id="checklist"><summary>Checklist tables ({len(rows)} rows)</summary>'
                    + "".join(tables) + "</details>")
    if before and row_mode:
        main.append(f'<details id="ticket-ref"><summary>Ticket Reference ({len(before)} images)</summary>'
                    + "".join(build_ticket_cards(before, run_dir, ref_ctx=ref_ctx)) + "</details>")
    if other:
        shown = "".join(f"<li>{esc(o)}</li>" for o in other[:OTHER_LIMIT])
        more = f"<li>and {len(other) - OTHER_LIMIT} more</li>" if len(other) > OTHER_LIMIT else ""
        main.append(f'<details id="other-files"><summary>Other files (not compared): {len(other)}</summary>'
                    f"<ul>{shown}{more}</ul></details>")
    if report_text:
        main.append(f'<details id="verify-report"><summary>verify-report.md</summary><pre>{esc(report_text)}</pre></details>')

    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            f'<title>{esc(key)} evidence</title><style>{STYLE}</style></head><body>'
            f'<div class="layout">{side}<div class="content">{head}<main>{"".join(main)}</main></div></div>'
            f'<button type="button" id="btt" class="btt" hidden aria-label="Back to top">↑ Top</button>'
            f'{LIGHTBOX}<script>{SCRIPT}</script></body></html>')
    return page, mismatch


def fail(message):
    print(json.dumps({"ok": False, "error": message}))
    sys.exit(2)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir", help="the run folder, <runs>/<RUN>")
    ap.add_argument("--out", help="HTML path (default <run dir>/06-handoff/evidence.html)")
    ap.add_argument("--key", help="ticket key shown in the title (default: folder name before first '--')")
    args = ap.parse_args(argv)

    run_dir = Path(args.run_dir).expanduser().resolve()
    if not run_dir.is_dir():
        fail(f"run folder not found: {run_dir}")
    key = args.key or (run_dir.name.split("--", 1)[0] or run_dir.name)
    out = Path(args.out).expanduser().resolve() if args.out else run_dir / "06-handoff" / "evidence.html"

    before, skipped_before = collect_before(run_dir)
    after_all, skipped_after = collect_after(run_dir)
    baseline_all, skipped_baseline = collect_baseline(run_dir)
    mock_before, mock_after, skipped_mock = collect_mock(run_dir)
    baseline = [p for p in baseline_all if shot_key(p)]
    row_mode = bool(baseline or mock_before or mock_after)
    if row_mode:
        after = [p for p in after_all if shot_key(p)]
        unused = [p for p in baseline_all + after_all if not shot_key(p)]
    else:
        after = after_all
        unused = baseline_all
    baseline, extra_baseline = dedupe_side(baseline)
    after, extra_after = dedupe_side(after)
    mock_before, extra_mock_before = dedupe_side(mock_before)
    mock_after, extra_mock_after = dedupe_side(mock_after)
    unused = unused + extra_baseline + extra_after + extra_mock_before + extra_mock_after
    other = sorted(set(collect_nested(run_dir) + [rel(p, run_dir) for p in unused]))
    report = run_dir / "05-verify" / "verify-report.md"
    rows, counts = parse_checklist(report)
    summary = report_summary(report, counts)
    report_text = report.read_text(errors="replace") if report.is_file() else ""
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        page, mismatch = render(key, before, after, rows, counts, report_text, run_dir, baseline, summary, other,
                                mock_before, mock_after)
        out.write_text(page, encoding="utf-8")
    except OSError as e:
        fail(f"cannot write {out}: {e}")

    md = count_mock_data(rows)
    keep = ("status", "text", "num", "label")  # the page uses the extra row fields; the JSON keeps its older row shape
    later = [{**l, "rows": [{k: r[k] for k in keep} for r in l["rows"]]} for l in summary["laterPasses"]]
    print(json.dumps({
        "ok": True,
        "html": str(out),
        "wslPath": wsl_path(out),
        "beforeCount": len(before),
        "afterCount": len(after),
        "baselineCount": len(baseline),
        "skipped": skipped_before + skipped_after + skipped_baseline + skipped_mock,
        "mockCount": len(mock_before) + len(mock_after),
        "framingMismatch": mismatch,
        "checklist": {**counts, **md, "verified": counts["pass"] + md["passMockData"],
                      "failed": counts["fail"] + md["failMockData"], **{**summary, "laterPasses": later}},
    }))


if __name__ == "__main__":
    main()
