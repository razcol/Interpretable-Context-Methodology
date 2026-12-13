#!/usr/bin/env python3
"""Tests for preflight.py with a fake process table, fake listeners and fake claims.
Nothing here signals a real process. Run: python3 test_preflight.py"""

import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import preflight  # noqa: E402

TERM, KILL = signal.SIGTERM, signal.SIGKILL
OLD = 5000  # seconds of age, beyond the default --min-age of 600


class FakeSystem:
    """Stands in for preflight.System. Records every signal; never touches a real process."""

    def __init__(self, tmp, claims=None, claims_error=None):
        self.tmp = os.path.realpath(tmp)
        self.main = os.path.join(self.tmp, "ai-system")
        self.checkout = os.path.join(self.main, ".worktrees", "feat")
        self.run_claim = "/fake/run_claim.py"
        self.data = os.path.join(self.tmp, "data")
        self.ora = os.path.join(self.tmp, "ora-next")
        self.jaecoo = os.path.join(self.tmp, "jaecoo-next")
        for d in (self.checkout, self.ora, self.jaecoo, self.data, os.path.join(self.tmp, "home"),
                  os.path.join(self.tmp, "other")):
            os.makedirs(d, exist_ok=True)
        Path(self.data, "workspaces", "ticket-execution").mkdir(parents=True, exist_ok=True)
        Path(self.data, "workspaces", "ticket-execution", "repos.md").write_text(
            "# Repos\n\n| Key | Repo | Root | Branch |\n|---|---|---|---|\n"
            f"| OND | ora | {self.ora} | `x` |\n| MAIN | jaecoo | {self.jaecoo} | `x` |\n"
            f"| PER | ai-system | {self.main} | `x` |\n| BAD | slash | / | `x` |\n"
            f"| GONE | gone | {self.tmp}/missing | `x` |\n\n| Repo | Command |\n|---|---|\n| ora | `eslint` |\n")
        self.claims_data = claims if claims is not None else {"ok": True, "dataRoot": self.data, "running": 0,
                                                               "runs": [], "shared": []}
        self.claims_error = claims_error
        self.table = []
        self.ports = {}
        self.pid_self = 900
        self.start_override = {}
        self.dies_on_term = set()
        self.dies_on_kill = True
        self.sent = []
        self.t = 0.0
        self.load, self.ncpu, self.mem, self.topout = 0.5, 8, self.meminfo_text(8000000, 0, 0), ""
        self.add(800, 700, 800, "bash", ["bash"], cwd=self.tmp + "/home", sid=800)
        self.add(900, 800, 800, "python3", ["python3", "preflight.py", "check"], cwd=self.tmp + "/home", sid=800)

    @staticmethod
    def meminfo_text(avail_kb, swap_total_kb, swap_free_kb):
        return (f"MemTotal: 16000000 kB\nMemAvailable: {avail_kb} kB\nSwapTotal: {swap_total_kb} kB\n"
                f"SwapFree: {swap_free_kb} kB\n")

    def add(self, pid, ppid, pgid, comm, argv, cwd="", age=OLD, tty=0, sid=None, port=None, state="S"):
        proc = preflight.Proc(pid=pid, ppid=ppid, pgid=pgid, sid=sid if sid is not None else pgid, tty=tty,
                              start=pid * 10, age_s=age, state=state, comm=comm, argv=list(argv), cwd=cwd)
        self.table.append(proc)
        if port:
            self.ports[pid] = [port] if isinstance(port, int) else list(port)
        return proc

    # --- the System interface
    def procs(self):
        return list(self.table)

    def listeners(self):
        return dict(self.ports)

    def claims(self):
        return (None, self.claims_error) if self.claims_error else (self.claims_data, None)

    def loadavg(self):
        return self.load

    def cpus(self):
        return self.ncpu

    def meminfo(self):
        return self.mem

    def top(self):
        return self.topout

    def home(self):
        return os.path.join(self.tmp, "home")

    def bcdp_home(self):
        return os.path.join(self.tmp, "bcdp")

    def self_pid(self):
        return self.pid_self

    def proc_state(self, pid):
        for p in self.table:
            if p.pid == pid:
                return self.start_override.get(pid, p.start), p.state
        return None

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    def _hit(self, p, sig):
        if sig == KILL and self.dies_on_kill or sig == TERM and p.pid in self.dies_on_term:
            self.table.remove(p)

    def kill(self, pid, sig):
        self.sent.append(("kill", pid, sig))
        for p in [p for p in self.table if p.pid == pid]:
            self._hit(p, sig)

    def killpg(self, pgid, sig):
        self.sent.append(("killpg", pgid, sig))
        for p in [p for p in self.table if p.pgid == pgid]:
            self._hit(p, sig)

    # --- helpers for tests
    def hold(self, run, stage, **record):
        folder = Path(self.data, "workspaces", "ticket-execution", "runs", run, stage)
        folder.mkdir(parents=True, exist_ok=True)
        file = folder / "dev-server.json"
        file.write_text(json.dumps({"startedBy": "ticket-execution", "startedByUs": True, **record}))
        return str(file)

    def node(self, pid, pgid=None, ppid=150, cwd=None, port=None, argv=None, comm="next-server (v1", **kw):
        return self.add(pid, ppid, pgid or pid, comm, argv or ["next-server (v16.4.3)"],
                        cwd=cwd or self.ora + "/code", port=port, **kw)


