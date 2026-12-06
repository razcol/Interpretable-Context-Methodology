#!/usr/bin/env python3
"""Lockfile-keyed node_modules template: copy a verified node_modules into a new worktree instead of running `npm ci`.

Usage:
  nm_template.py build --app-root <dir> [--cache-root <dir>] [--log <file>] [--force] [--min-free-gb 5]
  nm_template.py copy  --app-root <dir> [--cache-root <dir>] [--log <file>]
  nm_template.py check --app-root <dir> [--node-modules <dir>]
  nm_template.py list  [--cache-root <dir>]
  nm_template.py prune [--keep 1] [--max-age-days 14] [--apply] [--cache-root <dir>]

One template per sha256 of package-lock.json, under <cache>/<sha>/node_modules (+ meta.json). <cache> is
$NDLF_NM_CACHE, else ${XDG_CACHE_HOME:-~/.cache}/next-dev-loop-fast/node_modules; --cache-root overrides both.
build   runs `npm ci` in a scratch folder inside the cache, from a copy of package.json, package-lock.json, .npmrc and
        prisma/schema.prisma only. It never reads or copies the app root's node_modules or .env. Needs the registry
        token env var that `npm ci` needs (for example NPM_TOKEN); its value is never read or printed.
copy    never overwrites. It copies the template with `cp -a` (no hardlinks) only when the template's
        node_modules/.package-lock.json matches the app root's package-lock.json (rules in references/nm-template.md),
        then runs the root lifecycle scripts `npm ci` would run (`prepare` sets up husky). On any other outcome it
        exits 3 and leaves no node_modules, so the caller runs `npm ci`.
check   the lockfile check alone, on <app-root>/node_modules unless --node-modules is given.
list    read-only: templates, sizes, last use, total size, free space, leftover temp folders.
prune   lists the templates and temp folders to remove; --apply removes them. Keeps the --keep most recently used
        templates and anything younger than --max-age-days. A template a copy is reading is skipped (busy).

Prints one JSON object. Exit codes: 0 ok, 2 bad arguments or refused precondition, 3 no usable template or lockfile
mismatch (fall back to `npm ci`), 5 `npm ci` or the build check failed during build.
Python 3 standard library only.
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{64}$")
TEMP = re.compile(r"^\.(build|new|old)-([0-9a-f]{64})-(\d+)$")
LOCK_WAIT = float(os.environ.get("NDLF_NM_LOCK_WAIT", 60))  # seconds a copy waits for an exclusive holder (tests lower it)
LIFECYCLE = (("preinstall", "install", "postinstall"), ("preprepare", "prepare", "postprepare"))  # what `npm ci` runs for the root
DEP_FIELDS = ("dependencies", "devDependencies", "optionalDependencies")
TOKENISH = re.compile(r"[A-Za-z0-9+/_=-]{32,}")  # the same rule as dev_server.py tail()


def out(code=0, **data):
    print(json.dumps({"ok": code == 0, **data}, ensure_ascii=False))
    sys.exit(code)


def default_cache():
    env = os.environ.get("NDLF_NM_CACHE")
    if env:
        return Path(env)
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base, "next-dev-loop-fast", "node_modules")


def cache_root(args):
    return Path(os.path.abspath(args.cache_root)) if getattr(args, "cache_root", None) else default_cache()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_json(path):
    with open(path) as fh:
        return json.load(fh)


def rmtree(path):
    """Remove a folder even when the tree holds read-only folders."""
    def fix(func, p, _exc):
        try:
            os.chmod(os.path.dirname(p), 0o700)
            os.chmod(p, 0o700)
        except OSError:
            pass
        func(p)
    if os.path.lexists(path):
        shutil.rmtree(path, onerror=fix)


def tail(path, lines=25):
    try:
        text = Path(path).read_text(errors="replace").splitlines()[-lines:]
    except OSError:
        return []
    return [TOKENISH.sub("<redacted>", t) for t in text]


def tree_stats(path):
    """(bytes, files) of a folder. `du -sb` for the size, a walk for the count (the fallback for both)."""
    files = size = 0
    for root, _dirs, names in os.walk(path):
        files += len(names)
        if not shutil.which("du"):
            for n in names:
                try:
                    size += os.lstat(os.path.join(root, n)).st_size
                except OSError:
                    pass
    if shutil.which("du"):
        res = subprocess.run(["du", "-sb", str(path)], capture_output=True, text=True)
        try:
            size = int(res.stdout.split()[0])
        except (IndexError, ValueError):
            pass
    return size, files


def env_info():
    """node and npm versions, platform and arch of the tools on PATH (None for a tool that does not run)."""
    def run(cmd):
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return res.stdout.strip() if res.returncode == 0 else None
    pa = run(["node", "-p", "process.platform + ' ' + process.arch"]) or ""
    platform, _, arch = pa.partition(" ")
    return {"node": run(["node", "-v"]), "npm": run(["npm", "-v"]), "platform": platform or None, "arch": arch or None}


# ---------- the lockfile check ----------

def lock_diff(lock, hidden):
    """None when node_modules/.package-lock.json (hidden) is what `npm ci` writes for package-lock.json (lock),
    else the first difference as text. The hidden file lacks the root entry and the optional packages that do not fit
    this platform, so it is never byte-equal to the lockfile."""
    if not isinstance(lock, dict) or not isinstance(hidden, dict):
        return "lockfile is not a JSON object"
    for key in ("name", "version", "lockfileVersion", "requires"):
        if lock.get(key) != hidden.get(key):
            return f"{key} differs"
    lp, hp = lock.get("packages"), hidden.get("packages")
    if not isinstance(lp, dict) or not isinstance(hp, dict):
        return "packages missing"
    if "" in hp:
        return "hidden lockfile has a root entry"
    for key in sorted(hp):
        if key not in lp:
            return f"extra entry in node_modules: {key}"
        if hp[key] != lp[key]:
            return f"entry differs: {key}"
    for key in sorted(lp):
        if key != "" and key not in hp and not (isinstance(lp[key], dict) and lp[key].get("optional") is True):
            return f"missing entry in node_modules: {key}"
    return None


def root_diff(package, lock):
    """None when the root entry of the lockfile lists the dependencies package.json lists (`npm ci` fails otherwise)."""
    root = (lock.get("packages") or {}).get("") if isinstance(lock, dict) else None
    if not isinstance(root, dict) or not isinstance(package, dict):
        return "root entry missing"
    for field in DEP_FIELDS:
        if (package.get(field) or {}) != (root.get(field) or {}):
            return f"{field} in package.json differ from the lockfile root"
    return None


def check_modules(app_root, node_modules):
    """None when node_modules passes the lockfile check against app_root's package-lock.json, else the reason."""
    try:
        lock = read_json(Path(app_root, "package-lock.json"))
    except (OSError, ValueError) as err:
        return f"package-lock.json unreadable: {type(err).__name__}"
    try:
        hidden = read_json(Path(node_modules, ".package-lock.json"))
    except (OSError, ValueError) as err:
        return f"node_modules/.package-lock.json unreadable: {type(err).__name__}"
    return lock_diff(lock, hidden)


