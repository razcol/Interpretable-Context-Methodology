#!/usr/bin/env python3
"""Summarize the log of gql-prefetch.cjs (JSON Lines, one object per line).

Usage:
  prefetch_report.py --log <file> [--since <ISO timestamp>] [--path </route>] [--compare]

Prints one JSON object: ok, log, pages (per path), totals, skipped (unreadable lines), summary (one line) and,
with --compare, sha {compared, equal, uncompared, mismatched}.
Hits, misses, rejected and unused are summed over the on-mode renders of a path (the renders that prefetch).
msOn leaves out learn renders (planned == 0) and guarded renders; msOff is the off-mode renders.
--compare: for each qk with prefetched calls and off-mode calls, equal when every prefetched sha is one of
that qk's off-mode shas. It needs loads with and without the header `x-devloop-mode: off`.

Only the fields the preload documents are read; any other key in a line is ignored and never printed.
Exit codes: 0 ok, 1 --compare found a mismatch or had nothing to compare, 2 bad arguments or unreadable log.
Python 3 standard library only.
"""

import argparse
import json
import re
import sys
from datetime import datetime, timezone

REJ_KEYS = ("status", "errors", "header", "fetch")
RENDER_KEYS = ("on", "off", "learn", "guarded", "preview", "rsc")
MODES = ("on", "off", "preview", "rsc")
TOKENISH = re.compile(r"[A-Za-z0-9+/_=-]{32,}")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX16 = re.compile(r"^[0-9a-f]{16}$")


def out(code, **data):
    print(json.dumps({"ok": code == 0, **data}, ensure_ascii=False, indent=1))
    sys.exit(code)


def clean(value, limit=200):
    """A log string made safe to print: control characters removed, long token-like runs redacted."""
    text = CONTROL.sub("_", str(value))[:limit]
    return TOKENISH.sub("<redacted>", text)


def num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value)