def options(*extra):
    return preflight.parse_args(["check", *extra])


def claims(sys_, runs=(), shared=()):
    sys_.claims_data = {"ok": True, "dataRoot": sys_.data, "running": 0, "runs": list(runs), "shared": list(shared)}


def port_claim(port, kind="dev", state="live", key="OND-1"):
    return {"type": "port", "ws": "ticket-execution", "key": key, "kind": kind, "port": port, "state": state}


def target_claim(path, state="live", key="OND-1"):
    return {"type": "target", "ws": "ticket-execution", "key": key, "path": path, "branch": "b", "state": state}


def scan(sys_, *extra):
    return preflight.scan(sys_, options(*extra))


def candidate_pgids(result):
    return [c["pgid"] for c in result["candidates"]]


def protected_pgids(result):
    return [g["pgid"] for g in result["protected"]]


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.s = FakeSystem(self._tmp.name)

    def test_roots_come_from_repos_md_and_bad_roots_are_dropped(self):
        roots = scan(self.s)["ctx"].roots
        self.assertEqual(roots, [self.s.ora, self.s.jaecoo])  # not "/", not the missing dir, not ai-system

    def test_extra_root_is_added_and_dangerous_extra_roots_are_dropped(self):
        other = os.path.join(self.s.tmp, "other")
        roots = scan(self.s, "--root", other, "--root", self.s.home(), "--root", self.s.checkout,
                     "--root", os.path.dirname(self.s.main), "--root", "relative/dir")["ctx"].roots
        self.assertEqual(roots, [self.s.ora, self.s.jaecoo, other])

    def test_dev_listener_without_claim_is_a_candidate(self):
        self.s.node(200, port=3001)
        res = scan(self.s)
        self.assertEqual(candidate_pgids(res), [200])
        self.assertEqual(res["candidates"][0]["reason"], "unclaimed dev port 3001")
        self.assertEqual(res["candidates"][0]["signal"], "group")
        self.assertEqual(res["protected"], [])

    def test_process_outside_every_root_is_ignored_even_with_ppid_1(self):
        self.s.node(200, ppid=1, cwd=os.path.join(self.s.tmp, "other"), port=3001)
        res = scan(self.s)
        self.assertEqual((res["candidates"], res["protected"]), ([], []))
        self.assertGreaterEqual(res["ignored"], 1)

    def test_process_under_the_ai_system_checkout_is_ignored_with_ppid_1(self):
        self.s.node(200, ppid=1, cwd=self.s.checkout + "/_core", port=3001)
        self.s.node(201, ppid=1, cwd=self.s.main + "/workspaces", port=3002)
        res = scan(self.s)
        self.assertEqual((res["candidates"], res["protected"]), ([], []))

    def test_sibling_worktree_folder_is_in_scope(self):
        self.s.node(200, ppid=1, cwd=self.s.ora + "-NSS-3/code")
        self.s.node(201, ppid=1, cwd=self.s.ora + "/.worktrees/OND-9/code")
        self.assertEqual(candidate_pgids(scan(self.s)), [200, 201])

    def test_only_node_npm_next_and_cdp_chrome_kinds_are_considered(self):
        self.s.add(200, 1, 200, "python3", ["python3", "-m", "http.server"], cwd=self.s.ora, port=3001)
        self.s.add(201, 1, 201, "vim", ["vim", "x"], cwd=self.s.ora)
        self.s.add(202, 1, 202, "chrome", ["/usr/bin/google-chrome", f"--user-data-dir={os.path.join(self.s.tmp, 'user-chrome')}"],
                   cwd=self.s.ora)
        self.assertEqual(scan(self.s)["candidates"], [])

    def test_sh_running_next_counts_but_plain_sh_does_not(self):
        self.s.add(200, 1, 200, "sh", ["sh", "-c", "NEXT_LIFECYCLE=dev next dev"], cwd=self.s.ora + "/code")
        self.s.add(201, 1, 201, "sh", ["sh", "-c", "sleep 100"], cwd=self.s.ora + "/code")
        self.assertEqual(candidate_pgids(scan(self.s)), [200])

    def test_browser_cdp_script_and_profile_are_in_scope_anywhere(self):
        cdp = self.s.main + "/_core/skills/browser-cdp/scripts/browser.js"
        profile = os.path.join(self.s.tmp, "bcdp", "profiles", "ond-5")
        self.s.add(200, 1, 200, "node", ["node", cdp, "start"], cwd=os.path.join(self.s.tmp, "other"))
        self.s.add(201, 1, 201, "chrome", ["/opt/chrome/chrome", f"--user-data-dir={profile}"], cwd="/")
        self.assertEqual(candidate_pgids(scan(self.s)), [200, 201])

    def test_younger_than_min_age_is_not_a_candidate(self):
        self.s.node(200, port=3001, age=30)
        self.assertEqual(scan(self.s)["candidates"], [])
        self.assertEqual(candidate_pgids(scan(self.s, "--min-age", "10")), [200])

    def test_zombie_is_left_out(self):
        self.s.node(200, ppid=1, state="Z")
        res = scan(self.s)
        self.assertEqual((res["candidates"], res["protected"]), ([], []))


class ProtectionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.s = FakeSystem(self._tmp.name)
        self.profile = os.path.join(self.s.tmp, "bcdp", "profiles", "ond-84")

    def chrome(self, pid=3743847, ppid=1, port=9340):
        return self.s.add(pid, ppid, pid, "chrome", ["/opt/chrome/chrome", f"--user-data-dir={self.profile}",
                                                    f"--remote-debugging-port={port}"], cwd="/", port=port)

    def test_ppid_1_chrome_with_a_live_port_claim_is_protected(self):
        """The live OND-84 Chrome has PPID 1. A live claim wins over PPID."""
        self.chrome()
        claims(self.s, shared=[port_claim(9340, kind="cdp")])
        res = scan(self.s)
        self.assertEqual(res["candidates"], [])
        self.assertEqual(protected_pgids(res), [3743847])
        self.assertEqual(res["protected"][0]["reason"], "live port claim cdp 9340")

    def test_same_chrome_without_a_claim_is_a_candidate(self):
        self.chrome()
        res = scan(self.s)
        self.assertEqual(candidate_pgids(res), [3743847])
        self.assertEqual(res["candidates"][0]["reason"], "unclaimed cdp port 9340; orphan (PPID 1)")

    def test_chrome_with_a_stale_claim_is_still_a_candidate_and_the_claim_is_reported(self):
        self.chrome()
        claims(self.s, runs=[{"ws": "ticket-execution", "key": "HYUN-0", "state": "stale",
                              "reason": "process 968195 is gone"}], shared=[port_claim(9340, "cdp", state="stale")])
        res = scan(self.s)
        self.assertEqual(candidate_pgids(res), [3743847])
        self.assertEqual([c["kind"] for c in res["stale"]], ["run", "port"])
        self.assertEqual(res["stale"][0]["reason"], "process 968195 is gone")

    def test_orphan_without_a_port_is_a_candidate_by_ppid_1(self):
        self.s.add(200, 1, 200, "chrome", ["/opt/chrome/chrome", f"--user-data-dir={self.profile}"], cwd="/")
        res = scan(self.s)
        self.assertEqual(res["candidates"][0]["reason"], "orphan (PPID 1)")

    def test_dev_listener_with_a_live_port_claim_is_protected(self):
        self.s.node(200, port=3001)
        claims(self.s, shared=[port_claim(3001)])
        res = scan(self.s)
        self.assertEqual((res["candidates"], protected_pgids(res)), ([], [200]))

    def test_run_record_ports_of_a_live_run_protect_too(self):
        self.s.node(200, port=3001)
        claims(self.s, runs=[{"ws": "ticket-execution", "key": "OND-1", "state": "live", "ports": {"dev": 3001}}])
        self.assertEqual(protected_pgids(scan(self.s)), [200])

    def test_cwd_under_a_live_target_claim_is_protected(self):
        wt = self.s.ora + "/.worktrees/OND-7"
        self.s.node(200, ppid=1, cwd=wt + "/code", port=3001)
        claims(self.s, shared=[target_claim(wt)])
        res = scan(self.s)
        self.assertEqual((res["candidates"], protected_pgids(res)), ([], [200]))
        self.assertTrue(res["protected"][0]["reason"].startswith("live target claim"))

    def test_stale_target_claim_does_not_protect(self):
        wt = self.s.ora + "/.worktrees/OND-7"
        self.s.node(200, ppid=1, cwd=wt + "/code")
        claims(self.s, shared=[target_claim(wt, state="stale")])
        self.assertEqual(candidate_pgids(scan(self.s)), [200])

    def test_age_stale_claim_with_alive_pid_protects_ports_and_targets(self):
        wt = self.s.ora + "/.worktrees/OND-84"
        self.s.node(200, ppid=1, cwd=wt + "/code", port=3001)
        self.chrome(port=9340)
        flags = {"state": "stale", "pidAlive": True, "ageOnly": True}
        run = {"ws": "ticket-execution", "key": "OND-84", "reason": "not touched for more than 2 hours",
               "ports": {"dev": 3001, "cdp": 9340}, "targets": [{"path": wt}], **flags}
        shared = [{**port_claim(3001), **flags}, {**port_claim(9340, "cdp"), **flags},
                  {**target_claim(wt), **flags}]
        claims(self.s, runs=[run], shared=shared)
        res = scan(self.s)
        self.assertEqual(res["candidates"], [])
        self.assertEqual(sorted(protected_pgids(res)), [200, 3743847])
        self.assertIn("run", [c["kind"] for c in res["stale"]])

    def test_stale_claim_with_dead_pid_or_gone_checkout_does_not_protect(self):
        wt = self.s.ora + "/.worktrees/OND-84"
        self.s.node(200, ppid=1, cwd=wt + "/code", port=3001)
        self.chrome(port=9340)
        for alive in (False, True):
            flags = {"state": "stale", "pidAlive": alive, "ageOnly": False}
            run = {"ws": "ticket-execution", "key": "OND-84", "reason": "gone",
                   "ports": {"dev": 3001, "cdp": 9340}, "targets": [{"path": wt}], **flags}
            shared = [{**port_claim(3001), **flags}, {**port_claim(9340, "cdp"), **flags},
                      {**target_claim(wt), **flags}]
            claims(self.s, runs=[run], shared=shared)
            res = scan(self.s)
            self.assertEqual(res["protected"], [])
            self.assertEqual(sorted(candidate_pgids(res)), [200, 3743847])

    def test_a_claim_on_one_member_protects_the_whole_group(self):
        self.s.add(300, 1, 300, "npm run dev", ["npm run dev"], cwd=self.s.ora + "/code")
        self.s.add(301, 300, 300, "sh", ["sh", "-c", "next dev"], cwd=self.s.ora + "/code")
        self.s.node(302, pgid=300, ppid=301, port=3002)
        claims(self.s, shared=[port_claim(3002)])
        res = scan(self.s)
        self.assertEqual((res["candidates"], protected_pgids(res)), ([], [300]))
        self.assertEqual([p["pid"] for p in res["protected"][0]["processes"]], [300, 301, 302])

    def review_hold_group(self, **record):
        """The OND-84 shape: npm leader (PPID 1) -> sh -> node -> next-server listening on 3000."""
        self.s.add(500, 1, 500, "npm run dev", ["npm run dev"], cwd=self.s.ora + "/.worktrees/OND-84/code")
        self.s.add(501, 500, 500, "sh", ["sh", "-c", "next dev"], cwd=self.s.ora + "/.worktrees/OND-84/code")
        self.s.node(505, pgid=500, ppid=501, cwd=self.s.ora + "/.worktrees/OND-84/code", port=3000)
        return self.s.hold("OND-84", "03b-baseline", pid=500, port=3000,
                           appRoot=self.s.ora + "/.worktrees/OND-84/code", **record)

    def test_review_hold_protects_the_whole_group(self):
        file = self.review_hold_group()
        res = scan(self.s)
        self.assertEqual((res["candidates"], protected_pgids(res)), ([], [500]))
        self.assertEqual(res["protected"][0]["reason"], f"review hold {file}")
        self.assertEqual([p["pid"] for p in res["protected"][0]["processes"]], [500, 501, 505])

    def test_review_hold_by_listener_pid_from_the_verify_record(self):
        self.review_hold_group(listenerPid=505)
        self.assertEqual(protected_pgids(scan(self.s)), [500])

    def test_without_the_hold_the_same_servers_are_candidates(self):
        self.s.add(500, 1, 500, "npm run dev", ["npm run dev"], cwd=self.s.ora + "/code")
        self.s.node(505, pgid=500, ppid=500, port=3000)
        self.assertEqual(candidate_pgids(scan(self.s)), [500])

    def test_a_hold_record_that_does_not_match_does_not_protect(self):
        for record in ({"startedBy": "someone"}, {"port": 3001}, {"pid": 1234}, {"appRoot": self.s.jaecoo}):
            with self.subTest(record=record):
                self._tmp2 = tempfile.TemporaryDirectory()
                self.addCleanup(self._tmp2.cleanup)
                self.s = FakeSystem(self._tmp2.name)
                self.review_hold_group()
                path = next(Path(self.s.data).rglob("dev-server.json"))
                path.write_text(json.dumps({**json.loads(path.read_text()), **record}))
                self.assertEqual(protected_pgids(scan(self.s)), [], record)
                self.assertEqual(candidate_pgids(scan(self.s)), [500], record)

    def test_malformed_hold_files_are_ignored(self):
        folder = Path(self.s.data, "workspaces", "ticket-execution", "runs", "X-1", "05-verify")
        folder.mkdir(parents=True)
        (folder / "dev-server.json").write_text("{not json")
        self.s.node(200, port=3001)
        self.assertEqual(candidate_pgids(scan(self.s)), [200])

    def test_controlling_terminal_protects(self):
        self.s.node(200, ppid=1, port=3001, tty=34816)
        res = scan(self.s)
        self.assertEqual((res["candidates"], res["protected"][0]["reason"]), ([], "controlling terminal"))

    def test_own_process_tree_is_protected_even_as_an_old_orphan(self):
        """The agent that runs preflight is a node process in a project folder; it is never a candidate."""
        self.s.table = [p for p in self.s.table if p.pid != 800]
        self.s.add(800, 1, 800, "node", ["node", "agent.js"], cwd=self.s.ora + "/code", sid=800)
        res = scan(self.s)
        self.assertEqual(res["candidates"], [])
        self.assertEqual(res["protected"][0]["reason"], "own process tree")

    def test_a_process_in_the_own_session_is_protected(self):
        self.s.node(200, ppid=1, port=3001, sid=800)
        res = scan(self.s)
        self.assertEqual((res["candidates"], protected_pgids(res)), ([], [200]))


