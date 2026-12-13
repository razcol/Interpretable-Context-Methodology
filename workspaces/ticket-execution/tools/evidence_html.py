#!/usr/bin/env python3
"""Bundle a run's ticket images and verification screenshots into one self-contained HTML file.

Usage:
  evidence_html.py <runs>/<RUN> [--out <path>] [--key <KEY>]

Reads from the run folder:
  01-intake/attachments/*   ticket images (also images directly in 01-intake/)
  03b-baseline/shots/       Before (Baseline) screenshots, when present
  05-verify/shots/          verification screenshots, the Annotated After (png, jpg, jpeg, webp, gif)
  05-verify/shots/mock/     mock pass screenshots, embedded in the mock pass section (never paired or "Other files")
  05-verify/verify-report.md  checklist rows (PASS, FAIL, NOT VERIFIED), when present

Only the files directly in the two shots folders are evidence. A subfolder (for
example shots/full/) is never paired or embedded; its images are listed by path in
one collapsed "Other files (not compared)" block. Stage 05 keeps raw and full-page
captures in 05-verify/raw/.

Two-image contract (browser-cdp context framing): shots/row<N>__<W>x<H>.png is the
reviewer image (context clip, annotated in stage 05) and the only file that is paired
and embedded. raw/row<N>__<W>x<H>__tight.png is the tight unannotated measured twin; the
raw/ folders are never scanned, and a __tight, __full or __measure file that lands in a
shots folder does not match the shot name, so it is listed under "Other files" and never
paired. When one side has two files for the same row, width and variant, the canonical
name row<N>__<W>x<H>.png is the evidence and the __sel-<slug> duplicate goes to "Other
files", so file name order never decides a pair.

Checklist counts come only from markdown tables whose header has a "#" and a
"Result" column, by the first status word of the Result cell; list items and prose
never count. Tables before the first heading that contains "supplementary", "mock"
or "pass 2" are the primary pass; each such heading starts a later pass with its own
counts. A later pass whose heading contains "mock pass" is the mock pass: its rows
(PASS (mock), FAIL (mock)) count only there, never in the primary counts, and the page
shows its own "Mock pass:" count line. A stray PASS (mock) or FAIL (mock) row in the primary
table is shown with its own badge and never counted as PASS or FAIL. The report's first "- result:" line is parsed
too, and the page says so when it disagrees with the primary table counts.

Only real images are embedded: the extension must be an image type, the first bytes
must match that type, the file must resolve inside the run folder, and it must be
under 15 MB. Anything else is counted under "skipped".

Writes one HTML file (default <runs>/<RUN>/06-handoff/evidence.html). Images are
embedded as base64 data: URIs, so the file needs no server, no network and no
sibling files. The page carries a Content-Security-Policy that blocks scripts and
every external request. On WSL, open it from Windows through the wslPath below.

With baseline shots, the page has one card per row and width, in row then width
order. A shot is a baseline or verified evidence shot when its name is
row<N>[-<variant>]__<W>x<H>.<ext> (case-insensitive, for example row1__1440x900.png).
Baseline and verified shots with the same stem are paired. Each card heads with the
row number, the size, the row's status and its checklist line, and shows Before and
After in two fixed columns at the same scale, each with its pixel size and path once.
When the two sizes differ, the card says "Framing differs" and the stem goes into
"framingMismatch". No content repeats:
  - baseline files with identical bytes show once; the card names every row that uses it
  - a baseline with no verified shot goes on one "No after-shot" line, with the reason
  - verified shots with no baseline, and variants, go in one compact "After only" group
  - the ticket images and the full verify report sit in collapsed blocks below

Without baseline shots (older runs), the Nth ticket image pairs with the Nth verified
screenshot (ticket vs verified); leftovers get a card of their own.

Prints one JSON object:
  {"ok": true, "html": "<linux path>", "wslPath": "\\\\wsl.localhost\\<distro>\\<path>",
   "beforeCount": N (ticket images), "afterCount": M (verified evidence shots),
   "baselineCount": B (baseline evidence shots), "mockCount": C (embedded shots/mock images), "skipped": K,
   "framingMismatch": [stem, ...] (pairs whose Before and After pixel sizes differ),
   "checklist": {"pass", "fail", "notVerified" (primary table counts),
                 "reported": {"pass", "fail", "notVerified", "passMock", "failMock"} or null,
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
STATUS_RE = re.compile(r"\b((?:PASS|FAIL)\s*\(mock\)|NOT[ _-]VERIFIED\b|PASS(?:ED)?\b|FAIL(?:ED)?\b)", re.I)
CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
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


def collect_mock_shots(run_dir):
    """(images, skipped) directly in 05-verify/shots/mock/, sorted by row, variant and size."""
    images, skipped = list_images(Path(run_dir, "05-verify", "shots", "mock"), run_dir)
    return sorted(images, key=lambda p: (stem_key(p.stem), p.name)), skipped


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

    They are listed on the page and never paired or embedded. Images directly in
    05-verify/shots/mock/ are left out: collect_mock_shots embeds them in the mock pass.
    """
    found = []
    mock = Path(run_dir, "05-verify", "shots", "mock")
    for sub in (("03b-baseline", "shots"), ("05-verify", "shots")):
        folder = Path(run_dir, *sub)
        if folder.is_dir():
            found += [p for p in sorted(folder.rglob("*"))
                      if p.suffix.lower() in IMAGE_TYPES and p.parent != folder and p.parent != mock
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
    word = word.upper()
    if word.startswith("NOT"):
        return "NOT VERIFIED"
    base = "PASS" if word.startswith("PASS") else "FAIL"
    return f"{base} (mock)" if "(MOCK)" in word else base


LATER_PASS_RE = re.compile(r"supplementary|mock|pass 2", re.I)
HEADING_RE = re.compile(r"#{1,6}\s+(.*?)\s*#*\s*$")
STATUS_KEYS = {"PASS": "pass", "FAIL": "fail", "NOT VERIFIED": "notVerified"}
MOCK_KEYS = {"PASS (mock)": "pass", "FAIL (mock)": "fail"}
STATUS_CLASS = {"PASS": "PASS", "FAIL": "FAIL", "PASS (mock)": "PASS-MOCK", "FAIL (mock)": "FAIL-MOCK"}


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _column(header, name):
    names = [c.replace("*", "").replace("`", "").strip().lower() for c in header]
    return names.index(name) if name in names else None


def _scan(report_path):
    """(primary rows, later passes) of a verify-report.md.

    Status is read only from markdown tables whose header row has a "#" column and
    a "Result" column, by the first status word of the Result cell. List items and
    prose never count. Tables before the first later-pass heading (a heading that
    contains "supplementary", "mock" or "pass 2") are the primary pass; a table after
    it belongs to the most recent later-pass heading above it.
    """
    primary, passes = [], []
    path = Path(report_path)
    if not path.is_file():
        return primary, passes
    current, plain = primary, False
    header = result_col = num_col = label_col = None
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
            if label_col is None:
                label_col = _column(header, "check")
            continue
        if result_col is None or re.fullmatch(r"[|\s:-]+", line):
            continue
        cells = _cells(line)
        m = STATUS_RE.search(cells[result_col]) if result_col < len(cells) else None
        if not m:
            continue
        text = " · ".join(cells).replace("**", "").replace("`", "")
        num = re.match(r"\d+", cells[num_col]) if num_col < len(cells) else None
        label = cells[label_col] if label_col is not None and label_col < len(cells) else ""
        status = normalize_status(m.group(1))
        if plain and status in MOCK_KEYS:
            status = status.split()[0]  # a supplementary pass keeps its PASS (mock) rows as plain PASS/FAIL
        current.append({"status": status, "text": re.sub(r"\s+", " ", text).strip(),
                        "num": int(num.group()) if num else None,
                        "label": re.sub(r"\s+", " ", label.replace("**", "").replace("`", "")).strip()})
    return primary, passes


def count_rows(rows, mock=False):
    """Counts of PASS, FAIL and NOT VERIFIED rows. PASS (mock) and FAIL (mock) count only when mock is true."""
    counts = {"pass": 0, "fail": 0, "notVerified": 0}
    for r in rows:
        if r["status"] in MOCK_KEYS:
            if mock:
                counts[MOCK_KEYS[r["status"]]] += 1
        else:
            counts[STATUS_KEYS[r["status"]]] += 1
    return counts


def parse_checklist(report_path):
    """Primary-pass rows of verify-report.md and their counts.

    Returns (rows, counts). A row is {"status", "text"}; see _scan for which rows count.
    """
    rows, _ = _scan(report_path)
    return rows, count_rows(rows)


def first_count(pattern, text):
    m = re.search(r"\b(\d+) " + pattern, text)
    return int(m.group(1)) if m else 0


def parse_result_line(report_path):
    """Counts the report's first "- result:" line states, or None when it has none.

    The line splits at the first "pass below" (any case): the head gives pass,
    passMock, fail and notVerified, the tail adds passMock and gives failMock. Only
    the first match of each label counts; later matches are prose.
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
        "pass": first_count(r"PASS\b(?! \(mock\))", head),
        "fail": first_count(r"FAIL\b", head),
        "notVerified": first_count(r"NOT VERIFIED\b", head),
        "passMock": first_count(r"PASS \(mock\)", head) + first_count(r"PASS \(mock\)", tail),
        "failMock": first_count(r"FAIL\b", tail),
    }


def report_summary(report_path, counts=None):
    """{"reported", "laterPasses", "disagree"} for verify-report.md.

    reported is parse_result_line's dict or None. laterPasses lists
    {heading, mock, pass, fail, notVerified, rows} per later-pass heading, mock true
    when the heading contains "mock pass". disagree is true
    when reported is not None and its pass, fail or notVerified differs from the
    primary table counts (counts, or parse_checklist's when not given).
    """
    primary, passes = _scan(report_path)
    counts = counts or count_rows(primary)
    reported = parse_result_line(report_path)
    later = [{"heading": p["heading"], "mock": "mock pass" in p["heading"].lower(),
              **count_rows(p["rows"], mock="mock pass" in p["heading"].lower()), "rows": p["rows"]} for p in passes]
    disagree = reported is not None and any(reported[k] != counts[k] for k in STATUS_KEYS.values())
    return {"reported": reported, "laterPasses": later, "disagree": disagree}


def wsl_path(linux_path, distro=None):
    """Windows UNC path to a Linux file, for example \\\\wsl.localhost\\Ubuntu\\home\\me\\a.html."""
    distro = distro or os.environ.get("WSL_DISTRO_NAME") or "Ubuntu"
    rel = str(linux_path).lstrip("/").replace("/", "\\")
    return f"\\\\wsl.localhost\\{distro}\\{rel}"


def size_text(size):
    return f"{size[0]}x{size[1]}" if size else "size unknown"


def figure(path, label, run_dir):
    """One image with its label, its pixel size and its run-relative path, each once."""
    esc = html.escape
    return (f'<figure><figcaption class="tag">{esc(label)} <span>{esc(size_text(image_size(path)))}</span></figcaption>'
            f'<img src="{data_uri(path)}" alt="{esc(label)}: {esc(Path(path).name)}">'
            f'<figcaption class="name">{esc(rel(path, run_dir))}</figcaption></figure>')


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


def row_label(row):
    label = row["label"]
    return label if len(label) <= 120 else label[:117] + "..."


def build_pair_section(baseline, after, rows, run_dir):
    """(html parts, framingMismatch stems) for the Before vs. After section.

    One card per row and width. Baselines with identical bytes share one card; verified
    shots with identical bytes inside it share one figure. Baselines with no verified shot
    go on one "No after-shot" list, verified shots with no baseline in one "After only" group.
    """
    esc = html.escape
    by_num = {}
    for r in rows:
        if r["num"] is not None:
            by_num.setdefault(r["num"], r)
    pairs = pair_by_stem(baseline, after)
    cards, no_after, after_only, mismatch = [], [], [], []
    seen_baseline = {}
    for stem, b, a in pairs:
        if b and a:
            db, da = file_digest(b), file_digest(a)
            card = next((c for c in cards if c["digest"] == db), None)
            if card is None:
                card = {"digest": db, "before": b, "stem": stem, "afters": []}
                cards.append(card)
            entry = next((e for e in card["afters"] if e["digest"] == da), None)
            if entry is None:
                entry = {"digest": da, "after": a, "stems": []}
                card["afters"].append(entry)
            entry["stems"].append(stem)
            seen_baseline.setdefault(db, b)
        elif b:
            no_after.append((stem, b))
        else:
            after_only.append((stem, a))
    parts = []
    for card in cards:
        bsize = image_size(card["before"])
        stems = [st for e in card["afters"] for st in e["stems"]]
        names = [row_name(st) for st in stems]
        dims = f'{stem_key(card["stem"])[2]}x{stem_key(card["stem"])[3]}'
        single = len(stems) == 1
        row = by_num.get(stem_key(stems[0])[0]) if single else None
        if single:
            h3 = f'{esc(names[0])} · {esc(dims)}' + (f' · {status_span(row)} · {esc(row_label(row))}' if row else "")
        else:
            h3 = esc(f'{", ".join(names)} · {dims} · same Before file')
        out = [f'<section class="card"><h3>{h3}</h3>']
        if not single:
            lines = []
            for st in stems:
                r = by_num.get(stem_key(st)[0])
                lines.append(f'<li>{esc(row_name(st))}' + (f' · {status_span(r)} · {esc(row_label(r))}' if r else "") + '</li>')
            out.append(f'<ul class="rows">{"".join(lines)}</ul>')
        notes = []
        for e in card["afters"]:
            asize = image_size(e["after"])
            if bsize and asize and bsize != asize:
                notes.append(f'Framing differs: before {size_text(bsize)}, after {size_text(asize)}'
                             f' ({esc(", ".join(row_name(st) for st in e["stems"]))}).')
                mismatch.extend(e["stems"])
        for n in notes:
            out.append(f'<p class="warn">{n}</p>')
        afters = "".join(figure(e["after"], "After" if len(card["afters"]) == 1 else
                                "After · " + ", ".join(row_name(st) for st in e["stems"]), run_dir)
                         for e in card["afters"])
        out.append(f'<div class="pair">{figure(card["before"], "Before", run_dir)}<div class="col">{afters}</div></div></section>')
        parts.append("".join(out))
    if no_after:
        items = []
        first_seen = {}
        for stem, b in no_after:
            db = file_digest(b)
            same = seen_baseline.get(db) or first_seen.get(db)
            first_seen.setdefault(db, b)
            num = stem_key(stem)[0]
            if not rows:
                why = "no verify report rows"
            elif num in by_num:
                why = f"row {num} is in the verify table but has no verified shot"
            else:
                why = f"row {num} is not in the verify table"
            if same is not None and same != b:
                why += f"; same file as {rel(same, run_dir)}"
            items.append(f"<li>{esc(rel(b, run_dir))} ({esc(why)})</li>")
        parts.append(f'<section class="card"><h3>No after-shot</h3><ul class="rows">{"".join(items)}</ul></section>')
    if after_only:
        figs = "".join(figure(a, "After only · " + row_name(st), run_dir) for st, a in after_only)
        parts.append(f'<section class="card"><h3>After only (no matching Before)</h3><div class="grid">{figs}</div></section>')
    return parts, mismatch


def build_mock_section(mock_shots, mock_rows, run_dir):
    """HTML parts for the screenshots of 05-verify/shots/mock/, one captioned figure each, in a grid.

    The caption names the row, its PASS (mock) or FAIL (mock) badge from the mock pass table (a
    "no mock row" note when it has none), the pixel size and the run-relative path.
    """
    if not mock_shots:
        return []
    esc = html.escape
    by_num = {}
    for r in mock_rows:
        if r["num"] is not None:
            by_num.setdefault(r["num"], r)
    figs = []
    for p in mock_shots:
        key = shot_key(p)
        row = by_num.get(key[0]) if key else None
        badge = status_span(row) if row else '<span class="NV">no mock row</span>'
        figs.append(f'<figure><figcaption class="tag">{esc(row_name(p.stem))} {badge} '
                    f'<span>{esc(size_text(image_size(p)))}</span></figcaption>'
                    f'<img src="{data_uri(p)}" alt="Mock: {esc(p.name)}">'
                    f'<figcaption class="name">{esc(rel(p, run_dir))}</figcaption></figure>')
    return [f'<section class="card"><h3>Mock screenshots ({len(mock_shots)})</h3><div class="grid">{"".join(figs)}</div></section>']


def build_ticket_cards(before, run_dir):
    return [f'<section class="card"><h3>Ticket #{i}</h3><div class="pair">'
            f'{figure(p, "Ticket", run_dir)}</div></section>' for i, p in enumerate(before, 1)]


STYLE = """
body{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f4f5f7;color:#1d2125}
header,main{max-width:1800px;margin:0 auto;padding:16px 24px}
h1{margin:0 0 4px;font-size:22px}h2{font-size:18px;margin-top:28px}h3{margin:0 0 10px;font-size:15px}
.meta{color:#5e6c84}.sum{font-weight:600;margin:6px 0 0}
.card{background:#fff;border:1px solid #dfe1e6;border-radius:8px;padding:14px;margin:14px 0}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px;align-items:start}
.col{display:flex;flex-direction:column;gap:16px;min-width:0}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px}
figure{margin:0;min-width:0}
figure img{max-width:100%;height:auto;border:1px solid #dfe1e6;border-radius:4px;display:block}
.tag{font-weight:600;text-transform:uppercase;font-size:12px;letter-spacing:.05em;color:#5e6c84;margin-bottom:6px}
.tag span{text-transform:none;font-weight:400;letter-spacing:0;margin-left:6px}
.name{font-size:12px;margin-top:6px;word-break:break-all;color:#6b778c}
.warn{color:#c9372c;font-weight:600;margin:0 0 10px}
.rows{margin:0 0 10px;padding-left:20px}
table{border-collapse:collapse;width:100%;background:#fff}td{border:1px solid #dfe1e6;padding:6px 10px;vertical-align:top}
td.s{white-space:nowrap;font-weight:600;width:1%}
.PASS{color:#1b7f3b}.FAIL{color:#c9372c}.NV{color:#b65c02}
.PASS-MOCK{color:#1b6f7f;font-style:italic}.FAIL-MOCK{color:#a8322a;font-style:italic}
details{margin-top:12px}summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;background:#fff;border:1px solid #dfe1e6;padding:10px;border-radius:6px}
"""


def count_line(counts):
    total = counts["pass"] + counts["fail"] + counts["notVerified"]
    return (f'{counts["pass"]} of {total} passed, {counts["fail"]} failed, '
            f'{counts["notVerified"]} not verified.')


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


def render(key, before, after, rows, counts, report_text, run_dir, baseline=(), summary=None, other=(), mock_shots=()):
    """The page. In baseline mode the Before vs. After cards come first; the checklist summary leads."""
    esc = html.escape
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    if baseline:
        meta = (f'Generated {stamp}. Baseline screenshots: {len(baseline)}. '
                f'Verified screenshots: {len(after)}. Ticket images: {len(before)}.')
    else:
        meta = f'Generated {stamp}. Ticket images: {len(before)}. Verified screenshots: {len(after)}.'
    out = [f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
           f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
           f'<title>{esc(key)} evidence</title><style>{STYLE}</style></head><body>',
           f'<header><h1>{esc(key)}: evidence</h1><div class="meta">{meta}</div>'
           + (f'<p class="sum">{count_line(counts)}</p>' if rows else "") + '</header><main>']
    mismatch = []
    if baseline:
        out.append("<h2>Before vs. After</h2>")
        parts, mismatch = build_pair_section(baseline, after, rows, run_dir)
        out += parts
    else:
        out.append("<h2>Screenshots</h2>")
        if before or after:
            out += build_cards(before, after, run_dir)
        else:
            out.append('<p class="meta">No ticket images or verification screenshots were found.</p>')
    out.append("<h2>Checklist</h2>")
    summary = summary or {}
    if rows:
        out += row_table(rows)
    else:
        out.append('<p class="meta">No checklist rows found (05-verify/verify-report.md missing or without statuses).</p>')
    if summary.get("disagree"):
        rep = summary["reported"]
        out.append(f'<p class="FAIL">The report\'s result line says {rep["pass"]} PASS, {rep["fail"]} FAIL, '
                   f'{rep["notVerified"]} NOT VERIFIED; the table rows above count '
                   f'{counts["pass"]} PASS, {counts["fail"]} FAIL, {counts["notVerified"]} NOT VERIFIED.</p>')
    mock_shown = False
    for later in summary.get("laterPasses", []):
        out.append(f'<h3>{esc(later["heading"])}</h3>')
        if later["mock"]:
            out.append(f'<p>{mock_line(later, summary.get("reported"))}</p>')
        if later["rows"]:
            out.append(f"<p>{count_line(later)}</p>")
            out += row_table(later["rows"])
        else:
            out.append('<p class="meta">No checklist rows in this pass.</p>')
        if later["mock"] and not mock_shown:
            out += build_mock_section(mock_shots, later["rows"], run_dir)
            mock_shown = True
    if mock_shots and not mock_shown:
        out.append("<h3>Mock pass screenshots</h3>")
        out += build_mock_section(mock_shots, [], run_dir)
    if baseline and before:
        out.append(f"<details><summary>Ticket Reference ({len(before)} images)</summary>")
        out += build_ticket_cards(before, run_dir)
        out.append("</details>")
    if other:
        shown = "".join(f"<li>{esc(o)}</li>" for o in other[:OTHER_LIMIT])
        more = f"<li>and {len(other) - OTHER_LIMIT} more</li>" if len(other) > OTHER_LIMIT else ""
        out.append(f"<details><summary>Other files (not compared): {len(other)}</summary><ul>{shown}{more}</ul></details>")
    if report_text:
        out.append(f"<details><summary>verify-report.md</summary><pre>{esc(report_text)}</pre></details>")
    out.append("</main></body></html>")
    return "\n".join(out), mismatch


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
    mock_shots, skipped_mock = collect_mock_shots(run_dir)
    baseline = [p for p in baseline_all if shot_key(p)]
    if baseline:
        after = [p for p in after_all if shot_key(p)]
        unused = [p for p in baseline_all + after_all if not shot_key(p)]
    else:
        after = after_all
        unused = baseline_all
    baseline, extra_baseline = dedupe_side(baseline)
    after, extra_after = dedupe_side(after)
    unused = unused + extra_baseline + extra_after
    other = sorted(set(collect_nested(run_dir) + [rel(p, run_dir) for p in unused]))
    report = run_dir / "05-verify" / "verify-report.md"
    rows, counts = parse_checklist(report)
    summary = report_summary(report, counts)
    report_text = report.read_text(errors="replace") if report.is_file() else ""
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        page, mismatch = render(key, before, after, rows, counts, report_text, run_dir, baseline, summary, other,
                                mock_shots)
        out.write_text(page, encoding="utf-8")
    except OSError as e:
        fail(f"cannot write {out}: {e}")

    print(json.dumps({
        "ok": True,
        "html": str(out),
        "wslPath": wsl_path(out),
        "beforeCount": len(before),
        "afterCount": len(after),
        "baselineCount": len(baseline),
        "skipped": skipped_before + skipped_after + skipped_baseline + skipped_mock,
        "mockCount": len(mock_shots),
        "framingMismatch": mismatch,
        "checklist": {**counts, **summary},
    }))


if __name__ == "__main__":
    main()
