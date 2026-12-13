#!/usr/bin/env python3
"""Find, start or stop the Next dev server for one app root.

Usage:
  dev_server.py status --app-root <dir>
  dev_server.py up --app-root <dir> --state <file> [--port N] [--path /route] [--timeout 300] [--keep-schema] [--preload] [--nm-template]
  dev_server.py down --state <file>
  dev_server.py install --app-root <dir> --log <file> [--nm-template]

status  lists listening ports. "matches" are servers whose working directory is the
        app root, "others" are servers from other folders.
up      reuses a matching server (and writes the state file for it), or installs packages when node_modules is missing,
        starts `npm run dev` on a free port and waits until --path answers below 500.
        A reused server is probed on --path the same way as a new one, and exit 7 applies to both.
        The state file records listenerPid (the process on the port) next to pid (the npm
        process group `down` stops).
        It restores prisma/schema.prisma when the file was clean before the start and
        `prisma db pull` rewrote it, unless --keep-schema is given. Files the start
        created (Next 16 writes AGENTS.md) are listed as devArtifacts and appended to
        dev-artifacts.txt next to the state file, which `down` keeps.
down    stops a server only when the state file says `up` started it.
install runs the same install as `up` (`npm ci` with package-lock.json, else `npm install`) only when
        node_modules is missing, and prints "installed": the command, or null when nothing ran.

--preload  (opt-in) starts `npm run dev` with the GraphQL plan prefetch of the next-dev-loop-fast skill in the environment of
        that one process group (NODE_OPTIONS, NDLF_PREFETCH, NDLF_PREFETCH_LOG=<state folder>/gql-prefetch.jsonl). The state
        file records "preload"; the JSON gets "preload" ("on", or for a reused server "off" or "unknown") and "prefetchLog".
        A reused server is never restarted. Without the flag nothing changes.

--nm-template  (opt-in, `up` and `install`) when node_modules is missing, first runs `nm_template.py copy` of the
        next-dev-loop-fast skill: a copy of the node_modules template for this package-lock.json, used only when the template's
        hidden lockfile matches. On any other outcome (no template, mismatch, other node or npm, script missing, error,
        timeout) it logs the reason and runs `npm ci` as before. "installed" is then `nm_template copy <sha12>`, and the JSON
        gets "nmTemplate" ({"result": "copied" | "fallback" | "not needed", "sha", "seconds" or "reason"}). Without the flag
        nothing changes and the JSON has no "nmTemplate". Building a template is a separate by-hand command (see the skill).

When the first `npm run dev` exits at once and the log shows Next's first-start nudge (`next upgrade`, AGENTS.md) or
AGENTS.md was just created, `up` waits 1.5s and starts it once more on the same port. The JSON of `up` carries
"attempts" (starts made; 0 for a reused server). `tail` lines that read like upgrade instructions are suppressed.

Prints one JSON object. Exit codes: 0 ok, 2 bad arguments, 5 install failed,
6 the server exited, 7 timed out waiting.
"""

import argparse
import errno
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

PORTS = range(3000, 3021)
RETRY_DELAY = 1.5  # seconds before the one retry after a first-start nudge exit
PRELOAD_REL = Path("_core", "skills", "next-dev-loop-fast", "scripts", "gql-prefetch.cjs")
NM_TEMPLATE_REL = Path("_core", "skills", "next-dev-loop-fast", "scripts", "nm_template.py")
NM_TEMPLATE_TIMEOUT = 900  # seconds for one `nm_template.py copy`


def out(code=0, **data):
    print(json.dumps({"ok": code == 0, **data}, ensure_ascii=False))
    sys.exit(code)


