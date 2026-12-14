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

        status = normalize_status(m.group(1))
        if plain and status in MOCK_KEYS:
            status = status.split()[0]  # a supplementary pass keeps its PASS (mock) rows as plain PASS/FAIL
        current.append({"status": status, "text": re.sub(r"\s+", " ", text).strip(),
                        "num": int(num.group()) if num else None,
                        "label": cell(label_col),
                        "check": cell(check_col) if check_col != label_col else "",
                        "evidence": cell(ev_col), "kind": cell(kind_col)})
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


def figure(path, label, run_dir, images=None, cls=""):
    """One image with its label, its pixel size and its run-relative path, each once."""
    esc = html.escape
    img = images.tag(path, f"{label}: {Path(path).name}") if images else (
        f'<img class="zoom" src="{data_uri(path)}" alt="{esc(label)}: {esc(Path(path).name)}">')
    return (f'<figure{cls}><figcaption class="tag">{esc(label)} <span>{esc(size_text(image_size(path)))}</span></figcaption>'
            f'{img}<figcaption class="name">{esc(rel(path, run_dir))}</figcaption></figure>')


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


# ---------------------------------------------------------------------------- row cards

def pair_block(stem, b, a, run_dir, images, mismatch, mock=False):
    """One Before vs. After comparison with the Side-by-side and Flip controls."""
    esc = html.escape
    key = stem_key(stem)
    name = row_name(stem)
    warn = ""
    if b and a:
        bsize, asize = image_size(b), image_size(a)
        if bsize and asize and bsize != asize:
            warn = (f'<p class="warn">Framing differs: before {esc(size_text(bsize))}, '
                    f'after {esc(size_text(asize))} ({esc(name)}).</p>')
            mismatch.append(("mock/" if mock else "") + stem)
    before = figure(b, "Before", run_dir, images, ' class="fb"') if b else (
        '<figure class="fb missing"><figcaption class="tag">Before</figcaption>'
        '<p class="empty">No Before shot for this width.</p></figure>')
    after = figure(a, "After", run_dir, images, ' class="fa on"') if a else (
        '<figure class="fa missing"><figcaption class="tag">After</figcaption>'
        '<p class="empty">No After shot for this width.</p></figure>')
    if not a:
        before = before.replace('class="fb', 'class="fb on', 1)
        after = after.replace('class="fa on', 'class="fa', 1)
    variant = f'<span class="vname">{esc(name)}</span>' if key[1] or key[0] == 10 ** 9 else ""
    ctrl = ('<span class="ctrl"><button type="button" class="mode on" data-mode="side">Side by side</button>'
            '<button type="button" class="mode" data-mode="flip" title="Blink-compare Before and After at the same position">'
            'Flip Before↔After</button><span class="now"></span></span>')
    return (f'<div class="cmp" data-mode="side"><div class="cmphead">{variant}{ctrl}</div>{warn}'
            f'<div class="pair">{before}{after}</div></div>')


def source_block(entries, rid, src, run_dir, images, mismatch, on, mock):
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
        body = "".join(pair_block(stem, b, a, run_dir, images, mismatch, mock)
                       for _, stem, b, a in sorted(widths[wk], key=lambda t: (t[0], t[1])))
        panels.append(f'<div class="vp{" on" if i == 0 else ""}" data-w="{w}" id="{rid}-{src}-{w}">'
                      f'<h4 class="vph">{html.escape(w)}</h4>{body}</div>')
    if len(order) > 1:
        tabs.append('<button type="button" class="tab" data-w="all">All widths</button>')
    banner = ('<p class="srcnote mockn"><span class="badge MOCKED">Mocked data (real app code)</span> '
              'The real fixed code rendered with synthetic data. Before is the base code with the same mocked data.</p>'
              if mock else '<p class="srcnote"><span class="badge LIVE">Live data</span></p>')
    return (f'<div class="src{" on" if on else ""}" data-s="{src}">{banner}'
            f'<div class="tabs wtabs">{"".join(tabs)}</div>{"".join(panels)}</div>')


