#!/usr/bin/env python3
"""Snapshot a run's work tree as a numbered version, without touching the branch, the index or the stash.

Usage:
  version_snapshot.py take  --work-tree <wt> --run <RUN> --run-dir <runs>/<RUN> [--record] [--compare-tree <tree id>] [--exclude <pathspec>...]
  version_snapshot.py diff  --work-tree <wt> --run <RUN> --run-dir <runs>/<RUN> (--from v<N> | --from-tree <tree id>)
                            (--to v<M>|HEAD|worktree | --to-tree <tree id>) [--exclude <pathspec>...]
  version_snapshot.py list  --work-tree <wt> --run <RUN> --run-dir <runs>/<RUN>
  version_snapshot.py clean --work-tree <wt> --run <RUN> --run-dir <runs>/<RUN>

take    builds the tree of the work tree on a temporary index outside the work tree (read-tree HEAD,
        add -A, then the exclusion list reset to HEAD's entries, write-tree). With --record and a tree
        no version of this run has, it commits the tree (parent: the latest version, or HEAD when none)
        and points refs/ticket-execution/<RUN>/v<N+1> at it. N is the highest v<K> among the run's refs
        and the `- version:` lines of its records (04-implement/implement-record.md,
        05-verify/verify-report.md, every file in 05-verify/history/, 07-release/release-record.md),
        so a number is never reused, also after `clean`.
diff    lists the paths that differ between two versions, trees, HEAD or a fresh worktree tree,
        leaving out the exclusion list.
list    prints every version with its tree and commit id.
clean   deletes every ref under refs/ticket-execution/<RUN>/.

Exclusion list: NEVER_STAGED (shared/git-rules.md "Never staged", dev server output), every devArtifacts
entry of <run-dir>/03b-baseline/dev-server.json and <run-dir>/05-verify/dev-server.json, every line of
<run-dir>/03b-baseline/dev-artifacts.txt and <run-dir>/05-verify/dev-artifacts.txt, and every --exclude.

Prints one JSON object. Exit codes: 0 ok, 2 bad arguments (a <RUN> that is not a valid run id or ref
name), 3 a named version has no ref or a named tree is not in the repo, 4 any other git failure.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from write_record import RUN_RE  # noqa: E402

NEVER_STAGED = [":(glob)code/AGENTS.md", ":(glob)code/.env*", ":(glob)**/.next/**", ":(glob)**/*.log"]
VERSION_RE = re.compile(r"^v(\d+)$")
RECORD_VERSION_RE = re.compile(r"^\s*-\s*version:(.*)$")
VERSION_WORD_RE = re.compile(r"\bv(\d+)\b")
ARTIFACT_DIRS = ("03b-baseline", "05-verify")
C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def out(code=0, **data):
    print(json.dumps({"ok": code == 0, **data}, ensure_ascii=False))
    sys.exit(code)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        out(2, error=message)


def git(top, *args, env=None):
    return subprocess.run(["git", "-C", str(top), "-c", "core.quotePath=false", *args],
                          capture_output=True, text=True, errors="replace", env=env)


def ok_git(top, *args, env=None):
    res = git(top, *args, env=env)
    if res.returncode != 0:
        out(4, error=f"git {' '.join(args[:2])} failed", stderr=res.stderr.strip())
    return res.stdout


def unquote(path):
    """Undo git's C-quoting of a porcelain path ("surrounding quotes, \\\\, \\" and octal escapes")."""
    if len(path) < 2 or not (path.startswith('"') and path.endswith('"')):
        return path
    body, raw, i = path[1:-1], bytearray(), 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in "01234567" and re.match(r"[0-7]{3}", body[i + 1:i + 4]):
                raw.append(int(body[i + 1:i + 4], 8))
                i += 4
                continue
            if nxt in C_ESCAPES:
                raw.append(C_ESCAPES[nxt])
                i += 2
                continue
        raw.extend(ch.encode("utf-8"))
        i += 1
    return raw.decode("utf-8", errors="replace")