class LivenessTests(unittest.TestCase):
    def test_parse_claims(self):
        good = json.dumps({"ok": True, "runs": [], "shared": []})
        self.assertEqual(preflight.parse_claims(0, good)[1], None)
        for code, text, expect in ((1, good, "exited 1"), (0, "not json", "did not print JSON"),
                                   (0, json.dumps({"ok": False, "error": "no data worktree"}), "ok: false"),
                                   (0, json.dumps({"ok": True}), "no runs or shared"), (0, "[]", "ok: false")):
            data, err = preflight.parse_claims(code, text)
            self.assertIsNone(data)
            self.assertIn(expect, err)

    def test_only_the_list_command_is_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "run_claim.py")
            script.write_text("")
            calls = []

            def fake_run(cmd, **kw):
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"ok": True, "runs": [], "shared": []}))

            with mock.patch.object(preflight.subprocess, "run", fake_run):
                system = preflight.System(tmp, run_claim=str(script))
                data, err = system.claims()
            self.assertIsNone(err)
            claim_calls = [c for c in calls if str(script) in c]
            self.assertEqual(claim_calls, [[sys.executable, str(script), "list"]])

    def test_missing_run_claim_script_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            system = preflight.System(tmp, run_claim=os.path.join(tmp, "nope.py"))
            self.assertEqual(system.claims(), (None, "run_claim.py not found"))

    def test_timeout_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "run_claim.py")
            script.write_text("")
            system = preflight.System(tmp, run_claim=str(script))
            with mock.patch.object(preflight.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)):
                self.assertIsNotNone(system.claims()[1])

    def test_liveness_failure_lists_no_candidates_refuses_apply_and_exits_4(self):
        for apply in (False, True):
            with self.subTest(apply=apply), tempfile.TemporaryDirectory() as tmp:
                s = FakeSystem(tmp, claims_error="run_claim.py list reported ok: false")
                s.node(200, ppid=1, port=3001)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = preflight.main(["check", *(["--apply"] if apply else [])], system=s)
                data = json.loads(out.getvalue())
                self.assertEqual(code, 4)
                self.assertEqual((data["ok"], data["candidates"], data["protected"]), (False, [], []))
                self.assertIn("liveness unavailable", data["summary"])
                self.assertEqual(s.sent, [])
                if apply:
                    self.assertIn("refused", data["applied"][0]["result"])

    def test_main_checkout_comes_from_the_git_common_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = os.path.join(os.path.realpath(tmp), "main")
            wt = os.path.join(os.path.realpath(tmp), "wt")
            git = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
            subprocess.run([*git, "init", "-q", main], check=True)
            subprocess.run([*git, "-C", main, "commit", "-q", "--allow-empty", "-m", "x"], check=True)
            subprocess.run([*git, "-C", main, "worktree", "add", "-q", wt, "-b", "side"], check=True)
            self.assertEqual(preflight.find_main_checkout(wt), main)
            self.assertEqual(preflight.find_main_checkout(main), main)
            self.assertEqual(preflight.find_main_checkout(os.path.join(tmp, "not-a-repo")),
                             os.path.join(tmp, "not-a-repo"))


