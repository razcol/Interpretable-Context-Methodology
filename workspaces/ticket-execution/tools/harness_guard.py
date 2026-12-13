#!/usr/bin/env python3
"""Create-safe, crash-safe bookkeeping for the stage 05 mock harness route (a temporary Next `pages/` file).

Usage:
  harness_guard.py prepare     --work-tree <wt> --app-root <app> --run-dir <runs>/<RUN> --route </zz-harness/> --file <repo-rel path> [--file ...]
  harness_guard.py remove      --work-tree <wt> --run <RUN> --run-dir <runs>/<RUN> [--compare-tree <tree id>]
  harness_guard.py verify-gone --port <port> --route </zz-harness/> [--log <dev-server.log>] [--file <repo-rel path>] [--timeout 15]
  harness_guard.py status      --run-dir <runs>/<RUN>

prepare      writes <run-dir>/05-verify/harness-manifest.json BEFORE the caller creates any file: the files it will
             create and the directories that do not exist yet (deepest first). Refuses (exit 2) a route that is not
             lowercase [a-z0-9-] segments, a file outside --app-root, a file that exists, is tracked by git, matches
             version_snapshot.NEVER_STAGED or is listed in a dev-artifacts file, and a manifest that already exists.
remove       deletes the manifest's files, then its created directories with rmdir only (never rmtree), checks that no
             harness path leaked into dev-artifacts.txt, and with --compare-tree that version_snapshot.py take says the
             tree is equal. Only then it deletes the manifest. It is idempotent: no manifest means nothing to do (exit 0,
             "hadManifest": false). On any leftover it keeps the manifest and prints {"ok": false, "blocked":
             "harness not removed", ...} (exit 3).
verify-gone  GET http://localhost:<port><route> (one 301/308 redirect followed). Requires a final 404. With --log it
             also scans the log since its last "$ PORT=" start line for compile errors that name the harness file.
status       exit 0 when there is no manifest or nothing it lists remains, else 3.

Harness paths are deleted, never excluded: they are never added to NEVER_STAGED or dev-artifacts.txt.
Prints one JSON object. Exit codes: 0 ok, 2 bad arguments or a safety refusal, 3 harness not removed or still routable,
4 git or OS error.
"""

import argparse
import http.client
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import version_snapshot  # noqa: E402

ROUTE_RE = re.compile(r"/[a-z0-9-]+(?:/[a-z0-9-]+)*/?")
ERROR_WORDS = re.compile(r"error|failed to compile|module not found|syntax|cannot find|unexpected token", re.I)
BLOCKED = "harness not removed"


def out(code=0, **data):
    print(json.dumps({"ok": code == 0, **data}, ensure_ascii=False))
    sys.exit(code)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        out(2, error=message)


def manifest_path(run_dir):
    return Path(run_dir) / "05-verify" / "harness-manifest.json"


def read_manifest(path):
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as err:
        out(4, error=f"{path} is not a readable manifest: {err}")
    if not isinstance(data, dict) or not isinstance(data.get("files"), list) \
            or not isinstance(data.get("createdDirs", []), list):
        out(4, error=f"{path} is not a harness manifest")
    return data


def glob_regex(spec):
    """Regex for a NEVER_STAGED pathspec such as :(glob)**/.next/** (** crosses folders, * does not)."""
    spec = re.sub(r"^:\(glob\)", "", spec)
    i, rx = 0, ""
    while i < len(spec):
        if spec.startswith("**/", i):
            rx += "(?:.*/)?"
            i += 3
        elif spec.startswith("**", i):
            rx += ".*"
            i += 2
        elif spec[i] == "*":
            rx += "[^/]*"
            i += 1
        else:
            rx += re.escape(spec[i])
            i += 1
    return re.compile(rx)


def inside(base, target):
    try:
        Path(target).relative_to(base)
        return True
    except ValueError:
        return False


def safe_path(work_tree, rel):
    """The absolute path of a manifest entry, or None when it is absolute or leaves the work tree."""
    if not isinstance(rel, str) or not rel or os.path.isabs(rel):
        return None
    path = Path(os.path.normpath(os.path.join(work_tree, rel)))
    return path if inside(work_tree, path) and path != Path(work_tree) else None


def listed_artifacts(run_dir):
    try:
        return version_snapshot.artifact_paths(run_dir)
    except SystemExit:
        out(2, error="a dev-server.json under the run folder is not readable")