def row_notes(m):
    esc = html.escape
    row, mock = m["primary"], m["mock"]
    parts = []
    if row and row["check"]:
        parts.append(f'<dt>Check</dt><dd>{esc(row["check"])}</dd>')
    if row and row["evidence"]:
        parts.append(f'<dt>Evidence</dt><dd>{esc(row["evidence"])}</dd>')
    if row and not row["evidence"] and not row["check"] and row["text"]:
        parts.append(f'<dt>Report row</dt><dd>{esc(row["text"])}</dd>')
    if mock:
        why = mock["evidence"] or mock["text"]
        parts.append(f'<dt>Mock pass</dt><dd>{badge(mock["status"])} {esc(why)}</dd>')
    if not parts:
        return ""
    return f'<details class="notes" open><summary>Verification notes</summary><dl>{"".join(parts)}</dl></details>'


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


def row_card(m, live, mock, run_dir, images, mismatch, legacy=False):
    """One card for a checklist row: heading, full task, Before vs. After (mock first, live second), notes."""
    esc = html.escape
    row = m["primary"]
    status = row["status"] if row else None
    top = badge(status) if (row or not m["mock"]) else badge(m["mock"]["status"])
    mock_chip = ""
    if m["mock"] and row:
        mock_chip = f' <span class="chip">mock pass: {badge(m["mock"]["status"])}</span>'
    kind = f' <span class="kind">{esc(row["kind"])}</span>' if row and row["kind"] else ""
    task = m["label"] or "(no task text in the report)"
    blocks = []
    sources = []
    if mock:
        sources.append(("mock", mock))
    if live:
        sources.append(("live", live))
    for i, (src, entries) in enumerate(sources):
        blocks.append(source_block(entries, m["id"], src, run_dir, images, mismatch, i == 0, src == "mock"))
    if len(sources) > 1:
        stabs = "".join(
            f'<button type="button" class="tab stab{" on" if i == 0 else ""}" data-s="{src}">'
            f'{"Mocked data" if src == "mock" else "Live data"}</button>' for i, (src, _) in enumerate(sources))
        shots = f'<div class="srcs"><div class="tabs stabs">{stabs}</div>{"".join(blocks)}</div>'
    elif blocks:
        shots = f'<div class="srcs">{blocks[0]}</div>'
    else:
        shots = "" if legacy else '<p class="meta noshots">No screenshots for this row.</p>'
    return (f'<section class="card row" id="{m["id"]}" data-cats="{m["cats"]}">'
            f'<h3><span class="rn">Row {esc(str(m["num"])) if m["num"] is not None else "?"}</span> {top}{kind}{mock_chip}</h3>'
            f'<p class="task">{esc(task)}</p>{row_hint(m, bool(live), bool(mock))}{shots}{row_notes(m)}</section>')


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
    status = m["primary"]["status"] if m["primary"] else (m["mock"]["status"] if m["mock"] else None)
    return (f'<li><a class="navitem" href="#{m["id"]}" data-cats="{m["cats"]}">'
            f'<span class="nn">{esc(str(m["num"])) if m["num"] is not None else "?"}</span>'
            f'<span class="nt">{esc(m["label"])}</span>{badge(status)}</a></li>')


def group_rows(pairs):
    """{row number: [(stem, before, after)]} from pair_by_stem's output; names that are not shot names are left out."""
    out = {}
    for stem, b, a in pairs:
        key = shot_key(Path(stem + ".png"))
        if key:
            out.setdefault(key[0], []).append((stem, b, a))
    return out


