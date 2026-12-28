# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""State of the bench: the simulated supply, the target's state, approval requests and the action record.

Everything lives in one directory on the bench host, `$CC1_BENCH_STATE` (default `~/.cc1-bench`, mode 0700). The agents
never get it: they reach the bench through the bench MCP server (build plan item 5), which calls bench/cc1.sh. Only the
operator console (bench/console.py) and a scripted scenario change the supply; only a person at the console approves or
refuses a request (CC1-PN §8.1, §8.2; scenario page, section 4).

Target states: `off` (QEMU not running), `known`, `busy` (one action in progress) and `unknown` (an action was interrupted
or failed; only reads and a reconcile at the console until a person has checked it).
"""
import contextlib
import fcntl
import getpass
import json
import os
import pathlib
import secrets
import signal
import socket
import subprocess
import threading
import time
from datetime import datetime, timezone

VOLTAGE_MIN, VOLTAGE_MAX = 11.0, 14.8  # CC1-PN §8.1
# The actions that need the physical gate and a person's approval (CC1-PN §8.1; scenario page, section 3).
PHYSICAL = {"deploy": "Deploy a build", "restart": "Restart vstatd", "replay": "Start the drive replay"}


class GateError(Exception):
    pass


def timeout_s():
    return int(os.environ.get("CC1_APPROVAL_TIMEOUT_S", "300"))


def state_dir():
    d = pathlib.Path(os.environ.get("CC1_BENCH_STATE") or pathlib.Path.home() / ".cc1-bench")
    for sub in ("requests", "decisions", "builds"):
        (d / sub).mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def utc(t=None):
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).isoformat(timespec="milliseconds") \
        .replace("+00:00", "Z")


def who():
    tty = os.ttyname(0) if os.isatty(0) else "no tty"
    return f"{getpass.getuser()}@{socket.gethostname()} ({tty})"


def read_json(path, default=None):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    path = pathlib.Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, indent=1) + "\n")
    os.replace(tmp, path)


def record(event, **fields):
    """Appends one entry to the action record, actions.jsonl. Nothing in the bench rewrites it."""
    line = json.dumps({"at": utc(), "event": event, **fields})
    with open(state_dir() / "actions.jsonl", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(line + "\n")
        f.flush()
        os.fsync(f.fileno())


def records():
    p = state_dir() / "actions.jsonl"
    return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []


_held = threading.local()


def lock_timeout_s():
    return float(os.environ.get("CC1_LOCK_TIMEOUT_S", "60"))


def _flock(fd):
    """flock with a deadline: a holder that died has released it (the kernel drops the lock with its last open file),
    and a live one that keeps it too long is a refusal, not a wait without end."""
    end = time.monotonic() + lock_timeout_s()
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= end:
                raise GateError(f"another bench command has held the state lock for more than {lock_timeout_s():g} s "
                                "(a start, stop or reset of bench/cc1.sh, or an action beginning or ending); "
                                "bench/cc1.sh target shows the target")
            time.sleep(0.05)


def _inherited_lock(path):
    """The descriptor of target.lock that hold() passed to its command, or None. The lock belongs to that open file,
    so flock on it in a child succeeds at once while hold() keeps it."""
    fd = os.environ.get("CC1_STATE_LOCK_FD", "")
    if not fd.isdigit():
        return None
    try:
        a, b = os.fstat(int(fd)), os.stat(path)
    except OSError:
        return None
    return int(fd) if (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino) else None


@contextlib.contextmanager
def locked():
    """The state lock (flock on target.lock), between processes and between threads. Re-entrant within one thread, so
    a read that may write (target()) can be called with the lock held or not, and inherited by the command hold()
    runs. Yields the descriptor."""
    if getattr(_held, "depth", 0):
        _held.depth += 1
        try:
            yield _held.fd
        finally:
            _held.depth -= 1
        return
    path = state_dir() / "target.lock"
    fd = _inherited_lock(path)
    with contextlib.ExitStack() as stack:
        if fd is None:
            fd = stack.enter_context(open(path, "a")).fileno()
        _flock(fd)  # never unlocked explicitly: closing our own file releases it, and an inherited one is hold()'s
        _held.depth, _held.fd = 1, fd
        try:
            yield fd
        finally:
            _held.depth = 0


def holds_lock():
    """True in a command hold() runs (its inherited descriptor holds the state lock)."""
    fd = _inherited_lock(state_dir() / "target.lock")
    if fd is None:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def busy_why(t):
    """Who is doing what on a busy target, and what the bench owner can do about it."""
    rid = t.get("request")
    r, d = request(rid) or {}, decision(rid) or {}
    return (f"{t.get('action')} of {t.get('digest', '')[:12]} is in progress (request {rid}, requested by "
            f"{r.get('requested_by', '?')}, approved by {d.get('by', '?')}, bench/cc1.sh pid {t.get('pid')}). "
            "Wait for it to end (bench/cc1.sh target), or stop that process, which leaves the target unknown "
            "for a reconcile at the operator console")


def hold(argv, brief=False):
    """Runs a bench owner command (cc1.sh start, stop, reset, stop-vstatd) with the state lock held from its check
    to its last state change, so no physical action begins or ends in between. Refused while an action runs; *brief*:
    the refusal names only the action (stop-vstatd, which needs no approval)."""
    with locked() as fd:
        t = target()
        if t["state"] == "busy":
            raise GateError(f"{t.get('action')} of {t.get('digest', '')[:12]} is in progress; try again when it has "
                            "ended (bench/cc1.sh target)" if brief else busy_why(t))
        # The caller's pid is this process: its signals are passed on to the command's process group, which is of its
        # own, so a Ctrl-C (the terminal's group) or a killpg of ours reaches the command once, not also directly.
        # The handlers are in place before the command starts; a signal before it exists is passed on once it does.
        p, early = None, []

        def pass_on(n, _):
            if p is None:
                early.append(n)
                return
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, n)
        sigs = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)  # SIGKILL cannot be passed on
        old = {s: signal.signal(s, pass_on) for s in sigs}
        try:
            p = subprocess.Popen(argv, env={**os.environ, "CC1_STATE_LOCK_FD": str(fd)}, pass_fds=(fd,),
                                 start_new_session=True)
            for n in early:
                pass_on(n, None)
            rc = p.wait()
        finally:
            for s, h in old.items():
                signal.signal(s, h)
        return 128 - rc if rc < 0 else rc


# ---- the simulated supply (CC1-PN §8.1, §8.2) ----

def supply():
    return read_json(state_dir() / "supply.json")


def set_supply(voltage=None, kl15=None, by=None):
    cur = supply() or {}
    if voltage is not None:
        voltage = float(voltage)
        if not 0.0 <= voltage <= 30.0:
            raise GateError("the simulated supply sets 0 to 30 V")
        cur["voltage_v"] = round(voltage, 2)
    if kl15 is not None:
        if kl15 not in ("on", "off"):
            raise GateError("KL15 is on or off")
        cur["kl15"] = kl15
    cur["set_at"], cur["set_by"] = utc(), by or who()
    write_json(state_dir() / "supply.json", cur)
    record("supply", voltage_v=cur.get("voltage_v"), kl15=cur.get("kl15"), by=cur["set_by"])
    return cur


def physical_check(action):
    """The physical gate. Returns (passed, reason)."""
    if action not in PHYSICAL:
        return True, "no physical precondition"
    s = supply()
    if not s or "voltage_v" not in s or "kl15" not in s:
        return False, "the supply has not been set at the operator console"
    v = s["voltage_v"]
    if not VOLTAGE_MIN <= v <= VOLTAGE_MAX:
        return False, f"supply {v:.2f} V is outside {VOLTAGE_MIN} to {VOLTAGE_MAX} V (CC1-PN §8.1)"
    if s["kl15"] != "on":
        return False, f"ignition KL15 is off; {PHYSICAL[action].lower()} needs KL15 on (CC1-PN §8.1)"
    return True, f"supply {v:.2f} V, KL15 on"


# ---- the target ----

def _alive(pid):
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _read_target():
    return read_json(state_dir() / "target.json", {"state": "off", "why": "the emulated CC-1 is not running"})


def _interrupted(t):
    return t.get("state") == "busy" and not _alive(int(t.get("pid", 0)))


def target():
    """The target state. A busy target whose process is gone becomes unknown: decided again under the lock on the
    target read there, so a newer action that began in the meantime keeps its busy."""
    t = _read_target()
    if not _interrupted(t):
        return t
    with locked():
        t = _read_target()
        if _interrupted(t):
            t = {"state": "unknown", "since": utc(),
                 "why": f"{t.get('action')} of {t.get('digest', '')[:12]} was interrupted (request {t.get('request')})"}
            write_json(state_dir() / "target.json", t)
            record("target", state="unknown", why=t["why"])
    return t


def set_target(state, why, **extra):
    write_json(state_dir() / "target.json", {"state": state, "why": why, "since": utc(), **extra})
    record("target", state=state, why=why, **{k: v for k, v in extra.items() if k != "pid"})


def mismatch(why, since=None):
    """The installed build is not the approved one: the target is unknown. Not while an action runs, nor when the
    target changed since *since* (the caller's read of it): a deploy changes the installed build before it records the
    new approval, and reading both over SSH takes seconds. Decided and written under the lock."""
    with locked():
        t = target()
        if t["state"] == "busy":
            raise GateError(f"the target is busy: {t['why']} (one action at a time)")
        if since is not None and t.get("since", "") != since:
            raise GateError(f"the target changed during the check of the installed build ({t['why']}); request it again")
        set_target("unknown", why)


# ---- requests and decisions ----

def new_request(action, digest, detail="", target_since=None):
    """`target_since`: the target state the request is for; begin() refuses it if the target changed meanwhile."""
    t = timeout_s()
    rid = time.strftime("%Y%m%dT%H%M%S") + f"-{action}-{secrets.token_hex(2)}"
    req = {"id": rid, "action": action, "what": PHYSICAL.get(action, action), "digest": digest, "detail": detail,
           "requested_at": utc(), "expires": time.time() + t, "timeout_s": t,
           "requested_by": os.environ.get("CC1_REQUESTER", "bench tools"),
           "target_since": _read_target().get("since", "") if target_since is None else target_since}
    write_json(state_dir() / "requests" / f"{rid}.json", req)
    record("request", **{k: req[k] for k in ("id", "action", "digest", "detail", "timeout_s", "requested_by")})
    return req


def request(rid):
    return read_json(state_dir() / "requests" / f"{rid}.json")


def decision(rid):
    return read_json(state_dir() / "decisions" / f"{rid}.json")


def pending():
    now = time.time()
    out = []
    for p in sorted((state_dir() / "requests").glob("*.json")):
        r = read_json(p)
        if r and not decision(r["id"]):
            r["expired"] = now >= r["expires"]
            out.append(r)
    return out


def decide(rid, verdict, by, reason="", digest_prefix=None):
    r = request(rid)
    if not r:
        raise GateError(f"no request {rid}")
    if decision(rid):
        raise GateError(f"request {rid} has already been decided")
    if verdict == "approved":
        if time.time() >= r["expires"]:
            raise GateError(f"request {rid} has expired")
        if not digest_prefix or len(digest_prefix) < 6 or not r["digest"].startswith(digest_prefix.lower()):
            raise GateError("to approve, type at least the first 6 characters of the digest shown")
    elif verdict != "refused":
        raise GateError("a decision is approved or refused")
    dec = {"id": rid, "verdict": verdict, "action": r["action"], "digest": r["digest"], "by": by, "reason": reason,
           "at": utc()}
    path = state_dir() / "decisions" / f"{rid}.json"
    tmp = path.with_name(f".{rid}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(dec) + "\n")
    try:
        os.link(tmp, path)  # exclusive: a request is decided once
    except FileExistsError:
        raise GateError(f"request {rid} has already been decided")
    finally:
        tmp.unlink(missing_ok=True)
    record("decision", id=rid, verdict=verdict, action=r["action"], digest=r["digest"], by=by, reason=reason)
    return dec


def wait_decision(rid, poll=0.2):
    r = request(rid)
    while True:
        dec = decision(rid)
        if dec:
            return dec
        if time.time() >= r["expires"]:
            try:
                return decide(rid, "refused", "bench (timeout)",
                              f"no answer at the operator console within {r['timeout_s']} s")
            except GateError:
                continue
        time.sleep(poll)


def authorize(action, digest, detail="", since=None):
    """Target state, physical gate, a person's approval for this digest, the physical gate again.
    `since`: the target's `since` when the caller made its own checks (cc1.sh reads the installed build before this).
    Returns the request ID; raises GateError when the action may not run."""
    if action not in PHYSICAL:
        raise GateError(f"{action} is not a physical action")
    t = target()
    if t["state"] != "known":
        raise GateError(f"the target is {t['state']}: {t['why']}. Only reads and a reconcile at the operator console")
    if since is not None and t.get("since", "") != since:
        raise GateError(f"the target changed during the checks of this {action} ({t['why']}); request it again")
    ok, why = physical_check(action)
    record("gate", action=action, digest=digest, stage="before the request", passed=ok, why=why)
    if not ok:
        raise GateError(f"physical gate: {why}")
    req = new_request(action, digest, detail, t.get("since", ""))
    dec = wait_decision(req["id"])
    if dec["verdict"] != "approved":
        raise GateError(f"refused ({dec['by']}): {dec['reason'] or 'no reason given'}")
    if dec["digest"] != digest or dec["action"] != action:
        raise GateError("the approval is not for this action and digest")
    ok, why = physical_check(action)
    record("gate", action=action, digest=digest, stage="after the approval", passed=ok, why=why, id=req["id"])
    if not ok:
        raise GateError(f"physical gate after the approval: {why}")
    return req["id"]


def begin(rid, action, digest, pid):
    """Starts an approved action: one at a time, each approval used once."""
    with locked():
        t = target()
        if t["state"] == "busy":
            raise GateError(f"the target is busy: {t['why']} (one action at a time)")
        if t["state"] != "known":
            raise GateError(f"the target is {t['state']}: {t['why']}")
        r, dec = request(rid), decision(rid)
        if not r or not dec or dec["verdict"] != "approved" or r["action"] != action or r["digest"] != digest \
                or dec["digest"] != digest:
            raise GateError("no approval for this action and digest")
        if r.get("target_since") != t.get("since", ""):  # a start, stop or reconcile while the request waited
            raise GateError(f"the target changed while request {rid} waited for its approval ({t['why']}); "
                            "request it again")
        try:
            os.close(os.open(state_dir() / "decisions" / f"{rid}.used", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            raise GateError(f"the approval {rid} has already been used")
        set_target("busy", f"{action} in progress", action=action, digest=digest, request=rid, pid=pid)


def end(rid, ok, detail=""):
    with locked():
        t = target()
        if t.get("state") != "busy" or t.get("request") != rid:
            record("action", id=rid, result="ok" if ok else "failed", detail=detail,
                   note="the target was not busy with this request")
            return
        record("action", id=rid, action=t["action"], digest=t["digest"], result="ok" if ok else "failed",
               detail=detail)
        set_target("known" if ok else "unknown", ("done: " if ok else "failed: ") + detail,
                   last_request=rid, last_digest=t["digest"])
