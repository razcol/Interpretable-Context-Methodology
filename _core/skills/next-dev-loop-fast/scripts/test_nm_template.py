#!/usr/bin/env python3
"""Tests for nm_template.py with a fake `npm` and `node` first on PATH. No network, no real install.
Run: python3 test_nm_template.py"""

import copy
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import nm_template  # noqa: E402

SCRIPT = HERE / "nm_template.py"

FAKE_NPM = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
log = os.environ.get("FAKE_LOG")
def note(text):
    if log:
        with open(log, "a") as fh:
            fh.write(text + "\n")
if a == ["-v"]:
    print(os.environ.get("FAKE_NPM", "10.0.0")); sys.exit(0)
note(" ".join(a) + "|" + os.getcwd())
if a[:1] == ["run"]:
    sys.exit(1 if os.environ.get("NPM_FAKE_FAIL_RUN") == a[1] else 0)
if a[:1] == ["ci"]:
    if os.environ.get("NPM_FAKE_EXIT"):
        print("npm error " + "x" * 40); sys.exit(int(os.environ["NPM_FAKE_EXIT"]))
    lock = json.load(open("package-lock.json"))
    nm = os.path.join(os.getcwd(), "node_modules")
    os.makedirs(os.path.join(nm, ".bin"))
    pk = {k: v for k, v in lock["packages"].items() if k and not v.get("optional")}
    for key in pk:
        os.makedirs(os.path.join(nm, key[len("node_modules/"):]), exist_ok=True)
        with open(os.path.join(nm, key[len("node_modules/"):], "cli.js"), "w") as fh:
            fh.write("x")
    os.symlink("../left/cli.js", os.path.join(nm, ".bin", "left"))
    json.dump({**{k: v for k, v in lock.items() if k != "packages"}, "packages": pk}, open(os.path.join(nm, ".package-lock.json"), "w"))
    sys.exit(0)
sys.exit(0)
'''

FAKE_NODE = r'''#!/usr/bin/env python3
import os, sys
a = sys.argv[1:]
if a == ["-v"]:
    print(os.environ.get("FAKE_NODE", "v22.0.0"))
elif a[:1] == ["-p"]:
    print("linux x64")