def lifecycle_plan(scripts):
    """The `npm run` names that run the root scripts `npm ci` runs. `npm run <main>` also runs pre<main> and
    post<main>, so a group with a main script is one call and a group without one runs its pre and post by name."""
    scripts = scripts if isinstance(scripts, dict) else {}
    plan = []
    for pre, main, post in LIFECYCLE:
        if main in scripts:
            plan.append(main)
        else:
            plan.extend(n for n in (pre, post) if n in scripts)
    return plan


# ---------- locking ----------

class Lock:
    """flock on <cache>/<sha>.lock. shared=True for copy, exclusive for replacing or removing a template."""

    def __init__(self, root, sha, shared, wait):
        self.path, self.shared, self.wait, self.fd = Path(root, f"{sha}.lock"), shared, wait, None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        mode = fcntl.LOCK_SH if self.shared else fcntl.LOCK_EX
        deadline = time.time() + self.wait
        while True:
            try:
                fcntl.flock(self.fd, mode | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.time() >= deadline:
                    os.close(self.fd)
                    self.fd = None
                    raise TimeoutError("busy")
                time.sleep(0.2)

    def __exit__(self, *exc):
        if self.fd is not None:
            os.close(self.fd)


def template_dir(root, sha):
    return Path(root, sha)


def read_meta(root, sha):
    try:
        meta = read_json(Path(root, sha, "meta.json"))
    except (OSError, ValueError):
        return None
    return meta if isinstance(meta, dict) else None


# ---------- build ----------

def refuse_production_env():
    if os.environ.get("NODE_ENV") == "production":
        return "NODE_ENV=production would leave out dev packages"
    if os.environ.get("npm_config_omit") or os.environ.get("npm_config_production", "").lower() in ("true", "1"):
        return "npm_config_omit or npm_config_production would leave out packages"
    return None


def cmd_build(args):
    app = Path(os.path.abspath(args.app_root))
    lock_file, pkg_file = app / "package-lock.json", app / "package.json"
    if not lock_file.is_file() or not pkg_file.is_file():
        out(2, error=f"package.json and package-lock.json are both required in {app}")
    reason = refuse_production_env()
    if reason:
        out(2, error=reason)
    for f in (pkg_file, lock_file):
        try:
            read_json(f)
        except ValueError as err:
            out(2, error=f"{f.name} is not valid JSON: {err}")
    root = cache_root(args)
    sha = sha256_file(lock_file)
    final = template_dir(root, sha)
    if final.exists() and not args.force:
        out(0, result="exists", sha=sha, template=str(final))
    root.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(root).free
    if free < args.min_free_gb * 1024 ** 3:
        out(2, error=f"only {free // 1024 ** 2} MB free under {root}; a build needs about {args.min_free_gb} GB", freeBytes=free)

    pid = os.getpid()
    scratch = root / f".build-{sha}-{pid}"
    new = root / f".new-{sha}-{pid}"
    try:
        code = Path(scratch, "code")
        code.mkdir(parents=True)
        for rel in ("package.json", "package-lock.json", ".npmrc", "prisma/schema.prisma"):
            src = app / rel
            if src.is_file():
                (code / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, code / rel)
        try:
            top = subprocess.run(["git", "-C", str(scratch), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        except OSError:  # no git on PATH: nothing can be a git repo for husky to edit
            top = None
        if top is not None and top.returncode == 0:
            out(2, error="the cache root is inside a git repository; husky would edit that repository's config",
                repo=top.stdout.strip())
        log = Path(args.log) if args.log else scratch / "npm-ci.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        started = time.time()
        try:
            with open(log, "a") as fh:
                fh.write("\n$ npm ci\n")
                fh.flush()
                res = subprocess.run(["npm", "ci"], cwd=code, stdout=fh, stderr=subprocess.STDOUT, timeout=1800)
            npm_code = res.returncode
        except (OSError, subprocess.TimeoutExpired) as err:
            npm_code = f"{type(err).__name__}"
        seconds = round(time.time() - started, 1)
        if npm_code != 0:
            out(5, error="npm ci failed in the scratch folder", exit=npm_code, log=str(log), tail=tail(log))
        modules = code / "node_modules"
        bad = check_modules(code, modules) or root_diff(read_json(pkg_file), read_json(lock_file))
        if bad:
            out(5, error=f"scratch node_modules failed the lockfile check: {bad}")
        size, files = tree_stats(modules)
        new.mkdir()
        os.rename(modules, new / "node_modules")
        info = env_info()
        meta = {"lockSha256": sha, "packageJsonSha256": sha256_file(pkg_file), **info,
                "builtAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "buildSeconds": seconds, "sizeBytes": size,
                "files": files, "sourceAppRoot": str(app)}
        (new / "meta.json").write_text(json.dumps(meta, indent=1))
        replaced = False
        try:
            if args.force and final.exists():
                with Lock(root, sha, shared=False, wait=0):
                    old = root / f".old-{sha}-{pid}"
                    os.rename(final, old)
                    os.rename(new, final)
                    replaced = True
                    rmtree(old)
            else:
                os.rename(new, final)
        except TimeoutError:
            out(3, result="busy", error="the template is being copied; try again later", sha=sha)
        except OSError:
            if final.exists() and not replaced:
                out(0, result="exists", sha=sha, template=str(final))  # another build finished first
            raise
        total, _ = tree_stats(root)
        out(0, result="replaced" if replaced else "built", sha=sha, buildSeconds=seconds, sizeBytes=size, files=files,
            template=str(final), totalBytes=total, freeBytes=shutil.disk_usage(root).free)
    finally:
        rmtree(scratch)
        rmtree(new)


# ---------- copy ----------

def run_lifecycle(app, log):
    """Run the root lifecycle scripts after the copy. Returns the names run, or raises RuntimeError(name)."""
    try:
        scripts = read_json(app / "package.json").get("scripts")
    except (OSError, ValueError, AttributeError):
        scripts = None
    ran = []
    for name in lifecycle_plan(scripts):
        with open(log, "a") as fh:
            fh.write(f"\n$ npm run {name}\n")
            fh.flush()
            res = subprocess.run(["npm", "run", name], cwd=app, stdout=fh, stderr=subprocess.STDOUT, timeout=600)
        if res.returncode != 0:
            raise RuntimeError(name)
        ran.append(name)
    return ran


def miss(reason, **data):
    out(3, result="fallback", reason=reason, **data)


def cmd_copy(args):
    app = Path(os.path.abspath(args.app_root))
    lock_file, pkg_file = app / "package-lock.json", app / "package.json"
    if not lock_file.is_file() or not pkg_file.is_file():
        out(2, error=f"package.json and package-lock.json are both required in {app}")
    target = app / "node_modules"
    if os.path.lexists(target):
        out(2, error=f"{target} already exists; copy never overwrites")
    root = cache_root(args)
    sha = sha256_file(lock_file)
    log = args.log or os.devnull
    started = time.time()
    tmp = app / f".node_modules.nmtpl-{os.getpid()}"
    try:
        with Lock(root, sha, shared=True, wait=LOCK_WAIT):
            tpl = template_dir(root, sha)
            meta = read_meta(root, sha)
            if meta is None or not (tpl / "node_modules").is_dir():
                miss("miss: no template for this lockfile", sha=sha)
            now = env_info()
            for field in ("node", "npm", "platform", "arch"):
                if now[field] is None or now[field] != meta.get(field):
                    miss(f"env differs: {field}", sha=sha)
            bad = check_modules(app, tpl / "node_modules")
            if bad:
                miss(f"mismatch: {bad}", sha=sha)
            try:
                bad = root_diff(read_json(pkg_file), read_json(lock_file))
            except (OSError, ValueError):
                bad = "package.json unreadable"
            if bad:
                miss(f"mismatch: {bad}", sha=sha)
            res = subprocess.run(["cp", "-a", str(tpl / "node_modules"), str(tmp)], capture_output=True, text=True)
            if res.returncode != 0:
                rmtree(tmp)
                miss("copy failed", sha=sha, error=TOKENISH.sub("<redacted>", res.stderr.strip()[-300:]))
            os.rename(tmp, target)
            try:
                Path(tpl, "last-used").touch()
            except OSError:
                pass
    except TimeoutError:
        miss("busy: the template is being replaced or removed", sha=sha)
    finally:
        rmtree(tmp)
    bad = check_modules(app, target)
    if bad:
        rmtree(target)
        miss(f"mismatch after copy: {bad}", sha=sha)
    try:
        ran = run_lifecycle(app, log)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as err:
        rmtree(target)
        miss(f"lifecycle {err} failed", sha=sha)
    out(0, result="copied", sha=sha, seconds=round(time.time() - started, 1), scripts=ran,
        template=str(template_dir(root, sha)))


# ---------- check ----------

def cmd_check(args):
    app = Path(os.path.abspath(args.app_root))
    modules = Path(args.node_modules) if args.node_modules else app / "node_modules"
    for f in (app / "package-lock.json", app / "package.json", modules / ".package-lock.json"):
        if not f.is_file():
            out(2, error=f"missing {f}")
    diff = check_modules(app, modules) or root_diff(read_json(app / "package.json"), read_json(app / "package-lock.json"))
    if diff:
        out(3, match=False, diff=diff)
    out(0, match=True, diff=None, sha=sha256_file(app / "package-lock.json"))


# ---------- list and prune ----------

def last_used(tpl):
    for name in ("last-used", "meta.json"):
        try:
            return os.stat(Path(tpl, name)).st_mtime
        except OSError:
            continue
    return 0.0


def iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(epoch)) if epoch else None


def scan(root):
    templates, temps = [], []
    if not root.is_dir():
        return templates, temps
    for entry in sorted(root.iterdir()):
        if entry.is_symlink() or not entry.is_dir():
            continue
        if SHA.match(entry.name):
            templates.append(entry)
        elif TEMP.match(entry.name):
            temps.append(entry)
    return templates, temps


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def cmd_list(args):
    root = cache_root(args)
    templates, temps = scan(root)
    rows, total = [], 0
    for tpl in templates:
        meta = read_meta(root, tpl.name) or {}
        size = tree_stats(tpl)[0]
        total += size
        rows.append({"sha": tpl.name, "sizeBytes": size, "files": tree_stats(tpl / "node_modules")[1], "builtAt": meta.get("builtAt"),
                     "lastUsed": iso(last_used(tpl)), "node": meta.get("node")})
    leftovers = []
    for t in temps:
        size, _ = tree_stats(t)
        total += size
        leftovers.append({"name": t.name, "sizeBytes": size, "pidAlive": pid_alive(int(TEMP.match(t.name).group(3)))})
    free = shutil.disk_usage(root).free if root.is_dir() else None
    out(0, cacheRoot=str(root), templates=rows, leftovers=leftovers, totalBytes=total, freeBytes=free)


def cmd_prune(args):
    root = cache_root(args)
    templates, temps = scan(root)
    now = time.time()
    by_use = sorted(templates, key=last_used, reverse=True)
    protected = {t.name for t in by_use[:max(args.keep, 0)]}
    cutoff = now - args.max_age_days * 86400
    victims = [t for t in by_use if t.name not in protected and last_used(t) < cutoff]
    stale_temps = []
    for t in temps:
        try:
            old = os.stat(t).st_mtime < now - 3600
        except OSError:
            continue
        if old and not pid_alive(int(TEMP.match(t.name).group(3))):
            stale_temps.append(t)
    rows = [{"name": t.name, "kind": "template", "sizeBytes": tree_stats(t)[0], "lastUsed": iso(last_used(t))} for t in victims]
    rows += [{"name": t.name, "kind": "temp", "sizeBytes": tree_stats(t)[0]} for t in stale_temps]
    removed, busy, freed = [], [], 0
    if args.apply:
        real_root = os.path.realpath(root)
        for t, row in zip([*victims, *stale_temps], rows):
            if os.path.dirname(os.path.realpath(t)) != real_root or not (SHA.match(t.name) or TEMP.match(t.name)):
                continue
            try:
                if SHA.match(t.name):
                    with Lock(root, t.name, shared=False, wait=0):
                        rmtree(t)  # the lock file goes in the sweep below, not while we hold it
                else:
                    rmtree(t)
            except TimeoutError:
                busy.append(t.name)
                continue
            removed.append(t.name)
            freed += row["sizeBytes"]
    if args.apply:  # lock files whose template is gone
        for lock in root.glob("*.lock") if root.is_dir() else []:
            if SHA.match(lock.stem) and not Path(root, lock.stem).exists():
                lock.unlink(missing_ok=True)
    out(0, cacheRoot=str(root), applied=args.apply, candidates=rows, removed=removed, busy=busy, freedBytes=freed,
        kept=sorted(protected))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    def add(name, app=True):
        p = sub.add_parser(name)
        if app:
            p.add_argument("--app-root", required=True)
        p.add_argument("--cache-root")
        return p

    b = add("build")
    b.add_argument("--log")
    b.add_argument("--force", action="store_true")
    b.add_argument("--min-free-gb", type=float, default=5)
    c = add("copy")
    c.add_argument("--log")
    k = add("check")
    k.add_argument("--node-modules")
    add("list", app=False)
    p = add("prune", app=False)
    p.add_argument("--keep", type=int, default=1)
    p.add_argument("--max-age-days", type=float, default=14)
    p.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    {"build": cmd_build, "copy": cmd_copy, "check": cmd_check, "list": cmd_list, "prune": cmd_prune}[args.command](args)


if __name__ == "__main__":
    main()