def cmd_prepare(args):
    if not ROUTE_RE.fullmatch(args.route):
        out(2, error=f"route {args.route} must be lowercase [a-z0-9-] segments (no _ or @ segment)")
    route = args.route if args.route.endswith("/") else args.route + "/"
    work_tree = Path(os.path.realpath(args.work_tree))
    app_root = Path(os.path.realpath(args.app_root))
    if not inside(work_tree, app_root):
        out(2, error=f"--app-root {app_root} is not inside --work-tree {work_tree}")
    manifest = manifest_path(args.run_dir)
    if manifest.exists():
        out(2, error=f"{manifest} already exists; run `harness_guard.py remove` first")
    never = [glob_regex(s) for s in version_snapshot.NEVER_STAGED]
    listed = set(listed_artifacts(args.run_dir))
    files, created = [], []
    for rel in args.file:
        if os.path.isabs(rel):
            out(2, error=f"--file {rel} must be relative to the work tree")
        target = Path(os.path.normpath(os.path.join(work_tree, rel)))
        if target == app_root or not inside(app_root, target):
            out(2, error=f"--file {rel} is not strictly inside --app-root")
        posix = target.relative_to(work_tree).as_posix()
        if os.path.lexists(target):
            out(2, error=f"{posix} already exists; the harness never overwrites a file")
        probe = target.parent
        while not os.path.lexists(probe):
            probe = probe.parent
        if not inside(app_root, Path(os.path.realpath(probe))) and Path(os.path.realpath(probe)) != app_root:
            out(2, error=f"{posix} resolves outside --app-root through a link")
        res = subprocess.run(["git", "-C", str(work_tree), "ls-files", "--error-unmatch", "--", posix],
                             capture_output=True, text=True)
        if res.returncode == 0:
            out(2, error=f"{posix} is tracked by git")
        if any(rx.fullmatch(posix) for rx in never) or posix in listed:
            out(2, error=f"{posix} is a never-staged or dev-artifact path")
        if posix not in files:
            files.append(posix)
        parent = target.parent
        while parent != app_root and inside(app_root, parent):
            if not os.path.lexists(parent):
                d = parent.relative_to(work_tree).as_posix()
                if d not in created:
                    created.append(d)
            parent = parent.parent
    created.sort(key=lambda d: (-d.count("/"), d))
    data = {"version": 1, "workTree": str(work_tree), "appRoot": str(app_root), "route": route, "files": files,
            "createdDirs": created, "createdAt": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}
    try:
        manifest.parent.mkdir(parents=True, exist_ok=True)
        tmp = manifest.with_name(manifest.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        os.replace(tmp, manifest)
    except OSError as err:
        out(4, error=f"cannot write {manifest}: {err}")
    out(0, manifest=str(manifest), route=route, files=files, createdDirs=created)


def leftovers(work_tree, data):
    """(files, dirs, unsafe) from the manifest that still exist or are refused."""
    files, dirs, unsafe = [], [], []
    for rel in data["files"]:
        p = safe_path(work_tree, rel)
        if p is None:
            unsafe.append(rel)
        elif os.path.lexists(p):
            files.append(rel)
    for rel in data.get("createdDirs", []):
        p = safe_path(work_tree, rel)
        if p is None:
            unsafe.append(rel)
        elif os.path.lexists(p):
            dirs.append(rel)
    return files, dirs, unsafe


def cmd_remove(args):
    manifest = manifest_path(args.run_dir)
    if not manifest.exists():
        out(0, hadManifest=False, removedFiles=[], removedDirs=[])
    data = read_manifest(manifest)
    work_tree = Path(os.path.realpath(args.work_tree))
    removed_files, removed_dirs, failed_dirs, errors = [], [], [], []
    for rel in data["files"]:
        p = safe_path(work_tree, rel)
        if p is None:
            errors.append(f"{rel} is outside the work tree; not touched")
            continue
        try:
            if os.path.lexists(p):
                p.unlink()
                removed_files.append(rel)
        except OSError as err:
            errors.append(f"cannot delete {rel}: {err}")
    for rel in sorted(data.get("createdDirs", []), key=lambda d: (-d.count("/"), d)):
        p = safe_path(work_tree, rel)
        if p is None:
            errors.append(f"{rel} is outside the work tree; not touched")
            continue
        if not os.path.lexists(p):
            continue
        try:
            p.rmdir()
            removed_dirs.append(rel)
        except OSError:
            failed_dirs.append(rel)
            errors.append(f"{rel} is not empty or not a folder; left as is (never rmtree)")
    files, dirs, unsafe = leftovers(work_tree, data)
    owned = set(data["files"]) | set(data.get("createdDirs", []))
    leaked = sorted(owned & set(listed_artifacts(args.run_dir)))
    if leaked:
        errors.append(f"harness path listed in a dev-artifacts file: {', '.join(leaked)}")
    tree_equals = None
    if args.compare_tree and not (files or dirs or unsafe):
        res = subprocess.run([sys.executable, str(HERE / "version_snapshot.py"), "take", "--work-tree", str(work_tree),
                              "--run", args.run, "--run-dir", args.run_dir, "--compare-tree", args.compare_tree],
                             capture_output=True, text=True)
        try:
            snap = json.loads(res.stdout)
        except ValueError:
            snap = {}
        tree_equals = res.returncode == 0 and snap.get("equals") is True
        if not tree_equals:
            errors.append(snap.get("error") or "work tree differs from --compare-tree after the harness was removed")
    elif args.compare_tree:
        tree_equals = False
    if files or dirs or unsafe or leaked or tree_equals is False:
        out(3, blocked=BLOCKED, remainingFiles=files + unsafe, failedDirs=dirs, treeEquals=tree_equals,
            removedFiles=removed_files, removedDirs=removed_dirs, error="; ".join(errors) or BLOCKED)
    manifest.unlink()
    out(0, hadManifest=True, removedFiles=removed_files, removedDirs=removed_dirs, treeEquals=tree_equals)


def fetch(port, route, timeout):
    """(status, redirect location or None) of one GET without following redirects; (None, reason) on no answer."""
    try:
        conn = http.client.HTTPConnection("localhost", port, timeout=timeout)
        conn.request("GET", route, headers={"Cache-Control": "no-cache"})
        resp = conn.getresponse()
        resp.read(1024)
        loc = resp.getheader("Location")
        conn.close()
        return resp.status, loc
    except (OSError, http.client.HTTPException) as err:
        return None, str(err)[:120]


def log_errors(log, needles):
    """Error lines since the last start line of the log that name a harness needle (capped, trimmed)."""
    try:
        lines = Path(log).read_text(errors="replace").splitlines()
    except OSError:
        return []
    start = max([i for i, l in enumerate(lines) if l.startswith("$ PORT=")], default=0)
    hits = [l.strip()[:200] for l in lines[start:] if ERROR_WORDS.search(l) and any(n in l for n in needles)]
    return hits[:10]


def cmd_verify_gone(args):
    if not ROUTE_RE.fullmatch(args.route):
        out(2, error=f"route {args.route} is not a harness route")
    status, loc = fetch(args.port, args.route, args.timeout)
    if status in (301, 302, 307, 308) and loc:
        target = re.sub(r"^https?://[^/]+", "", loc) or "/"
        status, loc = fetch(args.port, target, args.timeout)
    needles = [Path(args.file).stem if args.file else args.route.strip("/").split("/")[-1], args.route.rstrip("/")]
    errors = log_errors(args.log, needles) if args.log else []
    if status == 404 and not errors:
        out(0, httpStatus=404, compileErrors=[])
    out(3, blocked=BLOCKED, httpStatus=status, compileErrors=errors,
        error=(f"{args.route} answered {status}" if status != 404 else "compile errors name the harness file")
        + (f" ({loc})" if status is None and loc else ""))


def cmd_status(args):
    manifest = manifest_path(args.run_dir)
    if not manifest.exists():
        out(0, hadManifest=False, remainingFiles=[], remainingDirs=[])
    data = read_manifest(manifest)
    files, dirs, unsafe = leftovers(Path(os.path.realpath(data.get("workTree", "."))), data)
    if files or dirs or unsafe:
        out(3, blocked=BLOCKED, hadManifest=True, remainingFiles=files + unsafe, remainingDirs=dirs)
    out(0, hadManifest=True, remainingFiles=[], remainingDirs=[], note="manifest left over; run remove to delete it")


def main():
    ap = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True, parser_class=Parser)
    p = sub.add_parser("prepare")
    for name in ("--work-tree", "--app-root", "--run-dir", "--route"):
        p.add_argument(name, required=True)
    p.add_argument("--file", action="append", required=True)
    p = sub.add_parser("remove")
    for name in ("--work-tree", "--run", "--run-dir"):
        p.add_argument(name, required=True)
    p.add_argument("--compare-tree")
    p = sub.add_parser("verify-gone")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--route", required=True)
    p.add_argument("--log")
    p.add_argument("--file")
    p.add_argument("--timeout", type=int, default=15)
    p = sub.add_parser("status")
    p.add_argument("--run-dir", required=True)
    args = ap.parse_args()
    if args.command in ("prepare", "remove"):
        res = subprocess.run(["git", "-C", args.work_tree, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        if res.returncode != 0:
            out(4, error=f"{args.work_tree} is not a git work tree", stderr=res.stderr.strip())
    if args.command == "remove" and (not version_snapshot.RUN_RE.fullmatch(args.run) or ".." in args.run):
        out(2, error=f"{args.run} is not a valid run id")
    {"prepare": cmd_prepare, "remove": cmd_remove, "verify-gone": cmd_verify_gone, "status": cmd_status}[args.command](args)


if __name__ == "__main__":
    main()
