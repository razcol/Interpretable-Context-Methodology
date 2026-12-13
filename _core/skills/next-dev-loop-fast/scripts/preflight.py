#!/usr/bin/env python3
"""Pre-flight for the local dev loop: machine health, stale dev servers and orphaned browsers.

Usage:
  preflight.py check [--apply] [--grace 10] [--min-age 600] [--root <dir>]... [--run-claim <path>]

check    read-only. Prints one JSON object: health (load, memory, swap, top CPU processes), protected groups,
         candidates (stale processes), staleClaims and a one-line summary.
--apply  stops the candidates and nothing else: TERM to the process group, wait --grace seconds, then KILL.
         It scans again right before acting, and it is refused when liveness is unavailable.

Liveness comes only from `run_claim.py list` of the main ai-system checkout (--run-claim overrides the path). A process
is never stale when a live port claim, a live target claim, a ticket-execution review hold, a controlling terminal or
this script's own process tree covers it, whatever its PPID. Only node, npm, next and browser-cdp Chrome processes
under the projects' paths (repos.md "Root" column, sibling folders, --root) and browser-cdp's paths are considered.
Stale claims are listed and left to run_claim.py. Rules: references/stale-process-rules.md.

Reads /proc (stat, cmdline and the cwd link only, never a process's environment), `ss`, `ps` and `run_claim.py list`; sends signals only with --apply.
Exit codes: 0 ok, 2 bad arguments, 4 liveness unavailable (fail closed: no candidates, --apply refused).
Python 3 standard library only.
"""

import argparse
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

DEV_PORTS = range(3000, 3050)  # run_claim.py dev range
CDP_PORTS = range(9340, 9400)  # run_claim.py cdp range
WS = "ticket-execution"
TOKENISH = re.compile(r"[A-Za-z0-9+/_=-]{32,}")  # the same rule as dev_server.py tail()
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
SECRET_NAME = re.compile(r"token|secret|passw|api[-_]?key|auth|bearer|cookie|credential|jwt", re.IGNORECASE)
CREDENTIALS_IN_URL = re.compile(r"(?<=://)[^/\s@]+:[^/\s@]*@")
ASSIGN = re.compile(r"^(-{0,2}[A-Za-z_][\w.-]*)=(.*)$", re.DOTALL)
KIND_NAMES = {"node", "npm", "npx", "next"}
SHELLS = {"sh", "bash", "dash"}


@dataclass
class Proc:
    pid: int
    ppid: int
    pgid: int
    sid: int
    tty: int
    start: int  # field 22 of /proc/<pid>/stat (clock ticks since boot): with the pid it names one process
    age_s: float
    state: str
    comm: str
    argv: list = field(default_factory=list)
    cwd: str = ""


# ---------- reading the machine ----------

def parse_stat(text):
    """Fields of /proc/<pid>/stat. comm may hold spaces and parentheses, so split at the last ')'."""
    left, right = text.index("("), text.rindex(")")
    rest = text[right + 2:].split()
    return {"pid": int(text[:left]), "comm": text[left + 1:right], "state": rest[0], "ppid": int(rest[1]),
            "pgid": int(rest[2]), "sid": int(rest[3]), "tty": int(rest[4]), "start": int(rest[19])}


def read_procs(proc_root="/proc"):
    """Every readable process. Reads stat, cmdline and the cwd link only."""
    try:
        uptime = float(Path(proc_root, "uptime").read_text().split()[0])
    except (OSError, ValueError, IndexError):
        uptime = 0.0
    try:
        clk = os.sysconf("SC_CLK_TCK")
    except (ValueError, OSError):
        clk = 100
    procs = []
    for name in os.listdir(proc_root):
        if not name.isdigit():
            continue
        base = Path(proc_root, name)
        try:
            st = parse_stat((base / "stat").read_text(errors="replace"))
            raw = (base / "cmdline").read_bytes()
        except (OSError, ValueError, IndexError):
            continue
        try:
            cwd = os.readlink(base / "cwd")
        except OSError:
            cwd = ""
        if cwd.endswith(" (deleted)"):
            cwd = cwd[:-len(" (deleted)")]
        argv = [a.decode(errors="replace") for a in raw.split(b"\0") if a]
        procs.append(Proc(pid=st["pid"], ppid=st["ppid"], pgid=st["pgid"], sid=st["sid"], tty=st["tty"],
                          start=st["start"], age_s=max(0.0, uptime - st["start"] / clk), state=st["state"],
                          comm=st["comm"], argv=argv, cwd=cwd))
    return procs