def build_unmatched_mock(pairs, run_dir, images, mismatch):
    """One card for mock pairs whose row number is in no checklist row, at full readable width."""
    if not pairs:
        return ""
    blocks = "".join(f'<div class="um"><h4>{html.escape(row_name(stem))}</h4>'
                     f'{pair_block(stem, b, a, run_dir, images, mismatch, True)}</div>' for stem, b, a in pairs)
    n = sum(bool(b) + bool(a) for _, b, a in pairs)
    return (f'<section class="card" id="unmatched-mock"><h3>Unmatched mock screenshots ({n})</h3>'
            f'<p class="srcnote mockn"><span class="badge MOCKED">Mocked data (real app code)</span> '
            f'These images match no checklist row number.</p>{blocks}</section>')


def build_ticket_cards(before, run_dir):
    return [f'<section class="card"><h3>Ticket #{i}</h3><div class="pair">'
            f'{figure(p, "Ticket", run_dir)}</div></section>' for i, p in enumerate(before, 1)]


STYLE = """
*{box-sizing:border-box}
body{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f4f5f7;color:#1d2125}
[hidden]{display:none!important}
.layout{display:grid;grid-template-columns:340px minmax(0,1fr);align-items:start}
.side{position:sticky;top:0;height:100vh;overflow:auto;background:#fff;border-right:1px solid #dfe1e6;padding:12px}
.content{min-width:0;padding:0 24px 48px;max-width:1700px}
@media(max-width:900px){.layout{display:block}.side{position:static;height:auto;max-height:60vh}.content{padding:0 12px 32px}}
header{padding:16px 0 4px}
h1{margin:0 0 4px;font-size:22px}h2{font-size:18px;margin-top:28px}h3{margin:0 0 10px;font-size:15px}h4{margin:10px 0 6px;font-size:13px}
.side h1{font-size:15px}
.meta{color:#5e6c84}.sum{font-weight:600;margin:6px 0 0}
.card{background:#fff;border:1px solid #dfe1e6;border-radius:8px;padding:14px;margin:14px 0;scroll-margin-top:12px}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}
.cmp[data-mode=flip] .pair{grid-template-columns:1fr}
.cmp[data-mode=flip] .pair figure{display:none}.cmp[data-mode=flip] .pair figure.on{display:block}
.col{display:flex;flex-direction:column;gap:16px;min-width:0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px}
figure{margin:0;min-width:0}
figure img{max-width:100%;height:auto;border:1px solid #dfe1e6;border-radius:4px;display:block;cursor:zoom-in}
.empty{color:#6b778c;border:1px dashed #c1c7d0;border-radius:4px;padding:24px;text-align:center;margin:0}
.tag{font-weight:600;text-transform:uppercase;font-size:12px;letter-spacing:.05em;color:#5e6c84;margin-bottom:6px}
.tag span{text-transform:none;font-weight:400;letter-spacing:0;margin-left:6px}
.name{font-size:12px;margin-top:6px;word-break:break-all;color:#6b778c}
.warn{color:#c9372c;font-weight:600;margin:0 0 10px}
.hint{color:#8a4b00;background:#fff4e5;border-radius:6px;padding:4px 10px;margin:0 0 10px;font-size:13px}
.rows{margin:0 0 10px;padding-left:20px}
table{border-collapse:collapse;width:100%;background:#fff}td{border:1px solid #dfe1e6;padding:6px 10px;vertical-align:top}
td.s{white-space:nowrap;font-weight:600;width:1%}
.PASS{color:#1b7f3b}.FAIL{color:#c9372c}.NV{color:#b65c02}
.PASS-MOCK{color:#1b6f7f;font-style:italic}.FAIL-MOCK{color:#a8322a;font-style:italic}
.PASS-MD{color:#1b6f7f}.FAIL-MD{color:#a8322a}
.badge{display:inline-block;border-radius:999px;padding:0 9px;font-size:11px;font-weight:700;letter-spacing:.03em;white-space:nowrap;line-height:19px}
.badge.PASS{background:#dff5e6}.badge.FAIL{background:#fde2de}.badge.NV{background:#ffefd6}
.badge.PASS-MD{background:#d6f0f5;font-style:normal}.badge.FAIL-MD{background:#fbd9d5;font-style:normal}
.badge.PASS-MOCK{background:#e3f1f4}.badge.FAIL-MOCK{background:#f8e0dd}
.badge.NIC{background:#ebecf0;color:#5e6c84}.badge.MOCKED{background:#d6f0f5;color:#0b5565}.badge.LIVE{background:#ebecf0;color:#44546f}
.chip{font-size:12px;font-weight:400;color:#5e6c84}.kind{font-size:12px;font-weight:600;color:#5e6c84;text-transform:uppercase}
.rn{margin-right:4px}.task{font-size:16px;margin:0 0 10px;overflow-wrap:anywhere}
.srcnote{margin:0 0 8px;font-size:13px;color:#44546f}
.tabs{display:none;gap:4px;flex-wrap:wrap;margin:0 0 10px}.js .tabs{display:flex}
.tab,.mode,.pill,.lbbtns button{border:1px solid #c1c7d0;background:#fff;border-radius:6px;padding:3px 12px;cursor:pointer;font:inherit;font-size:13px;color:inherit}
.tab.on,.mode.on{background:#0c66e4;border-color:#0c66e4;color:#fff}
.stabs .tab{font-weight:600}
.js .src{display:none}.js .src.on{display:block}
.js .vp{display:none}.js .vp.on{display:block}
.vph{display:none}.src.allw .vph,html:not(.js) .vph{display:block}
.vp .cmp{margin-bottom:14px}.cmphead{display:flex;gap:10px;align-items:center;margin:0 0 6px;flex-wrap:wrap;min-height:26px}
.vname{font-weight:600}.ctrl{display:none;gap:4px;align-items:center}.js .ctrl{display:inline-flex}.now{font-size:12px;color:#5e6c84;margin-left:6px}
.notes{margin-top:12px;border-top:1px solid #ebecf0;padding-top:8px}.notes dl{margin:6px 0 0;display:grid;grid-template-columns:auto 1fr;gap:4px 12px}
.notes dt{font-weight:600;color:#5e6c84}.notes dd{margin:0;overflow-wrap:anywhere}
.um{margin:10px 0 18px}
.pills{display:none;flex-wrap:wrap;gap:6px;margin:10px 0}.js .pills{display:flex}
.pill.on{background:#1d2125;color:#fff;border-color:#1d2125}
.nav{list-style:none;margin:0;padding:0}
.navitem{display:grid;grid-template-columns:2.2em 1fr;gap:2px 6px;padding:6px 8px;border-radius:6px;text-decoration:none;color:inherit;font-size:13px;line-height:1.35;border:1px solid transparent}
.navitem:hover{background:#f4f5f7;border-color:#dfe1e6}.navitem .nn{font-weight:700;color:#5e6c84}.navitem .badge{grid-column:2;justify-self:start}
.nt{overflow-wrap:anywhere}
.sections{margin:12px 0 0;padding-top:8px;border-top:1px solid #ebecf0;font-size:13px}.sections a{display:block;padding:2px 8px}
details{margin-top:12px}summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;background:#fff;border:1px solid #dfe1e6;padding:10px;border-radius:6px}
.lb{position:fixed;inset:0;z-index:99;background:rgba(9,30,66,.92);display:flex;flex-direction:column}
.lbbar{display:flex;gap:12px;justify-content:space-between;align-items:center;padding:8px 14px;color:#fff;flex-wrap:wrap}
.lbbtns{display:flex;gap:6px}.lbbtns button{background:#fff}.lbcap{font-size:13px;overflow-wrap:anywhere}
.stage{flex:1;overflow:auto;display:flex;padding:0 14px 14px}
.stage img{margin:auto;max-width:100%;max-height:calc(100vh - 80px);cursor:zoom-in;background:#fff}
.lb.full .stage img{max-width:none;max-height:none;cursor:zoom-out}
body.lbopen{overflow:hidden}
"""

