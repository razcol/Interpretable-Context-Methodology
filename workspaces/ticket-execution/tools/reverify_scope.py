#!/usr/bin/env python3
"""Say which checklist rows stage 05 must run again and which it may carry from its previous report
(the file stage 05 moved to 05-verify/history/ at its start, shared/run-records.md "Pass history").

Usage:
  reverify_scope.py --work-tree <wt> --run <RUN> --run-dir <runs>/<RUN>
                    (--from v<N> | --from-tree <tree id>) (--to v<M>|HEAD|worktree | --to-tree <tree id>)
                    --plan <plan.md> --report <05-verify/history/ file> --repo <repo> --notes <repos.md>

Changed files come from `version_snapshot.py diff` with the same arguments (same exclusion list).
The scope comes from the repo's Notes line `- <repo> re-verify scope: global <globs>; dynamic <globs>`.

Every checklist row is in exactly one list:
  new      the plan row is not in the previous report; always run.
  rerun    run again.
  carried  {"row", "from"}: the previous row passed, has a `Verified at` value, and no changed file is in
           its scope; "from" is that `Verified at` value, copied unchanged.

fullReason (every row that is not new is in rerun) when: the Notes line is missing; the previous report
has no `Verified at` column; the previous version has no ref or tree (version_snapshot.py exit 3,
"previous version not available"); a changed file is a package or lock file or matches a global or
dynamic glob; or the closure cannot be proved (no app router folder, a pages router, a URL that maps to
no route or to more than one, an import that does not resolve, an import() or require() of a
non-literal, an unreadable tsconfig or jsconfig).

Scope of a row: the import closure (read from the --to tree) of every URL in its plan "Where" cell, plus
the login path's closure when the repo has a "Test logins" row. A URL maps to its app router page;
its seeds are the page, every layout, template, loading, error, not-found, global-error and default
file in each folder on the way (route groups included), and middleware, proxy and instrumentation
files at the app root. Imports: static import and export ... from, import(), require(); comments are
not stripped, so a commented import only widens the scope. Specifiers resolve relative, then by the
tsconfig/jsconfig `paths`, then `baseUrl`, with the extensions .ts .tsx .js .jsx .mjs .cjs .json and
index files. A package in package.json, a Node built-in, next, react, react-dom and server-only are
external (package changes are global).

Prints one JSON object {"ok", "from", "to", "files", "rerun", "new", "carried", "fullReason"}.
Exit codes: 0 ok, 2 bad arguments (a missing file, a plan with no checklist, a bad run id),
4 a git failure.
"""

import argparse
import json
import posixpath
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from extra_lint import expand_braces, glob_regex  # noqa: E402

CODE_EXT = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
RESOLVE_EXT = CODE_EXT + (".json",)
PAGE_EXT = (".ts", ".tsx", ".js", ".jsx")
SEGMENT_FILES = ("layout", "template", "loading", "error", "not-found", "global-error", "default")
ROOT_FILES = re.compile(r"^(middleware|proxy|instrumentation[\w-]*)\.(ts|tsx|js|jsx|mjs|cjs)$")
PACKAGE_FILES = {"package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
                 "pnpm-workspace.yaml", "bun.lock", "bun.lockb"}
EXTERNAL = {"next", "react", "react-dom", "server-only"}
BUILTINS = {"assert", "async_hooks", "buffer", "child_process", "cluster", "console", "crypto", "dgram",
            "dns", "events", "fs", "http", "http2", "https", "module", "net", "os", "path", "perf_hooks",
            "process", "punycode", "querystring", "readline", "stream", "string_decoder", "timers", "tls",
            "tty", "url", "util", "v8", "vm", "worker_threads", "zlib"}