'''

LOCK = {
    "name": "app", "version": "1.0.0", "lockfileVersion": 3, "requires": True,
    "packages": {
        "": {"name": "app", "version": "1.0.0", "dependencies": {"left": "^1.0.0"},
             "devDependencies": {"dev-tool": "^2.0.0"}, "optionalDependencies": {"plat-only": "^1.0.0"}},
        "node_modules/left": {"version": "1.2.0", "resolved": "https://registry.example/left-1.2.0.tgz", "integrity": "sha512-AAAA"},
        "node_modules/dev-tool": {"version": "2.0.0", "resolved": "https://registry.example/dev-tool-2.0.0.tgz",
                                  "integrity": "sha512-BBBB", "dev": True},
        "node_modules/plat-only": {"version": "1.0.0", "resolved": "https://registry.example/plat-only-1.0.0.tgz",
                                   "integrity": "sha512-CCCC", "optional": True},
    },
}
PACKAGE = {"name": "app", "version": "1.0.0", "scripts": {"prepare": "husky"},
           "dependencies": {"left": "^1.0.0"}, "devDependencies": {"dev-tool": "^2.0.0"},
           "optionalDependencies": {"plat-only": "^1.0.0"}}


def tree_hashes(root):
    """sha256 of every file under root, keyed by relative path."""
    found = {}
    for base, _dirs, names in os.walk(root):
        for n in names:
            p = Path(base, n)
            found[str(p.relative_to(root))] = hashlib.sha256(p.read_bytes()).hexdigest()
    return found


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(os.path.realpath(self._tmp.name))
        self.addCleanup(self.cleanup)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        for name, text in (("npm", FAKE_NPM), ("node", FAKE_NODE)):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)
        self.cache = self.tmp / "cache"
        self.calls = self.tmp / "calls.txt"
        self.env = {**os.environ, "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "FAKE_LOG": str(self.calls)}
        for key in ("NODE_ENV", "npm_config_omit", "npm_config_production", "NPM_FAKE_EXIT", "NPM_FAKE_FAIL_RUN", "FAKE_NODE"):
            self.env.pop(key, None)
        self.env["NPM_TOKEN"] = "fake-token-value-that-must-not-leak"

    def cleanup(self):
        for base, dirs, files in os.walk(self.tmp):
            for n in dirs + files:
                p = os.path.join(base, n)
                if not os.path.islink(p):
                    try:
                        os.chmod(p, 0o700)
                    except OSError:
                        pass
        self._tmp.cleanup()

    def app(self, name="app", lock=None, package=None, npmrc=True):
        root = self.tmp / name
        root.mkdir(parents=True, exist_ok=True)
        (root / "package-lock.json").write_text(json.dumps(lock or LOCK, indent=2))
        (root / "package.json").write_text(json.dumps(package or PACKAGE))
        if npmrc:
            (root / ".npmrc").write_text("@scope:registry=https://npm.example/\n//npm.example/:_authToken=${NPM_TOKEN}\n")
        (root / "prisma").mkdir(exist_ok=True)
        (root / "prisma" / "schema.prisma").write_text("generator client {}\n")
        (root / ".env").write_text("SECRET=do-not-copy\n")
        return root

    def nm(self, *args, env=None):
        res = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                             env={**self.env, **(env or {})})
        try:
            data = json.loads(res.stdout)
        except ValueError:
            data = None
        return res.returncode, data, res

    def build(self, app, *extra, **kw):
        return self.nm("build", "--app-root", app, "--cache-root", self.cache, *extra, **kw)

    def copy(self, app, env=None):
        return self.nm("copy", "--app-root", app, "--cache-root", self.cache, env=env)

    def logged(self):
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def sha(self, app):
        return hashlib.sha256((app / "package-lock.json").read_bytes()).hexdigest()


class BuildTests(Base):
    def test_build_makes_template_in_scratch_and_leaves_app_root_alone(self):
        app = self.app()
        before = tree_hashes(app)
        code, data, res = self.build(app)
        self.assertEqual((code, data["result"]), (0, "built"), res.stdout)
        tpl = self.cache / self.sha(app)
        self.assertTrue((tpl / "node_modules" / ".package-lock.json").is_file())
        self.assertTrue((tpl / "node_modules" / ".bin" / "left").is_symlink())
        meta = json.loads((tpl / "meta.json").read_text())
        self.assertEqual((meta["node"], meta["npm"], meta["platform"], meta["arch"]), ("v22.0.0", "10.0.0", "linux", "x64"))
        self.assertNotIn("fake-token-value", (tpl / "meta.json").read_text())
        self.assertEqual(tree_hashes(app), before)
        self.assertFalse((app / "node_modules").exists())
        ci = [c for c in self.logged() if c.startswith("ci|")]
        self.assertEqual(len(ci), 1)
        self.assertIn(str(self.cache / ".build-"), ci[0])
        self.assertFalse(any(p.name.startswith(".") for p in self.cache.iterdir() if p.is_dir()))
        self.assertNotIn("fake-token-value", res.stdout + res.stderr)

    def test_build_does_not_copy_env_or_app_node_modules(self):
        app = self.app()
        (app / "node_modules").mkdir()
        (app / "node_modules" / "stale.txt").write_text("stale")
        self.assertEqual(self.build(app)[0], 0)
        tpl = self.cache / self.sha(app)
        self.assertFalse((tpl / "node_modules" / "stale.txt").exists())
        self.assertEqual(self.build(app)[1]["result"], "exists")
        self.assertEqual(len([c for c in self.logged() if c.startswith("ci|")]), 1)

    def test_build_refuses_inside_a_git_repo(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        code, data, _ = self.nm("build", "--app-root", self.app(), "--cache-root", repo / "cache")
        self.assertEqual(code, 2)
        self.assertIn("git repository", data["error"])
        self.assertEqual([c for c in self.logged() if c.startswith("ci")], [])
        self.assertEqual(list((repo / "cache").iterdir()) if (repo / "cache").exists() else [], [])

    def test_invalid_package_json_is_refused_without_npm(self):
        app = self.app()
        (app / "package.json").write_text("{not json")
        code, data, _ = self.build(app)
        self.assertEqual(code, 2)
        self.assertIn("not valid JSON", data["error"])
        self.assertEqual([c for c in self.logged() if c.startswith("ci")], [])

    def test_failing_npm_ci_leaves_nothing(self):
        app = self.app()
        code, data, _ = self.build(app, env={"NPM_FAKE_EXIT": "1"})
        self.assertEqual(code, 5)
        self.assertEqual(data["exit"], 1)
        self.assertIn("<redacted>", "".join(data["tail"]))
        self.assertEqual(list(self.cache.iterdir()), [])

    def test_production_env_is_refused(self):
        code, data, _ = self.build(self.app(), env={"NODE_ENV": "production"})
        self.assertEqual(code, 2)
        self.assertEqual(self.logged(), [])
        self.assertEqual(self.build(self.app(), env={"npm_config_omit": "dev"})[0], 2)

    def test_missing_lockfile_is_refused(self):
        app = self.app()
        (app / "package-lock.json").unlink()
        self.assertEqual(self.build(app)[0], 2)

    def test_force_replaces_the_template(self):
        app = self.app()
        self.build(app)
        tpl = self.cache / self.sha(app)
        (tpl / "marker").write_text("old")
        code, data, _ = self.build(app, "--force")
        self.assertEqual((code, data["result"]), (0, "replaced"))
        self.assertFalse((tpl / "marker").exists())
        self.assertFalse(any(p.name.startswith(".") for p in self.cache.iterdir() if p.is_dir()))


class CopyTests(Base):
    def built(self, app=None):
        app = app or self.app("tpl-src")
        self.assertEqual(self.build(app)[0], 0)
        self.calls.unlink()
        return app

    def test_matching_lockfile_gets_a_copy_and_runs_prepare_not_npm_ci(self):
        self.built()
        wt = self.app("worktree")
        code, data, res = self.copy(wt)
        self.assertEqual((code, data["result"], data["scripts"]), (0, "copied", ["prepare"]), res.stdout)
        self.assertEqual(data["sha"], self.sha(wt))
        self.assertTrue((wt / "node_modules" / ".bin" / "left").is_symlink())
        self.assertEqual(os.readlink(wt / "node_modules" / ".bin" / "left"), "../left/cli.js")
        self.assertEqual(self.nm("check", "--app-root", wt)[0], 0)
        calls = self.logged()
        self.assertEqual(calls, [f"run prepare|{wt}"])
        self.assertTrue((self.cache / self.sha(wt) / "last-used").exists())
        self.assertFalse(any(p.name.startswith(".node_modules") for p in wt.iterdir()))
        # separate inodes: a copy, not hardlinks
        src = self.cache / self.sha(wt) / "node_modules" / "left" / "cli.js"
        self.assertNotEqual(os.stat(src).st_ino, os.stat(wt / "node_modules" / "left" / "cli.js").st_ino)

    def test_no_template_falls_back(self):
        wt = self.app("worktree")
        code, data, _ = self.copy(wt)
        self.assertEqual((code, data["result"]), (3, "fallback"))
        self.assertTrue(data["reason"].startswith("miss"))
        self.assertFalse((wt / "node_modules").exists())

    def test_mismatched_lockfile_falls_back(self):
        """Same lockfile bytes (so the same key), but the template's hidden lockfile has another version."""
        self.built()
        tpl = self.cache / self.sha(self.app("worktree"))
        hidden = tpl / "node_modules" / ".package-lock.json"
        data = json.loads(hidden.read_text())
        data["packages"]["node_modules/left"]["version"] = "1.1.0"
        hidden.write_text(json.dumps(data))
        wt = self.tmp / "worktree"
        code, out, _ = self.copy(wt)
        self.assertEqual((code, out["result"]), (3, "fallback"))
        self.assertIn("mismatch: entry differs: node_modules/left", out["reason"])
        self.assertFalse((wt / "node_modules").exists())
        self.assertEqual([c for c in self.logged() if c.startswith("run")], [])

    def test_changed_worktree_lockfile_has_no_template(self):
        self.built()
        changed = copy.deepcopy(LOCK)
        changed["packages"]["node_modules/left"]["version"] = "1.3.0"
        wt = self.app("worktree", lock=changed)
        code, data, _ = self.copy(wt)
        self.assertEqual((code, data["result"]), (3, "fallback"))
        self.assertTrue(data["reason"].startswith("miss"))
        self.assertFalse((wt / "node_modules").exists())

    def test_package_json_out_of_step_with_lockfile_falls_back(self):
        self.built()
        pkg = copy.deepcopy(PACKAGE)
        pkg["dependencies"]["left"] = "^9.0.0"
        wt = self.app("worktree", package=pkg)
        code, data, _ = self.copy(wt)
        self.assertEqual(code, 3)
        self.assertIn("dependencies in package.json differ", data["reason"])
        self.assertFalse((wt / "node_modules").exists())

    def test_other_node_version_falls_back(self):
        self.built()
        wt = self.app("worktree")
        code, data, _ = self.copy(wt, env={"FAKE_NODE": "v24.1.0"})
        self.assertEqual((code, data["reason"]), (3, "env differs: node"))
        self.assertFalse((wt / "node_modules").exists())

    def test_existing_node_modules_is_never_overwritten(self):
        self.built()
        wt = self.app("worktree")
        (wt / "node_modules").mkdir()
        (wt / "node_modules" / "keep").write_text("mine")
        code, _, _ = self.copy(wt)
        self.assertEqual(code, 2)
        self.assertEqual((wt / "node_modules" / "keep").read_text(), "mine")

    @unittest.skipIf(os.geteuid() == 0, "root reads any file")
    def test_failed_cp_leaves_no_node_modules(self):
        self.built()
        wt = self.app("worktree")
        locked = self.cache / self.sha(wt) / "node_modules" / "left" / "cli.js"
        locked.chmod(0)
        code, data, _ = self.copy(wt)
        self.assertEqual((code, data["reason"]), (3, "copy failed"))
        self.assertEqual([p.name for p in wt.iterdir() if "node_modules" in p.name], [])

    def test_failed_prepare_removes_the_copy(self):
        self.built()
        wt = self.app("worktree")
        code, data, _ = self.copy(wt, env={"NPM_FAKE_FAIL_RUN": "prepare"})
        self.assertEqual((code, data["reason"]), (3, "lifecycle prepare failed"))
        self.assertFalse((wt / "node_modules").exists())

    def test_copy_reports_busy_while_the_template_is_being_replaced(self):
        self.built()
        wt = self.app("worktree")
        fd = os.open(self.cache / f"{self.sha(wt)}.lock", os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            code, data, _ = self.copy(wt, env={"NDLF_NM_LOCK_WAIT": "0.5"})
        finally:
            os.close(fd)
        self.assertEqual(code, 3)
        self.assertTrue(data["reason"].startswith("busy"))
        self.assertFalse((wt / "node_modules").exists())


class LockDiffTests(unittest.TestCase):
    def hidden(self):
        packages = {k: v for k, v in LOCK["packages"].items() if k and not v.get("optional")}
        return copy.deepcopy({**{k: v for k, v in LOCK.items() if k != "packages"}, "packages": packages})

    def test_missing_optional_entry_matches(self):
        self.assertIsNone(nm_template.lock_diff(LOCK, self.hidden()))

    def test_each_difference_is_a_mismatch(self):
        cases = {}
        h = self.hidden()
        del h["packages"]["node_modules/left"]
        cases["missing non-optional"] = (h, "missing entry in node_modules: node_modules/left")
        h = self.hidden()
        del h["packages"]["node_modules/dev-tool"]
        cases["missing dev"] = (h, "missing entry in node_modules: node_modules/dev-tool")
        h = self.hidden()
        h["packages"]["node_modules/extra"] = {"version": "1.0.0"}
        cases["extra"] = (h, "extra entry in node_modules: node_modules/extra")
        h = self.hidden()
        h["packages"]["node_modules/left"]["integrity"] = "sha512-ZZZZ"
        cases["integrity"] = (h, "entry differs: node_modules/left")
        h = self.hidden()
        h["lockfileVersion"] = 2
        cases["lockfileVersion"] = (h, "lockfileVersion differs")
        h = self.hidden()
        h["packages"][""] = LOCK["packages"][""]
        cases["root entry"] = (h, "hidden lockfile has a root entry")
        for name, (hidden, want) in cases.items():
            with self.subTest(name):
                self.assertEqual(nm_template.lock_diff(LOCK, hidden), want)

    def test_root_diff(self):
        self.assertIsNone(nm_template.root_diff(PACKAGE, LOCK))
        self.assertIn("devDependencies", nm_template.root_diff({**PACKAGE, "devDependencies": {}}, LOCK))

    def test_lifecycle_plan(self):
        self.assertEqual(nm_template.lifecycle_plan({"prepare": "husky", "preprepare": "x", "dev": "next"}), ["prepare"])
        self.assertEqual(nm_template.lifecycle_plan({"postinstall": "a", "preprepare": "b"}), ["postinstall", "preprepare"])
        self.assertEqual(nm_template.lifecycle_plan({"install": "a", "postinstall": "b"}), ["install"])
        self.assertEqual(nm_template.lifecycle_plan({"dev": "next"}), [])
        self.assertEqual(nm_template.lifecycle_plan(None), [])


class CheckTests(Base):
    def test_check_exit_codes(self):
        self.build(self.app("src"))
        wt = self.app("worktree")
        self.assertEqual(self.nm("check", "--app-root", wt)[0], 2)  # no node_modules
        code, data, _ = self.nm("check", "--app-root", wt, "--node-modules",
                                self.cache / self.sha(wt) / "node_modules")
        self.assertEqual((code, data["match"]), (0, True))
        hidden = self.cache / self.sha(wt) / "node_modules" / ".package-lock.json"
        d = json.loads(hidden.read_text())
        d["packages"]["node_modules/left"]["version"] = "0.0.1"
        hidden.write_text(json.dumps(d))
        code, data, _ = self.nm("check", "--app-root", wt, "--node-modules", hidden.parent)
        self.assertEqual((code, data["match"]), (3, False))


class CacheTests(Base):
    def make(self, sha_char, age_days, size=10, used=True):
        sha = sha_char * 64
        tpl = self.cache / sha
        (tpl / "node_modules").mkdir(parents=True)
        (tpl / "node_modules" / "f").write_text("x" * size)
        (tpl / "meta.json").write_text(json.dumps({"builtAt": "2026-01-01T00:00:00", "node": "v22.0.0"}))
        stamp = tpl / ("last-used" if used else "meta.json")
        stamp.touch()
        t = time.time() - age_days * 86400
        os.utime(stamp, (t, t))
        return tpl

    def test_list_reports_sizes_and_total(self):
        self.make("a", 1, size=1000)
        self.make("b", 2, size=2000)
        code, data, _ = self.nm("list", "--cache-root", self.cache)
        self.assertEqual(code, 0)
        self.assertEqual({r["sha"]: r["files"] for r in data["templates"]}, {"a" * 64: 1, "b" * 64: 1})
        self.assertGreaterEqual(data["totalBytes"], 3000)
        self.assertGreater(data["freeBytes"], 0)

    def test_prune_dry_run_then_apply_keeps_newest_and_foreign_names(self):
        newest = self.make("a", 1)
        old1 = self.make("b", 30)
        old2 = self.make("c", 40, used=False)
        foreign = self.cache / "notes"
        foreign.mkdir()
        (foreign / "keep.txt").write_text("keep")
        code, data, _ = self.nm("prune", "--cache-root", self.cache)
        self.assertEqual((code, data["applied"], data["removed"]), (0, False, []))
        self.assertEqual({c["name"] for c in data["candidates"]}, {"b" * 64, "c" * 64})
        self.assertTrue(old1.exists() and old2.exists())
        code, data, _ = self.nm("prune", "--cache-root", self.cache, "--apply")
        self.assertEqual(set(data["removed"]), {"b" * 64, "c" * 64})
        self.assertTrue(newest.exists() and (foreign / "keep.txt").exists())
        self.assertFalse(old1.exists() or old2.exists())

    def test_prune_apply_keeps_the_lock_file_until_the_sweep(self):
        self.make("a", 1)
        old = self.make("b", 30)
        lock = self.cache / f"{'b' * 64}.lock"
        lock.write_text("")
        _, data, _ = self.nm("prune", "--cache-root", self.cache, "--apply")
        self.assertEqual(data["removed"], ["b" * 64])
        self.assertFalse(old.exists() or lock.exists())  # swept after the template went, not while it was held

    def test_prune_keeps_the_newest_even_when_old(self):
        only = self.make("a", 90)
        _, data, _ = self.nm("prune", "--cache-root", self.cache, "--apply")
        self.assertEqual((data["removed"], data["kept"]), ([], ["a" * 64]))
        self.assertTrue(only.exists())

    def test_prune_removes_dead_old_temp_folders_only(self):
        self.make("a", 1)
        dead = self.cache / f".build-{'a' * 64}-999999"
        live = self.cache / f".build-{'b' * 64}-{os.getpid()}"
        fresh = self.cache / f".new-{'c' * 64}-999998"
        for d in (dead, live, fresh):
            d.mkdir()
        old = time.time() - 7200
        for d in (dead, live):
            os.utime(d, (old, old))
        _, data, _ = self.nm("prune", "--cache-root", self.cache, "--apply")
        self.assertEqual(data["removed"], [dead.name])
        self.assertTrue(live.exists() and fresh.exists())

    def test_prune_skips_a_template_a_copy_is_reading(self):
        self.make("a", 1)
        busy = self.make("b", 30)
        fd = os.open(self.cache / f"{'b' * 64}.lock", os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_SH)
        try:
            _, data, _ = self.nm("prune", "--cache-root", self.cache, "--apply")
        finally:
            os.close(fd)
        self.assertEqual((data["removed"], data["busy"]), ([], ["b" * 64]))
        self.assertTrue(busy.exists())


if __name__ == "__main__":
    unittest.main(verbosity=1)
