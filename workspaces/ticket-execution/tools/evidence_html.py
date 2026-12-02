#!/usr/bin/env python3
"""Bundle a run's ticket images and verification screenshots into one self-contained HTML file.

Usage:
  evidence_html.py <runs>/<RUN> [--out <path>] [--key <KEY>]

Reads from the run folder:
  01-intake/attachments/*   ticket images (also images directly in 01-intake/)
  03b-baseline/shots/**     Before (Baseline) screenshots, when present
  05-verify/shots/**        verification screenshots, the Annotated After (png, jpg, jpeg, webp, gif)
  05-verify/verify-report.md  checklist rows (PASS, FAIL, NOT VERIFIED), when present

Checklist counts come only from markdown tables whose header has a "#" and a
"Result" column, by the first status word of the Result cell; list items and prose
never count. Tables before the first heading that contains "supplementary", "mock"
or "pass 2" are the primary pass; each such heading starts a later pass with its own
counts. A later pass whose heading contains "mock pass" is the mock pass: its rows
(PASS (mock), FAIL (mock)) count only there, never in the primary counts, and the page
shows its own "Mock pass:" count line. The report's first "- result:" line is parsed
too, and the page says so when it disagrees with the primary table counts.

Only real images are embedded: the extension must be an image type, the first bytes
must match that type, the file must resolve inside the run folder, and it must be
under 15 MB. Anything else is counted under "skipped".

Writes one HTML file (default <runs>/<RUN>/06-handoff/evidence.html). Images are
embedded as base64 data: URIs, so the file needs no server, no network and no
sibling files. The page carries a Content-Security-Policy that blocks scripts and
every external request. On WSL, open it from Windows through the wslPath below.

With baseline shots, "Before vs. After" pairs each baseline shot with the verified shot
of the same filename stem (case-insensitive, so row1__1440x900.png meets
row1__1440x900.png). Unmatched shots get "Before only" or "After only" cards. Ticket
images then go in a separate "Ticket Reference" section.

Without baseline shots (older runs), the Nth ticket image pairs with the Nth verified
screenshot (ticket vs verified); leftovers get a card of their own.

Prints one JSON object:
  {"ok": true, "html": "<linux path>", "wslPath": "\\\\wsl.localhost\\<distro>\\<path>",
   "beforeCount": N (ticket images), "afterCount": M (verified shots),
   "baselineCount": B (baseline shots), "skipped": K,
   "checklist": {"pass", "fail", "notVerified" (primary table counts),
                 "reported": {"pass", "fail", "notVerified", "passMock", "failMock"} or null,
                 "laterPasses": [{"heading", "mock", "pass", "fail", "notVerified", "rows"}],
                 "disagree": true when reported differs from the primary counts}}
Exit codes: 0 done, 2 the run folder is missing or the file cannot be written.
"""

import argparse
import base64
import html
import json
import os
import re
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
STATUS_RE = re.compile(r"\b(NOT[ _-]VERIFIED|PASS(?:ED)?|FAIL(?:ED)?)\b", re.I)
CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"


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
    """Before (Baseline) screenshots from 03b-baseline/shots, searched recursively."""
    return list_images(Path(run_dir, "03b-baseline", "shots"), run_dir, recursive=True)


def collect_after(run_dir):
    return list_images(Path(run_dir, "05-verify", "shots"), run_dir, recursive=True)


def data_uri(path):
    mime = IMAGE_TYPES[Path(path).suffix.lower()]
    return f"data:{mime};base64," + base64.b64encode(Path(path).read_bytes()).decode("ascii")


def normalize_status(word):
    word = word.upper()
    if word.startswith("NOT"):
        return "NOT VERIFIED"
    return "PASS" if word.startswith("PASS") else "FAIL"