def artifact_paths(run_dir):
    paths = []
    for folder in ARTIFACT_DIRS:
        state = Path(run_dir, folder, "dev-server.json")
        if state.is_file():
            try:
                items = json.loads(state.read_text()).get("devArtifacts") or []
            except (OSError, ValueError, AttributeError):
                out(2, error=f"{state} is not a readable dev_server.py state file")
            paths += [p for p in items if isinstance(p, str)]
        listed = Path(run_dir, folder, "dev-artifacts.txt")
        if listed.is_file():
            paths += [line for line in listed.read_text().splitlines() if line.strip()]
    seen = []
    for p in paths:
        p = unquote(p.strip())
        if p and p not in seen:
            seen.append(p)
    return seen


def exclusions(run_dir, extra):
    return NEVER_STAGED + [f":(literal,top){p}" for p in artifact_paths(run_dir)] + list(extra or [])


def as_exclude(spec):
    if spec.startswith(":("):
        return ":(exclude," + spec[2:]
    if spec.startswith(":/"):
        return ":(exclude,top)" + spec[2:]
    return ":(exclude)" + spec


def versions(top, run):
    fmt = "%(refname)%09%(objectname)%09%(tree)"
    found = {}
    for line in ok_git(top, "for-each-ref", f"--format={fmt}", f"refs/ticket-execution/{run}/").splitlines():
        ref, commit, tree = line.split("\t")
        m = VERSION_RE.match(ref.rsplit("/", 1)[-1])
        if m:
            found[int(m.group(1))] = {"version": f"v{m.group(1)}", "tree": tree, "commit": commit}
    return dict(sorted(found.items()))


def record_numbers(run_dir):
    run_dir = Path(run_dir)
    files = [run_dir / "04-implement" / "implement-record.md", run_dir / "05-verify" / "verify-report.md",
             run_dir / "07-release" / "release-record.md"]
    history = run_dir / "05-verify" / "history"
    if history.is_dir():
        files += sorted(p for p in history.iterdir() if p.is_file())
    nums = []
    for f in files:
        if not f.is_file():
            continue
        for line in f.read_text(errors="replace").splitlines():
            m = RECORD_VERSION_RE.match(line)
            if m:
                nums += [int(n) for n in VERSION_WORD_RE.findall(m.group(1))]
    return nums


def snapshot(top, specs):
    tmp = tempfile.mkdtemp(prefix="version-snapshot-")
    env = {**os.environ, "GIT_INDEX_FILE": os.path.join(tmp, "index")}
    try:
        ok_git(top, "read-tree", "HEAD", env=env)
        ok_git(top, "add", "-A", env=env)
        ok_git(top, "reset", "-q", "HEAD", "--", *specs, env=env)
        return ok_git(top, "write-tree", env=env).strip()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def resolve_tree(top, tree_id, what):
    if git(top, "cat-file", "-e", f"{tree_id}^{{tree}}").returncode != 0:
        out(3, error=f"{what} {tree_id} is not a tree in this repo")
    return ok_git(top, "rev-parse", f"{tree_id}^{{tree}}").strip()


def resolve_version(top, run, name, have):
    m = VERSION_RE.match(name or "")
    if not m:
        out(2, error=f"{name} is not a version name (v<N>)")
    entry = have.get(int(m.group(1)))
    if not entry:
        out(3, error=f"{name} has no ref refs/ticket-execution/{run}/{name}")
    return entry


