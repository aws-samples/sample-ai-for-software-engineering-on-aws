# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The `twin` service: the frozen push tests and the fidelity check in the twin (build plan item 3, `twin/`), on the
build that `checks/build.sh` recorded, with the guardrails of the scenario page (section 4). This module has no MCP
dependency; `server.py` exposes it over MCP and the tests call it directly.

The twin runs the host build of the firmware (`librb1_fil.so`) in the loop, in its own process: that library is the
agents' code. So every run is in a sandbox, the build server's container rules (`../build/rb1build/core.py`, Sandbox,
written again here) with the twin's image (`twin/tools/Dockerfile`), and only the folders the run needs are mounted:

- the push tests: the model, the harness, the knowledge (facts and the frozen push tests) and the reference project's
  tools (make-calibration.py), read-only. Not `twin/data/` (the recorded pushes) and never `rehearsal/` (the reference
  model that generates them, the generators and the answer keys);
- the fidelity check: also `checks/` and the whole of `twin/`, read-only, so the recorded pushes are read only through
  it; still never `rehearsal/`.

Guardrails, enforced here whatever the agent session allows:
- deny by default: a call runs only when the server's role grants the tool's permission class;
- no tool takes a path, a test file, a seed list or an impulse: `twin/harness/push.py` runs the frozen push tests of
  `knowledge/tests/push-tests.yaml` with every seed, at the rated impulse of the configuration;
- the library is the one `checks/build.sh` recorded: its SHA-256 is compared with the build result before anything
  runs, and `fil.py` compares it again;
- every call is audited; one call at a time; a run that passes its timeout is killed with its container, not retried.
"""

import contextlib
import datetime
import fcntl
import grp
import hashlib
import itertools
import json
import os
import pathlib
import pwd
import re
import shlex
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import tomllib

READ_ONLY, CONTROLLED_WRITE = "read-only", "controlled-write"
CLASSES = (READ_ONLY, CONTROLLED_WRITE)
TOOLS = {
    "run_push_tests": (CONTROLLED_WRITE, ()),
    "read_push_results": (READ_ONLY, ()),
    "read_trace": (READ_ONLY, ("point", "seed")),
    "run_fidelity": (CONTROLLED_WRITE, ()),
    "read_fidelity": (READ_ONLY, ()),
}
OPTIONAL = set()
CHECKS = ("fidelity",)  # Sandbox.check_args may name it
# What the push tests read, relative to the sample (twin/harness/push.py version_files and its imports); twin/data is
# not among them.
PUSH_MOUNTS = ("twin/model", "twin/harness", "knowledge", "reference-project/tools")
# What the fidelity check reads besides: the checks and the whole twin, the recorded pushes included.
FIDELITY_MOUNTS = ("checks", "knowledge", "twin", "reference-project")
NEVER = ("rehearsal",)  # the reference model, the generators and the answer keys
TRACE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*-seed[0-9]{2}\.csv")
VERDICTS = {0: "PASS", 1: "FAIL", 2: "USAGE", 3: "BLOCKED"}
PUSH_VERDICTS = {0: "PASS", 1: "FAIL", 3: "REFUSED"}  # push.py: 3 when it refuses the library
TAIL_BYTES = 8192
DOCKER_CLIENT_ENV = ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "DOCKER_CERT_PATH",
                     "DOCKER_TLS_VERIFY", "XDG_RUNTIME_DIR")


class Refused(Exception):
    """The call is not allowed; nothing was run."""


class ConfigError(Exception):
    """The server configuration is unsafe or incomplete; the server does not start."""


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_nofollow(path, limit=16 * 1024 * 1024, start=None):
    """Bytes of a regular file the sandbox may have written, or None. Never follows a symlink at the last step and
    never blocks on a FIFO. `start=None` reads from the start; otherwise from `limit` bytes before the end."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            return None
        if start == "tail":
            size = f.seek(0, os.SEEK_END)
            f.seek(max(0, size - limit))
            return (b"[... truncated ...]\n" if size > limit else b"") + f.read(limit)
        return f.read(limit)


def tail(path, limit=TAIL_BYTES):
    data = read_nofollow(path, limit, start="tail")
    return data.decode(errors="replace") if data else ""