STATIC_RE = re.compile(r"""\b(?:import|export)\b\s*(?:type\s+)?(?:[\w$*{}\s,]*?\s*\bfrom\s*)?(['"])([^'"\n]+)\1""")
CALL_RE = re.compile(r"""\b(?:import|require)\s*\(""")
LITERAL_RE = re.compile(r"""\s*(?:(['"])([^'"\n]+)\1|`([^`$]*)`)\s*[,)]""")
URL_RE = re.compile(r"(?<![\w.:/])(/[^\s`'\",;()]*)")
HOST_RE = re.compile(r"https?://[^/\s`]+")


def out(code=0, **data):
    print(json.dumps({"ok": code == 0, **data}, ensure_ascii=False))
    sys.exit(code)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        out(2, error=message)


class FullRerun(Exception):
    pass


def read(path, what):
    p = Path(path)
    if not p.is_file():
        out(2, error=f"{what} {path} is not a file")
    return p.read_text(errors="replace")


def tables(text):
    """Every markdown table as (header cells, [row cells]), with the heading it sits under."""
    found, heading, rows = [], "", None
    for line in text.splitlines() + [""]:
        if line.startswith("#"):
            heading = line.lstrip("#").strip()
        if line.lstrip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if rows is None:
                rows = [cells]
            elif not all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
                rows.append(cells)
            continue
        if rows:
            found.append((heading, rows[0], rows[1:]))
        rows = None
    return found


def keyed(header, row):
    return {h: (row[i] if i < len(row) else "") for i, h in enumerate(header)}


def checklist(plan_text):
    """[(row number, Where cell)]; the Where cell is None when the table has no Where column."""
    for heading, header, rows in tables(plan_text):
        if heading.lower().startswith("acceptance checklist") and "#" in header:
            return [(int(r["#"]), r.get("Where")) for r in (keyed(header, x) for x in rows) if r["#"].isdigit()]
    out(2, error="the plan has no Acceptance checklist table with a # column")


def report_rows(report_text):
    for _, header, rows in tables(report_text):
        if "#" in header and "Result" in header:
            items = {int(r["#"]): r for r in (keyed(header, x) for x in rows) if r["#"].isdigit()}
            return items, "Verified at" in header
    return {}, False


def notes_scope(notes_text, repo):
    section = notes_text.split("\n## Notes", 1)[-1].split("\n## ", 1)[0] if "\n## Notes" in notes_text else ""
    line_re = re.compile(rf"^\s*-\s*{re.escape(repo)}\s+re-verify scope:\s*global\s+(.*?);\s*dynamic\s+(.*?)\s*$")
    for line in section.splitlines():
        m = line_re.match(line)
        if m:
            split = lambda s: [g for g in re.split(r"[,\s]+", s.replace("`", "")) if g and g != "none"]
            return split(m.group(1)), split(m.group(2))
    return None


def login_path(notes_text, repo):
    for heading, header, rows in tables(notes_text):
        if heading == "Test logins" and "Repo" in header and "Login path" in header:
            for r in (keyed(header, x) for x in rows):
                if r["Repo"] == repo and r["Login path"].startswith("/"):
                    return r["Login path"]
    return None


def where_urls(cell):
    """The paths a Where cell names: its backticked values, or the whole cell when it has none."""
    texts = re.findall(r"`([^`]+)`", cell) or [cell]
    return sorted({u for t in texts for u in URL_RE.findall(HOST_RE.sub("", t.strip()))})


def strip_jsonc(text):
    res, i, n, in_str = [], 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            res.append(ch)
            if ch == "\\" and i + 1 < n:
                res.append(text[i + 1])
                i += 1
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
            res.append(ch)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        else:
            res.append(ch)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(res))