LATER_PASS_RE = re.compile(r"supplementary|mock|pass 2", re.I)
HEADING_RE = re.compile(r"#{1,6}\s+(.*?)\s*#*\s*$")
STATUS_KEYS = {"PASS": "pass", "FAIL": "fail", "NOT VERIFIED": "notVerified"}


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
    current = primary
    header = result_col = None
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
            continue
        if header is None:
            header = _cells(line)
            result_col = _column(header, "result") if _column(header, "#") is not None else None
            continue
        if result_col is None or re.fullmatch(r"[|\s:-]+", line):
            continue
        cells = _cells(line)
        m = STATUS_RE.search(cells[result_col]) if result_col < len(cells) else None
        if not m:
            continue
        text = " · ".join(cells).replace("**", "").replace("`", "")
        current.append({"status": normalize_status(m.group(1)), "text": re.sub(r"\s+", " ", text).strip()})
    return primary, passes


def count_rows(rows):
    counts = {"pass": 0, "fail": 0, "notVerified": 0}
    for r in rows:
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
    later = [{"heading": p["heading"], "mock": "mock pass" in p["heading"].lower(), **count_rows(p["rows"]),
              "rows": p["rows"]} for p in passes]
    disagree = reported is not None and any(reported[k] != counts[k] for k in STATUS_KEYS.values())
    return {"reported": reported, "laterPasses": later, "disagree": disagree}


def wsl_path(linux_path, distro=None):
    """Windows UNC path to a Linux file, for example \\\\wsl.localhost\\Ubuntu\\home\\me\\a.html."""
    distro = distro or os.environ.get("WSL_DISTRO_NAME") or "Ubuntu"
    rel = str(linux_path).lstrip("/").replace("/", "\\")
    return f"\\\\wsl.localhost\\{distro}\\{rel}"


def figure(path, label, run_dir):
    esc = html.escape
    try:
        shown = str(Path(path).relative_to(run_dir))
    except ValueError:
        shown = str(path)
    return (f'<figure><figcaption class="tag">{esc(label)}</figcaption>'
            f'<img src="{data_uri(path)}" alt="{esc(Path(path).name)}">'
            f'<figcaption class="name">{esc(Path(path).name)}<br><span>{esc(shown)}</span></figcaption></figure>')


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


def pair_by_stem(baseline, after):
    """[(stem, baseline path or None, after path or None)] sorted by lowercase stem.

    Files match on the case-insensitive filename stem. Files that share a stem (in
    different folders) pair in sorted order, so the result is deterministic.
    """
    groups = {}
    for side, paths in ((0, baseline), (1, after)):
        for p in paths:
            groups.setdefault(p.stem.lower(), ([], []))[side].append(p)
    pairs = []
    for key in sorted(groups):
        bs, as_ = groups[key]
        for i in range(max(len(bs), len(as_))):
            b = bs[i] if i < len(bs) else None
            a = as_[i] if i < len(as_) else None
            pairs.append(((b or a).stem, b, a))
    return pairs


def build_baseline_cards(baseline, after, run_dir):
    cards = []
    for stem, b, a in pair_by_stem(baseline, after):
        parts = []
        if b:
            parts.append(figure(b, "Before (Baseline)", run_dir))
        if a:
            parts.append(figure(a, "After (Annotated)", run_dir))
        title = "Before vs. After: " if b and a else ("Before only: " if b else "After only: ")
        cards.append(f'<section class="card"><h3>{html.escape(title + stem)}</h3>'
                     f'<div class="pair">{"".join(parts)}</div></section>')
    return cards


def build_ticket_cards(before, run_dir):
    return [f'<section class="card"><h3>Ticket #{i}</h3><div class="pair">'
            f'{figure(p, "Ticket", run_dir)}</div></section>' for i, p in enumerate(before, 1)]


