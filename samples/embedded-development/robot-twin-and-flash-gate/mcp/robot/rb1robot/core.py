# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The `robot` service: the agents' side of the bench (bench/lib/gate.py, build plan item 4) behind the guardrails of
the scenario page (section 4). This module has no MCP dependency; `server.py` exposes it over MCP and the tests call it
directly.

Every tool runs one fixed `gate.py` subcommand (`state`, `log`, `lease`, `power`, `flash`, `move`) as a process of its
own, with a clean environment that names only the bench's settings from the server's configuration. The server never
runs `console.py` and has no tool that sets the robot's state, turns the motion switch on, approves, or recovers:
those are the operator console's, and a person's.

- A flash or a test move is a request: the server runs `gate.py flash|move --submit`, which returns once the gate has
  refused it or has put its request in front of the operator console. The gate's own process waits for the person's
  answer and carries the action out; `read_request` reads how it ended with `gate.py status`. One request of a lease
  waits at a time (the gate's rule).
- A session that ends ends its requests: when the server exits (its client closed stdin, or SIGTERM, SIGHUP, SIGINT)
  it stops, under the bench's state lock, every gate process of its requests that has not begun its action, so the
  request expires and cannot be approved any more, and it gives the lease back. An action already begun (approved,
  the target busy with it) is left to finish: stopping a write half-way would leave the board unknown. `lease
  release` stops the lease's requests the same way once it has given the lease back, and a call stops at once a
  request the gate names that is not the call's (Quick's review of a948f2e, points 1 and 2).
- The images it can ask to flash are the build server's signed images (`<build state>/signed/<sequence>/`), checked
  by the gate against the build server's published check results. No tool takes a path, a key or a results folder.