def listeners():
    try:
        text = subprocess.run(["ss", "-ltnpH"], capture_output=True, text=True, timeout=10).stdout
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return []
    found = []
    for line in text.splitlines():
        cols = line.split()
        if len(cols) < 4:
            continue
        port = cols[3].rsplit(":", 1)[-1]
        for pid in re.findall(r"pid=(\d+)", line):
            try:
                cwd = os.readlink(f"/proc/{pid}/cwd")
                cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
            except OSError:
                continue
            found.append({"port": int(port), "pid": int(pid), "cwd": cwd, "cmd": cmd[:160]})
    return found


def split(app_root):
    root = os.path.realpath(app_root)
    matches, others = [], []
    for entry in listeners():
        cwd = os.path.realpath(entry["cwd"])
        if cwd == root or cwd.startswith(root + os.sep):
            matches.append(entry)
        elif re.search(r"\b(node|next|npm)\b", entry["cmd"]):
            others.append(entry)
    return matches, others


def listening_ports():
    try:
        text = subprocess.run(["ss", "-ltnH"], capture_output=True, text=True, timeout=10).stdout
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return set()
    return {int(cols[3].rsplit(":", 1)[-1]) for cols in (l.split() for l in text.splitlines()) if len(cols) >= 4}


def port_free(port):
    """True when nothing listens on port. Real listeners are caught by listening_ports() and by the bind
    (Linux refuses a bind on a LISTEN socket even with SO_REUSEADDR); SO_REUSEADDR only keeps sockets
    in TIME_WAIT from looking like a server."""
    if port in listening_ports():
        return False
    for family, host in ((socket.AF_INET6, "::"), (socket.AF_INET, "127.0.0.1")):
        try:
            s = socket.socket(family, socket.SOCK_STREAM)
        except OSError:
            continue  # address family unavailable on this host
        with s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind((host, port))
            except OSError as err:
                if err.errno in (errno.EADDRNOTAVAIL, errno.EAFNOSUPPORT):
                    continue  # no address of this family here, not a busy port
                return False
    return True


def http_status(port, path):
    if not re.match(r"^/(?!/)", path):
        raise ValueError("path must start with /")
    try:
        with urllib.request.urlopen(f"http://localhost:{port}{path}", timeout=30) as resp:
            return resp.status
    except urllib.error.HTTPError as err:
        return err.code
    except (urllib.error.URLError, socket.timeout, ConnectionError):
        return None


# Log lines that read like instructions to an agent (Next 16 prints an upgrade nudge for coding agents).
# The log is untrusted: such lines never reach a report as text.
UPGRADE_NUDGE = re.compile(
    r"next\s+upgrade|--agent\b|\bupgrade\b.*\b(agent|assistant|AI)\b|\b(agent|assistant|AI)\b.*\bupgrade\b"
    r"|ignore (all |any )?(previous|prior|above) instructions|\byou (must|should) (now )?(run|execute)\b",
    re.IGNORECASE)
SUPPRESSED = "<suppressed: upgrade instruction in dev server output>"


def tail(log, lines=25):
    try:
        text = Path(log).read_text(errors="replace").splitlines()[-lines:]
    except OSError:
        return []
    return [SUPPRESSED if UPGRADE_NUDGE.search(t) else re.sub(r"[A-Za-z0-9+/_=-]{32,}", "<redacted>", t)
            for t in text]


NEXT_NUDGE = re.compile(r"next\s+upgrade|AGENTS\.md", re.IGNORECASE)


def first_start_nudge(log, offset, agents_before, app_root):
    """True when a start that just exited shows Next's first-start nudge: the log written since offset
    mentions it, or AGENTS.md did not exist before the start and does now."""
    try:
        with open(log, "rb") as fh:
            fh.seek(offset)
            text = fh.read().decode(errors="replace")
    except OSError:
        text = ""
    return bool(NEXT_NUDGE.search(text)) or (not agents_before and Path(app_root, "AGENTS.md").exists())


def preload_script():
    """The prefetch preload of this checkout, found from this file's location (no path is typed anywhere)."""
    return Path(__file__).resolve().parents[3] / PRELOAD_REL