STYLE = """
body{font:15px/1.5 system-ui,sans-serif;margin:0;background:#f4f5f7;color:#1d2125}
header,main{max-width:1280px;margin:0 auto;padding:16px 24px}
h1{margin:0 0 4px;font-size:22px}h2{font-size:18px;margin-top:28px}h3{margin:0 0 10px;font-size:15px}
.meta{color:#5e6c84}
.card{background:#fff;border:1px solid #dfe1e6;border-radius:8px;padding:14px;margin:14px 0}
.pair{display:flex;gap:16px;flex-wrap:wrap}
figure{flex:1 1 360px;margin:0;min-width:0}
figure img{max-width:100%;height:auto;border:1px solid #dfe1e6;border-radius:4px;display:block}
.tag{font-weight:600;text-transform:uppercase;font-size:12px;letter-spacing:.05em;color:#5e6c84;margin-bottom:6px}
.name{font-size:13px;margin-top:6px;word-break:break-all}.name span{color:#6b778c}
table{border-collapse:collapse;width:100%;background:#fff}td{border:1px solid #dfe1e6;padding:6px 10px;vertical-align:top}
td.s{white-space:nowrap;font-weight:600;width:1%}
.PASS{color:#1b7f3b}.FAIL{color:#c9372c}.NV{color:#b65c02}
details{margin-top:12px}pre{white-space:pre-wrap;background:#fff;border:1px solid #dfe1e6;padding:10px;border-radius:6px}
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
        cls = {"PASS": "PASS", "FAIL": "FAIL"}.get(r["status"], "NV")
        out.append(f'<tr><td class="s {cls}">{html.escape(r["status"])}</td><td>{html.escape(r["text"])}</td></tr>')
    out.append("</table>")
    return out


def render(key, before, after, rows, counts, report_text, run_dir, baseline=(), summary=None):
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
           f'<header><h1>{esc(key)}: evidence</h1><div class="meta">{meta}</div></header><main>']
    if baseline:
        out.append("<h2>Before vs. After</h2>")
        out += build_baseline_cards(baseline, after, run_dir)
        if before:
            out.append("<h2>Ticket Reference</h2>")
            out += build_ticket_cards(before, run_dir)
    else:
        out.append("<h2>Screenshots</h2>")
        if before or after:
            out += build_cards(before, after, run_dir)
        else:
            out.append('<p class="meta">No ticket images or verification screenshots were found.</p>')
    out.append("<h2>Checklist</h2>")
    summary = summary or {}
    if rows:
        out.append(f"<p>{count_line(counts)}</p>")
        out += row_table(rows)
    else:
        out.append('<p class="meta">No checklist rows found (05-verify/verify-report.md missing or without statuses).</p>')
    if summary.get("disagree"):
        rep = summary["reported"]
        out.append(f'<p class="FAIL">The report\'s result line says {rep["pass"]} PASS, {rep["fail"]} FAIL, '
                   f'{rep["notVerified"]} NOT VERIFIED; the table rows above count '
                   f'{counts["pass"]} PASS, {counts["fail"]} FAIL, {counts["notVerified"]} NOT VERIFIED.</p>')
    for later in summary.get("laterPasses", []):
        out.append(f'<h3>{esc(later["heading"])}</h3>')
        if later["mock"]:
            out.append(f'<p>{mock_line(later, summary.get("reported"))}</p>')
        if later["rows"]:
            out.append(f"<p>{count_line(later)}</p>")
            out += row_table(later["rows"])
        else:
            out.append('<p class="meta">No checklist rows in this pass.</p>')
    if report_text:
        out.append(f"<details><summary>verify-report.md</summary><pre>{esc(report_text)}</pre></details>")
    out.append("</main></body></html>")
    return "\n".join(out)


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
    after, skipped_after = collect_after(run_dir)
    baseline, skipped_baseline = collect_baseline(run_dir)
    report = run_dir / "05-verify" / "verify-report.md"
    rows, counts = parse_checklist(report)
    summary = report_summary(report, counts)
    report_text = report.read_text(errors="replace") if report.is_file() else ""
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render(key, before, after, rows, counts, report_text, run_dir, baseline, summary),
                       encoding="utf-8")
    except OSError as e:
        fail(f"cannot write {out}: {e}")

    print(json.dumps({
        "ok": True,
        "html": str(out),
        "wslPath": wsl_path(out),
        "beforeCount": len(before),
        "afterCount": len(after),
        "baselineCount": len(baseline),
        "skipped": skipped_before + skipped_after + skipped_baseline,
        "checklist": {**counts, **summary},
    }))


if __name__ == "__main__":
    main()