def real_dir(path):
    """A directory, not a symlink to one."""
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def inside(path, root):
    path, root = pathlib.Path(path).resolve(), pathlib.Path(root).resolve()
    return path == root or root in path.parents


def write_atomic(path, data):
    tmp = path.with_name(path.name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640)
    with os.fdopen(fd, "wb") as f:
        f.write(data.encode() if isinstance(data, str) else data)
    os.replace(tmp, path)


def clear(path):
    """Removes a folder the sandbox wrote, also when the project's code made parts of it unreadable."""
    if os.path.lexists(path) and not real_dir(path):
        os.unlink(path)
    if real_dir(path):
        os.chmod(path, 0o700)
        for root, dirs, _ in os.walk(path):
            for d in dirs:
                p = os.path.join(root, d)
                if real_dir(p):
                    os.chmod(p, 0o700)
        shutil.rmtree(path)


def private_group(gid):
    """The server user's own group, with no other members: writable by it means writable by the server only."""
    if gid != os.getgid():
        return False
    try:
        members = set(grp.getgrgid(gid).gr_mem)
        me = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return False
    # Users whose primary group it is; a directory service that does not enumerate its accounts can hide some, so
    # keep the server's group to itself (useradd --system does).
    members |= {u.pw_name for u in pwd.getpwall() if u.pw_gid == gid}
    return members <= {me}


def check_trusted(path, name, include_self=True, extra=()):
    """Refuses a path that someone other than root or the server's user could replace or redirect: every folder from
    the root down must be theirs and not writable by others (a sticky folder may hold one of theirs). `extra` names
    further users trusted for this path only."""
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