def parse_ts(text):
    """ISO 8601 text to an aware datetime (naive counts as UTC), or None."""
    if not isinstance(text, str):
        return None
    try:
        when = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def read_lines(path):
    """Yield (dict or None) per non-empty line: None marks a line that is not a JSON object."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except ValueError:
                yield None
                continue
            yield obj if isinstance(obj, dict) else None


def new_stat():
    return {"n": 0, "sum": 0, "min": None, "max": None}


def add_ms(stat, ms):
    stat["n"] += 1
    stat["sum"] += ms
    stat["min"] = ms if stat["min"] is None else min(stat["min"], ms)
    stat["max"] = ms if stat["max"] is None else max(stat["max"], ms)


def finish_stat(stat):
    if not stat["n"]:
        return {"n": 0, "mean": None, "min": None, "max": None}
    return {"n": stat["n"], "mean": round(stat["sum"] / stat["n"], 1), "min": stat["min"], "max": stat["max"]}


def new_path():
    return {"renders": {k: 0 for k in RENDER_KEYS}, "hits": 0, "misses": 0, "rejected": 0,
            "rejBy": {k: 0 for k in REJ_KEYS}, "unused": 0, "_on": new_stat(), "_off": new_stat()}


def add_page(entry, page):
    mode = page["mode"]
    entry["renders"][mode] += 1
    learn = mode == "on" and page["planned"] == 0
    if learn:
        entry["renders"]["learn"] += 1
    if page["guarded"]:
        entry["renders"]["guarded"] += 1
    if mode == "on":
        for key in ("hits", "misses", "rejected", "unused"):
            entry[key] += page[key]
        for key in REJ_KEYS:
            entry["rejBy"][key] += page["rejBy"][key]
        if not learn and not page["guarded"]:
            add_ms(entry["_on"], page["ms"])
    elif mode == "off":
        add_ms(entry["_off"], page["ms"])


def read_page(obj):
    mode = obj.get("mode")
    if mode not in MODES:
        return None
    rej_by = obj.get("rejBy") if isinstance(obj.get("rejBy"), dict) else {}
    return {"path": clean(obj.get("path", "")), "mode": mode, "ms": num(obj.get("ms")),
            "planned": num(obj.get("planned")), "guarded": obj.get("guarded") is True,
            "hits": num(obj.get("hits")), "misses": num(obj.get("misses")),
            "rejected": num(obj.get("rejected")), "unused": num(obj.get("unused")),
            "rejBy": {k: num(rej_by.get(k)) for k in REJ_KEYS}}


def read_gql(obj):
    qk, sha = obj.get("qk"), obj.get("sha")
    if not isinstance(qk, str) or not HEX16.match(qk):
        return None
    return {"path": clean(obj.get("path", "")), "op": clean(obj.get("op", ""), 80), "qk": qk,
            "mode": obj.get("mode"), "src": obj.get("src"),
            "sha": sha if isinstance(sha, str) and HEX64.match(sha) else None}


def compare(gql_lines):
    prefetched, off = {}, {}
    for line in gql_lines:
        if line["sha"] is None:
            continue
        if line["src"] == "prefetch":
            prefetched.setdefault(line["qk"], {"path": line["path"], "op": line["op"], "shas": set()})["shas"].add(line["sha"])
        elif line["mode"] == "off":
            off.setdefault(line["qk"], set()).add(line["sha"])
    compared, mismatched = 0, []
    for qk, info in prefetched.items():
        if qk not in off:
            continue
        compared += 1
        if not info["shas"] <= off[qk]:
            mismatched.append({"path": info["path"], "op": info["op"], "qk": qk})
    return {"compared": compared, "uncompared": len(prefetched) - compared,
            "equal": compared > 0 and not mismatched, "mismatched": mismatched}


def seconds(stat):
    return "n/a" if stat["mean"] is None else f"{stat['mean'] / 1000:.1f} s"


def summarize(pages, sha):
    parts = []
    for path in sorted(pages):
        p = pages[path]
        r = p["renders"]
        text = (f"{path} {r['on']} on ({r['learn']} learn), {r['off']} off; hits {p['hits']}, misses {p['misses']}, "
                f"rejected {p['rejected']}, unused {p['unused']}; on {seconds(p['msOn'])} vs off {seconds(p['msOff'])}")
        parts.append(text)
    text = "prefetch: " + (" | ".join(parts) if parts else "no page lines in the log")
    if sha is not None:
        text += f"; sha {'equal' if sha['equal'] else 'NOT equal'} {sha['compared'] - len(sha['mismatched'])}/{sha['compared']}"
    return text


def build(args):
    since = parse_ts(args.since) if args.since else None
    want_path = clean(args.path) if args.path else None
    pages, gql_lines, skipped = {}, [], 0
    for obj in read_lines(args.log):
        if obj is None:
            skipped += 1
            continue
        ev = obj.get("ev")
        if ev not in ("page", "gql"):
            if ev not in ("start",):
                skipped += 1
            continue
        if since is not None:
            when = parse_ts(obj.get("ts"))
            if when is None:
                skipped += 1
                continue
            if when < since:
                continue
        if ev == "page":
            page = read_page(obj)
            if page is None:
                skipped += 1
            elif want_path is None or page["path"] == want_path:
                add_page(pages.setdefault(page["path"], new_path()), page)
        else:
            line = read_gql(obj)
            if line is None:
                skipped += 1
            elif want_path is None or line["path"] == want_path:
                gql_lines.append(line)
    totals = new_path()
    for entry in pages.values():
        for key in RENDER_KEYS:
            totals["renders"][key] += entry["renders"][key]
        for key in ("hits", "misses", "rejected", "unused"):
            totals[key] += entry[key]
        for key in REJ_KEYS:
            totals["rejBy"][key] += entry["rejBy"][key]
        for stat in ("_on", "_off"):
            totals[stat]["n"] += entry[stat]["n"]
            totals[stat]["sum"] += entry[stat]["sum"]
    for entry in list(pages.values()) + [totals]:
        entry["msOn"] = finish_stat(entry.pop("_on"))
        entry["msOff"] = finish_stat(entry.pop("_off"))
    totals.pop("msOn"), totals.pop("msOff")
    sha = compare(gql_lines) if args.compare else None
    return pages, totals, skipped, sha


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log", required=True, help="the JSON Lines log (NDLF_PREFETCH_LOG)")
    ap.add_argument("--since", help="only lines at or after this ISO 8601 time")
    ap.add_argument("--path", help="only this page path, for example /")
    ap.add_argument("--compare", action="store_true", help="compare prefetched response digests with off-mode loads")
    args = ap.parse_args()
    if args.since and parse_ts(args.since) is None:
        out(2, error="--since must be an ISO 8601 timestamp")
    try:
        pages, totals, skipped, sha = build(args)
    except OSError as err:
        out(2, error=f"cannot read the log: {err.strerror or 'error'}", log=args.log)
    result = {"log": args.log, "pages": pages, "totals": totals, "skipped": skipped,
              "summary": summarize(pages, sha)}
    if sha is not None:
        result["sha"] = sha
    code = 1 if sha is not None and not sha["equal"] else 0
    print(json.dumps({"ok": code == 0, **result}, ensure_ascii=False, indent=1))
    sys.exit(code)


if __name__ == "__main__":
    main()