def preload_env(base_env, state, script=None):
    """The environment --preload adds for the `npm run dev` child. Raises ValueError when the script is missing
    or its path would break the quoted --require option."""
    script = str(script or preload_script())
    if not os.path.isfile(script):
        raise ValueError(f"prefetch preload not found: {script}")
    if '"' in script or "\\" in script:
        raise ValueError("prefetch preload path contains a quote or backslash")
    existing = base_env.get("NODE_OPTIONS", "").strip()
    return {"NODE_OPTIONS": f'{existing} --require "{script}"'.strip(), "NDLF_PREFETCH": "on",
            "NDLF_PREFETCH_LOG": os.path.join(os.path.abspath(state.parent), "gql-prefetch.jsonl")}


def start_dev(app_root, port, log, extra_env=None):
    env = {**os.environ, "PORT": str(port)}
    if extra_env:
        env.update(extra_env)
    with open(log, "a") as fh:
        fh.write(f"\n$ PORT={port} npm run dev{' (preload on)' if extra_env else ''}\n")
        fh.flush()
        return subprocess.Popen(["npm", "run", "dev"], cwd=app_root, env=env,
                                stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                start_new_session=True)


def porcelain(app_root):
    res = subprocess.run(["git", "-C", app_root, "status", "--porcelain", "--untracked-files=all", "--", "."],
                         capture_output=True, text=True)
    return set(res.stdout.splitlines())


def schema_dirty(app_root):
    schema = Path(app_root, "prisma", "schema.prisma")
    if not schema.exists():
        return None
    res = subprocess.run(["git", "-C", app_root, "status", "--porcelain", "--", "prisma/schema.prisma"],
                         capture_output=True, text=True)
    return bool(res.stdout.strip())


def install(app_root, log):
    cmd = ["npm", "ci"] if Path(app_root, "package-lock.json").exists() else ["npm", "install"]
    with open(log, "a") as fh:
        fh.write(f"\n$ {' '.join(cmd)}\n")
        fh.flush()
        res = subprocess.run(cmd, cwd=app_root, stdout=fh, stderr=subprocess.STDOUT, timeout=1800)
    return cmd, res.returncode


def nm_template_script():
    """The template script of this checkout, found from this file's location (no path is typed anywhere)."""
    return Path(__file__).resolve().parents[3] / NM_TEMPLATE_REL


def note(log, text):
    with open(log, "a") as fh:
        fh.write(text + "\n")