def cmd_take(top, args):
    specs = exclusions(args.run_dir, args.exclude)
    have = versions(top, args.run)
    tree = snapshot(top, specs)
    latest = have[max(have)] if have else None
    result = {"tree": tree, "latest": latest["version"] if latest else None,
              "equalsLatest": bool(latest and latest["tree"] == tree), "excluded": specs}
    if args.compare_tree:
        result["equals"] = resolve_tree(top, args.compare_tree, "--compare-tree") == tree
    if args.record:
        same = [v for v in have.values() if v["tree"] == tree]
        if same:
            result.update(version=same[-1]["version"], commit=same[-1]["commit"], new=False)
        else:
            n = max([0, *have, *record_numbers(args.run_dir)]) + 1
            parent = latest["commit"] if latest else ok_git(top, "rev-parse", "HEAD").strip()
            commit = ok_git(top, "commit-tree", "--no-gpg-sign", "-p", parent,
                            "-m", f"ticket-execution {args.run} v{n}", tree).strip()
            ok_git(top, "update-ref", f"refs/ticket-execution/{args.run}/v{n}", commit, "")
            result.update(version=f"v{n}", commit=commit, new=True)
    out(0, **result)


def cmd_diff(top, args):
    specs = exclusions(args.run_dir, args.exclude)
    have = versions(top, args.run)
    if args.from_tree:
        a = resolve_tree(top, args.from_tree, "--from-tree")
    else:
        a = resolve_version(top, args.run, args.from_version, have)["tree"]
    if args.to_tree:
        b = resolve_tree(top, args.to_tree, "--to-tree")
    elif args.to == "worktree":
        b = snapshot(top, specs)
    elif args.to == "HEAD":
        b = ok_git(top, "rev-parse", "HEAD^{tree}").strip()
    else:
        b = resolve_version(top, args.run, args.to, have)["tree"]
    names = ok_git(top, "diff", "--name-only", "-z", "--no-renames", a, b, "--", ".",
                   *[as_exclude(s) for s in specs])
    out(0, **{"from": a, "to": b, "files": [n for n in names.split("\0") if n], "excluded": specs})


def cmd_list(top, args):
    out(0, versions=list(versions(top, args.run).values()))


def cmd_clean(top, args):
    have = versions(top, args.run)
    for v in have.values():
        ok_git(top, "update-ref", "-d", f"refs/ticket-execution/{args.run}/{v['version']}")
    left = ok_git(top, "for-each-ref", f"refs/ticket-execution/{args.run}/").strip()
    if left:
        out(4, error="refs left after clean", left=left.splitlines())
    out(0, removed=len(have))


def main():
    ap = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True, parser_class=Parser)
    cmds = {}
    for name in ("take", "diff", "list", "clean"):
        p = cmds[name] = sub.add_parser(name)
        p.add_argument("--work-tree", required=True)
        p.add_argument("--run", required=True)
        p.add_argument("--run-dir", required=True)
        if name in ("take", "diff"):
            p.add_argument("--exclude", action="append", default=[])
    cmds["take"].add_argument("--record", action="store_true")
    cmds["take"].add_argument("--compare-tree")
    src = cmds["diff"].add_mutually_exclusive_group(required=True)
    src.add_argument("--from", dest="from_version")
    src.add_argument("--from-tree")
    dst = cmds["diff"].add_mutually_exclusive_group(required=True)
    dst.add_argument("--to")
    dst.add_argument("--to-tree")
    args = ap.parse_args()

    if not RUN_RE.fullmatch(args.run) or ".." in args.run:
        out(2, error=f"{args.run} is not a valid run id")
    if subprocess.run(["git", "check-ref-format", f"refs/ticket-execution/{args.run}/v1"],
                      capture_output=True).returncode != 0:
        out(2, error=f"{args.run} cannot be used in a git ref name")
    res = git(args.work_tree, "rev-parse", "--show-toplevel")
    if res.returncode != 0:
        out(4, error=f"{args.work_tree} is not a git work tree", stderr=res.stderr.strip())
    top = res.stdout.strip()
    {"take": cmd_take, "diff": cmd_diff, "list": cmd_list, "clean": cmd_clean}[args.command](top, args)


if __name__ == "__main__":
    main()