SCRIPT = r"""
(function(){
var d=document;d.documentElement.className+=' js';
function all(r,s){return Array.prototype.slice.call(r.querySelectorAll(s));}
function kids(e,c){return Array.prototype.filter.call(e.children,function(x){return x.classList.contains(c);});}
all(d,'img[data-ref]').forEach(function(i){var s=d.getElementById(i.getAttribute('data-ref'));if(s){i.src=s.src;}});
function setFilter(f){
  all(d,'.pill').forEach(function(p){p.classList.toggle('on',p.getAttribute('data-filter')===f);});
  all(d,'[data-cats]').forEach(function(e){
    e.hidden=!(f==='all'||(' '+e.getAttribute('data-cats')+' ').indexOf(' '+f+' ')>-1);
  });
}
function now(cmp){
  var on=cmp.querySelector('figure.on'),n=cmp.querySelector('.now');
  if(n){n.textContent=cmp.getAttribute('data-mode')==='flip'&&on?'showing '+(on.classList.contains('fb')?'Before':'After'):'';}
}
all(d,'.cmp').forEach(now);
var lb=d.getElementById('lb'),lbimg=d.getElementById('lbimg'),lbcap=d.getElementById('lbcap'),items=[],idx=0;
function show(){
  var f=items[idx];if(!f){return;}
  var img=f.querySelector('img');if(!img){return;}
  lbimg.src=img.src;
  var t=f.querySelector('.tag'),n=f.querySelector('.name');
  lbcap.textContent=(t?t.textContent:'')+(n?' · '+n.textContent:'')+(items.length>1?'  ('+(idx+1)+'/'+items.length+')':'');
}
function openLb(img){
  var scope=img.closest('.cmp')||img.closest('.card')||d.body;
  items=all(scope,'figure').filter(function(f){return f.querySelector('img');});
  idx=Math.max(0,items.indexOf(img.closest('figure')));
  lb.classList.remove('full');lb.hidden=false;d.body.classList.add('lbopen');show();
}
function closeLb(){lb.hidden=true;lbimg.removeAttribute('src');d.body.classList.remove('lbopen');}
function step(n){if(items.length){idx=(idx+n+items.length)%items.length;show();}}
d.addEventListener('click',function(ev){
  var t=ev.target;
  if(t===lb||t.classList.contains('stage')){closeLb();return;}
  if(t===lbimg){lb.classList.toggle('full');return;}
  if(t.tagName==='IMG'&&t.classList.contains('zoom')){openLb(t);return;}
  var a=t.closest('a[href^="#"]');
  if(a){
    var tgt=d.getElementById(a.getAttribute('href').slice(1));
    if(tgt){
      if(tgt.hidden){setFilter('all');}
      if(tgt.tagName==='DETAILS'){tgt.open=true;}
    }
    return;
  }
  var b=t.closest('button');if(!b){return;}
  if(b.hasAttribute('data-filter')){setFilter(b.getAttribute('data-filter'));return;}
  if(b.hasAttribute('data-lb')){
    var c=b.getAttribute('data-lb');
    if(c==='close'){closeLb();}else if(c==='next'){step(1);}else if(c==='prev'){step(-1);}
    else if(c==='swap'){step(1);}else if(c==='fit'){lb.classList.toggle('full');}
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
    all(cmp,'.mode').forEach(function(x){x.classList.toggle('on',x.getAttribute('data-mode')===cmp.getAttribute('data-mode'));});
    now(cmp);
  }
});
d.addEventListener('keydown',function(ev){
  if(lb.hidden){return;}
  var k=ev.key;
  if(k==='Escape'){closeLb();}
  else if(k==='ArrowRight'){step(1);ev.preventDefault();}
  else if(k==='ArrowLeft'){step(-1);ev.preventDefault();}
  else if(k===' '||k==='b'||k==='B'){step(1);ev.preventDefault();}
});
function hash(){
  var id=location.hash.slice(1),t=id&&d.getElementById(id);
  if(t){if(t.hidden){setFilter('all');}if(t.tagName==='DETAILS'){t.open=true;}t.scrollIntoView();}
}
window.addEventListener('hashchange',hash);hash();
})();
"""

