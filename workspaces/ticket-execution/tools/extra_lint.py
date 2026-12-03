#!/usr/bin/env python3
"""Check a change's added lines against the opted-in lint rules kept in the data root.

Usage:
  extra_lint.py --work-tree <wt> --base <base ref> --repo <repo> [--enable <id>,<id>...] [--rules-dir <dir>]

Added lines come from `git -C <wt> diff -U0 <base ref>` (committed, staged and unstaged),
plus every line of each untracked file (`git ls-files --others --exclude-standard`).
Rules come from <rules-dir>/global.lint.json and <rules-dir>/<repo>.lint.json; the default
<rules-dir> is <data root>/workspaces/ticket-execution/review-rules, the data root being what
_core/data-root/data_root.py resolve prints. A missing rules file means zero rules. Only rules
whose id is in --enable apply; no --enable, or `none`, applies zero rules. An enabled id that
no file defines is ignored.

A rules file is {"version": 1, "_example": {...}, "rules": [...]}; only "rules" is read.
A rule is {"id", "files": [globs], "pattern": regex on an added line, "message", "level": "block" | "flag"}.
Globs match the repo-relative POSIX path git prints: `**/` is zero or more folders, `*` stays
within one folder, `?` is one character, `{a,b}` expands.

Prints one JSON object: {"ok", "enabled", "hits": [{"id", "file", "line", "text", "level"}], "blocking"}.
Exit codes: 0 no block hit, 1 at least one block hit, 2 bad input (a rules file that is not valid
JSON or has no "rules" list, a rule missing a field, a bad level or pattern, an id in both files,
a --work-tree that is not a git work tree, a --base that is not a commit, no data root).
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
HELPER = WS.parent.parent / "_core" / "data-root" / "data_root.py"
FIELDS = ("id", "files", "pattern", "message", "level")
LEVELS = ("block", "flag")
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def out(code=0, **data):
    print(json.dumps({"ok": code == 0, **data}, ensure_ascii=False))
    sys.exit(code)


def git(wt, *args):
    return subprocess.run(["git", "-C", str(wt), "-c", "core.quotePath=false", *args],
                          capture_output=True, text=True, errors="replace")


def default_rules_dir():
    if not HELPER.is_file():
        out(2, error=f"no data-root helper at {HELPER}; pass --rules-dir")
    r = subprocess.run([sys.executable, str(HELPER), "resolve"], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        out(2, error="no data root: " + (r.stderr.strip() or "resolve printed nothing") + " (run setup)")
    return Path(r.stdout.strip()) / "workspaces" / WS.name / "review-rules"


def expand_braces(glob):
    m = re.search(r"\{([^{}]*)\}", glob)
    if not m:
        return [glob]
    head, tail = glob[:m.start()], glob[m.end():]
    return [g for alt in m.group(1).split(",") for g in expand_braces(head + alt + tail)]


def glob_regex(glob):
    parts, i = [], 0
    while i < len(glob):
        if glob.startswith("**/", i):
            parts.append("(?:.*/)?")
            i += 3
        elif glob.startswith("**", i):
            parts.append(".*")
            i += 2
        elif glob[i] == "*":
            parts.append("[^/]*")
            i += 1
        elif glob[i] == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(glob[i]))
            i += 1
    return re.compile("".join(parts) + r"\Z")


def load_rules(path):
    """The rules of one file, validated; [] when the file is missing."""
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        out(2, error=f"{path}: not valid JSON ({e})")
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        out(2, error=f"{path}: no \"rules\" list")
    rules = []
    for n, rule in enumerate(data["rules"]):
        name = rule.get("id") if isinstance(rule, dict) and isinstance(rule.get("id"), str) else f"rules[{n}]"
        if not isinstance(rule, dict):
            out(2, error=f"{path}: rule {name} is not an object")
        missing = [f for f in FIELDS if f not in rule]
        if missing:
            out(2, error=f"{path}: rule {name} lacks {', '.join(missing)}")
        if not isinstance(rule["id"], str) or not rule["id"]:
            out(2, error=f"{path}: rule {name}: id must be a non-empty string")
        if not isinstance(rule["files"], list) or not all(isinstance(g, str) for g in rule["files"]):
            out(2, error=f"{path}: rule {name}: files must be a list of globs")
        if rule["level"] not in LEVELS:
            out(2, error=f"{path}: rule {name}: level must be block or flag, not {rule['level']!r}")
        if not isinstance(rule["pattern"], str):
            out(2, error=f"{path}: rule {name}: pattern must be a string")
        try:
            regex = re.compile(rule["pattern"])
        except re.error as e:
            out(2, error=f"{path}: rule {name}: pattern does not compile ({e})")
        globs = [glob_regex(g) for glob in rule["files"] for g in expand_braces(glob)]
        rules.append({**rule, "_regex": regex, "_globs": globs, "_file": str(path)})
    return rules


def added_lines(wt, top, base):
    """(file, line number, text) for every added line against base, and every line of untracked files."""
    diff = git(wt, "diff", "-U0", "--no-color", "--no-ext-diff", base)
    if diff.returncode != 0:
        out(2, error=f"git diff {base} failed: {diff.stderr.strip()}")
    current, line = None, 0
    for raw in diff.stdout.splitlines():
        if raw.startswith("+++ "):
            name = raw[4:]
            if name.startswith('"') and name.endswith('"'):
                name = name[1:-1]
            current = name[2:] if name.startswith("b/") else None
            continue
        if raw.startswith("--- ") or raw.startswith("diff --git "):
            continue
        m = HUNK_RE.match(raw)
        if m:
            line = int(m.group(1))
            continue
        if current and raw.startswith("+"):
            yield current, line, raw[1:]
            line += 1
    listed = git(wt, "ls-files", "--others", "--exclude-standard", "--full-name", "-z")
    for rel in filter(None, listed.stdout.split("\0")):
        try:
            data = (top / rel).read_bytes()
        except OSError:
            continue
        if b"\0" in data:
            continue
        for n, text in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
            yield rel, n, text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work-tree", required=True, help="the run's work tree (or a folder inside it)")
    ap.add_argument("--base", required=True, help="the run's <base ref> from plan.md")
    ap.add_argument("--repo", required=True, help="the table's Repo value (intake.md \"repo\")")
    ap.add_argument("--enable", default="none", help="comma-separated opted-in rule ids, or none")
    ap.add_argument("--rules-dir", help="folder with global.lint.json and <repo>.lint.json")
    args = ap.parse_args()

    if not REPO_RE.match(args.repo):
        out(2, error=f"bad --repo {args.repo!r}")
    wt = Path(args.work_tree).expanduser()
    inside = git(wt, "rev-parse", "--is-inside-work-tree") if wt.is_dir() else None
    if inside is None or inside.returncode != 0 or inside.stdout.strip() != "true":
        out(2, error=f"--work-tree {wt} is not a git work tree")
    verify = git(wt, "rev-parse", "--verify", "--quiet", f"{args.base}^{{commit}}")
    if args.base.startswith("-") or verify.returncode != 0:
        out(2, error=f"--base {args.base} is not a commit in {wt}")
    top = Path(git(wt, "rev-parse", "--show-toplevel").stdout.strip())

    rules_dir = Path(args.rules_dir).expanduser() if args.rules_dir else default_rules_dir()
    global_rules = load_rules(rules_dir / "global.lint.json")
    repo_rules = load_rules(rules_dir / f"{args.repo}.lint.json")
    global_ids = {r["id"] for r in global_rules}
    for r in repo_rules:
        if r["id"] in global_ids:
            out(2, error=f"rule {r['id']} is in both {rules_dir / 'global.lint.json'} and {r['_file']}")

    wanted = {i.strip() for i in args.enable.split(",") if i.strip() and i.strip() != "none"}
    active = [r for r in global_rules + repo_rules if r["id"] in wanted]
    hits = []
    if active:
        for rel, n, text in added_lines(wt, top, args.base):
            for r in active:
                if any(g.match(rel) for g in r["_globs"]) and r["_regex"].search(text):
                    hits.append({"id": r["id"], "file": rel, "line": n, "text": text, "level": r["level"]})
    blocking = sum(1 for h in hits if h["level"] == "block")
    out(1 if blocking else 0, enabled=[r["id"] for r in active], hits=hits, blocking=blocking)


if __name__ == "__main__":
    main()