class Sandbox:
    """Runs a command in a container started for that one call: no network, read-only root, no capabilities, no new
    privileges, a fresh home, at most 1024 processes and only the given mounts, which keep their host paths.
    `runner = "none"` runs the command directly, for the server's own tests only."""

    def __init__(self, cfg, env_path, label):
        self.runner = cfg.get("runner", "docker")
        self.image = str(cfg.get("image", "rb1-twin"))
        self.user = str(cfg.get("user", f"{os.getuid()}:{os.getgid()}"))
        if self.user.split(":")[0] in ("0", "root"):
            raise ConfigError("sandbox.user must not be root")
        # Extra docker options per check, e.g. unit = ["--security-opt", "seccomp=unconfined"] for TSan's setarch -R.
        self.check_args = {str(k): [str(a) for a in v] for k, v in cfg.get("check_args", {}).items()}
        unknown = sorted(set(self.check_args) - set(CHECKS))
        if unknown:
            raise ConfigError(f"sandbox.check_args: unknown checks {unknown}")
        self.limits = [f"--{k}={cfg[k]}" for k in ("memory", "cpus") if k in cfg]
        self.docker_host = cfg.get("docker_host")  # e.g. rootless Docker's socket, which sudo's clean environment loses
        self.env_path = env_path
        self.label = f"rb1twin.state={label}"
        self.names = itertools.count()
        if self.runner == "none" and os.environ.get("RB1_TWINSERVER_UNSANDBOXED_FOR_TESTS") != "1":
            raise ConfigError('sandbox.runner = "none" runs project code without isolation; it is for the server\'s '
                              "own tests only (set RB1_TWINSERVER_UNSANDBOXED_FOR_TESTS=1 there)")
        if self.runner not in ("docker", "none"):
            raise ConfigError(f"sandbox.runner must be docker (or none for tests), not {self.runner!r}")

    def env(self):
        return {"PATH": self.env_path, "HOME": "/tmp/home", "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}

    def client_env(self):
        """What the docker client needs to find its daemon (rootless included); none of it reaches the container."""
        env = {k: os.environ[k] for k in DOCKER_CLIENT_ENV if k in os.environ}
        env.setdefault("PATH", "/usr/bin:/bin")
        if self.docker_host:
            env["DOCKER_HOST"] = str(self.docker_host)
        return env

    def argv(self, cmd, name, ro=(), rw=(), workdir=None, extra=()):
        full = ["docker", "run", "--rm", "--init", "--name", name, "--label", self.label, "--network", "none",
                "--read-only", "--tmpfs", "/tmp:rw,exec,size=1g", "--user", self.user, "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--pids-limit", "1024", *self.limits, *extra]
        for k, v in self.env().items():
            full += ["-e", f"{k}={v}"]
        for mounts, flag in ((ro, ",readonly"), (rw, "")):
            for p in mounts:
                src, dst = (str(p[0]), str(p[1])) if isinstance(p, tuple) else (str(p), str(p))
                if any(c in src + dst for c in ",\n=") or not pathlib.Path(src).exists():
                    raise RuntimeError(f"cannot mount {src}: missing, or a comma, '=' or newline in its path")
                full += ["--mount", f"type=bind,source={src},target={dst}{flag}"]
        if workdir:
            full += ["-w", str(workdir)]
        return full + [self.image, "sh", "-c", 'mkdir -p "$HOME" && exec "$@"', "sandbox", *map(str, cmd)]

    def reap(self):
        """Removes containers left by a server of this state that died mid-call; the caller holds the lock."""
        if self.runner != "docker":
            return
        ps = subprocess.run(["docker", "ps", "-aq", "--filter", f"label={self.label}"], capture_output=True,
                            text=True, env=self.client_env(), timeout=60)
        if ps.returncode != 0:
            raise RuntimeError(f"docker ps failed: {ps.stderr.strip()[:300]}")
        ids = ps.stdout.split()
        if ids:
            rm = subprocess.run(["docker", "rm", "-f", *ids], capture_output=True, text=True, env=self.client_env(),
                                timeout=60)
            if rm.returncode != 0:
                raise RuntimeError(f"cannot remove containers a crashed server left: {rm.stderr.strip()[:300]}")

    def run(self, cmd, log, timeout, ro=(), rw=(), workdir=None, extra=()):
        """`ro` and `rw` are host paths, mounted at the same path; an `ro` entry may be (host path, container path)."""
        name = f"rb1twin-{os.getpid()}-{next(self.names)}"
        home = None
        if self.runner == "docker":
            full, run_env, cwd = self.argv(cmd, name, ro, rw, workdir, extra), self.client_env(), None
        else:
            home = tempfile.mkdtemp(prefix="rb1twin-home-")
            full, run_env, cwd = list(map(str, cmd)), {**self.env(), "HOME": home}, workdir
        fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o640)
        try:
            with os.fdopen(fd, "w") as f:
                f.write(f"$ {shlex.join(map(str, cmd))}\n")
                f.flush()
                try:
                    proc = subprocess.Popen(full, cwd=cwd, env=run_env, stdout=f, stderr=subprocess.STDOUT,
                                            start_new_session=True)
                except FileNotFoundError as e:
                    f.write(f"{e}\n")
                    return {"outcome": "error", "exit_status": 127}
                try:
                    rc = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    if self.runner == "docker":
                        subprocess.run(["docker", "kill", name], capture_output=True, env=run_env, timeout=60)
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, 9)
                    proc.wait()
                    f.write(f"\n[killed after {timeout} s; not retried]\n")
                    return {"outcome": "timeout", "exit_status": None}
            return {"outcome": "ok" if rc == 0 else "failed", "exit_status": rc}
        finally:
            if home:
                shutil.rmtree(home, ignore_errors=True)