class CheckIsReadOnlyTests(unittest.TestCase):
    def test_check_sends_no_signal_and_prints_one_json_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = FakeSystem(tmp)
            s.node(200, ppid=1, port=3001)
            with mock.patch.object(preflight.os, "kill") as k, mock.patch.object(preflight.os, "killpg") as kg:
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = preflight.main(["check"], system=s)
            data = json.loads(out.getvalue())
            self.assertEqual(code, 0)
            self.assertEqual(s.sent, [])
            k.assert_not_called()
            kg.assert_not_called()
            self.assertEqual([c["pgid"] for c in data["candidates"]], [200])
            self.assertNotIn("applied", data)
            self.assertIn("candidates 1 group(s)", data["summary"])

    def test_the_script_never_reads_process_environment_files(self):
        text = (HERE / "preflight.py").read_text()
        self.assertNotIn("/environ", text)
        self.assertNotIn('"environ"', text)

    def test_bad_arguments_exit_2(self):
        for argv in ([], ["check", "--grace", "-1"], ["check", "--min-age", "x"], ["stop"]):
            with self.subTest(argv=argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exc:
                    preflight.parse_args(argv)
                self.assertEqual(exc.exception.code, 2)


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.s = FakeSystem(self._tmp.name)

    def apply(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = preflight.main(["check", "--apply", *extra], system=self.s)
        return code, json.loads(out.getvalue())

    def server_group(self, leader=300, port=3001):
        self.s.add(leader, 1, leader, "npm run dev", ["npm run dev"], cwd=self.s.ora + "/code")
        self.s.add(leader + 1, leader, leader, "sh", ["sh", "-c", "next dev"], cwd=self.s.ora + "/code")
        self.s.node(leader + 2, pgid=leader, ppid=leader + 1, port=port)

    def test_term_to_the_group_is_enough_when_it_exits(self):
        self.server_group()
        self.s.dies_on_term = {300, 301, 302}
        code, data = self.apply()
        self.assertEqual(code, 0)
        self.assertEqual(self.s.sent, [("killpg", 300, TERM)])
        self.assertEqual(data["applied"][0]["result"], "stopped")
        self.assertEqual(data["applied"][0]["survivors"], [])
        self.assertEqual([p.pid for p in self.s.table if p.pgid == 300], [])

    def test_survivors_get_kill_after_the_grace_period(self):
        self.server_group()
        code, data = self.apply("--grace", "4")
        self.assertEqual(self.s.sent, [("killpg", 300, TERM), ("killpg", 300, KILL)])
        self.assertGreaterEqual(self.s.t, 4)
        self.assertEqual(data["applied"][0]["result"], "stopped")

    def test_kill_is_not_sent_when_term_worked_for_all(self):
        self.server_group()
        self.s.dies_on_term = {300, 301, 302}
        self.apply()
        self.assertNotIn(KILL, [sig for _, _, sig in self.s.sent])

    def test_only_survivors_are_reported_when_kill_fails(self):
        self.server_group()
        self.s.dies_on_kill = False
        _, data = self.apply("--grace", "1")
        self.assertEqual(data["applied"][0]["result"], "still running")
        self.assertEqual(data["applied"][0]["survivors"], [300, 301, 302])

    def test_group_with_a_foreign_member_gets_per_pid_signals_for_candidates_only(self):
        self.server_group()
        self.s.add(399, 2, 300, "less", ["less", "notes.txt"], cwd=self.s.tmp)  # in the group, not ours
        self.s.dies_on_term = {300, 301, 302}
        _, data = self.apply()
        self.assertEqual(data["candidates"][0]["signal"], "pids")
        self.assertNotIn("killpg", [kind for kind, _, _ in self.s.sent])
        self.assertNotIn(399, [pid for _, pid, _ in self.s.sent])
        self.assertTrue(all(kind == "kill" for kind, _, _ in self.s.sent))

    def test_a_process_that_changed_since_the_scan_is_skipped(self):
        self.server_group()
        self.s.start_override = {302: 12345}  # the pid now belongs to another process
        _, data = self.apply()
        self.assertEqual(self.s.sent, [])
        self.assertEqual(data["applied"][0]["result"], "skipped: a process changed since the scan")

    def test_a_new_member_in_the_group_before_the_signal_switches_to_per_pid(self):
        self.server_group()
        res = scan(self.s)
        cand = res["candidates"][0]
        self.assertEqual(cand["signal"], "group")
        self.s.add(399, 2, 300, "less", ["less"], cwd=self.s.tmp)
        own = preflight.own_tree(self.s, {p.pid: p for p in self.s.procs()})
        self.s.dies_on_term = {300, 301, 302}
        preflight.act(self.s, cand, own, 1)
        self.assertNotIn("killpg", [kind for kind, _, _ in self.s.sent])
        self.assertNotIn(399, [pid for _, pid, _ in self.s.sent])

    def test_protected_groups_are_never_signaled(self):
        """Live OND-84-style Chrome (PPID 1, live claim) and a review-held server survive --apply."""
        profile = os.path.join(self.s.tmp, "bcdp", "profiles", "ond-84")
        self.s.add(3743847, 1, 3743847, "chrome", ["/opt/chrome/chrome", f"--user-data-dir={profile}"], cwd="/",
                   port=9340)
        self.s.add(500, 1, 500, "npm run dev", ["npm run dev"], cwd=self.s.ora + "/.worktrees/OND-84/code")
        self.s.node(505, pgid=500, ppid=500, cwd=self.s.ora + "/.worktrees/OND-84/code", port=3000)
        self.s.hold("OND-84", "05-verify", pid=500, port=3000, listenerPid=505,
                    appRoot=self.s.ora + "/.worktrees/OND-84/code")
        claims(self.s, shared=[port_claim(9340, "cdp")])
        self.server_group(leader=300, port=3001)  # the one real candidate
        code, data = self.apply()
        self.assertEqual([c["pgid"] for c in data["candidates"]], [300])
        self.assertEqual({pid for _, pid, _ in self.s.sent}, {300})
        self.assertEqual(sorted(g["pgid"] for g in data["protected"]), [500, 3743847])
        self.assertTrue(any(p.pid == 3743847 for p in self.s.table))
        self.assertTrue(any(p.pid == 505 for p in self.s.table))

    def test_every_candidate_group_is_handled(self):
        self.server_group(300, 3001)
        self.server_group(400, 3002)
        _, data = self.apply("--grace", "1")
        self.assertEqual([a["pgid"] for a in data["applied"]], [300, 400])
        self.assertEqual([a["result"] for a in data["applied"]], ["stopped", "stopped"])

    def test_nothing_to_stop_applies_nothing(self):
        code, data = self.apply()
        self.assertEqual((code, data["applied"]), (0, []))
        self.assertEqual(self.s.sent, [])

    def test_never_signals_group_0_or_1_or_the_own_group(self):
        own = preflight.own_tree(self.s, {p.pid: p for p in self.s.procs()})
        for pgid in (0, 1, 800):
            self.assertEqual(preflight.send(self.s, TERM, True, pgid, [5], own), [])
        for pid in (0, 1, 900, 800):
            self.assertEqual(preflight.send(self.s, TERM, False, 5, [pid], own), [])
        self.assertEqual(self.s.sent, [])

    def test_liveness_lost_between_scan_and_apply_stops_everything(self):
        self.server_group()
        original = self.s.claims
        calls = []

        def flaky():
            calls.append(1)
            return (None, "run_claim.py list exited 1") if len(calls) > 1 else original()

        self.s.claims = flaky
        _, data = self.apply()
        self.assertEqual(self.s.sent, [])
        self.assertIn("refused", data["applied"][0]["result"])


class HealthTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.s = FakeSystem(self._tmp.name)

    def test_healthy_machine_has_no_warnings(self):
        health = preflight.read_health(self.s)
        self.assertEqual(health["warnings"], [])
        self.assertEqual((health["cpus"], health["memAvailableGB"], health["swapUsedPct"]), (8, 7.6, 0))

    def test_each_threshold(self):
        self.s.load = 4.1  # above half of 8 CPUs
        self.assertEqual(len(preflight.read_health(self.s)["warnings"]), 1)
        self.s.load = 4.0
        self.assertEqual(preflight.read_health(self.s)["warnings"], [])
        self.s.mem = FakeSystem.meminfo_text(2 * 1048576 - 1, 0, 0)
        self.assertIn("memory", preflight.read_health(self.s)["warnings"][0])
        self.s.mem = FakeSystem.meminfo_text(2 * 1048576, 0, 0)
        self.assertEqual(preflight.read_health(self.s)["warnings"], [])
        self.s.mem = FakeSystem.meminfo_text(8000000, 4000000, 1900000)  # 52.5% used
        self.assertIn("swap 52% used", preflight.read_health(self.s)["warnings"][0])
        self.s.mem = FakeSystem.meminfo_text(8000000, 4000000, 2000000)  # exactly 50%
        self.assertEqual(preflight.read_health(self.s)["warnings"], [])

    def test_top_has_pid_cpu_and_name_only(self):
        self.s.topout = "".join(f" {i} {90 - i}.0 proc{i}\n" for i in range(1, 9))
        top = preflight.read_health(self.s)["top"]
        self.assertEqual(len(top), 5)
        self.assertEqual(top[0], {"pid": 1, "cpu": "89.0", "comm": "proc1"})

    def test_summary_shows_warnings(self):
        self.s.load = 20
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            preflight.main(["check"], system=self.s)
        self.assertIn("WARN: load 20.0", json.loads(out.getvalue())["summary"])


class RedactionTests(unittest.TestCase):
    def test_long_tokens_secret_flags_and_url_credentials_are_hidden(self):
        token = "eyJhbGciOiJIUzI1NiJ9" + "A1b2C3" * 8
        argv = ["node", "app.js", f"--header=Authorization:{token}", "--token=abc", "--password", "hunter2",
                "API_KEY=xyz", "NODE_ENV=development", "https://user:pw123@host.example/x", token]
        shown = preflight.redact_cmd(argv, limit=1000)
        for secret in (token, "abc", "hunter2", "xyz", "pw123"):
            self.assertNotIn(secret, shown)
        self.assertIn("NODE_ENV=development", shown)
        self.assertIn("--token=<redacted>", shown)
        self.assertIn("--password <redacted>", shown)

    def test_control_characters_and_length(self):
        shown = preflight.redact_cmd(["node", "a\nb\x1b[31mc"] + ["x"] * 300)
        self.assertNotIn("\n", shown)
        self.assertNotIn("\x1b", shown)
        self.assertLessEqual(len(shown), 160)

    def test_output_never_carries_a_token_from_a_command_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = FakeSystem(tmp)
            token = "Zq9" * 20
            s.node(200, ppid=1, port=3001, argv=["node", "server.js", f"--session={token}", f"--api-key={token}"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                preflight.main(["check"], system=s)
            self.assertNotIn(token, out.getvalue())


class ProcReadingTests(unittest.TestCase):
    def test_parse_stat_with_spaces_and_parentheses_in_comm(self):
        text = "1234 (node (x) y) S 1 1234 1200 34816 1234 4194560 " + " ".join(["0"] * 12) + " 987654 0 0\n"
        st = preflight.parse_stat(text)
        self.assertEqual((st["pid"], st["comm"], st["state"], st["ppid"], st["pgid"], st["sid"], st["tty"]),
                         (1234, "node (x) y", "S", 1, 1234, 1200, 34816))
        self.assertEqual(st["start"], 987654)

    def test_read_procs_from_a_fake_proc_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "proc")
            root.mkdir()
            (root / "uptime").write_text("2000.50 100.0\n")
            work = Path(tmp, "work")
            work.mkdir()
            for pid, cmd in ((10, b"node\0server.js\0"), (11, b"")):
                folder = root / str(pid)
                folder.mkdir()
                tail = " ".join(["0"] * 12) + " 100000 0"
                (folder / "stat").write_text(f"{pid} (node) S 1 {pid} {pid} 0 -1 0 {tail}\n")
                (folder / "cmdline").write_bytes(cmd)
                os.symlink(work, folder / "cwd")
            (root / "self").mkdir()
            (root / "12").mkdir()  # no stat: skipped
            by_pid = {p.pid: p for p in preflight.read_procs(str(root))}
            self.assertEqual(sorted(by_pid), [10, 11])
            self.assertEqual(by_pid[10].argv, ["node", "server.js"])
            self.assertEqual(by_pid[10].cwd, str(work))
            self.assertEqual(by_pid[11].argv, [])
            self.assertAlmostEqual(by_pid[10].age_s, 2000.5 - 1000.0, delta=1)

    def test_read_procs_sees_this_process(self):
        mine = {p.pid: p for p in preflight.read_procs()}[os.getpid()]
        self.assertEqual(mine.ppid, os.getppid())
        self.assertEqual(mine.pgid, os.getpgid(0))
        self.assertTrue(any("python" in a or "unittest" in a or "test_preflight" in a for a in mine.argv))

    def test_parse_ss(self):
        text = ('LISTEN 0 511 *:3000 *:* users:(("next-server (v1",pid=3598269,fd=21))\n'
                'LISTEN 0 511 [::]:3004 [::]:* users:(("next-server (v1",pid=3765596,fd=21))\n'
                'LISTEN 0 4096 127.0.0.1:9340 0.0.0.0:* users:(("chrome",pid=7,fd=3),("chrome",pid=8,fd=3))\n'
                'LISTEN 0 128 0.0.0.0:22 0.0.0.0:*\n')
        self.assertEqual(preflight.parse_ss(text), {3598269: [3000], 3765596: [3004], 7: [9340], 8: [9340]})


if __name__ == "__main__":
    unittest.main()
