#!/usr/bin/env python3
"""Print the field tree of one ACF field group from a user-supplied ACF export JSON.

Usage: acf_fields.py EXPORT.json GROUP [--flat | --checklist]
  GROUP  group key (group_...) or a case-insensitive part of the group title.
Exit 0 and one JSON object on stdout: {"export_sha256", "group": {key,title}, "fields": [...], "clones": {...}}.
Exit 2 when GROUP matches no group or more than one (the matches are listed on stderr).
Read-only. A clone field is expanded from the export when the cloned group is in it; otherwise it is listed under
"unresolved_clones" and the agent says so in the report.
--flat adds "rows": one line per field with its numbering candidate (path, label, type), for the numbered list.
--checklist prints, instead of JSON, the Markdown completeness table the agent fills by looking at each screenshot
(visible / hidden / n-a) with what the export says the screenshot must show (table from candidate C).
"""
import hashlib
import json
import sys

KEEP = ("label", "name", "type", "layout", "button_label", "min", "max", "collapsed", "conditional_logic",
        "instructions", "required", "choices", "pagination", "rows_per_page", "display")


def node(f, groups, unresolved, depth=0):
    out = {k: f[k] for k in KEEP if k in f and f[k] not in ("", None)}
    out["key"] = f.get("key")
    if f.get("type") == "clone":
        refs = f.get("clone", [])
        out["clone"] = refs
        out["clone_display"] = f.get("display")
        subs = []
        for r in refs:
            g = groups.get(r)
            if g is None:
                unresolved.append(r)
            elif depth < 6:
                subs += [node(x, groups, unresolved, depth + 1) for x in g.get("fields", [])]
        if subs:
            out["sub_fields"] = subs
    elif f.get("type") == "flexible_content":
        out["layouts"] = [{"name": l.get("name"), "label": l.get("label"),
                           "sub_fields": [node(x, groups, unresolved, depth + 1) for x in l.get("sub_fields", [])]}
                          for l in (f.get("layouts") or {}).values()] if isinstance(f.get("layouts"), dict) else \
                         [{"name": l.get("name"), "label": l.get("label"),
                           "sub_fields": [node(x, groups, unresolved, depth + 1) for x in l.get("sub_fields", [])]}
                          for l in f.get("layouts", [])]
    elif f.get("sub_fields"):
        out["sub_fields"] = [node(x, groups, unresolved, depth + 1) for x in f["sub_fields"]]
    return out


def rows(fields, prefix=""):
    for f in fields:
        label = f.get("label") or f.get("name") or "(" + f.get("type", "?") + ")"
        path = prefix + label
        if f.get("type") != "clone":
            yield {"path": path, "name": f.get("name"), "type": f.get("type"),
                   "layout": f.get("layout"), "conditional_logic": f.get("conditional_logic", 0)}
        yield from rows(f.get("sub_fields", []), prefix if f.get("type") == "clone" and f.get("clone_display") == "seamless" else path + " > ")


def expect(f):
    t, exp = f.get("type"), []
    if t == "repeater":
        exp.append({"table": "column header row", "row": "an open row with its sub fields"}.get(f.get("layout"), "an open block row"))
        exp.append("at least one open row")
        if f.get("button_label"):
            exp.append("add-row button '%s'" % f["button_label"])
        if f.get("collapsed"):
            exp.append("rows may be collapsed (collapsed=%s)" % f["collapsed"])
    elif t == "group":
        exp.append("group fields shown")
    elif t == "clone":
        exp.append("cloned fields visible (%s)" % ",".join(f.get("clone", [])))
    elif t == "flexible_content":
        exp.append("layouts expanded")
    elif t == "tab":
        exp.append("one screenshot with this tab selected")
    if f.get("conditional_logic"):
        exp.append("shown only when its condition holds: screenshot the trigger value")
    return "; ".join(exp) or "field and its label"


def checklist(fields, prefix="", out=None):
    out = [] if out is None else out
    for f in fields:
        label = f.get("label") or f.get("name") or "(" + f.get("type", "?") + ")"
        path = prefix + label
        out.append("| %d | %s | %s | %s | %s | | | |" % (len(out) + 1, path, f.get("name") or "", f.get("type"), expect(f)))
        checklist(f.get("sub_fields", []), path + " > ", out)
    return out


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 1
    path, want = argv[1], argv[2]
    raw = open(path, "rb").read()
    data = json.loads(raw)
    if isinstance(data, dict):
        data = [data]
    groups = {g["key"]: g for g in data if isinstance(g, dict) and "key" in g}
    w = want.lower()
    hits = [g for g in data if g.get("key") == want or w in str(g.get("title", "")).lower()]
    exact = [g for g in hits if g.get("key") == want]
    hits = exact or hits
    if len(hits) != 1:
        print(f"GROUP '{want}' matched {len(hits)} groups:", file=sys.stderr)
        for g in hits:
            print(f"  {g['key']}  {g.get('title')}", file=sys.stderr)
        return 2
    g = hits[0]
    unresolved = []
    fields = [node(f, groups, unresolved) for f in g.get("fields", [])]
    res = {"export": path, "export_sha256": hashlib.sha256(raw).hexdigest(),
           "group": {"key": g["key"], "title": g.get("title")}, "fields": fields,
           "unresolved_clones": sorted(set(unresolved))}
    if "--checklist" in argv:
        print("Export %s sha256 %s, group %s %s" % (path, res["export_sha256"], g["key"], g.get("title")))
        if res["unresolved_clones"]:
            print("UNRESOLVED CLONES (tell the user): " + ", ".join(res["unresolved_clones"]))
        print("\n| # | field (path) | name | type | must show on the screenshot | wp | desktop | mobile |\n|---|---|---|---|---|---|---|---|")
        print("\n".join(checklist(fields)))
        print("\nFill wp/desktop/mobile with visible, hidden or n/a. Every hidden row goes on the map (gray/dashed) and into the report.")
        return 0
    if "--flat" in argv:
        res["rows"] = list(rows(fields))
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


sys.exit(main(sys.argv))