class Tree:
    """Files of one git tree, read through `git cat-file --batch`."""

    def __init__(self, top, tree):
        self.top, self.tree = top, tree
        res = subprocess.run(["git", "-C", top, "ls-tree", "-r", "-z", "--name-only", tree], capture_output=True)
        if res.returncode != 0:
            out(4, error=f"git ls-tree {tree} failed", stderr=res.stderr.decode(errors="replace").strip())
        self.files = {p.decode("utf-8", errors="replace") for p in res.stdout.split(b"\0") if p}
        self.dirs = {}
        for f in self.files:
            parts = f.split("/")
            for k in range(len(parts)):
                parent = "/".join(parts[:k])
                self.dirs.setdefault(parent, set())
                if k < len(parts) - 1:
                    self.dirs[parent].add(parts[k])
        self.batch, self.cache = None, {}

    def text(self, path):
        if path not in self.cache:
            if self.batch is None:
                self.batch = subprocess.Popen(["git", "-C", self.top, "cat-file", "--batch"],
                                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            self.batch.stdin.write(f"{self.tree}:{path}\n".encode())
            self.batch.stdin.flush()
            head = self.batch.stdout.readline().split()
            if len(head) != 3 or head[1] != b"blob":
                out(4, error=f"git cat-file could not read {path}")
            data = self.batch.stdout.read(int(head[2]) + 1)[:-1]
            self.cache[path] = data.decode("utf-8", errors="replace")
        return self.cache[path]

    def close(self):
        if self.batch:
            self.batch.stdin.close()
            self.batch.wait()


def join(*parts):
    parts = [p for p in parts if p]
    path = posixpath.normpath(posixpath.join(*parts)) if parts else "."
    return "" if path == "." else path


class Closure:
    def __init__(self, tree, app):
        self.tree, self.app = tree, app
        self.app_dir = next((d for d in (join(app, "app"), join(app, "src", "app")) if d in tree.dirs), None)
        if self.app_dir is None:
            raise FullRerun(f"no app router folder under {app or '.'}")
        for pages in (join(app, "pages"), join(app, "src", "pages")):
            if pages in tree.dirs:
                raise FullRerun(f"{pages} is a pages router; the closure covers the app router only")
        self.base_url, self.paths = self.config()
        self.packages = self.dependencies()
        self.cache = {}

    def config(self):
        for name in ("tsconfig.json", "jsconfig.json"):
            path = join(self.app, name)
            if path in self.tree.files:
                return self.options(path, set())
        return None, []

    def options(self, path, seen):
        if path in seen:
            raise FullRerun(f"{path} extends itself")
        try:
            data = json.loads(strip_jsonc(self.tree.text(path)))
        except ValueError:
            raise FullRerun(f"{path} is not readable")
        base_url, paths = None, []
        parent = data.get("extends")
        if isinstance(parent, str):
            if not parent.startswith("."):
                raise FullRerun(f"{path} extends the package {parent}")
            target = join(posixpath.dirname(path), parent)
            target = target if target in self.tree.files else target + ".json"
            if target not in self.tree.files:
                raise FullRerun(f"{path} extends {parent}, which is not in the tree")
            base_url, paths = self.options(target, seen | {path})
        opts = data.get("compilerOptions") or {}
        here = posixpath.dirname(path)
        if "baseUrl" in opts:
            base_url = join(here, opts["baseUrl"]) if opts["baseUrl"] not in (".", "./") else here
        if "paths" in opts:
            root = base_url if base_url is not None else here
            paths = [(k, [join(root, t) for t in v]) for k, v in (opts["paths"] or {}).items()]
        return base_url, paths

    def dependencies(self):
        path = join(self.app, "package.json")
        if path not in self.tree.files:
            return set()
        try:
            data = json.loads(self.tree.text(path))
        except ValueError:
            raise FullRerun(f"{path} is not valid JSON")
        keys = ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
        return {name for k in keys for name in (data.get(k) or {})}

    def file(self, base):
        candidates = [base] + [base + e for e in RESOLVE_EXT] + [f"{base}/index{e}" for e in RESOLVE_EXT]
        stem, ext = posixpath.splitext(base)
        if ext in (".js", ".jsx", ".mjs", ".cjs"):
            candidates += [stem + ".ts", stem + ".tsx"]
        return next((c for c in candidates if c in self.tree.files), None)

    def resolve(self, spec, importer):
        if spec.startswith("."):
            hit = self.file(join(posixpath.dirname(importer), spec))
            if hit:
                return hit
            raise FullRerun(f"{importer}: import {spec} does not resolve")
        for pattern, targets in sorted(self.paths, key=lambda p: -len(p[0].split("*")[0])):
            head, star, tail = pattern.partition("*")
            if star and spec.startswith(head) and spec.endswith(tail) and len(spec) >= len(head) + len(tail):
                rest = spec[len(head):len(spec) - len(tail)]
                hits = [self.file(t.replace("*", rest, 1)) for t in targets]
            elif not star and spec == pattern:
                hits = [self.file(t) for t in targets]
            else:
                continue
            hit = next((h for h in hits if h), None)
            if hit:
                return hit
        if self.base_url is not None:
            hit = self.file(join(self.base_url, spec))
            if hit:
                return hit
        name = spec.removeprefix("node:")
        package = "/".join(name.split("/")[:2]) if name.startswith("@") else name.split("/")[0]
        if spec.startswith("node:") or package in BUILTINS or package in EXTERNAL or package in self.packages:
            return None
        raise FullRerun(f"{importer}: import {spec} does not resolve")

    def imports(self, path):
        text = self.tree.text(path)
        specs = [m.group(2) for m in STATIC_RE.finditer(text)]
        for m in CALL_RE.finditer(text):
            lit = LITERAL_RE.match(text, m.end())
            if not lit:
                raise FullRerun(f"{path}: {m.group(0).strip()} of a non-literal")
            specs.append(lit.group(2) or lit.group(3))
        return specs

    def of(self, seeds):
        todo, seen = list(seeds), set()
        while todo:
            path = todo.pop()
            if path in seen:
                continue
            seen.add(path)
            if path.endswith(CODE_EXT):
                for spec in self.imports(path):
                    hit = self.resolve(spec, path)
                    if hit and hit not in seen:
                        todo.append(hit)
        return seen

    def route(self, url):
        if url not in self.cache:
            path = url.split("?", 1)[0].split("#", 1)[0]
            segs = [unquote(s) for s in path.split("/") if s]
            leaves = self.walk(self.app_dir, segs, [self.app_dir])
            if len(leaves) != 1:
                raise FullRerun(f"{url} maps to {len(leaves)} routes")
            chain = leaves[0]
            seeds = [f"{chain[-1]}/page{e}" for e in PAGE_EXT if f"{chain[-1]}/page{e}" in self.tree.files]
            for folder in chain:
                seeds += [f"{folder}/{n}{e}" for n in SEGMENT_FILES for e in PAGE_EXT
                          if f"{folder}/{n}{e}" in self.tree.files]
            roots = {self.app, join(self.app, "src")}
            seeds += [f for f in self.tree.files
                      if posixpath.dirname(f) in roots and ROOT_FILES.match(posixpath.basename(f))]
            self.cache[url] = self.of(seeds)
        return self.cache[url]

    def walk(self, folder, segs, chain):
        found = []
        if not segs and any(f"{folder}/page{e}" in self.tree.files for e in PAGE_EXT):
            found.append(chain)
        for child in sorted(self.tree.dirs.get(folder, ())):
            sub = f"{folder}/{child}"
            if child.startswith(("_", "@")):
                continue
            if child.startswith("(") and child.endswith(")"):
                found += self.walk(sub, segs, chain + [sub])
            elif child.startswith("[[...") or (child.startswith("[...") and segs):
                found += self.walk(sub, [], chain + [sub])
            elif child.startswith("[") and segs:
                found += self.walk(sub, segs[1:], chain + [sub])
            elif segs and child == segs[0]:
                found += self.walk(sub, segs[1:], chain + [sub])
        return found


def app_folder(plan_text, tree):
    def field(name):
        m = re.search(rf"^-\s*{name}:\s*(\S+)", plan_text, re.M)
        return m.group(1).strip("`") if m else None
    wt, app = field("work tree"), field("app root")
    if wt and app and (app == wt or app.startswith(wt.rstrip("/") + "/")):
        return join(posixpath.relpath(app, wt))
    return "code" if "code/package.json" in tree.files else ""


def changed(args):
    cmd = [sys.executable, str(HERE / "version_snapshot.py"), "diff", "--work-tree", args.work_tree,
           "--run", args.run, "--run-dir", args.run_dir]
    cmd += ["--from-tree", args.from_tree] if args.from_tree else ["--from", args.from_version]
    cmd += ["--to-tree", args.to_tree] if args.to_tree else ["--to", args.to]
    res = subprocess.run(cmd, capture_output=True, text=True)
    try:
        data = json.loads(res.stdout)
    except ValueError:
        out(4, error="version_snapshot.py diff printed no JSON", stderr=res.stderr.strip())
    if res.returncode == 3:
        return None
    if res.returncode != 0:
        out(res.returncode if res.returncode in (2, 4) else 4, error="version_snapshot.py diff failed", diff=data)
    return data


def main():
    ap = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--work-tree", "--run", "--run-dir", "--plan", "--report", "--repo", "--notes"):
        ap.add_argument(name, required=True)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--from", dest="from_version")
    src.add_argument("--from-tree")
    dst = ap.add_mutually_exclusive_group(required=True)
    dst.add_argument("--to")
    dst.add_argument("--to-tree")
    args = ap.parse_args()

    plan_text = read(args.plan, "--plan")
    notes_text = read(args.notes, "--notes")
    report, has_verified_at = report_rows(read(args.report, "--report"))
    rows = checklist(plan_text)
    numbers = [n for n, _ in rows]
    new = [n for n in numbers if n not in report]
    old = [n for n in numbers if n in report]
    result = {"from": None, "to": None, "files": [], "rerun": old, "new": new, "carried": [], "fullReason": None}

    def full(reason):
        out(0, **{**result, "rerun": old, "carried": [], "fullReason": reason})

    diff = changed(args)
    if diff is None:
        full("previous version not available")
    result.update({"from": diff["from"], "to": diff["to"], "files": diff["files"]})
    scope = notes_scope(notes_text, args.repo)
    if scope is None:
        full(f"no Notes line `{args.repo} re-verify scope`")
    if not has_verified_at:
        full("previous report has no Verified at column")
    if any(where is None for _, where in rows):
        full("plan checklist has no Where column")
    for f in diff["files"]:
        if posixpath.basename(f) in PACKAGE_FILES:
            full(f"{f} is a package or lock file")
    for kind, globs in zip(("global", "dynamic"), scope):
        for g in globs:
            regexes = [glob_regex(x) for x in expand_braces(g)]
            hit = next((f for f in diff["files"] if any(r.match(f) for r in regexes)), None)
            if hit:
                full(f"{hit} matches the {kind} glob {g}")

    top = subprocess.run(["git", "-C", args.work_tree, "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True).stdout.strip()
    tree = Tree(top, diff["to"])
    try:
        closure = Closure(tree, app_folder(plan_text, tree))
        login = login_path(notes_text, args.repo)
        files, rerun, carried = set(diff["files"]), [], []
        for n, where in rows:
            if n not in report:
                continue
            prev = report[n]
            urls = where_urls(where)
            if not urls:
                raise FullRerun(f"row {n} names no URL in Where")
            scope_files = set()
            for url in urls + ([login] if login else []):
                scope_files |= closure.route(url)
            if prev["Result"].startswith("PASS") and prev.get("Verified at") and not scope_files & files:
                carried.append({"row": n, "from": prev["Verified at"]})
            else:
                rerun.append(n)
    except FullRerun as why:
        tree.close()
        full(str(why))
    tree.close()
    out(0, **{**result, "rerun": rerun, "carried": carried})


if __name__ == "__main__":
    main()