- The server holds the lease's token itself: the agent asks for the lease and never sees the token, and the gate gets
  it in RB1_LEASE, never on a command line (Qiang's review of #81, S2).
- At start the server refuses its paths (the sample, its state and configuration, the bench, the manifest key, the
  build server's results and signed images) when someone other than root, the server's user or `trust.readers` could
  write or replace them: an agent-writable results folder would be trusted by the gate (S4).
- Every call is recorded with its risk tier, its result and the build digest in the server's audit log; the bench
  records the action in its own record (`actions.jsonl`).

On one machine this shows the controls; it is not a boundary (README.md, Trust boundary).
"""

import contextlib
import datetime
import fcntl
import grp
import json
import os
import pathlib
import pwd
import re
import signal
import stat
import subprocess
import sys
import threading
import time
import tomllib

# The risk tiers of the scenario page (section 4). Recovery is not here: it is the operator console's.
OBSERVE, TEST_MOVE, PERSISTENT_WRITE = "observe", "test-move", "persistent-write"
CLASSES = (OBSERVE, TEST_MOVE, PERSISTENT_WRITE)
# The lease and the board's power are for a role that may act on the robot, not for one that only observes: a reviewer
# holding the lease would lock the developer out (Qiang's review of #81, S3). Either acting tier grants them.
ACTS = (TEST_MOVE, PERSISTENT_WRITE)
TOOLS = {
    "state": (OBSERVE, ()),
    "read_records": (OBSERVE, ("count",)),
    "lease": (ACTS, ("action",)),
    "power": (ACTS, ("state",)),
    "request_flash": (PERSISTENT_WRITE, ("sequence",)),
    "request_move": (TEST_MOVE, ("speed_mm_s", "turn_decideg_s", "seconds")),
    "read_request": (OBSERVE, ("request_id",)),
}
OPTIONAL = {("read_records", "count"), ("request_move", "speed_mm_s"), ("request_move", "turn_decideg_s"),
            ("request_move", "seconds")}
# The only gate.py subcommands the server runs.
GATE_COMMANDS = ("state", "log", "lease", "power", "flash", "move", "status")
# The bench's settings the gate reads (bench/lib/gate.py), passed from the configuration and nothing else.
GATE_ENV = {"bench_state": "RB1_BENCH_STATE", "flash": "RB1_FLASH", "bootloader": "RB1_BOOTLOADER_DIR",
            "manifest_key": "RB1_MANIFEST_KEY"}
GATE_SETTINGS = ("RB1_APPROVAL_TIMEOUT_S", "RB1_TRIAL_TIMEOUT_S", "RB1_LEASE_S", "RB1_SOCK_DIR", "QEMU")
REQUEST_ID = re.compile(r"[0-9]{8}T[0-9]{6}-(flash|move)-[0-9a-f]{4}")


class Refused(Exception):
    """The call is not allowed, or the gate refused it."""


class ConfigError(Exception):
    """The server configuration is unsafe or incomplete; the server does not start."""


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def regular(path):
    """A regular file, not a link to one."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def tier_of(cls):
    return " or ".join(cls) if isinstance(cls, tuple) else cls


def private_group(gid):
    """The server user's own group, with no other members: writable by it means writable by the server only."""
    if gid != os.getgid():
        return False
    try:
        members = set(grp.getgrgid(gid).gr_mem)
        me = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return False
    members |= {u.pw_name for u in pwd.getpwall() if u.pw_gid == gid}
    return members <= {me}


def check_trusted(path, name, include_self=True, extra=()):
    """Refuses a path that someone other than root or the server's user could replace or redirect: every folder from
    the root down must be theirs and not writable by others (a sticky folder may hold one of theirs). `extra` names
    further users trusted for this path only. As the build and twin servers do (../build/rb1build/core.py)."""
    path = pathlib.Path(path).resolve()
    chain = [*reversed(path.parents), path] if include_self else list(reversed(path.parents))
    chain = [d for d in chain if os.path.lexists(d)]  # a path still to be made is as safe as its parent
    trusted = (0, os.getuid(), *extra)
    for i, d in enumerate(chain):
        st = os.lstat(d)
        if st.st_uid not in trusted:
            raise ConfigError(f"paths.{name}: {d} belongs to uid {st.st_uid}, not root, the server's user or a "
                              "trusted reader")
        other = st.st_mode & stat.S_IWOTH or (st.st_mode & stat.S_IWGRP and not private_group(st.st_gid))
        if other:
            nxt = chain[i + 1] if i + 1 < len(chain) else None
            if not (st.st_mode & stat.S_ISVTX and nxt is not None and os.lstat(nxt).st_uid in trusted):
                raise ConfigError(f"paths.{name}: {d} is writable by other users, who could replace {path}")


def read_json(path):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return None


def integer(name, value, low, high):
    if not isinstance(value, str) or not re.fullmatch(r"-?[0-9]{1,6}", value) or not low <= int(value) <= high:
        raise Refused(f"{name} must be a whole number from {low} to {high}")
    return int(value)


class RobotService:
    def __init__(self, config_path, role):
        config_path = pathlib.Path(config_path).resolve()
        cfg = tomllib.loads(config_path.read_text())
        try:
            p = cfg["paths"]
            names = ("sample", "state", "build_results", "build_signed", *GATE_ENV)
            relative = [k for k in names if not pathlib.Path(str(p[k])).is_absolute()]
            if relative:
                raise ConfigError(f"paths {relative} must be absolute")
            self.paths = {k: pathlib.Path(p[k]).resolve() for k in names}
        except KeyError as e:
            raise ConfigError(f"missing paths.{e.args[0]} in {config_path}") from None
        self.gate = self.paths["sample"] / "bench" / "lib" / "gate.py"
        if not regular(self.gate):
            raise ConfigError(f"no bench/lib/gate.py in paths.sample {self.paths['sample']}")
        if b"PRIVATE KEY" in self.paths["manifest_key"].read_bytes():
            raise ConfigError("paths.manifest_key is a private key; the gate takes the public key only")
        bench = cfg.get("bench", {})
        self.twin_version = bench.get("twin_version")
        if not isinstance(self.twin_version, str) or not self.twin_version:
            raise ConfigError("bench.twin_version (the current twin version the gate compares) is not set")
        self.holder = str(bench.get("holder", "agent"))
        self.max_speed = int(bench.get("max_speed_mm_s", 200))
        self.max_turn = int(bench.get("max_turn_decideg_s", 300))
        self.max_seconds = int(bench.get("max_seconds", 5))
        self.settings = {k: str(v) for k, v in bench.get("gate_settings", {}).items()}
        unknown = sorted(set(self.settings) - set(GATE_SETTINGS))
        if unknown:
            raise ConfigError(f"bench.gate_settings: not a setting of the gate: {unknown}")
        self.python = cfg.get("tools", {}).get("python", sys.executable)
        self.env_path = cfg.get("environment", {}).get("path", "/usr/local/bin:/usr/bin:/bin")
        # request: until `gate.py --submit` returns; it waits up to 60 s for its own process to make the request, so
        # this must be longer, or a gate process could make a request after the server gave up on it.
        self.timeouts = {"read": 30, "power": 180, "request": 120, **cfg.get("timeouts", {})}
        request = self.timeouts["request"]
        if isinstance(request, bool) or not isinstance(request, (int, float)) or not request > 60:
            raise ConfigError("timeouts.request must be a number of seconds more than 60 (gate.py --submit waits up "
                              "to 60 s)")
        self.state = self.paths["state"]
        readers = self.readers(cfg)
        for name in ("sample", "state", "bench_state", "flash", "bootloader", "manifest_key"):
            check_trusted(self.paths[name], name)
        for name in ("build_results", "build_signed"):
            check_trusted(self.paths[name], name, extra=readers)
        check_trusted(config_path, "config")
        check_trusted(pathlib.Path(__file__).resolve().parent, "the server's own code")
        (self.state / "logs").mkdir(parents=True, exist_ok=True)
        os.chmod(self.state, 0o700)
        self.audit_log = self.state / "audit.jsonl"
        self.role = role
        granted = cfg.get("roles", {}).get(role, {}).get("classes", [])
        unknown = [c for c in granted if c not in CLASSES]
        if unknown:
            raise ConfigError(f"role {role}: unknown permission classes {unknown}")
        self.granted = set(granted)
        self.token = None  # the lease's token: the server's, never returned
        self.requests = {}  # request id -> {action, digest} of this session's requests
        self.lock = threading.Lock()
        self.lease_id = None  # the lease's id (not secret): the bench names it in each request of the lease
        self.lease_ids = set()  # the ids of every lease this session held: the requests it may stop
        self.inside = threading.local()  # .stopping: this thread runs stop_requests
        self.deferred = None  # a signal that came during stop_requests in its thread, raised again when it returns
        self.ended = self.end_done = False

    @staticmethod
    def readers(cfg):
        """trust.readers: the build server's user, trusted as the owner of paths.build_results and build_signed."""
        out = []
        for user in cfg.get("trust", {}).get("readers", []):
            try:
                out.append(pwd.getpwnam(str(user)).pw_uid)
            except KeyError:
                raise ConfigError(f"trust.readers: no user {user!r}") from None
        return out

    # ------------------------------------------------------------------------------------------ audit and calls

    def audit(self, entry):
        line = json.dumps({"t": now(), "role": self.role, **entry}, ensure_ascii=False, sort_keys=True, default=repr)
        fd = os.open(self.audit_log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (line + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)

    @staticmethod
    def malformed(tool, args):
        cls, params = TOOLS.get(tool, (None, ())) if isinstance(tool, str) else (None, ())
        if cls is None:
            return "unknown tool"
        extra = sorted(set(args) - set(params))
        missing = [p for p in params if p not in args and (tool, p) not in OPTIONAL]
        wrong = sorted(k for k, v in args.items() if not isinstance(v, str))
        return (f"unexpected arguments {extra}" if extra else f"missing arguments {missing}" if missing else
                f"arguments that are not strings {wrong}" if wrong else None)

    def call(self, tool, /, **args):
        """One tool call through the guardrails, audited with its tier, its result and the build digest."""
        cls = TOOLS.get(tool, (None,))[0] if isinstance(tool, str) else None
        entry = {"tool": tool if isinstance(tool, str) else repr(tool), "tier": tier_of(cls), "args": args}
        allowed = set(cls if isinstance(cls, tuple) else (cls,)) & self.granted
        why = self.malformed(tool, args) or (None if allowed else
                                             f"role {self.role!r} is not granted the {tier_of(cls)} tier")
        if why:
            self.audit({**entry, "outcome": "refused", "detail": why})
            raise Refused(why if why != "unknown tool" else f"unknown tool {entry['tool']}")
        with self.lock:
            try:
                result = getattr(self, "_" + tool)(**args)
            except Refused as e:
                self.audit({**entry, "outcome": "refused", "detail": str(e)})
                raise
            except Exception as e:  # noqa: BLE001 - audited, then reported without internals
                self.audit({**entry, "outcome": "error", "detail": f"{type(e).__name__}: {e}"})
                raise RuntimeError(f"{tool} failed on the server; see the audit log") from None
            self.audit({**entry, "outcome": result.get("outcome", "ok"),
                        **{k: result[k] for k in ("digest", "build_digest", "request_id") if result.get(k)}})
            return result

    # ------------------------------------------------------------------------------------------ the gate

    def env(self, lease=False):
        """The gate's environment: PATH, HOME and the bench's settings of the configuration; nothing of the server's
        own environment (no key, no other bench), so a request reaches only the bench the configuration names. With
        `lease`, the lease's token in RB1_LEASE: the gate reads it there, never from its arguments."""
        env = {"PATH": self.env_path, "HOME": str(self.state), "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1",
               "RB1_TWIN_VERSION": self.twin_version, "RB1_REQUESTER": f"robot server ({self.holder})",
               **{v: str(self.paths[k]) for k, v in GATE_ENV.items()}, **self.settings}
        if lease:
            env["RB1_LEASE"] = self.lease_token()
        return env

    def argv(self, command, *args):
        if command not in GATE_COMMANDS:  # not reached by any tool; the tests pin it
            raise Refused(f"the robot server does not run gate.py {command}")
        return [self.python, "-I", str(self.gate), command, *map(str, args)]

    def gate_run(self, command, *args, timeout, lease=False):
        """Runs a gate command to its end: (exit status, standard output, the refusal or error line)."""
        try:
            r = subprocess.run(self.argv(command, *args), capture_output=True, text=True, timeout=timeout,
                               env=self.env(lease), cwd=self.state, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"gate.py {command} did not answer within {timeout} s") from None
        return r.returncode, r.stdout, r.stderr.strip().splitlines()[-1:] and r.stderr.strip().splitlines()[-1]

    @staticmethod
    def refused(rc, err, command):
        """A refusal is exit status 1 with the gate's `refused: ` line; any other failure (a missing qemu-system-arm,
        a crash) is an error, not a refusal."""
        if rc == 1 and isinstance(err, str) and err.startswith("refused: "):
            raise Refused(f"the gate refused: {err[len('refused: '):]}")
        if rc != 0:
            raise RuntimeError(f"gate.py {command} exited with {rc}: {err}")

    def lease_token(self):
        if not self.token:
            raise Refused("this session does not hold the lease; call lease with action acquire")
        return self.token

    def submit(self, command, args, expect):
        """`gate.py flash|move ... --submit`: returns once the gate's own process has put its request in front of the
        operator console, or the gate has refused. The request the gate names is taken as this call's only when it
        is for this action and has what this call asked for (`expect(request)` is None)."""
        rc, out, err = self.gate_run(command, *args, "--submit", timeout=self.timeouts["request"], lease=True)
        self.refused(rc, err, command)
        try:
            req = json.loads(out)
            rid = req["request_id"]
        except (ValueError, TypeError, KeyError):
            raise RuntimeError(f"gate.py {command} --submit printed no request") from None
        if not isinstance(rid, str) or not REQUEST_ID.fullmatch(rid):
            raise RuntimeError(f"gate.py {command} --submit printed a request id that is not one")
        self.requests[rid] = {"action": command, "digest": req.get("digest")}  # ended with the session, whatever
        why = None if req.get("action") == command else f"it is a {req.get('action')!r} request"
        why = why or expect(req)
        if why:
            # Point 1 of Quick's review of a948f2e: the one request the server knows should not exist is stopped now,
            # not only at the session's end, so it cannot be approved meanwhile.
            try:
                self.stop_requests({rid}, f"the request gate.py returned is not this call's ({why})")
            except Exception as e:  # noqa: BLE001 - the session's end tries again; the mismatch is still reported
                why += f"; stopping it failed: {e}"
            raise RuntimeError(f"the request gate.py returned is not this call's: {why}")
        detail = req.get("detail") or {}
        build = detail.get("build_digest") or ((detail.get("manifest") or {}).get("build-digest") or {}).get("value")
        return {"outcome": "pending", "request_id": rid, "digest": req["digest"], "build_digest": build,
                "tier": req.get("tier"), "detail": detail, "expires": req.get("expires"),
                "next": "a person approves or refuses it at the operator console; read_request tells how it ended"}

    # ------------------------------------------------------------------------------------------ the end of a session

    def end_session(self, why="the session ended"):
        """When the server ends (its client went away, a signal). First the lease is given back: from then on the gate
        makes no new request of it (rs.new_request checks the lease under the state lock) and begins no action of it
        (rs.begin checks it again). Then, under the bench's state lock (the lock rs.begin takes, so none can begin
        meanwhile), every gate process of a request of this lease that has not begun its action is stopped: the
        requests this server recorded, and any the bench names with this lease's id, such as one a call in progress
        had made but not returned yet. Its request then expires (the process that asked has ended) and cannot be
        approved. An action already begun (the target busy with that request) is left to finish. Takes no lock of
        the server's: the call in progress may hold it. Runs once; end_on_exit keeps a second signal from cutting it
        short."""
        if self.ended:
            return
        self.ended = True
        try:
            if self.token:
                with contextlib.suppress(Exception):
                    rc, _, err = self.gate_run("lease", "release", timeout=self.timeouts["read"], lease=True)
                    self.audit({"tool": "lease", "tier": tier_of(ACTS), "args": {"action": "release"},
                                "outcome": "ok" if rc == 0 else "error",
                                "detail": f"{why}: the lease given back" if rc == 0 else
                                f"{why}: lease release exited with {rc}: {err}"})
                    if rc == 0:
                        self.token = None
            with contextlib.suppress(Exception):
                self.stop_requests(set(self.requests), why, lease=self.lease_id, tool="end_session")
        finally:
            self.end_done = True

    def stop_requests(self, rids, why, lease=None, tool="stop_requests"):
        """Under the bench's state lock (the lock rs.begin takes, so none of them can begin meanwhile), stops the gate
        process of each request of `rids`, and of each the bench names with the lease id `lease`, that has not begun
        its action: the request then expires (the process that asked has ended) and cannot be approved. Left alone:
        a request whose action has begun (the target busy with it: stopping a write half-way would leave the board
        unknown), and one of a lease this session never held. Audited as `tool`; returns the ids stopped. Used by the
        session's end, `lease release`, and submit() for a request it does not take.

        A call runs in a worker thread of the MCP SDK: a signal meanwhile ends the session in the main thread, which
        waits for this lock and then finds the request stopped. A signal that interrupts this in the main thread (the
        end at exit, the tests) waits until it returns (end_on_exit): its handler ends the session, which takes this
        lock and runs `gate.py lease release`, which takes it too, and neither could while the interrupted frame holds
        it."""
        bench = self.paths["bench_state"]
        if not (rids or lease) or not os.path.isdir(bench):
            self.audit({"tool": tool, "tier": None, "args": {}, "outcome": "ok",
                        "detail": f"{why}: stopped the gate processes of 0 request(s) []"})
            return []
        self.inside.stopping = True
        fd = None
        try:
            fd = os.open(bench / "target.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
            deadline = time.monotonic() + 10
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise RuntimeError("the bench's state lock stayed held for 10 s") from None
                    time.sleep(0.05)
            target = read_json(bench / "target.json") or {}
            stopped, begun, others = [], [], []
            mine = set(rids)
            if lease:
                for f in sorted((bench / "requests").glob("*.json")):
                    if (read_json(f) or {}).get("lease") == lease and REQUEST_ID.fullmatch(f.stem):
                        mine.add(f.stem)
            for rid in sorted(mine):
                if target.get("state") == "busy" and target.get("request") == rid:
                    begun.append(rid)
                    continue
                req = read_json(bench / "requests" / f"{rid}.json") or {}
                if req and req.get("lease") not in self.lease_ids:
                    others.append(rid)
                    continue
                pid = req.get("pid")
                if isinstance(pid, int) and self.gate_process(pid):
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(pid, signal.SIGKILL)
                    end = time.monotonic() + 5
                    while self.gate_process(pid) and time.monotonic() < end:
                        time.sleep(0.02)
                    stopped.append(rid)
            self.audit({"tool": tool, "tier": None, "args": {}, "outcome": "ok",
                        "detail": f"{why}: stopped the gate processes of {len(stopped)} request(s) {stopped}"
                                  + (f"; left {begun}, whose action had begun" if begun else "")
                                  + (f"; left {others}, not of this session's lease" if others else "")})
            return stopped
        finally:
            if fd is not None:
                os.close(fd)
            self.inside.stopping = False
            sig, self.deferred = self.deferred, None
            if sig:
                signal.raise_signal(sig)

    def gate_process(self, pid):
        """Whether pid runs this server's gate.py (not a pid reused by another process), and is not a zombie."""
        r = subprocess.run(["ps", "-o", "stat=,command=", "-p", str(pid)], capture_output=True, text=True, timeout=10)
        state, _, cmd = r.stdout.strip().partition(" ")
        return r.returncode == 0 and not state.startswith("Z") and str(self.gate) in cmd

    # ------------------------------------------------------------------------------------------ tools

    def _state(self):
        rc, out, err = self.gate_run("state", timeout=self.timeouts["read"])
        self.refused(rc, err, "state")
        data = json.loads(out)
        data["this_session_holds_the_lease"] = bool(self.token) and bool(data.get("lease"))
        digest = ((data.get("robot") or {}).get("image") or {}).get("build_digest")
        return {"state": data, **({"digest": digest} if digest else {})}

    def _read_records(self, count="20"):
        n = integer("count", count, 1, 200)
        rc, out, err = self.gate_run("log", "-n", n, timeout=self.timeouts["read"])
        self.refused(rc, err, "log")
        return {"records": [json.loads(line) for line in out.splitlines() if line.strip()]}

    def _lease(self, action):
        if action == "acquire":
            if self.token:
                raise Refused("this session already holds the lease")
            rc, out, err = self.gate_run("lease", "acquire", self.holder, timeout=self.timeouts["read"])
            self.refused(rc, err, "lease")
            lease = json.loads(out)
            # The id the bench names the lease by in its requests (rs.new_request: `acquired` for a lease without one).
            self.token, self.lease_id = lease["token"], lease.get("id") or lease["acquired"]
            self.lease_ids.add(self.lease_id)
            return {"holder": lease["holder"], "acquired": lease["acquired"]}
        if action == "release":
            # Point 2 of Quick's review of a948f2e: as at the session's end, the lease is given back first (from then
            # on the gate makes no request of it and begins none), then its requests not begun are stopped, so none
            # stays pending at the console.
            rc, out, err = self.gate_run("lease", "release", timeout=self.timeouts["read"], lease=True)
            self.refused(rc, err, "lease")
            self.token, lease_id, self.lease_id = None, self.lease_id, None
            self.stop_requests(set(self.requests), "the lease was given back", lease=lease_id)
            return {"released": True}
        raise Refused("action must be one of acquire, release")

    def _power(self, state):
        if state not in ("on", "off"):
            raise Refused("state must be one of on, off")
        rc, out, err = self.gate_run("power", state, timeout=self.timeouts["power"], lease=True)
        self.refused(rc, err, "power")
        img = json.loads(out)
        return {"board": img, **({"digest": img["build_digest"]} if img.get("build_digest") else {})}

    def _request_flash(self, sequence):
        seq = integer("sequence", sequence, 1, 2**31 - 1)
        signed = self.paths["build_signed"] / str(seq)
        manifest, image = signed / "manifest.json", signed / "rb1_fw.signed.bin"
        if not (regular(manifest) and regular(image)):
            raise Refused(f"the build server has signed no image with sequence number {seq}")
        self.lease_token()
        payload = (((read_json(manifest) or {}).get("manifest") or {}).get("payload-digest") or {}).get("value")

        def expect(req):  # the gate verified the manifest; the request must be for its payload
            if req.get("digest") != payload:
                return f"its digest {str(req.get('digest'))[:12]} is not the manifest's payload {str(payload)[:12]}"
            return None
        return self.submit("flash", [manifest, image, "--results", self.paths["build_results"]], expect)

    def _request_move(self, speed_mm_s="100", turn_decideg_s="0", seconds="1"):
        speed = integer("speed_mm_s", speed_mm_s, -self.max_speed, self.max_speed)
        turn = integer("turn_decideg_s", turn_decideg_s, -self.max_turn, self.max_turn)
        secs = integer("seconds", seconds, 1, self.max_seconds)
        self.lease_token()

        def expect(req):
            d = req.get("detail") or {}
            asked = (speed, turn, float(secs))
            got = (d.get("speed_mm_s"), d.get("turn_decideg_s"), d.get("seconds"))
            return None if got == asked else f"it moves {got}, this call asked {asked}"
        return self.submit("move", ["--speed", speed, "--turn", turn, "--seconds", secs], expect)

    def _read_request(self, request_id):
        if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id) or request_id not in self.requests:
            raise Refused("no request of this session with that id")
        rc, out, err = self.gate_run("status", request_id, timeout=self.timeouts["read"])
        self.refused(rc, err, "status")
        st = json.loads(out)
        status = st.get("status")
        base = {"request_id": request_id, "status": status, "target": st.get("target")}
        if status in ("pending", "approved"):
            return {**base, "outcome": "waiting", "detail": st.get("why") or "the gate waits for the operator console",
                    **({"expires_in_s": st["expires_in_s"]} if "expires_in_s" in st else {})}
        if status == "done":
            result = st.get("result") or {}
            digest = (result.get("digests") or {}).get("build") or result.get("build_digest")
            return {**base, "outcome": "done", "result": result, **({"digest": digest} if digest else {})}
        if status in ("refused", "expired", "failed"):
            return {**base, "outcome": status, "detail": st.get("why")}
        raise RuntimeError(f"gate.py status gave {status!r}")


def end_on_exit(service):
    """The server's exit handlers: on a normal exit (the client closed stdin) and on SIGTERM, SIGHUP and SIGINT, end
    the session (RobotService.end_session) and exit at once, without waiting for the call in progress."""
    import atexit
    atexit.register(service.end_session)

    def on_signal(signum, _frame):
        if getattr(service.inside, "stopping", False):
            service.deferred = signum  # this thread holds or waits for the bench's lock: stop_requests raises it
            return
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):  # one end only: a second signal waits for it
            signal.signal(sig, signal.SIG_IGN)
        if service.ended and not service.end_done:
            return  # the end runs in the frame this signal interrupted (atexit): let it finish, then the exit follows
        service.end_session(f"the server got signal {signal.Signals(signum).name}")
        os._exit(128 + signum)
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, on_signal)