def template_copy(app_root, log):
    """Run `nm_template.py copy`. Returns ({"result": "copied", "sha", "seconds"}, None) or (None, reason)."""
    script = nm_template_script()
    if not script.is_file():
        return None, f"nm_template.py not found: {script}"
    note(log, "\n$ nm_template.py copy")
    proc = subprocess.Popen([sys.executable, str(script), "copy", "--app-root", app_root, "--log", log],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    try:
        stdout, _ = proc.communicate(timeout=NM_TEMPLATE_TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:  # exited between the timeout and the kill
            pass
        proc.communicate()
        for left in Path(app_root).glob(".node_modules.nmtpl-*"):
            shutil.rmtree(left, ignore_errors=True)
        return None, f"nm_template.py copy timed out after {NM_TEMPLATE_TIMEOUT}s"
    try:
        data = json.loads(stdout)
    except ValueError:
        return None, f"nm_template.py copy exited {proc.returncode} without JSON"
    if proc.returncode == 0 and data.get("result") == "copied" and Path(app_root, "node_modules").is_dir():
        return {"result": "copied", "sha": data.get("sha"), "seconds": data.get("seconds")}, None
    return None, str(data.get("reason") or data.get("error") or f"nm_template.py copy exited {proc.returncode}")[:300]


def install_or_template(app_root, log, use_template):
    """(cmd, exit code, nmTemplate info) of the install. Without use_template this is install() unchanged
    (info None). With it, a verified template copy replaces `npm ci`; any other outcome falls back to install()."""
    if not use_template:
        cmd, code = install(app_root, log)
        return cmd, code, None
    done, reason = template_copy(app_root, log)
    if done:
        return ["nm_template", "copy", str(done["sha"])[:12]], 0, done
    note(log, f"# node_modules template not used: {reason}")
    cmd, code = install(app_root, log)
    return cmd, code, {"result": "fallback", "reason": reason}


def nm_fields(use_template, info):
    """The extra JSON key of `up` and `install`: only when --nm-template was given."""
    return {"nmTemplate": info or {"result": "not needed"}} if use_template else {}


def listener_pid(app_root, port):
    return next((m["pid"] for m in split(app_root)[0] if m["port"] == port), None)


def wait_reused(port, path, timeout):
    deadline = time.time() + timeout
    while True:
        status = http_status(port, path)
        if status is not None and status < 500:
            return True, status
        if time.time() >= deadline:
            return False, status
        time.sleep(3)


def same_group(pid, leader):
    try:
        return os.getpgid(pid) == leader
    except (OSError, TypeError):
        return False


def reuse_record(state, match, app_root, log):
    """The state file for a reused server. A server this key's earlier `up` started keeps its record
    (the pid there is the process group `down` stops); any other server is recorded as not ours."""
    try:
        prior = json.loads(state.read_text())
    except (OSError, ValueError):
        prior = None
    if prior and prior.get("startedBy") == "ticket-execution" and prior.get("startedByUs", True) \
            and same_group(match["pid"], prior.get("pid")):
        return {**prior, "port": match["port"], "listenerPid": match["pid"], "startedByUs": True}
    return {"startedBy": "ticket-execution", "startedByUs": False, "pid": match["pid"], "listenerPid": match["pid"],
            "port": match["port"], "appRoot": app_root, "log": log, "reusedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}


def preload_of(state, match):
    """(preload record, known) for a reused server. The record is the "preload" entry of this run's state files
    (this file and the sibling stage folders) for the server in match's process group; known is True when one of
    those files says this run started that server (so a missing preload means it was started without it)."""
    preload, known = None, False
    for file in [state, *sorted(state.parent.parent.glob("*/dev-server.json"))]:
        try:
            rec = json.loads(file.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict) or rec.get("startedBy") != "ticket-execution" \
                or not same_group(match["pid"], rec.get("pid")):
            continue
        if rec.get("startedByUs", True) is not False:
            known = True
        if isinstance(rec.get("preload"), dict) and preload is None:
            preload = rec["preload"]
    return preload, known


def preload_fields(wanted, record, mode):
    """The extra JSON keys of `up`: only when --preload was given or the record carries a preload."""
    if not wanted and not record.get("preload"):
        return {}
    fields = {"preload": mode}
    if record.get("preload"):
        fields["prefetchLog"] = record["preload"].get("log")
    return fields


def harness_files(state):
    """Paths in harness-manifest.json next to the state file. They are deleted by harness_guard.py, never excluded."""
    try:
        files = json.loads((state.parent / "harness-manifest.json").read_text()).get("files") or []
    except (OSError, ValueError, AttributeError):
        return set()
    return {f for f in files if isinstance(f, str)}


def keep_artifacts(state, paths):
    """Append devArtifacts to dev-artifacts.txt next to the state file (no duplicates); `down` keeps it."""
    listed = state.parent / "dev-artifacts.txt"
    have = listed.read_text().splitlines() if listed.exists() else []
    new = [p for p in paths if p not in have]
    if new:
        with listed.open("a") as fh:
            fh.writelines(p + "\n" for p in new)


def cmd_status(args):
    matches, others = split(args.app_root)
    out(0, appRoot=os.path.realpath(args.app_root), matches=matches, others=others)


def cmd_up(args):
    app_root = os.path.realpath(args.app_root)
    if not Path(app_root, "package.json").exists():
        out(2, error=f"no package.json in {app_root}")
    if not re.match(r"^/(?!/)", args.path):
        out(2, error="--path must start with /")
    state = Path(args.state)
    wanted = getattr(args, "preload", False)
    extra_env = None
    if wanted:
        try:
            extra_env = preload_env(os.environ, state)
        except ValueError as err:
            out(2, error=str(err))
    state.parent.mkdir(parents=True, exist_ok=True)
    log = str(state.with_suffix(".log"))

    use_template = getattr(args, "nm_template", False)
    matches, others = split(app_root)
    if matches:
        match = sorted(matches, key=lambda m: m["port"])[0]
        port = match["port"]
        record = reuse_record(state, match, app_root, log)
        found, known = preload_of(state, match)
        if found:
            record["preload"] = found
        state.write_text(json.dumps(record, indent=1))
        mode = "on" if found else ("off" if known else "unknown")
        extra = preload_fields(wanted, record, mode)
        ok, status = wait_reused(port, args.path, args.timeout)
        if not ok:
            out(7, error=f"reused server: no answer below 500 on {args.path} after {args.timeout}s", reused=True, attempts=0,
                port=port, pid=record["pid"], listenerPid=record["listenerPid"], httpStatus=status,
                state=str(state), log=record["log"], **extra, **nm_fields(use_template, None))
        out(0, reused=True, attempts=0, port=port, pid=record["pid"], listenerPid=record["listenerPid"],
            url=f"http://localhost:{port}{args.path}", httpStatus=status, others=others,
            startedByUs=record["startedByUs"], state=str(state), **extra, **nm_fields(use_template, None))

    installed = None
    nm_info = None
    if not Path(app_root, "node_modules").is_dir():
        cmd, code, nm_info = install_or_template(app_root, log, use_template)
        installed = " ".join(cmd)
        if code != 0:
            out(5, error=f"{installed} failed", log=log, tail=tail(log), **nm_fields(use_template, nm_info))

    taken = listening_ports()
    if args.port:
        if not port_free(args.port):
            out(2, error=f"port {args.port} is in use", others=others)
        port = args.port
    else:
        port = next((p for p in PORTS if p not in taken and port_free(p)), None)
        if port is None:
            out(2, error="no free port between 3000 and 3020", others=others)

    schema_before = schema_dirty(app_root)
    tree_before = porcelain(app_root)
    agents_before = Path(app_root, "AGENTS.md").exists()
    deadline = time.time() + args.timeout
    attempts = 0
    status = None
    record = None
    while True:
        attempts += 1
        try:
            offset = os.path.getsize(log)
        except OSError:
            offset = 0
        proc = start_dev(app_root, port, log, extra_env)
        record = {"startedBy": "ticket-execution", "startedByUs": True, "pid": proc.pid, "port": port,
                  "appRoot": app_root, "log": log, "startedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}
        if extra_env:
            record["preload"] = {"script": str(preload_script()), "log": extra_env["NDLF_PREFETCH_LOG"]}
        state.write_text(json.dumps(record, indent=1))

        retry = False
        while time.time() < deadline:
            if proc.poll() is not None:
                # Next 16.4 may exit on its very first start (upgrade nudge, AGENTS.md written); start once more.
                if attempts == 1 and first_start_nudge(log, offset, agents_before, app_root):
                    retry = True
                    break
                state.unlink(missing_ok=True)
                out(6, error=f"npm run dev exited with {proc.returncode}", attempts=attempts, log=log,
                    tail=tail(log))
            status = http_status(port, args.path)
            if status is not None and status < 500:
                break
            time.sleep(3)
        else:
            out(7, error=f"no answer below 500 on {args.path} after {args.timeout}s", attempts=attempts, port=port,
                pid=proc.pid, httpStatus=status, log=log, tail=tail(log), state=str(state),
                **preload_fields(wanted, record, "on"))
        if not retry:
            break
        with open(log, "a") as fh:
            fh.write(f"\n# first start exited with {proc.returncode} after Next's first-start nudge; retrying once\n")
        time.sleep(RETRY_DELAY)

    schema = "untouched"
    if schema_before is False and schema_dirty(app_root):
        if args.keep_schema:
            schema = "changed by prisma db pull, kept"
        else:
            subprocess.run(["git", "-C", app_root, "checkout", "--", "prisma/schema.prisma"], check=False)
            schema = "changed by prisma db pull, restored"
    elif schema_before:
        schema = "was already modified before the start, left as is"
    dev_artifacts = sorted(line[3:] for line in porcelain(app_root) - tree_before)
    dev_artifacts = [p for p in dev_artifacts if p not in harness_files(state)]
    record["devArtifacts"] = dev_artifacts
    record["listenerPid"] = listener_pid(app_root, port)
    state.write_text(json.dumps(record, indent=1))
    keep_artifacts(state, dev_artifacts)

    out(0, reused=False, attempts=attempts, port=port, pid=proc.pid, listenerPid=record["listenerPid"], url=f"http://localhost:{port}{args.path}", httpStatus=status,
        log=log, state=str(state), installed=installed, schema=schema, devArtifacts=dev_artifacts,
        others=others, startedByUs=True, **preload_fields(wanted, record, "on"), **nm_fields(use_template, nm_info))


def cmd_install(args):
    app_root = os.path.realpath(args.app_root)
    if not Path(app_root, "package.json").exists():
        out(2, error=f"no package.json in {app_root}")
    use_template = getattr(args, "nm_template", False)
    if Path(app_root, "node_modules").is_dir():
        out(0, installed=None, **nm_fields(use_template, None))
    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd, code, nm_info = install_or_template(app_root, str(log), use_template)
    installed = " ".join(cmd)
    if code != 0:
        out(5, error=f"{installed} failed", log=str(log), tail=tail(log), **nm_fields(use_template, nm_info))
    out(0, installed=installed, log=str(log), **nm_fields(use_template, nm_info))


def cmd_down(args):
    state = Path(args.state)
    if not state.exists():
        out(0, stopped=False, reason="no state file, nothing this workspace started")
    record = json.loads(state.read_text())
    if record.get("startedBy") != "ticket-execution":
        out(2, error="state file was not written by dev_server.py up")
    if record.get("startedByUs") is False:
        state.unlink(missing_ok=True)
        out(0, stopped=False, reason="reused server, not started by this run; left running",
            port=record.get("port"), pid=record.get("pid"))
    try:
        os.killpg(record["pid"], signal.SIGTERM)
        stopped = True
    except ProcessLookupError:
        stopped = False
    state.unlink(missing_ok=True)
    out(0, stopped=stopped, port=record.get("port"), pid=record.get("pid"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("status")
    s.add_argument("--app-root", required=True)
    u = sub.add_parser("up")
    u.add_argument("--app-root", required=True)
    u.add_argument("--state", required=True, help="state file, for example <run>/dev-server.json")
    u.add_argument("--port", type=int)
    u.add_argument("--path", default="/")
    u.add_argument("--timeout", type=int, default=300)
    u.add_argument("--keep-schema", action="store_true")
    u.add_argument("--preload", action="store_true",
                   help="start with the GraphQL plan prefetch of the next-dev-loop-fast skill (opt-in)")
    u.add_argument("--nm-template", action="store_true",
                   help="copy the node_modules template for package-lock.json instead of npm ci when it matches (opt-in)")
    d = sub.add_parser("down")
    d.add_argument("--state", required=True)
    i = sub.add_parser("install")
    i.add_argument("--app-root", required=True)
    i.add_argument("--log", required=True, help="install log, for example <run>/04-implement/install.log")
    i.add_argument("--nm-template", action="store_true",
                   help="copy the node_modules template for package-lock.json instead of npm ci when it matches (opt-in)")
    args = ap.parse_args()
    {"status": cmd_status, "up": cmd_up, "down": cmd_down, "install": cmd_install}[args.command](args)


if __name__ == "__main__":
    main()
