# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The `robot` service: the agents' side of the bench (bench/lib/gate.py, build plan item 4) behind the guardrails of
the scenario page (section 4). This module has no MCP dependency; `server.py` exposes it over MCP and the tests call it
directly.

Every tool runs one fixed `gate.py` subcommand (`state`, `log`, `lease`, `power`, `flash`, `move`) as a process of its
own, with a clean environment that names only the bench's settings from the server's configuration. The server never
runs `console.py` and has no tool that sets the robot's state, turns the motion switch on, approves, or recovers:
those are the operator console's, and a person's.

- A flash or a test move is a request: the server starts `gate.py flash` or `gate.py move` in its own session and
  returns once the gate has refused it or has put its request in front of the operator console. The gate process
  waits for the person's answer and carries the action out; `read_request` reads how it ended.
- The images it can ask to flash are the build server's signed images (`<build state>/signed/<sequence>/`), checked
  by the gate against the build server's published check results. No tool takes a path, a key or a results folder.
- The server holds the lease's token itself: the agent asks for the lease and never sees the token.
- Every call is recorded with its risk tier, its result and the build digest in the server's audit log; the bench
  records the action in its own record (`actions.jsonl`).

On one machine this shows the controls; it is not a boundary (README.md, Trust boundary).
"""

import datetime
import itertools
import json
import os
import pathlib
import re
import stat
import subprocess
import sys
import threading
import time
import tomllib

# The risk tiers of the scenario page (section 4). Recovery is not here: it is the operator console's.
OBSERVE, TEST_MOVE, PERSISTENT_WRITE = "observe", "test-move", "persistent-write"
CLASSES = (OBSERVE, TEST_MOVE, PERSISTENT_WRITE)
TOOLS = {
    "state": (OBSERVE, ()),
    "read_records": (OBSERVE, ("count",)),
    "lease": (OBSERVE, ("action",)),
    "power": (OBSERVE, ("state",)),
    "request_flash": (PERSISTENT_WRITE, ("sequence",)),
    "request_move": (TEST_MOVE, ("speed_mm_s", "turn_decideg_s", "seconds")),
    "read_request": (OBSERVE, ("request_id",)),
}
OPTIONAL = {("read_records", "count"), ("request_move", "speed_mm_s"), ("request_move", "turn_decideg_s"),
            ("request_move", "seconds")}
GATE_COMMANDS = ("state", "log", "lease", "power", "flash", "move")  # the only gate.py subcommands the server runs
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
        self.timeouts = {"read": 30, "power": 180, "request": 60, **cfg.get("timeouts", {})}
        self.state = self.paths["state"]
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
        self.requests = {}  # request id -> (process, log) of the gate process that waits for it
        self.count = itertools.count()
        self.lock = threading.Lock()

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
        entry = {"tool": tool if isinstance(tool, str) else repr(tool), "tier": cls, "args": args}
        why = self.malformed(tool, args) or (None if cls in self.granted else
                                             f"role {self.role!r} is not granted the {cls} tier")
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

    def env(self):
        """The gate's environment: PATH, HOME and the bench's settings of the configuration; nothing of the server's
        own environment (no key, no other bench), so a request reaches only the bench the configuration names."""
        env = {"PATH": self.env_path, "HOME": str(self.state), "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1",
               "RB1_TWIN_VERSION": self.twin_version, "RB1_REQUESTER": f"robot server ({self.holder})",
               **{v: str(self.paths[k]) for k, v in GATE_ENV.items()}, **self.settings}
        return env

    def argv(self, command, *args):
        if command not in GATE_COMMANDS:  # not reached by any tool; the tests pin it
            raise Refused(f"the robot server does not run gate.py {command}")
        return [self.python, "-I", str(self.gate), command, *map(str, args)]

    def gate_run(self, command, *args, timeout):
        """Runs a gate command to its end: (exit status, standard output, the refusal or error line)."""
        try:
            r = subprocess.run(self.argv(command, *args), capture_output=True, text=True, timeout=timeout,
                               env=self.env(), cwd=self.state)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"gate.py {command} did not answer within {timeout} s") from None
        return r.returncode, r.stdout, r.stderr.strip().splitlines()[-1:] and r.stderr.strip().splitlines()[-1]

    @staticmethod
    def refused(rc, err, command):
        if rc == 1 and isinstance(err, str) and err.startswith("refused: "):
            raise Refused(f"the gate refused: {err[len('refused: '):]}")
        if rc != 0:
            raise RuntimeError(f"gate.py {command} exited with {rc}: {err}")

    def lease_token(self):
        if not self.token:
            raise Refused("this session does not hold the lease; call lease with action acquire")
        return self.token

    def pending(self):
        rc, out, err = self.gate_run("state", timeout=self.timeouts["read"])
        self.refused(rc, err, "state")
        return {r["id"]: r for r in json.loads(out).get("pending", [])}

    def start_request(self, command, *args):
        """Starts a gate process that asks for a person's approval, and returns once its request is pending at the
        operator console, or the gate has refused (or ended) without one."""
        before = set(self.pending())
        log = self.state / "logs" / f"{time.strftime('%Y%m%dT%H%M%S')}-{command}-{os.getpid()}-{next(self.count)}.out"
        fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            proc = subprocess.Popen(self.argv(command, *args), stdout=f, stderr=subprocess.STDOUT, env=self.env(),
                                    cwd=self.state, start_new_session=True)
        deadline = time.monotonic() + float(self.timeouts["request"])
        while True:
            new = {rid: r for rid, r in self.pending().items() if rid not in before and r.get("action") == command}
            if new:
                rid, req = sorted(new.items())[-1]
                self.requests[rid] = (proc, log)
                detail = req.get("detail") or {}
                build = detail.get("build_digest") or ((detail.get("manifest") or {}).get("build-digest") or {}).get(
                    "value")
                return {"outcome": "pending", "request_id": rid, "digest": req["digest"], "build_digest": build,
                        "tier": req["tier"],
                        "detail": req["detail"], "expires_in_s": round(req["expires"] - time.time()),
                        "next": "a person approves or refuses it at the operator console; read_request tells how "
                                "it ended"}
            rc = proc.poll()
            if rc is not None:
                lines = log.read_text(errors="replace").strip().splitlines()
                self.refused(rc, lines[-1] if lines else "", command)
                return {"outcome": "done without a request", "result": "\n".join(lines[-40:])}
            if time.monotonic() > deadline:
                proc.kill()
                raise RuntimeError(f"gate.py {command} made no request within {self.timeouts['request']} s")
            time.sleep(0.2)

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
            self.token = lease["token"]
            return {"holder": lease["holder"], "acquired": lease["acquired"]}
        if action == "release":
            rc, out, err = self.gate_run("lease", "release", self.lease_token(), timeout=self.timeouts["read"])
            self.refused(rc, err, "lease")
            self.token = None
            return {"released": True}
        raise Refused("action must be one of acquire, release")

    def _power(self, state):
        if state not in ("on", "off"):
            raise Refused("state must be one of on, off")
        rc, out, err = self.gate_run("power", state, "--lease", self.lease_token(), timeout=self.timeouts["power"])
        self.refused(rc, err, "power")
        img = json.loads(out)
        return {"board": img, **({"digest": img["build_digest"]} if img.get("build_digest") else {})}

    def _request_flash(self, sequence):
        seq = integer("sequence", sequence, 1, 2**31 - 1)
        signed = self.paths["build_signed"] / str(seq)
        manifest, image = signed / "manifest.json", signed / "rb1_fw.signed.bin"
        if not (regular(manifest) and regular(image)):
            raise Refused(f"the build server has signed no image with sequence number {seq}")
        token = self.lease_token()
        return self.start_request("flash", manifest, image, "--results", self.paths["build_results"],
                                  "--lease", token)

    def _request_move(self, speed_mm_s="100", turn_decideg_s="0", seconds="1"):
        speed = integer("speed_mm_s", speed_mm_s, -self.max_speed, self.max_speed)
        turn = integer("turn_decideg_s", turn_decideg_s, -self.max_turn, self.max_turn)
        secs = integer("seconds", seconds, 1, self.max_seconds)
        token = self.lease_token()
        return self.start_request("move", "--lease", token, "--speed", speed, "--turn", turn, "--seconds", secs)

    def _read_request(self, request_id):
        if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id) or request_id not in self.requests:
            raise Refused("no request of this session with that id")
        proc, log = self.requests[request_id]
        rc = proc.poll()
        lines = log.read_text(errors="replace").strip().splitlines()
        if rc is None:
            return {"request_id": request_id, "outcome": "waiting", "detail": "the gate waits for the operator "
                    "console, or carries the action out"}
        if rc == 0:
            try:
                result = json.loads("\n".join(lines))
            except ValueError:
                result = "\n".join(lines[-40:])
            digest = (result.get("digests") or {}).get("build") if isinstance(result, dict) else None
            return {"request_id": request_id, "outcome": "done", "result": result,
                    **({"digest": digest} if digest else {})}
        return {"request_id": request_id, "outcome": "refused" if rc == 1 else "failed",
                "detail": lines[-1] if lines else f"exit {rc}"}
