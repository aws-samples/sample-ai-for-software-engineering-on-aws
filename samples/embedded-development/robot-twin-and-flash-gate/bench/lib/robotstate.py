# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""State of the robot bench: the simulated robot, the emulated board's target state, the lease, approval requests and
the action record (build plan item 4; scenario page, "Operator console", "Physical gate", section 4).

Everything lives in one directory, `$RB1_BENCH_STATE` (default `~/.rb1-bench`, mode 0700): `robot.json` (the simulated
robot), `target.json`, `board.json` (the running QEMU), `lease.json`, `requests/`, `decisions/`, `backups/` and
`actions.jsonl`. The rules are those of the in-vehicle bench (`in-vehicle-dev-server/bench/lib/benchstate.py`),
written again here rather than shared (scenario page, build plan item 7):

- an approval needs at least the first 6 characters of the digest shown, and is used once; no answer in time is a
  refusal;
- one action at a time;
- an interrupted or failed action leaves the target `unknown`: then only reads and a reconcile at the operator console;
- `actions.jsonl` is only appended to.

Who changes what: the robot's inputs (battery voltage, moving, on its stand, a person present, the motion switch) only
the operator console (bench/console.py) and a scripted scenario, through `set_robot`; turning the motion switch off is
always allowed, and the bench itself turns it off when the controller restarts. What the bench derives (flashing, the
running image's sequence number and confirmation) only the flash gate. The agents' side (bench/gate.py, and build plan
item 6's `robot` server) only reads them. On one machine this is a convention of the code, not a boundary (bench/
README.md, "Trust boundary").
"""
import contextlib
import fcntl
import getpass
import json
import os
import pathlib
import secrets
import socket
import sys
import threading
import time
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "board"))
import board  # noqa: E402

# [RB1-NOTES p.7 §6.4]: 6.6 V is 0 %, 8.4 V is 100 %, linear between.
VOLTAGE_EMPTY, VOLTAGE_FULL = 6.6, 8.4
FLASH_BATTERY_MIN_PCT = 50  # [RB1-NOTES p.7 §6.1]
INPUTS = ("voltage_v", "moving", "on_stand", "person_present", "motion_switch")
# Risk tiers (scenario page, section 4). Observe needs only the lease.
TIERS = {"flash": "persistent write", "move": "test move", "recover": "recovery"}
WHAT = {"flash": "Flash the controller", "move": "Test move", "recover": "Recovery"}
WRITES = ("flash", "recover")  # the actions that write the flash: "flashing", and the motion switch stays off
TIMED_OUT = "bench (timeout)"  # who refuses a request nobody answered in time


class GateError(Exception):
    pass


def timeout_s():
    return float(os.environ.get("RB1_APPROVAL_TIMEOUT_S", "300"))


def lease_s():
    return float(os.environ.get("RB1_LEASE_S", "900"))


def state_dir():
    d = pathlib.Path(os.environ.get("RB1_BENCH_STATE") or pathlib.Path.home() / ".rb1-bench")
    for sub in ("requests", "decisions", "backups"):
        (d / sub).mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def utc(t=None):
    return datetime.fromtimestamp(time.time() if t is None else t, timezone.utc).isoformat(timespec="milliseconds") \
        .replace("+00:00", "Z")


def who():
    tty = os.ttyname(0) if os.isatty(0) else "no tty"
    try:
        user = getpass.getuser()
    except (KeyError, OSError):  # a container user without a passwd entry
        user = f"uid {os.getuid()}"
    return f"{user}@{socket.gethostname()} ({tty})"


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
    """Appends one entry to the action record, actions.jsonl (O_APPEND). Nothing in the bench rewrites it."""
    line = (json.dumps({"at": utc(), "event": event, **fields}) + "\n").encode()
    fd = os.open(state_dir() / "actions.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


def records():
    p = state_dir() / "actions.jsonl"
    return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []


_held = threading.local()


@contextlib.contextmanager
def locked():
    """The state lock (flock on target.lock), between processes and between threads. Re-entrant within one thread, so
    a read that may write (target()) can be called with the lock held or not."""
    if getattr(_held, "depth", 0):
        _held.depth += 1
        try:
            yield
        finally:
            _held.depth -= 1
        return
    with open(state_dir() / "target.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        _held.depth = 1
        try:
            yield
        finally:
            _held.depth = 0


alive = board.pid_alive  # a zombie counts as gone


# ---- the simulated robot ----

def battery_pct(voltage):
    return max(0.0, min(100.0, (voltage - VOLTAGE_EMPTY) / (VOLTAGE_FULL - VOLTAGE_EMPTY) * 100))


def robot():
    """The robot as the bench sees it: the inputs set at the console, the battery percentage, and what the bench
    derives (flashing, the running image)."""
    r = read_json(state_dir() / "robot.json", {})
    out = {k: r.get(k) for k in INPUTS}
    out["motion_switch"] = bool(r.get("motion_switch"))
    out["battery_pct"] = None if r.get("voltage_v") is None else round(battery_pct(r["voltage_v"]), 1)
    out["set_at"], out["set_by"] = r.get("set_at"), r.get("set_by")
    out["flashing"] = writing(target())
    out["image"] = r.get("image")
    return out


def _update_robot(changes, by, event="robot"):
    with locked():
        r = read_json(state_dir() / "robot.json", {})
        r.update(changes)
        r["set_at"], r["set_by"] = utc(), by
        write_json(state_dir() / "robot.json", r)
    record(event, by=by, **changes)


def set_robot(by, voltage_v=None, moving=None, on_stand=None, person_present=None, motion_switch=None):
    """The robot's inputs, from the operator console or a scripted scenario only."""
    changes = {}
    if voltage_v is not None:
        voltage_v = float(voltage_v)
        if not 0.0 <= voltage_v <= 10.0:
            raise GateError("the simulated battery sets 0 to 10 V")
        changes["voltage_v"] = round(voltage_v, 3)
    for name, value in (("moving", moving), ("on_stand", on_stand), ("person_present", person_present),
                        ("motion_switch", motion_switch)):
        if value is not None:
            if not isinstance(value, bool):
                raise GateError(f"{name} is true or false")
            changes[name] = value
    if changes:
        with locked():  # under the lock that starts an action: a flash cannot begin between the check and the write
            if changes.get("motion_switch") and writing(target()):
                raise GateError("the motion switch stays off during a flash or a recovery [RB1-NOTES p.7 §6.2]")
            _update_robot(changes, by)
    return robot()


def writing(t):
    """Whether the target is busy with an action that writes the flash (a flash or a recovery)."""
    return t.get("state") == "busy" and t.get("action") in WRITES


def motion_off(why):
    """The bench turns the motion switch off: after a flash and at every start of the controller
    [RB1-NOTES p.7 §6.2]. Turning it off is always allowed."""
    if read_json(state_dir() / "robot.json", {}).get("motion_switch"):
        _update_robot({"motion_switch": False}, f"bench ({why})")


def set_image(image):
    """The running image, as the flash gate read it from the board: sequence number, build digest, confirmed."""
    _update_robot({"image": image}, "bench (flash gate)", event="image")


# ---- the target: the emulated board ----

def _read_target():
    return read_json(state_dir() / "target.json", {"state": "off", "why": "the emulated board is not running"})


def _interrupted(t):
    return t.get("state") == "busy" and not alive(int(t.get("pid", 0)))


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


def board_process():
    """The running QEMU of the bench ({pid, sock_dir, flash}), or None."""
    b = read_json(state_dir() / "board.json")
    return b if b and alive(int(b.get("pid", 0))) else None


def set_board_process(info):
    p = state_dir() / "board.json"
    if info:
        write_json(p, info)
    else:
        p.unlink(missing_ok=True)


# ---- the lease: one session holds the robot at a time ----

def lease():
    lz = read_json(state_dir() / "lease.json")
    return lz if lz and lz["expires"] > time.time() else None


def acquire_lease(holder):
    with locked():
        cur = lease()
        if cur:
            raise GateError(f"the robot is leased to {cur['holder']} until {utc(cur['expires'])}")
        # id: not secret, it names the lease in its requests (new_request); the token is what proves holding it.
        lz = {"holder": holder, "token": secrets.token_hex(8), "id": secrets.token_hex(4), "acquired": utc(),
              "expires": time.time() + lease_s()}
        write_json(state_dir() / "lease.json", lz)
    record("lease", holder=holder, result="acquired", until=utc(lz["expires"]))
    return lz


def release_lease(token):
    with locked():
        cur = lease()
        if not cur or cur["token"] != token:
            raise GateError("this session does not hold the lease")
        (state_dir() / "lease.json").unlink()
    record("lease", holder=cur["holder"], result="released")


def check_lease(token):
    cur = lease()
    if not cur:
        raise GateError("no session holds the lease; acquire it first")
    if cur["token"] != token:
        raise GateError(f"the robot is leased to {cur['holder']}, not to this session")
    return cur


# ---- requests and decisions ----

def is_open(r):
    """Whether request r can still start an action: the process that asked runs, and the request waits for its answer
    or is approved and its approval not used yet."""
    if requester_gone(r):
        return False
    dec = decision(r["id"])
    if not dec:
        return time.time() < r["expires"]
    return dec["verdict"] == "approved" and not (state_dir() / "decisions" / f"{r['id']}.used").exists()


def new_request(action, digest, detail, lease=None):
    """A request, created exclusively: two in the same second with the same random part get two ids, neither file
    overwritten. `pid` is the process that waits for the decision. With `lease` (a token: the agents' flash and move)
    the lease is checked and the request is its only open one: under the lock, so two at once cannot both pass."""
    t = timeout_s()
    with locked():
        lease_id = None
        if lease is not None:
            cur = check_lease(lease)
            lease_id = cur.get("id") or cur["acquired"]  # a lease.json written before leases had an id
            for p in sorted((state_dir() / "requests").glob("*.json")):
                r = read_json(p)
                if r and r.get("lease") == lease_id and is_open(r):
                    raise GateError(f"this session's request {r['id']} ({r['action']}) is still open: one request of "
                                    "a lease at a time")
        while True:
            rid = time.strftime("%Y%m%dT%H%M%S") + f"-{action}-{secrets.token_hex(2)}"
            req = {"id": rid, "action": action, "tier": TIERS[action], "what": WHAT[action], "digest": digest,
                   "detail": detail, "requested_at": utc(), "expires": time.time() + t, "timeout_s": t,
                   "requested_by": os.environ.get("RB1_REQUESTER", "bench tools"), "pid": os.getpid(),
                   **({"lease": lease_id} if lease_id else {})}
            path = state_dir() / "requests" / f"{rid}.json"
            tmp = path.with_name(f".{rid}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(req, indent=1) + "\n")
            try:
                os.link(tmp, path)
                break
            except FileExistsError:
                continue
            finally:
                tmp.unlink(missing_ok=True)
    record("request", **{k: req[k] for k in ("id", "action", "tier", "digest", "timeout_s", "requested_by")})
    return req


def request(rid):
    return read_json(state_dir() / "requests" / f"{rid}.json")


def decision(rid):
    return read_json(state_dir() / "decisions" / f"{rid}.json")


def requester_gone(r):
    """The process that made the request and waits for its decision has ended: nothing would act on an approval."""
    return "pid" in r and not alive(int(r["pid"]))


def pending():
    now = time.time()
    out = []
    for p in sorted((state_dir() / "requests").glob("*.json")):
        r = read_json(p)
        if r and not decision(r["id"]):
            r["gone"] = requester_gone(r)
            r["expired"] = now >= r["expires"] or r["gone"]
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
        if requester_gone(r):
            raise GateError(f"request {rid}: the process that asked has ended")
        if not digest_prefix or len(digest_prefix) < 6 or not r["digest"].startswith(digest_prefix.lower()):
            raise GateError("to approve, type at least the first 6 characters of the digest shown")
    elif verdict != "refused":
        raise GateError("a decision is approved or refused")
    now = time.time()
    dec = {"id": rid, "verdict": verdict, "action": r["action"], "digest": r["digest"], "by": by, "reason": reason,
           "at": utc(now), "at_s": now}
    path = state_dir() / "decisions" / f"{rid}.json"
    tmp = path.with_name(f".{rid}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(dec) + "\n")
    try:
        os.link(tmp, path)  # exclusive: a request is decided once
    except FileExistsError:
        raise GateError(f"request {rid} has already been decided") from None
    finally:
        tmp.unlink(missing_ok=True)
    record("decision", id=rid, verdict=verdict, action=r["action"], digest=r["digest"], by=by, reason=reason)
    return dec


def wait_decision(rid, poll=0.1):
    r = request(rid)
    while True:
        dec = decision(rid)
        if dec:
            return dec
        if time.time() >= r["expires"]:
            try:
                return decide(rid, "refused", TIMED_OUT,
                              f"no answer at the operator console within {r['timeout_s']:g} s")
            except GateError:
                continue
        time.sleep(poll)


def begin(rid, action, digest, pid, token=None, check=None):
    """Starts an approved action: one at a time, each approval used once, within RB1_APPROVAL_TIMEOUT_S of being
    given. The approval is marked used first, so one that a later check refuses cannot start an action afterwards.
    Under the same lock, at the time of use: the target is off or known, the lease is still this session's (token),
    and check() (the action's own conditions, which raises GateError) still holds."""
    with locked():
        r, dec = request(rid), decision(rid)
        if not r or not dec or dec["verdict"] != "approved" or r["action"] != action or r["digest"] != digest \
                or dec["digest"] != digest:
            raise GateError("no approval for this action and digest")
        try:
            os.close(os.open(state_dir() / "decisions" / f"{rid}.used", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            raise GateError(f"the approval {rid} has already been used") from None
        if time.time() - dec.get("at_s", 0) > timeout_s():
            raise GateError(f"the approval {rid} is older than {timeout_s():g} s")
        t = target()
        if t["state"] == "busy":
            raise GateError(f"the target is busy: {t['why']} (one action at a time)")
        if t["state"] not in ("off", "known"):
            raise GateError(f"the target is {t['state']}: {t['why']}")
        if token is not None:
            check_lease(token)
        if check:
            check()
        set_target("busy", f"{action} in progress", action=action, digest=digest, request=rid, pid=pid,
                   before=t["state"])


def end(rid, state, detail):
    """Ends the action of request rid: the target is `state` (known, off or unknown) afterwards."""
    with locked():
        t = target()
        if t.get("state") != "busy" or t.get("request") != rid:
            record("action", id=rid, result=state, detail=detail, note="the target was not busy with this request")
            return
        set_target(state, detail, last_request=rid, last_digest=t["digest"])