def parse_ss(text):
    """`ss -ltnpH` output to {pid: [ports]}."""
    found = {}
    for line in text.splitlines():
        cols = line.split()
        if len(cols) < 4:
            continue
        port = cols[3].rsplit(":", 1)[-1]
        if not port.isdigit():
            continue
        for pid in re.findall(r"pid=(\d+)", line):
            found.setdefault(int(pid), set()).add(int(port))
    return {pid: sorted(ports) for pid, ports in found.items()}


def find_main_checkout(here):
    """The main ai-system checkout: the parent of the git common dir. From the main checkout that is itself."""
    try:
        res = subprocess.run(["git", "-C", str(here), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             capture_output=True, text=True, timeout=10)
        common = res.stdout.strip()
        if res.returncode == 0 and os.path.basename(common) == ".git":
            return os.path.dirname(common)
    except (OSError, subprocess.SubprocessError):
        pass
    return str(here)


class System:
    """Everything that touches the machine. Tests replace it with a fake."""

    def __init__(self, checkout, run_claim=None):
        self.checkout = str(checkout)
        self.main = find_main_checkout(checkout)
        self.run_claim = run_claim or os.path.join(self.main, "_core", "data-root", "run_claim.py")

    def procs(self):
        return read_procs()

    def listeners(self):
        try:
            res = subprocess.run(["ss", "-ltnpH"], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return {}
        return parse_ss(res.stdout)

    def claims(self):
        """(parsed `run_claim.py list` output, error text). Only the `list` command is ever run."""
        if not os.path.isfile(self.run_claim):
            return None, "run_claim.py not found"
        try:
            res = subprocess.run([sys.executable, self.run_claim, "list"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None, "run_claim.py list could not run"
        return parse_claims(res.returncode, res.stdout)

    def loadavg(self):
        return os.getloadavg()[0]

    def cpus(self):
        return os.cpu_count() or 1

    def meminfo(self):
        try:
            return Path("/proc/meminfo").read_text()
        except OSError:
            return ""

    def top(self):
        try:
            res = subprocess.run(["ps", "-eo", "pid=,pcpu=,comm=", "--sort=-pcpu"], capture_output=True, text=True,
                                 timeout=10)
        except (OSError, subprocess.SubprocessError):
            return ""
        return res.stdout

    def home(self):
        return os.path.realpath(os.path.expanduser("~"))

    def bcdp_home(self):
        return os.environ.get("BCDP_HOME") or os.path.join(self.home(), ".cache", "browser-cdp")

    def self_pid(self):
        return os.getpid()

    def proc_state(self, pid):
        """(start, state) of a pid now, or None when it is gone."""
        try:
            st = parse_stat(Path("/proc", str(pid), "stat").read_text(errors="replace"))
        except (OSError, ValueError, IndexError):
            return None
        return st["start"], st["state"]

    def kill(self, pid, sig):
        os.kill(pid, sig)

    def killpg(self, pgid, sig):
        os.killpg(pgid, sig)

    def sleep(self, seconds):
        time.sleep(seconds)

    def now(self):
        return time.monotonic()


def parse_claims(returncode, stdout):
    if returncode != 0:
        return None, f"run_claim.py list exited {returncode}"
    try:
        data = json.loads(stdout)
    except ValueError:
        return None, "run_claim.py list did not print JSON"
    if not isinstance(data, dict) or data.get("ok") is not True:
        return None, "run_claim.py list reported ok: false"
    if not isinstance(data.get("runs"), list) or not isinstance(data.get("shared"), list):
        return None, "run_claim.py list output has no runs or shared list"
    return data, None


# ---------- health ----------

def read_health(system):
    load1, cpus = system.loadavg(), system.cpus()
    info = {}
    for line in system.meminfo().splitlines():
        parts = line.replace(":", " ").split()
        if len(parts) >= 2 and parts[1].isdigit():
            info[parts[0]] = int(parts[1])
    avail_kb = info.get("MemAvailable", 0)
    avail_gb = round(avail_kb / 1048576, 1)
    swap_total, swap_free = info.get("SwapTotal", 0), info.get("SwapFree", 0)
    swap_pct = round(100 * (swap_total - swap_free) / swap_total) if swap_total else 0
    warnings = []
    if load1 > cpus / 2:
        warnings.append(f"load {load1:.1f} is above half of {cpus} CPUs")
    if "MemAvailable" in info and avail_kb < 2 * 1048576:
        warnings.append(f"only {avail_gb} GB of memory available")
    if swap_pct > 50:
        warnings.append(f"swap {swap_pct}% used")
    top = []
    for line in system.top().splitlines()[:5]:
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit():
            top.append({"pid": int(parts[0]), "cpu": parts[1], "comm": CONTROL.sub("?", parts[2])[:30]})
    return {"load1": round(load1, 2), "cpus": cpus, "memAvailableGB": avail_gb, "swapUsedPct": swap_pct,
            "warnings": warnings, "top": top}


# ---------- scope ----------

def under(path, base):
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


def project_roots(data_root, extra, system, ai_paths):
    """Allowed project roots: the repos.md Root column plus --root. A root that is not an existing absolute
    directory, is / or the home folder, or equals, contains or is inside an ai-system checkout is dropped."""
    found = []
    repos = Path(data_root or "/nonexistent", "workspaces", WS, "repos.md")
    try:
        lines = repos.read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    col = None
    for line in lines:
        if not line.strip().startswith("|"):
            col = None
            continue
        cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
        if "Root" in cells:
            col = cells.index("Root")
        elif col is not None and col < len(cells) and cells[col].startswith("/"):
            found.append(cells[col])
    found += [os.path.expanduser(r) for r in extra]
    home = system.home()
    roots = []
    for root in found:
        if not os.path.isabs(root) or not os.path.isdir(root):
            continue
        real = os.path.realpath(root)
        if real in ("/", home) or any(under(real, a) or under(a, real) for a in ai_paths):
            continue
        if real not in roots:
            roots.append(real)
    return roots


def under_root(cwd, root):
    """cwd is the root, inside it, a sibling `<root>-*` folder or inside `<root>.worktrees/`."""
    return under(cwd, root) or cwd.startswith(root + "-") or cwd.startswith(root + ".worktrees" + os.sep)


def kind_of(proc):
    if not proc.argv:
        return None
    first = proc.argv[0].split()[0] if proc.argv[0].split() else ""
    name = os.path.basename(first).lower()
    comm = proc.comm.split()[0].lower() if proc.comm.split() else ""
    if name in KIND_NAMES or name.startswith("next-") or comm in KIND_NAMES or comm.startswith("next-"):
        return "node"
    if name in SHELLS and re.search(r"\bnext\b", " ".join(proc.argv[1:])):
        return "node"
    if "chrom" in name:
        return "chrome"
    return None


def cdp_scope(proc, profiles, cdp_dirs):
    """browser-cdp's own paths: a Chrome profile under BCDP_HOME/profiles or a script under browser-cdp."""
    for arg in proc.argv:
        if arg.startswith("--user-data-dir="):
            if under(os.path.realpath(arg.split("=", 1)[1]), profiles):
                return True
        elif any(arg.startswith(d + os.sep) for d in cdp_dirs):
            return True
    return False


class Context:
    """Everything a scan needs besides the process table."""

    def __init__(self, system, opts, claims):
        self.system = system
        self.opts = opts
        self.claims = claims
        self.data_root = claims.get("dataRoot")
        checkouts = {os.path.realpath(system.main), os.path.realpath(system.checkout)}
        self.ai_paths = sorted(checkouts | {c + ".worktrees" for c in checkouts})
        self.roots = project_roots(self.data_root, opts.roots, system, self.ai_paths)
        self.profiles = os.path.join(os.path.realpath(system.bcdp_home()), "profiles")
        self.cdp_dirs = sorted({os.path.join(c, "_core", "skills", "browser-cdp") for c in checkouts})
        self.live_ports, self.live_targets = live_claims(claims)
        self.holds = review_holds(self.data_root)

    def in_ai_system(self, path):
        return any(under(path, a) for a in self.ai_paths)

    def in_scope(self, proc):
        kind = kind_of(proc)
        if kind is None:
            return False
        if cdp_scope(proc, self.profiles, self.cdp_dirs):
            return True
        if kind == "chrome" or not proc.cwd:
            return False
        cwd = os.path.realpath(proc.cwd)
        return not self.in_ai_system(cwd) and any(under_root(cwd, r) for r in self.roots)


def claim_protects(entry):
    """True for a live claim, or an age-stale claim whose owner PID is still alive."""
    if not isinstance(entry, dict):
        return False
    return entry.get("state") == "live" or (entry.get("pidAlive") is True and entry.get("ageOnly") is True)


def live_claims(claims):
    """({port: kind} of protected port claims, [work tree paths] of protected target claims)."""
    ports, targets = {}, []
    for run in claims.get("runs", []):
        if claim_protects(run):
            for kind, port in (run.get("ports") or {}).items():
                if isinstance(port, int) and not isinstance(port, bool):
                    ports[port] = kind
            for tgt in run.get("targets") or []:
                if isinstance(tgt, dict) and isinstance(tgt.get("path"), str):
                    targets.append(os.path.realpath(tgt["path"]))
    for item in claims.get("shared", []):
        if not claim_protects(item):
            continue
        if item.get("type") == "port" and isinstance(item.get("port"), int):
            ports[item["port"]] = item.get("kind") or "dev"
        elif item.get("type") == "target" and isinstance(item.get("path"), str):
            targets.append(os.path.realpath(item["path"]))
    return ports, sorted(set(targets))


def review_holds(data_root):
    """Dev servers a ticket-execution run keeps for review: valid dev-server.json records (file, record)."""
    if not data_root:
        return []
    holds = []
    pattern = os.path.join(glob.escape(str(data_root)), "workspaces", WS, "runs", "*", "*", "dev-server.json")
    for file in sorted(glob.glob(pattern)):
        try:
            rec = json.loads(Path(file).read_text())
        except (OSError, ValueError):
            continue
        ints = all(isinstance(rec.get(k), int) and not isinstance(rec.get(k), bool) for k in ("pid", "port")) \
            if isinstance(rec, dict) else False
        if ints and rec.get("startedBy") == WS and isinstance(rec.get("appRoot"), str) \
                and os.path.isabs(rec["appRoot"]):
            holds.append((file, rec))
    return holds


# ---------- scan ----------

def own_tree(system, by_pid):
    """Process groups and sessions of this process and its ancestors."""
    pgids, sids, pid, seen = set(), set(), system.self_pid(), set()
    while pid in by_pid and pid not in seen and pid > 1:
        seen.add(pid)
        proc = by_pid[pid]
        pgids.add(proc.pgid)
        sids.add(proc.sid)
        pid = proc.ppid
    return seen, pgids, sids


def protect_reason(proc, ports, ctx, own):
    """Why this process must not be stopped, or None. PPID is never a reason to override any of these."""
    seen, pgids, sids = own
    if proc.pid in seen or proc.pgid in pgids or proc.sid in sids:
        return "own process tree"
    for port in ports:
        if port in ctx.live_ports:
            return f"live port claim {ctx.live_ports[port]} {port}"
    cwd = os.path.realpath(proc.cwd) if proc.cwd else ""
    for target in ctx.live_targets:
        if cwd and under(cwd, target):
            return f"live target claim {target}"
    for file, rec in ctx.holds:
        if rec["port"] in ports and cwd and under(cwd, os.path.realpath(rec["appRoot"])) \
                and (proc.pgid == rec["pid"] or proc.pid in (rec["pid"], rec.get("listenerPid"))):
            return f"review hold {file}"
    if proc.tty:
        return "controlling terminal"
    return None


def redact_cmd(argv, limit=160):
    """The command line for output: secret-looking values and long token-like runs hidden, control characters removed."""
    shown, hide_next = [], False
    for arg in argv:
        if hide_next:
            shown.append("<redacted>")
            hide_next = False
            continue
        m = ASSIGN.match(arg)
        if m and SECRET_NAME.search(m.group(1)):
            shown.append(m.group(1) + "=<redacted>")
        elif arg.startswith("-") and "=" not in arg and SECRET_NAME.search(arg):
            shown.append(arg)
            hide_next = True
        else:
            shown.append(arg)
    text = CREDENTIALS_IN_URL.sub("<redacted>@", CONTROL.sub("?", " ".join(shown)))
    return TOKENISH.sub("<redacted>", text)[:limit]


def describe(proc, ports):
    return {"pid": proc.pid, "ppid": proc.ppid, "comm": CONTROL.sub("?", proc.comm)[:30], "cwd": CONTROL.sub("?", proc.cwd),
            "ports": ports, "ageS": int(proc.age_s), "cmd": redact_cmd(proc.argv)}


def candidate_reason(proc, ports, min_age):
    if proc.age_s < min_age:
        return None
    reasons = []
    for port in ports:
        if port in DEV_PORTS:
            reasons.append(f"unclaimed dev port {port}")
        elif port in CDP_PORTS:
            reasons.append(f"unclaimed cdp port {port}")
    if proc.ppid == 1:
        reasons.append("orphan (PPID 1)")
    return "; ".join(reasons) or None


def descends_from(proc, scoped_pids, by_pid, group):
    """True when an ancestor inside the same group is one of the in-scope processes."""
    seen, pid = set(), proc.ppid
    while pid in by_pid and pid not in seen and by_pid[pid].pgid == group:
        if pid in scoped_pids:
            return True
        seen.add(pid)
        pid = by_pid[pid].ppid
    return False


def stale_claims(claims):
    found = []
    for run in claims.get("runs", []):
        if isinstance(run, dict) and run.get("state") == "stale":
            found.append({"kind": "run", "ws": run.get("ws"), "key": run.get("key"), "reason": run.get("reason")})
    for item in claims.get("shared", []):
        if isinstance(item, dict) and item.get("state") == "stale":
            entry = {"kind": item.get("type"), "ws": item.get("ws"), "key": item.get("key")}
            for k in ("port", "path"):
                if k in item:
                    entry[k] = item[k]
            found.append(entry)
    return found


def scan(system, opts):
    """One look at the machine. Returns a dict; `error` is set (and nothing else) when liveness is unavailable."""
    claims, error = system.claims()
    if error:
        return {"error": error}
    ctx = Context(system, opts, claims)
    procs = [p for p in system.procs() if p.state != "Z"]
    by_pid = {p.pid: p for p in procs}
    listening = system.listeners()
    own = own_tree(system, by_pid)
    groups = {}
    for p in procs:
        groups.setdefault(p.pgid, []).append(p)
    ports_of = {p.pid: listening.get(p.pid, []) for p in procs}

    protected_by = {}
    for p in sorted(procs, key=lambda q: q.pid):
        reason = protect_reason(p, ports_of[p.pid], ctx, own)
        if reason and p.pgid not in protected_by:
            protected_by[p.pgid] = reason

    scoped = {p.pid for p in procs if ctx.in_scope(p)}
    ignored = sum(1 for p in procs if p.argv and p.pid not in scoped)
    protected, candidates = [], []
    for pgid in sorted(groups):
        members = sorted(groups[pgid], key=lambda q: q.pid)
        in_scope = [m for m in members if m.pid in scoped]
        if not in_scope:
            continue
        shown = [describe(m, ports_of[m.pid]) for m in in_scope]
        if pgid in protected_by:
            protected.append({"pgid": pgid, "reason": protected_by[pgid], "processes": shown})
            continue
        picked = [(m, candidate_reason(m, ports_of[m.pid], opts.min_age)) for m in in_scope]
        picked = [(m, r) for m, r in picked if r]
        if not picked:
            continue
        scoped_pids = {m.pid for m in in_scope}
        own_group = pgid in own[1]
        foreign = [m for m in members if m.pid not in scoped_pids and not descends_from(m, scoped_pids, by_pid, pgid)]
        whole = not foreign and pgid not in (0, 1) and not own_group
        reasons = []
        for _, r in picked:
            for part in r.split("; "):
                if part not in reasons:
                    reasons.append(part)
        candidates.append({"pgid": pgid, "reason": "; ".join(reasons), "signal": "group" if whole else "pids",
                           "processes": shown, "_members": members, "_picked": [m for m, _ in picked]})
    return {"claims": claims, "ctx": ctx, "protected": protected, "candidates": candidates, "ignored": ignored,
            "stale": stale_claims(claims)}


# ---------- apply ----------

def unsafe_pid(system, pid, own):
    return pid <= 1 or pid in own[0] or pid == system.self_pid()


def alive(system, proc):
    now = system.proc_state(proc.pid)
    return now is not None and now[0] == proc.start and now[1] != "Z"


def send(system, sig, group, pgid, pids, own):
    """Signal the group or the given pids. Returns the pids a signal went to."""
    sent = []
    if group:
        if pgid in (0, 1) or pgid in own[1]:
            return sent
        try:
            system.killpg(pgid, sig)
            sent = list(pids)
        except (ProcessLookupError, PermissionError):
            pass
        return sent
    for pid in pids:
        if unsafe_pid(system, pid, own):
            continue
        try:
            system.kill(pid, sig)
            sent.append(pid)
        except (ProcessLookupError, PermissionError):
            pass
    return sent


def act(system, cand, own, grace):
    """Stop one candidate group. Start times are checked right before each signal."""
    members = cand["_members"]
    now_in_group = {p.pid for p in system.procs() if p.pgid == cand["pgid"] and p.state != "Z"}
    group = cand["signal"] == "group" and now_in_group <= {p.pid for p in members}
    targets = members if group else cand["_picked"]
    result = {"pgid": cand["pgid"], "signal": cand["signal"], "pids": [p.pid for p in targets]}
    gone = [p for p in targets if system.proc_state(p.pid) is None]
    changed = [p for p in targets if p not in gone and not alive(system, p)]
    if changed:
        result["result"] = "skipped: a process changed since the scan"
        return result
    sent = send(system, signal.SIGTERM, group, cand["pgid"], [p.pid for p in targets], own)
    if not sent:
        result["result"] = "skipped: nothing to signal"
        return result
    result["term"] = sent
    deadline = system.now() + grace
    while system.now() < deadline and any(alive(system, p) for p in targets):
        system.sleep(0.25)
    survivors = [p for p in targets if alive(system, p)]
    if survivors:
        in_group = {p.pid for p in system.procs() if p.pgid == cand["pgid"] and p.state != "Z"}
        known = {p.pid for p in members}
        whole = group and in_group <= known
        result["kill"] = send(system, signal.SIGKILL, whole, cand["pgid"], [p.pid for p in survivors], own)
        system.sleep(0.25)
        survivors = [p for p in survivors if alive(system, p)]
    result["survivors"] = [p.pid for p in survivors]
    result["result"] = "stopped" if not survivors else "still running"
    return result


def apply_candidates(system, opts):
    """Scan again right before acting, then stop one candidate group at a time (a fresh scan before each)."""
    done, results = set(), []
    while True:
        now = scan(system, opts)
        if "error" in now:
            results.append({"result": f"refused: {now['error']}"})
            return results
        own = own_tree(system, {p.pid: p for p in system.procs()})
        todo = [c for c in now["candidates"] if (c["pgid"], tuple(p.pid for p in c["_picked"])) not in done]
        if not todo:
            return results
        cand = todo[0]
        done.add((cand["pgid"], tuple(p.pid for p in cand["_picked"])))
        results.append(act(system, cand, own, opts.grace))


# ---------- output ----------

def clean_group(group):
    return {k: v for k, v in group.items() if not k.startswith("_")}


def summary_line(health, protected, candidates, stale, applied, error):
    if error:
        return f"preflight: liveness unavailable ({error}); no candidates listed, --apply refused"
    text = (f"preflight: load {health['load1']} ({health['cpus']} CPUs), memory {health['memAvailableGB']} GB free, "
            f"swap {health['swapUsedPct']}%; protected {len(protected)} group(s), candidates {len(candidates)} "
            f"group(s), stale claims {len(stale)}")
    if health["warnings"]:
        text += "; WARN: " + "; ".join(health["warnings"])
    if applied is not None:
        stopped = sum(1 for a in applied if a.get("result") == "stopped")
        text += f"; applied: {stopped} of {len(applied)} group(s) stopped"
    return text


def run(system, opts):
    """Returns (exit code, result dict)."""
    health = read_health(system)
    first = scan(system, opts)
    if "error" in first:
        res = {"ok": False, "error": first["error"], "health": health, "protected": [], "candidates": [],
               "ignored": 0, "staleClaims": []}
        if opts.apply:
            res["applied"] = [{"result": "refused: liveness unavailable"}]
        res["summary"] = summary_line(health, [], [], [], None, first["error"])
        return 4, res
    protected = first["protected"]
    candidates = [clean_group(c) for c in first["candidates"]]
    applied = apply_candidates(system, opts) if opts.apply else None
    res = {"ok": True, "summary": summary_line(health, protected, candidates, first["stale"], applied, None),
           "health": health, "protected": protected, "candidates": candidates, "ignored": first["ignored"],
           "staleClaims": first["stale"]}
    if applied is not None:
        res["applied"] = applied
    return 0, res


def parse_args(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    chk = sub.add_parser("check", help="read-only report; --apply stops the listed candidates")
    chk.add_argument("--apply", action="store_true", help="stop the candidates (TERM to the group, wait, then KILL)")
    chk.add_argument("--grace", type=float, default=10.0, help="seconds to wait after TERM (default 10)")
    chk.add_argument("--min-age", dest="min_age", type=float, default=600.0,
                     help="a process younger than this many seconds is never a candidate (default 600)")
    chk.add_argument("--root", dest="roots", action="append", default=[], help="one more project root (repeatable)")
    chk.add_argument("--run-claim", dest="run_claim", help="path of run_claim.py (default: the main checkout's)")
    args = ap.parse_args(argv)
    if args.grace < 0 or args.min_age < 0:
        ap.error("--grace and --min-age must not be negative")
    return args


def main(argv=None, system=None):
    opts = parse_args(argv)
    if system is None:
        system = System(Path(__file__).resolve().parents[4], opts.run_claim)
    code, result = run(system, opts)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