LIGHTBOX = ('<div id="lb" class="lb" hidden role="dialog" aria-modal="true" aria-label="Image viewer">'
            '<div class="lbbar"><span id="lbcap" class="lbcap"></span><span class="lbbtns">'
            '<button type="button" data-lb="prev">‹ Prev</button>'
            '<button type="button" data-lb="swap">Before↔After</button>'
            '<button type="button" data-lb="next">Next ›</button>'
            '<button type="button" data-lb="fit">Fit / 100%</button>'
            '<button type="button" data-lb="close">Close ✕ (Esc)</button></span></div>'
            '<div class="stage"><img id="lbimg" alt=""></div></div>')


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


def row_table(rows):
    out = ["<table>"]
    for r in rows:
        cls = STATUS_CLASS.get(r["status"], "NV")
        out.append(f'<tr><td class="s {cls}">{html.escape(r["status"])}</td><td>{html.escape(r["text"])}</td></tr>')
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
    data and Live data views, Side-by-side or Flip, and a lightbox. Otherwise (older runs) the row
    cards hold notes only and the ticket images pair with the verified screenshots.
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
    side = (f'<aside class="side"><h1>{esc(key)}</h1>'
            f'<div class="pills">{pill_html}</div>'
            f'<nav><ul class="nav">{"".join(nav_item(m) for m in models)}</ul>'
            f'<div class="sections">{"".join(links)}</div></nav></aside>') if models or links else (
        f'<aside class="side"><h1>{esc(key)}</h1><div class="sections">{"".join(links)}</div></aside>')

    head = (f'<header><h1>{esc(key)}: evidence</h1><div class="meta">{meta}</div>'
            + (f'<p class="sum">{count_line(counts, md)}</p>' if rows else "") + '</header>')
    main = []
    if summary.get("disagree"):
        main.append(disagree_line(summary["reported"], counts, md))
    if row_mode:
        main.append("<h2>Before vs. After</h2>")
        for m in models:
            main.append(row_card(m, live.get(m["num"], []), mock.get(m["num"], []), run_dir, images, mismatch))
        if not models:
            main.append('<p class="meta">No checklist rows or row-named screenshots were found.</p>')
        main.append(build_unmatched_mock(unmatched, run_dir, images, mismatch))
    else:
        for m in models:
            main.append(row_card(m, [], [], run_dir, images, mismatch, legacy=True))
        main.append("<h2>Screenshots</h2>")
        if before or after:
            main += build_cards(before, after, run_dir)
        else:
            main.append('<p class="meta">No ticket images or verification screenshots were found.</p>')
    if not rows and not row_mode:
        main.append('<p class="meta">No checklist rows found (05-verify/verify-report.md missing or without statuses).</p>')

    tables = []
    if rows:
        tables += row_table(rows)
    for later in summary.get("laterPasses", []):
        tables.append(f'<h3>{esc(later["heading"])}</h3>')
        if later["mock"]:
            tables.append(f'<p>{mock_line(later, summary.get("reported"))}</p>')
        if later["rows"]:
            tables.append(f"<p>{count_line(later)}</p>")
            tables += row_table(later["rows"])
        else:
            tables.append('<p class="meta">No checklist rows in this pass.</p>')
    if tables:
        main.append(f'<details id="checklist"><summary>Checklist tables ({len(rows)} rows)</summary>'
                    + "".join(tables) + "</details>")
    if before and row_mode:
        main.append(f'<details id="ticket-ref"><summary>Ticket Reference ({len(before)} images)</summary>'
                    + "".join(build_ticket_cards(before, run_dir)) + "</details>")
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