class TwinService:
    def __init__(self, config_path, role):
        config_path = pathlib.Path(config_path).resolve()
        cfg = tomllib.loads(config_path.read_text())
        try:
            p = cfg["paths"]
            relative = [k for k in ("sample", "state", "build_results") if not pathlib.Path(str(p[k])).is_absolute()]
            if relative:
                raise ConfigError(f"paths {relative} must be absolute")
            self.sample = pathlib.Path(p["sample"]).resolve()
            self.state = pathlib.Path(p["state"]).resolve()
            # The build server's published results: build.json and artifacts/, read only.
            self.build_results = pathlib.Path(p["build_results"]).resolve()
        except KeyError as e:
            raise ConfigError(f"missing paths.{e.args[0]} in {config_path}") from None
        for rel in PUSH_MOUNTS:
            if not real_dir(self.sample / rel):
                raise ConfigError(f"paths.sample has no {rel}/")
        if inside(self.state, self.sample) or inside(self.sample, self.state):
            raise ConfigError("paths.state and paths.sample must not contain each other")
        if inside(config_path, self.state) or inside(self.build_results, self.state):
            raise ConfigError("the configuration and paths.build_results must lie outside paths.state")
        twin = cfg.get("twin", {})
        self.rated = twin.get("rated_n_s")
        if not isinstance(self.rated, (int, float)) or isinstance(self.rated, bool) or self.rated <= 0:
            raise ConfigError("twin.rated_n_s (the rated push impulse the push tests are fractions of) is not set")
        fidelity = twin.get("fidelity", "checks/fidelity.sh")
        self.fidelity = (self.sample / fidelity).resolve()
        if not inside(self.fidelity, self.sample / "checks") or self.fidelity == (self.sample / "checks").resolve():
            raise ConfigError("twin.fidelity must be a script under the sample's checks/")
        self.state.mkdir(parents=True, exist_ok=True)
        for name, path in (("sample", self.sample), ("state", self.state), ("config", config_path)):
            check_trusted(path, name)
        check_trusted(self.build_results, "build_results", extra=self.readers(cfg))
        check_trusted(pathlib.Path(__file__).resolve().parent, "the server's own code")
        self.mounted = {p: os.stat(p)[1:3] for p in (self.sample, self.state)}
        for d in ("logs", "results"):
            (self.state / d).mkdir(exist_ok=True)
        self.audit_log = self.state / "audit.jsonl"
        self.role = role
        granted = cfg.get("roles", {}).get(role, {}).get("classes", [])
        unknown = [c for c in granted if c not in CLASSES]
        if unknown:
            raise ConfigError(f"role {role}: unknown permission classes {unknown}")
        self.granted = set(granted)
        self.timeouts = {"push": 1800, "fidelity": 1800, **cfg.get("timeouts", {})}
        env_path = cfg.get("environment", {}).get("path", "/opt/rb1-twin/venv/bin:/usr/local/bin:/usr/bin:/bin")
        label = hashlib.sha256(str(self.state).encode()).hexdigest()[:16]
        self.sandbox = Sandbox({"image": "rb1-twin", **cfg.get("sandbox", {})}, env_path, label)
        self.python = cfg.get("tools", {}).get("python", "python3")
        self.lock = threading.Lock()
        self.lock_path = self.state / "lock"

    @staticmethod
    def readers(cfg):
        """trust.readers: the build server's user, trusted as the owner of paths.build_results only."""
        out = []
        for user in cfg.get("trust", {}).get("readers", []):
            try:
                out.append(pwd.getpwnam(str(user)).pw_uid)
            except KeyError:
                raise ConfigError(f"trust.readers: no user {user!r}") from None
        return out

    @contextlib.contextmanager
    def exclusive(self):
        with self.lock:
            fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o640)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                os.close(fd)

    def check_mounts(self):
        for path, ident in self.mounted.items():
            try:
                same = os.stat(path)[1:3] == ident and real_dir(path)
            except OSError:
                same = False
            if not same:
                raise Refused(f"{path} changed since the server started; a person checks the twin server")

    def audit(self, entry):
        line = json.dumps({"t": now(), "role": self.role, **entry}, ensure_ascii=False, sort_keys=True, default=repr)
        fd = os.open(self.audit_log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o640)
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
        cls = TOOLS.get(tool, (None,))[0] if isinstance(tool, str) else None
        entry = {"tool": tool if isinstance(tool, str) else repr(tool), "class": cls, "args": args}
        why = self.malformed(tool, args) or (None if cls in self.granted else
                                             f"role {self.role!r} is not granted {cls}")
        if why:
            self.audit({**entry, "outcome": "refused", "detail": why})
            raise Refused(why if why != "unknown tool" else f"unknown tool {entry['tool']}")
        with self.exclusive():
            started = time.monotonic()
            self.audit({**entry, "outcome": "started"})
            try:
                self.check_mounts()
                self.sandbox.reap()
                result = getattr(self, "_" + tool)(**args)
            except Refused as e:
                self.audit({**entry, "outcome": "refused", "detail": str(e)})
                raise
            except Exception as e:  # noqa: BLE001
                self.audit({**entry, "outcome": "error", "detail": f"{type(e).__name__}: {e}"})
                raise RuntimeError(f"{tool} failed on the server; see the audit log") from None
            self.audit({**entry, "outcome": result.get("outcome", "ok"), "exit_status": result.get("exit_status"),
                        "duration_ms": int((time.monotonic() - started) * 1000),
                        **{k: result[k] for k in ("verdict", "twin_version", "twin_library_sha256", "commit")
                           if result.get(k)}})
            return result

    # ------------------------------------------------------------------------------------------ the build

    def recorded_build(self):
        """(commit, the twin library's bytes and file name, its SHA-256) of the build server's published build
        result: checks/build.sh PASS on a committed source, and the library in artifacts/ with the SHA-256 it
        recorded (checks/lib/check_build.py, details.artifacts.twin_library)."""
        try:
            build = json.loads(read_nofollow(self.build_results / "build.json") or b"")
        except ValueError:
            build = None
        if not isinstance(build, dict):
            raise Refused("the build server has published no result of checks/build.sh")
        commit = build.get("commit")
        if build.get("verdict") != "PASS" or build.get("local") is not False or not isinstance(commit, str) or \
                not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise Refused(f"checks/build.sh is {build.get('verdict')} for {commit!r}, not PASS for a committed source")
        lib = ((build.get("details") or {}).get("artifacts") or {}).get("twin_library") or {}
        name = os.path.basename(str(lib.get("path", "")))
        if name not in ("librb1_fil.so", "librb1_fil.dylib") or not isinstance(lib.get("sha256"), str):
            raise Refused("the build result records no twin library")
        blob = read_nofollow(self.build_results / "artifacts" / name, limit=64 * 1024 * 1024)
        if blob is None or hashlib.sha256(blob).hexdigest() != lib["sha256"]:
            raise Refused(f"artifacts/{name} is not the twin library checks/build.sh recorded")
        return commit, blob, name, lib["sha256"]

    def stage(self, run):
        """The recorded build in `run/`, as push.py takes it: build-host/<library> and its build record
        candidate.json, with the SHA-256 that fil.py checks again before it loads the library."""
        commit, blob, name, digest = self.recorded_build()
        (run / "build-host").mkdir(parents=True)
        write_atomic(run / "build-host" / name, blob)
        record = {"name": f"build {commit[:12]}", "commit": commit, "sha256": {f"build-host/{name}": digest}}
        write_atomic(run / "candidate.json", json.dumps(record, indent=1) + "\n")
        return commit, name, digest

    def mounts(self, rels):
        return [self.sample / r for r in rels]

    # ------------------------------------------------------------------------------------------ tools

    def _run_push_tests(self):
        run = self.state / "run"
        clear(run)
        run.mkdir()
        commit, name, digest = self.stage(run)
        out = run / "out"
        out.mkdir()
        log = self.state / "logs" / "push.log"
        cmd = [self.python, self.sample / "twin" / "harness" / "push.py", "--lib", run / "build-host" / name,
               "--record", run / "candidate.json", "--rated", repr(float(self.rated)), "--out", out]
        r = self.sandbox.run(cmd, log, self.timeouts["push"], ro=[*self.mounts(PUSH_MOUNTS), run / "build-host",
                                                                  run / "candidate.json"], rw=[out],
                             workdir=out)
        verdict = "ERROR" if r["outcome"] == "timeout" else PUSH_VERDICTS.get(r["exit_status"], "ERROR")
        dest = self.state / "results" / "push"
        clear(dest)
        dest.mkdir()
        for f in os.listdir(out) if real_dir(out) else []:
            if f in ("results.jsonl", "verdicts.txt", "trace-fields.json") or TRACE.fullmatch(f):
                blob = read_nofollow(out / f, limit=16 * 1024 * 1024)
                if blob is not None:
                    write_atomic(dest / f, blob)
        results = self.push_results()
        versions = {x.get("twin_version") for x in results}
        version = versions.pop() if len(versions) == 1 else None
        if verdict in ("PASS", "FAIL") and (not results or version is None):
            verdict = "ERROR"
        summary = {"verdict": verdict, "tier": "simulation", "commit": commit, "twin_library_sha256": digest,
                   "twin_version": version, "rated_n_s": float(self.rated), "tests": len(results),
                   "passed": sum(1 for x in results if x.get("passed")), "at": now()}
        write_atomic(dest / "summary.json", json.dumps(summary, indent=1) + "\n")
        clear(run)
        failed = [x for x in self.verdict_lines() if " PASS " not in x][:20]
        return {**r, **summary, "failed": failed, "log_tail": tail(log, 2048)}

    def push_results(self):
        p = self.state / "results" / "push" / "results.jsonl"
        out = []
        for line in (read_nofollow(p) or b"").decode(errors="replace").splitlines():
            with contextlib.suppress(ValueError):
                x = json.loads(line)
                if isinstance(x, dict):
                    out.append(x)
        return out

    def verdict_lines(self):
        text = (read_nofollow(self.state / "results" / "push" / "verdicts.txt") or b"").decode(errors="replace")
        return text.splitlines()[1:]

    def _read_push_results(self):
        try:
            summary = json.loads(read_nofollow(self.state / "results" / "push" / "summary.json") or b"")
        except ValueError:
            summary = None
        text = (read_nofollow(self.state / "results" / "push" / "verdicts.txt") or b"").decode(errors="replace")
        return {"summary": summary, "header": text.splitlines()[0] if text else None,
                "results": [{k: x.get(k) for k in ("test", "direction", "impulse_n_s", "seed", "passed", "acs",
                                                   "fell", "travel_m", "stable_s", "peak_tilt_dev_deg",
                                                   "max_wheel_cmd_m_s", "max_torque_cmd_n_m")}
                            for x in self.push_results()]}

    def _read_trace(self, point, seed):
        if not isinstance(seed, str) or not re.fullmatch(r"[0-9]{1,2}", seed):
            raise Refused("seed must be a number of the published run")
        known = {(x.get("test"), x.get("seed")) for x in self.push_results()}
        if (point, int(seed)) not in known:
            raise Refused("no trace of that test point and seed in the last push test run")
        name = f"{point}-seed{int(seed):02d}.csv"
        if not TRACE.fullmatch(name):
            raise Refused("no trace of that test point and seed in the last push test run")
        blob = read_nofollow(self.state / "results" / "push" / name, limit=512 * 1024)
        fields = read_nofollow(self.state / "results" / "push" / "trace-fields.json")
        return {"point": point, "seed": int(seed), "trace_csv": blob.decode(errors="replace") if blob else None,
                "fields": json.loads(fields) if fields else None}

    def _run_fidelity(self):
        missing = [r for r in FIDELITY_MOUNTS if not real_dir(self.sample / r)]
        if missing or not os.path.isfile(self.fidelity):
            raise Refused(f"the sample has no {self.fidelity.relative_to(self.sample)} or no {', '.join(missing)}/ "
                          "(the checks are build plan item 5)")
        run = self.state / "run"
        clear(run)
        run.mkdir()
        commit, name, digest = self.stage(run)
        results = run / "results"
        results.mkdir()
        log = self.state / "logs" / "fidelity.out"
        call_start = now()
        cmd = [self.fidelity, "--results", results, "--run", run]
        r = self.sandbox.run(cmd, log, self.timeouts["fidelity"], ro=[*self.mounts(FIDELITY_MOUNTS), run / "build-host",
                                                                      run / "candidate.json"], rw=[results],
                             workdir=results, extra=self.sandbox.check_args.get("fidelity", ()))
        verdict = VERDICTS.get(r["exit_status"], "ERROR") if r["outcome"] != "timeout" else "ERROR"
        try:
            data = json.loads(read_nofollow(results / "fidelity.json") or b"")
        except ValueError:
            data = None
        if not isinstance(data, dict) or data.get("check") != "fidelity" or data.get("verdict") != verdict or \
                not isinstance(data.get("started"), str) or data["started"] < call_start:
            data, verdict = None, "ERROR"
        dest = self.state / "results"
        for f in ("fidelity.json", "fidelity.log"):
            (dest / f).unlink(missing_ok=True)
        if data is not None:
            write_atomic(dest / "fidelity.json", json.dumps(data, indent=2) + "\n")
            write_atomic(dest / "fidelity.log", read_nofollow(results / "fidelity.log") or b"")
        clear(run)
        return {**r, "verdict": verdict, "tier": "simulation", "commit": commit, "twin_library_sha256": digest,
                "twin_version": (data or {}).get("details", {}).get("twin_version") if data else None,
                "result": data, "summary": tail(log, 2048)}

    def _read_fidelity(self):
        try:
            data = json.loads(read_nofollow(self.state / "results" / "fidelity.json") or b"")
        except ValueError:
            data = None
        return {"result": data, "log_tail": tail(self.state / "results" / "fidelity.log")}
