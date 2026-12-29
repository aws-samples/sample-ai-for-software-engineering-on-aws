# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The robot's `build` service: configure, build, run a check, read results, and sign the image the checks passed, with
the guardrails of the scenario page (section 4, "Action gate"). This module has no MCP dependency; `server.py` exposes
it over MCP and the tests call it directly.

It is the in-vehicle build server (`in-vehicle-dev-server/mcp/build/buildserver/core.py`) written again for RB-1: the
sandbox, the trusted paths, the closed arguments, the audit and the publishing of a check's own result are that
server's; the profiles, the targets and the checks are the robot's (`checks/README.md`). The in-vehicle repair count,
the bench's results and the evidence page are not here. New: the bootloader's hand-over to `checks/sbom.sh` after a
passing `checks/build.sh`, and the signing step.

Configuring and building a project runs the project's own code (CMake scripts, build rules, tests). So everything
that touches the agents' content runs in a sandbox: a container with no network, a read-only root, no capabilities,
a fresh home, and only the mounts the call needs. Even git runs on the agents' work tree only in the sandbox, because
a repository's config can run commands. The server's state (logs, published results, signed images, the sequence
record, audit log) and the signing key are never mounted where the project's code could reach them.

Guardrails, enforced here whatever the agent session allows:
- deny by default: a call runs only when the server's role grants the tool's permission class;
- closed arguments: profiles, targets, checks and log kinds come from fixed lists; `sign` takes none;
- checks run with fixed arguments on a clean clone of the committed HEAD, never `--local`; a result is published only
  when it is this run's and agrees with the check's exit status, otherwise an ERROR record replaces it;
- each check runs in the image and with the folders of the sample a fixed table gives it (CHECK_SANDBOX): the twin
  checks in the twin's image with the fidelity layer, the others in the build image; never the whole sample, so
  never `rehearsal/` (the answer keys). All eight publish to one results folder, the only one the flash gate reads;
- an artifact is published only with the SHA-256 the check (or, for the bootloader's files, the server) recorded;
- `sign` signs only the controller image of the published results when every check passed on one committed source,
  none failed or BLOCKED, and the image is the one `checks/build.sh` recorded; the sequence number only increases;
- the signing key's path is in the configuration only: no result, error, audit line or log carries it or its content;
- every call is audited, refusals and errors included;
- one call at a time; timeouts kill the sandbox; nothing is retried automatically.
"""

import contextlib
import datetime
import fcntl
import grp
import hashlib
import importlib.util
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

READ_ONLY, CONTROLLED_WRITE, SIGN = "read-only", "controlled-write", "sign"
CLASSES = (READ_ONLY, CONTROLLED_WRITE, SIGN)
PROFILES = {  # the project's two builds from one source (checks/README.md, build.sh)
    "controller": ["-DCMAKE_TOOLCHAIN_FILE={workspace}/cmake/arm-none-eabi.cmake"],
    "host": [],
}
TARGETS = ("rb1_fw.elf", "rb1_fil", "all")
# The checks of checks/README.md, in the order the flash gate reads them (bench/lib/gate.py CHECKS). None reads a
# triage: the robot's checks have none.
CHECKS = ("build", "static", "unit", "size", "trace", "sbom", "fidelity", "twin")
# The sandbox of each check: which of the configuration's images it runs in, and the parts of the sample it reads,
# read-only. A fixed table, so that the configuration cannot give a check more of the sample. Every check reads checks/
# and knowledge/ (checks/lib/common.py). Of twin/, each check gets what its code reads, and only the fidelity check gets
# twin/data/, the recorded pushes it judges the twin on: the other checks run the agents' code or the agents'
# library, and none of them reads the recordings. build, static, unit, size and sbom read none of twin/; trace reads
# the twin's text files (check_trace.py: the fall values in every .md, .py, .xml and .yaml of twin/, the facts the
# model and the harness cite, twin/params.yaml), which are in every part of twin/ but data/ and tools/; the twin check
# runs the push tests with what the twin server's push tests get (PUSH_MOUNTS), and imports twin/fidelity/fidelity.py
# to load the twin (check_fidelity.twin_environment); the fidelity check gets all of twin/ and reference-project/.
# Never the whole sample: rehearsal/ holds the answer keys, and bench/ is not the checks'. checks/ and knowledge/ must
# be there; the others are mounted when the sample has them. tests/test_guardrails.py (WhatChecksRead) reads each
# check's code for the files it imports or opens under the sample and fails when one is outside its mounts.
SAMPLE_MOUNTS = ("checks", "knowledge")
TRACE_TWIN = ("twin/README.md", "twin/verification-plan.md", "twin/model", "twin/harness", "twin/tests",
              "twin/identify", "twin/fidelity", "twin/params.yaml")
PUSH_TWIN = ("twin/model", "twin/harness", "twin/identify", "reference-project/tools")
CHECK_SANDBOX = {**{c: ("image", SAMPLE_MOUNTS) for c in ("build", "static", "unit", "size", "sbom")},
                 "trace": ("image", SAMPLE_MOUNTS + TRACE_TWIN),
                 "fidelity": ("twin_image", SAMPLE_MOUNTS + ("twin", "reference-project")),
                 "twin": ("twin_image", SAMPLE_MOUNTS + PUSH_TWIN + ("twin/fidelity",))}
REQUIRED_MOUNTS = SAMPLE_MOUNTS
# PATH in every sandbox. The twin's image has its Python with MuJoCo, NumPy and PyArrow in /opt/rb1-twin/venv
# (twin/tools/Dockerfile); without it there, python3 is the system one and the twin checks are BLOCKED ("not the
# twin's environment"). The build image has no such folder, so there PATH finds its usual python3.
SANDBOX_PATH = "/opt/rb1-twin/venv/bin:/usr/local/bin:/usr/bin:/bin"
WORK_LIMIT = 256 * 1024 * 1024  # what the build check's work folder may hold, published as a whole for checks/sbom.sh
LOG_KINDS = ("configure", "build")
TOOLS = {
    "workspace_status": (READ_ONLY, ()),
    "configure": (CONTROLLED_WRITE, ("profile",)),
    "build": (CONTROLLED_WRITE, ("profile", "target")),
    "run_check": (CONTROLLED_WRITE, ("check",)),
    "read_result": (READ_ONLY, ("check",)),
    "read_log": (READ_ONLY, ("kind", "profile")),
    "sign": (SIGN, ()),
}
OPTIONAL = {("build", "target")}
VERDICTS = {0: "PASS", 1: "FAIL", 2: "USAGE", 3: "BLOCKED"}
TAIL_BYTES = 8192
# What checks/build.sh puts in <results>/artifacts/ (checks/lib/check_build.py), and the bootloader's five files that
# checks/sbom.sh reads there (checks/README.md rule 2; bench/README.md "Hand-over to the sbom check"). The server puts
# the bootloader's there after a passing build check: build.sh empties artifacts/ first.
BUILD_ARTIFACTS = ("rb1_fw.bin", "rb1_fw.elf", "rb1_fw.map", "librb1_fil.so", "librb1_fil.dylib", "rb1_fw.spdx.json")
BOOTLOADER_FILES = ("bootloader.bin", "bootloader.map", "bootloader.compile_commands.json")
BOOTLOADER_RECORD, BOOTLOADER_SBOM = "bootloader-record.json", "bootloader.spdx.json"
# The image the gate writes: imgtool's arguments as the robot notes give them (bench/README.md, "The board"); the
# version's build number is the sequence number.
SLOT_SIZE = 0x40000
IMGTOOL_ARGS = ["sign", "--header-size", "0x200", "--pad-header", "--pad", "--align", "4", "--slot-size", "0x40000"]
SAFE_GIT = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.attributesFile=/dev/null"]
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


def real_file(path):
    """A regular file, not a symlink to one."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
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


def check_tree(root, name):
    """Refuses a folder whose content (the sample, the bootloader) someone other than root or the server's user could
    change."""
    trusted = (0, os.getuid())

    def unreadable(e):
        raise ConfigError(f"paths.{name}: cannot check {e.filename}: {e.strerror}")
    for dirpath, dirs, files in os.walk(root, onerror=unreadable):
        for entry in [dirpath, *(os.path.join(dirpath, n) for n in dirs + files)]:
            st = os.lstat(entry)
            if st.st_uid not in trusted:
                raise ConfigError(f"paths.{name}: {entry} belongs to uid {st.st_uid}, not root or the server's user")
            if not stat.S_ISLNK(st.st_mode) and (
                    st.st_mode & stat.S_IWOTH or (st.st_mode & stat.S_IWGRP and not private_group(st.st_gid))):
                raise ConfigError(f"paths.{name}: {entry} is writable by other users")


def bundle_head(path):
    """The commit of HEAD in a git bundle, read from its header in Python (no git runs on the agents' data)."""
    data = read_nofollow(path, 64 * 1024)
    if not data or b"\n\n" not in data:
        return None
    lines = data.split(b"\n\n", 1)[0].decode(errors="replace").split("\n")
    if lines[0] not in ("# v2 git bundle", "# v3 git bundle"):
        return None
    heads = [ln.split(" ", 1) for ln in lines[1:] if ln and ln[0] not in "-@"]
    found = [sha for sha, *ref in heads if ref == ["HEAD"] and re.fullmatch(r"[0-9a-f]{40}([0-9a-f]{24})?", sha)]
    return found[0] if len(found) == 1 else None


class Sandbox:
    """Runs a command in a container started for that one call: no network, read-only root, no capabilities, no new
    privileges, a fresh home, at most 1024 processes and only the given mounts, which keep their host paths.
    `runner = "none"` runs the command directly, for the server's own tests only."""

    def __init__(self, cfg, env_path, label):
        self.runner = cfg.get("runner", "docker")
        self.image = str(cfg.get("image", "rb1-build"))
        # The twin's image with the fidelity layer (twin/tools/Dockerfile, then twin/fidelity/Dockerfile, #74 and #89).
        self.images = {"image": self.image, "twin_image": str(cfg.get("twin_image", "rb1-twin-fidelity"))}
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
        self.label = f"rb1build.state={label}"
        self.names = itertools.count()
        if self.runner == "none" and os.environ.get("RB1_BUILDSERVER_UNSANDBOXED_FOR_TESTS") != "1":
            raise ConfigError('sandbox.runner = "none" runs project code without isolation; it is for the server\'s '
                              "own tests only (set RB1_BUILDSERVER_UNSANDBOXED_FOR_TESTS=1 there)")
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

    def argv(self, cmd, name, ro=(), rw=(), workdir=None, extra=(), image=None):
        # --pull never: an image not built on this host is an error, never one fetched from a registry by its name.
        full = ["docker", "run", "--rm", "--init", "--pull", "never", "--name", name, "--label", self.label,
                "--network", "none", "--read-only", "--tmpfs", "/tmp:rw,exec,size=1g", "--user", self.user,
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "1024", *self.limits,
                *extra]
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
        return full + [image or self.image, "sh", "-c", 'mkdir -p "$HOME" && exec "$@"', "sandbox", *map(str, cmd)]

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

    def run(self, cmd, log, timeout, ro=(), rw=(), workdir=None, extra=(), image=None):
        """`ro` and `rw` are host paths, mounted at the same path; an `ro` entry may be (host path, container path)."""
        name = f"rb1build-{os.getpid()}-{next(self.names)}"
        home = None
        if self.runner == "docker":
            full, run_env, cwd = self.argv(cmd, name, ro, rw, workdir, extra, image), self.client_env(), None
        else:
            home = tempfile.mkdtemp(prefix="rb1build-home-")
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


def plain_size(src):
    """The bytes of the regular files under a folder the sandbox wrote, links and FIFOs not followed or counted."""
    total = 0
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if real_dir(os.path.join(root, d))]
        for f in files:
            st = os.lstat(os.path.join(root, f))
            if stat.S_ISREG(st.st_mode):
                total += st.st_size
    return total


def copy_plain(src, dst):
    """Copies a folder the sandbox wrote: its folders and regular files, without following a link or opening a FIFO."""
    for root, dirs, files in os.walk(src):
        rel = pathlib.Path(root).relative_to(src)
        (dst / rel).mkdir(parents=True, exist_ok=True)
        dirs[:] = [d for d in dirs if real_dir(os.path.join(root, d))]
        for f in files:
            blob = read_nofollow(os.path.join(root, f), limit=256 * 1024 * 1024)
            if blob is not None:
                write_atomic(dst / rel / f, blob)


def dig(data, *keys):
    """data[k1][k2]... or None when a level is missing or not a dict."""
    for k in keys:
        if not isinstance(data, dict):
            return None
        data = data.get(k)
    return data


class BuildService:
    def __init__(self, config_path, role):
        config_path = pathlib.Path(config_path).resolve()
        cfg = tomllib.loads(config_path.read_text())
        try:
            p = cfg["paths"]
            relative = [k for k in ("workspace", "state", "checks", "bootloader")
                        if k in p and not pathlib.Path(str(p[k])).is_absolute()]
            if relative:  # they would resolve against the caller's working directory
                raise ConfigError(f"paths {relative} must be absolute")
            self.workspace = pathlib.Path(p["workspace"]).resolve()
            self.state = pathlib.Path(p["state"]).resolve()
            self.checks = pathlib.Path(p["checks"]).resolve()
            # The output folder of bench/tools/build-mcuboot.sh: the bootloader's files and its record.
            self.bootloader = pathlib.Path(p["bootloader"]).resolve()
        except KeyError as e:
            raise ConfigError(f"missing paths.{e.args[0]} in {config_path}") from None
        if not (self.workspace / ".git").exists():
            raise ConfigError(f"workspace {self.workspace} is not a git work tree")
        for name in ("state", "checks", "bootloader"):
            if inside(getattr(self, name), self.workspace):
                raise ConfigError(f"paths.{name} lies inside the agents' work tree; the agents could change it")
        if inside(config_path, self.workspace):
            raise ConfigError("the configuration lies inside the agents' work tree; the agents could change it")
        if inside(self.workspace, self.state) or inside(self.bootloader, self.state):
            raise ConfigError("paths.workspace and paths.bootloader must lie outside paths.state")
        self.sample = self.checks.parent
        if inside(self.workspace, self.sample) or inside(self.sample, self.workspace):
            raise ConfigError("paths.workspace and the sample (the parent of paths.checks) must not contain each other")
        if inside(self.state, self.sample) or inside(self.state, self.bootloader):
            raise ConfigError("paths.state must lie outside the sample and the bootloader folder, which checks can "
                              "read")
        if not real_dir(self.bootloader):
            raise ConfigError(f"paths.bootloader: {self.bootloader} is not a folder")
        self.key = self.signing_key(cfg.get("signing", {}))
        self.state.mkdir(parents=True, exist_ok=True)
        # The agents own the work tree, not the folders above it; everything else is the server's or root's.
        check_trusted(self.workspace, "workspace", include_self=False)
        for name, path in (("state", self.state), ("checks", self.sample), ("bootloader", self.bootloader),
                           ("config", config_path)):
            check_trusted(path, name)
        check_trusted(pathlib.Path(__file__).resolve().parent, "the server's own code")
        check_tree(self.sample, "checks")
        check_tree(self.bootloader, "bootloader")
        missing = [r for r in REQUIRED_MOUNTS if not real_dir(self.sample / r)]
        if missing:
            raise ConfigError(f"the sample (the parent of paths.checks) has no {', '.join(missing)}/")
        # The sample's folders and files a check mounts, as they are at start: each one there as a folder or a file
        # with no other name (a hard link could be twin/data/'s), not a link, in a folder that is not a link either
        # (checks/ and knowledge/ must be there).
        self.check_dirs = {r: self.sample / r for r in {m for _, ms in CHECK_SANDBOX.values() for m in ms}
                           if (real_dir(self.sample / r) or real_file(self.sample / r)
                               and os.lstat(self.sample / r).st_nlink == 1) and real_dir((self.sample / r).parent)}
        # With the folders they are in (twin/, reference-project/), so that none of those becomes a link either. A
        # second layer that no test can catch: today both are pinned as the fidelity check's own mounts too; this
        # keeps them pinned if that check's mounts change.
        self.mounted = {p: os.stat(p)[1:3] for p in (self.workspace, self.state, self.sample, self.bootloader,
                                                     *self.check_dirs.values(),
                                                     *(d.parent for d in self.check_dirs.values()))}
        for d in ("builds", "logs", "results", "signed"):
            (self.state / d).mkdir(exist_ok=True)
        os.chmod(self.state / "signed", 0o750)
        self.audit_log = self.state / "audit.jsonl"
        self.sequence_file = self.state / "sequence.json"
        self.role = role
        granted = cfg.get("roles", {}).get(role, {}).get("classes", [])
        unknown = [c for c in granted if c not in CLASSES]
        if unknown:
            raise ConfigError(f"role {role}: unknown permission classes {unknown}")
        self.granted = set(granted)
        self.timeouts = {"status": 60, "snapshot": 300, "configure": 600, "build": 1800, "check": 3600, "sbom": 300,
                         "sign": 120, **cfg.get("timeouts", {})}
        env_path = cfg.get("environment", {}).get("path", SANDBOX_PATH)
        label = hashlib.sha256(str(self.state).encode()).hexdigest()[:16]
        self.sandbox = Sandbox(cfg.get("sandbox", {}), env_path, label)
        tools = cfg.get("tools", {})
        self.cmake, self.ninja = tools.get("cmake", "cmake"), tools.get("ninja", "ninja")
        self.git, self.python = tools.get("git", "git"), tools.get("python", "python3")
        imgtool = tools.get("imgtool", ["imgtool"])
        if not (isinstance(imgtool, list) and imgtool and all(isinstance(a, str) for a in imgtool)):
            raise ConfigError("tools.imgtool must be a list of strings, the command that runs imgtool")
        self.imgtool = imgtool
        self.first_sequence = cfg.get("signing", {}).get("first_sequence", 2)
        if not isinstance(self.first_sequence, int) or isinstance(self.first_sequence, bool) or self.first_sequence < 1:
            raise ConfigError("signing.first_sequence must be a positive integer")
        # The manifest of bench/lib/manifest.py (build plan item 4), loaded from the sample, not copied.
        spec = importlib.util.spec_from_file_location("rb1_manifest", self.sample / "bench" / "lib" / "manifest.py")
        try:
            self.manifest = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.manifest)
        except (OSError, ImportError) as e:
            raise ConfigError(f"cannot load bench/lib/manifest.py from the sample: {e}") from None
        self.lock = threading.Lock()
        self.lock_path = self.state / "lock"

    def signing_key(self, signing):
        """The signing key's path, checked. No message names it: the path stays in the configuration."""
        key = signing.get("key")
        if not isinstance(key, str) or not os.path.isabs(key):
            raise ConfigError("signing.key must be the absolute path of the signing key")
        key = pathlib.Path(key)
        try:
            st = os.lstat(key)
        except OSError:
            raise ConfigError("signing.key: the key file is missing") from None
        if not stat.S_ISREG(st.st_mode):
            raise ConfigError("signing.key: not a regular file (a link is refused)")
        if st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise ConfigError("signing.key: must belong to the server's user, readable by it alone (mode 600 or 400)")
        for name, path in (("workspace", self.workspace), ("state", self.state), ("sample", self.sample),
                           ("bootloader", self.bootloader)):
            if inside(key, path):
                raise ConfigError(f"signing.key lies inside paths.{name}, which a sandbox can mount")
        try:
            check_trusted(key, "signing.key", include_self=False)
        except ConfigError:
            raise ConfigError("signing.key: a folder above the key could be replaced by other users") from None
        try:
            pem = key.read_text()
        except (OSError, UnicodeDecodeError):
            raise ConfigError("signing.key: the server's user cannot read the key as PEM") from None
        # The key's own lines, so that scrub() can take them out of anything a tool returns or a log keeps.
        self.key_lines = [ln.strip() for ln in pem.splitlines() if len(ln.strip()) >= 16 and "-----" not in ln]
        if "PRIVATE KEY" not in pem or not self.key_lines:
            raise ConfigError("signing.key is not a PEM private key")
        return key

    def scrub(self, text):
        """The text without the signing key's path or any line of its content; for anything an agent or a log could
        see."""
        text = str(text).replace(str(self.key), "<signing key>")
        if any(k in text for k in self.key_lines) or "PRIVATE KEY" in text:
            text = "\n".join("<a line with the signing key's content, removed>"
                             if any(k in ln for k in self.key_lines) or "PRIVATE KEY" in ln else ln
                             for ln in text.split("\n"))
        return text

    @contextlib.contextmanager
    def exclusive(self):
        """The server's lock across threads and processes."""
        with self.lock:
            fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o640)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                os.close(fd)

    def check_mounts(self):
        """The folders and files mounted into a sandbox (twin/'s parts included) are still the ones checked at start,
        not something swapped in: the same folder or file, and not a link to it. The folders the sample's parts are
        in (twin/, reference-project/) are among them, so neither can become a link, even to the folder that was
        there."""
        for path, ident in self.mounted.items():
            try:
                same = os.stat(path)[1:3] == ident and (real_dir(path) or real_file(path))
            except OSError:
                same = False
            if not same:
                raise Refused(f"{path} changed since the server started; a person checks the build server")

    # ------------------------------------------------------------------------------------------ audit and calls

    def audit(self, entry):
        line = json.dumps({"t": now(), "role": self.role, **entry}, ensure_ascii=False, sort_keys=True, default=repr)
        fd = os.open(self.audit_log, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o640)
        try:
            os.write(fd, (self.scrub(line) + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)

    @staticmethod
    def malformed(tool, args):
        """Why a call is not well formed, or None. Decided without the lock, so a refusal never waits for a build."""
        cls, params = TOOLS.get(tool, (None, ())) if isinstance(tool, str) else (None, ())
        if cls is None:
            return "unknown tool"
        extra = sorted(set(args) - set(params))
        missing = [p for p in params if p not in args and (tool, p) not in OPTIONAL]
        wrong = sorted(k for k, v in args.items() if not isinstance(v, str))
        return (f"unexpected arguments {extra}" if extra else f"missing arguments {missing}" if missing else
                f"arguments that are not strings {wrong}" if wrong else None)

    def call(self, tool, /, **args):
        """One tool call through the guardrails. Audited before and after; raises Refused, or RuntimeError on an
        unexpected failure (also audited). `self` and `tool` are positional-only, so that an argument of the request
        named `tool` or `self` is one more argument to refuse, not a clash before the audit."""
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
                raise Refused(self.scrub(e)) from None
            except Exception as e:  # noqa: BLE001 - audited, then reported without internals
                self.audit({**entry, "outcome": "error", "detail": f"{type(e).__name__}: {e}"})
                raise RuntimeError(f"{tool} failed on the server; see the audit log") from None
            self.audit({**entry, "outcome": result.get("outcome", "ok"), "exit_status": result.get("exit_status"),
                        "duration_ms": int((time.monotonic() - started) * 1000),
                        **({"verdict": result["verdict"]} if "verdict" in result else {}),
                        **({"digest": result["digest"]} if result.get("digest") else {}),
                        **{k: result[k] for k in ("sequence", "payload_sha256", "build_digest", "manifest_sha256")
                           if tool == "sign" and k in result}})
            return result

    @staticmethod
    def pick(name, value, allowed):
        if not isinstance(value, str) or value not in allowed:
            raise Refused(f"{name} must be one of {', '.join(allowed)}")
        return value

    # ------------------------------------------------------------------------------------------ tools

    def _workspace_status(self):
        log = self.state / "logs" / "status.log"
        g = f"{shlex.join([self.git, *SAFE_GIT, '-c', 'safe.directory=*', '-C', str(self.workspace)])}"
        # Git's warnings would shift the lines, so only standard output reaches the log.
        r = self.sandbox.run(["sh", "-c", f"{g} rev-parse HEAD 2>/dev/null && {g} rev-parse --abbrev-ref HEAD "
                                          f"2>/dev/null && {g} status --porcelain 2>/dev/null"], log,
                             self.timeouts["status"], ro=[self.workspace])
        lines = (read_nofollow(log, 256 * 1024) or b"").decode(errors="replace").splitlines()[1:]
        if r["outcome"] != "ok":
            why = "timed out" if r["outcome"] == "timeout" else "no commit, or not a git work tree"
            return {**r, "head": "", "branch": "", "changes": [], "problem": why}
        return {**r, "head": lines[0] if lines else "", "branch": lines[1] if len(lines) > 1 else "",
                "changes": lines[2:202]}

    def _configure(self, profile):
        self.pick("profile", profile, PROFILES)
        bdir = self.state / "builds" / profile
        clear(bdir)
        bdir.mkdir()
        args = [a.format(workspace=self.workspace) for a in PROFILES[profile]]
        log = self.state / "logs" / f"{profile}.configure.log"
        r = self.sandbox.run([self.cmake, "-S", self.workspace, "-B", bdir, "-G", "Ninja", *args], log,
                             self.timeouts["configure"], ro=[self.workspace], rw=[bdir])
        return {**r, "profile": profile, "log_tail": tail(log)}

    def _build(self, profile, target="all"):
        self.pick("profile", profile, PROFILES)
        self.pick("target", target, TARGETS)
        bdir = self.state / "builds" / profile
        if not real_dir(bdir) or read_nofollow(bdir / "build.ninja", 1) is None:
            raise Refused(f"profile {profile} is not configured; call configure first")
        log = self.state / "logs" / f"{profile}.build.log"
        r = self.sandbox.run([self.ninja, "-C", bdir] + ([] if target == "all" else [target]), log,
                             self.timeouts["build"], ro=[self.workspace], rw=[bdir])
        return {**r, "profile": profile, "target": target, "log_tail": tail(log)}

    def _snapshot_head(self, run):
        """A clean clone of the work tree's HEAD. The work tree's own git config can run commands, so git runs on it
        only in the sandbox, where it writes a bundle of HEAD; a second sandbox clones the bundle into `run/`. The
        server itself only reads the bundle's header (git's SECURITY notes: never run git on an untrusted .git)."""
        snap = self.state / "snap"
        clear(snap)
        snap.mkdir()
        bundle, log = snap / "head.bundle", self.state / "logs" / "snapshot.log"
        g = [self.git, *SAFE_GIT, "-c", "safe.directory=*"]
        r = self.sandbox.run([*g, "-C", self.workspace, "bundle", "create", bundle, "HEAD"], log,
                             self.timeouts["snapshot"], ro=[self.workspace], rw=[snap])
        head = bundle_head(bundle) if r["outcome"] == "ok" else None
        if not head:
            raise Refused(f"could not take the committed HEAD of the work tree; is there a commit?\n{tail(log, 1024)}")
        project = run / "project"
        q = shlex.join
        script = " && ".join([
            q([*g, "init", "-q", "-b", "judged", str(project)]),
            q([*g, "-C", str(project), "fetch", "-q", "--no-tags", "--update-head-ok", str(bundle),
               "+HEAD:refs/heads/judged"]),
            q([*g, "-C", str(project), "reset", "-q", "--hard", "judged"]),
            q([*g, "-C", str(project), "config", "user.name", "build server"]),
            q([*g, "-C", str(project), "config", "user.email", "build-server@example.invalid"])])
        r = self.sandbox.run(["sh", "-c", script], self.state / "logs" / "clone.log", self.timeouts["snapshot"],
                             ro=[snap], rw=[run])
        clear(snap)
        if r["outcome"] != "ok":
            raise RuntimeError(f"cloning the committed HEAD failed: {tail(self.state / 'logs' / 'clone.log', 1024)}")
        return project, head

    @staticmethod
    def owned(check):
        """The files of the results folder that belong to a check: its result, log and diff, its work folder and,
        for build, the artifacts. Paths relative to the results folder."""
        return ([f"{check}.json", f"{check}.log", f"{check}.diff", f"work/{check}"] +
                (["artifacts"] if check == "build" else []))

    def drop(self, base, check):
        """Removes what a check published in `base`."""
        for rel in self.owned(check):
            p = base / rel
            if real_dir(p):
                clear(p)
            elif os.path.lexists(p):
                os.unlink(p)

    def _run_check(self, check):
        self.pick("check", check, CHECKS)
        run = self.state / "run"
        clear(run)
        run.mkdir()
        project, head = self._snapshot_head(run)
        results = run / "results"
        shutil.copytree(self.state / "results", results, symlinks=True)
        self.drop(results, check)
        cmd = [self.checks / f"{check}.sh", "--project", project, "--results", results]
        log = self.state / "logs" / f"check-{check}.out"
        call_start = now()
        # Taking HEAD ran two containers since the call's own check_mounts(): a part swapped meanwhile is refused here,
        # before the check sees it. One swapped from here to `docker run` is still swapped after the check.
        self.check_mounts()
        r = self.sandbox.run(cmd, log, self.timeouts["check"], ro=self.check_mounts_of(check), rw=[run], workdir=run,
                             extra=self.sandbox.check_args.get(check, ()),
                             image=self.sandbox.images[CHECK_SANDBOX[check][0]])
        verdict = VERDICTS.get(r["exit_status"], "ERROR")
        data, problem = self.judge(results, check, verdict, call_start, head)
        swapped = False
        try:
            self.check_mounts()
        except Refused as e:
            problem, swapped = f"the mounts changed during the check: {e}", True
        if r["outcome"] == "timeout" and not problem:
            problem = "the check timed out"
        if not problem and check == "build" and real_dir(results / "work" / "build") and \
                plain_size(results / "work" / "build") > WORK_LIMIT:
            problem = f"the build check's work folder holds more than {WORK_LIMIT // (1024 * 1024)} MiB"
        handed = {}
        if not problem and check == "build" and verdict == "PASS":
            problem = self.bootloader_into(run, results, project, head, handed)
        if problem:
            verdict = "ERROR"
            self.record_error(check, head, problem, call_start, None if swapped else log)
        else:
            self.publish(results, check, data, handed)
        # The log of a check that ran on a swapped part can carry what was swapped in: it is not returned.
        out = {**r, "check": check, "commit": head, "verdict": verdict,
               "summary": "" if swapped else tail(log, 2048)}
        if problem:
            out["problem"] = problem
        else:
            out["result"] = data
            digest = dig(data, "details", "artifacts", "controller_image", "sha256")
            if isinstance(digest, str):
                out["digest"] = digest
        return out

    def check_mounts_of(self, check):
        """The sample's folders (and file) this check reads, read-only (CHECK_SANDBOX)."""
        return [self.check_dirs[r] for r in CHECK_SANDBOX[check][1] if r in self.check_dirs]

    def bootloader_into(self, run, results, project, head, handed):
        """After a passing checks/build.sh, which empties <results>/artifacts/ first: the bootloader's files from
        paths.bootloader, each with the SHA-256 its record gives, and its SBOM made by the project's own generator in
        the sandbox, as checks/build.sh makes the controller's (bench/README.md, "Hand-over to the sbom check").
        Returns why it could not, or None; a problem turns the build result into an ERROR. `handed` gets the SHA-256
        of each file the server put there, which is what publish() checks them against."""
        arts = results / "artifacts"
        raw = read_nofollow(self.bootloader / BOOTLOADER_RECORD)
        try:
            record = json.loads(raw or b"")
        except ValueError:
            record = None
        if not isinstance(dig(record, "files"), dict):
            return f"the bootloader's {BOOTLOADER_RECORD} is missing or unreadable"
        if not real_dir(arts):
            return "checks/build.sh left no artifacts folder"
        for name in BOOTLOADER_FILES:
            blob = read_nofollow(self.bootloader / name, limit=64 * 1024 * 1024)
            if blob is None or hashlib.sha256(blob).hexdigest() != record["files"].get(name):
                return f"the bootloader's {name} is missing or not the one its record gives"
            write_atomic(arts / name, blob)
            handed[name] = hashlib.sha256(blob).hexdigest()
        write_atomic(arts / BOOTLOADER_RECORD, raw)
        handed[BOOTLOADER_RECORD] = hashlib.sha256(raw).hexdigest()
        # The project's generator runs in the sandbox with the run read-only; only its output folder is writable, so
        # it cannot change the bootloader's files it describes.
        out = self.state / "sbom-out"
        clear(out)
        out.mkdir()
        log = self.state / "logs" / "bootloader-sbom.log"
        r = self.sandbox.run([self.python, project / "tools" / "make-sbom.py", "--image", "bootloader", "--file",
                              arts / "bootloader.bin", "--dependencies", project / "dependencies.yaml", "--commit",
                              head, "--out", out / BOOTLOADER_SBOM], log, self.timeouts["sbom"], ro=[run], rw=[out],
                             workdir=out)
        blob = read_nofollow(out / BOOTLOADER_SBOM)
        clear(out)
        if r["outcome"] != "ok" or blob is None:
            return f"make-sbom.py --image bootloader failed: {tail(log, 1024)}"
        write_atomic(arts / BOOTLOADER_SBOM, blob)
        handed[BOOTLOADER_SBOM] = hashlib.sha256(blob).hexdigest()
        return None

    @staticmethod
    def judge(results, check, verdict, call_start, head):
        """The run's result and None, or None and why it cannot be published."""
        if not real_dir(results):
            return None, "the check replaced its results folder"
        try:
            data = json.loads(read_nofollow(results / f"{check}.json") or b"")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return None, "the check wrote no result"
        started = data.get("started")
        if data.get("check") != check or not isinstance(started, str) or started < call_start:
            return None, "the result file is not this run's"
        if data.get("verdict") != verdict:
            return None, f"the result says {data.get('verdict')!r}, the exit status says {verdict}"
        if data.get("commit") != head and not (data.get("commit") is None and verdict in ("BLOCKED", "USAGE")):
            return None, f"the result judged {data.get('commit')!r}, not HEAD {head}"
        if not isinstance(data.get("inputs", {}), dict) or not isinstance(data.get("details", {}), dict):
            return None, "the result is malformed"
        return data, None

    def publish(self, results, check, data, handed=None):
        """Copies this check's own files out of the finished run (the sandbox is gone, nothing races the copy): its
        result, log and diff, and for build the files of artifacts/ the later checks and the signing step read, each
        only when it matches the SHA-256 recorded for it: by the check (its inputs), or by the server for the
        bootloader's files it put there (`handed`). A file with no recorded SHA-256 is not published, with one
        exception: the controller's SBOM, rb1_fw.spdx.json, which checks/build.sh names (details.sbom) but records
        no SHA-256 of; checks/sbom.sh judges it. Whatever this check published before is removed first, so nothing
        stale stays next to the new result."""
        dest = self.state / "results"
        self.drop(dest, check)
        files = {rel: read_nofollow(results / rel) for rel in self.owned(check)[:3]}
        if check == "build" and real_dir(results / "artifacts"):
            recorded = {os.path.normpath(i["path"]): i.get("sha256") for i in data.get("inputs", {}).values()
                        if isinstance(i, dict) and isinstance(i.get("path"), str)}
            sbom = dig(data, "details", "sbom")
            for name in (*BUILD_ARTIFACTS, *BOOTLOADER_FILES, BOOTLOADER_RECORD, BOOTLOADER_SBOM):
                blob = read_nofollow(results / "artifacts" / name, limit=256 * 1024 * 1024)
                want = (handed or {}).get(name) if name in (*BOOTLOADER_FILES, BOOTLOADER_RECORD, BOOTLOADER_SBOM) \
                    else recorded.get(str(results / "artifacts" / name))
                named = name == "rb1_fw.spdx.json" and isinstance(sbom, str) and \
                    os.path.normpath(sbom) == str(results / "artifacts" / name)
                if blob is not None and (hashlib.sha256(blob).hexdigest() == want if want else named):
                    files[f"artifacts/{name}"] = blob
        for rel, blob in files.items():
            if blob is not None:
                (dest / rel).parent.mkdir(parents=True, exist_ok=True)
                write_atomic(dest / rel, blob)
        if check == "build" and real_dir(results / "work" / "build"):
            # checks/sbom.sh reads build.sh's work folder of the same results (the committed tree's
            # dependencies.yaml, the controller's link map and compile database), so it is published as a whole:
            # folders and regular files only, never a link or a FIFO.
            copy_plain(results / "work" / "build", dest / "work" / "build")

    def record_error(self, check, head, problem, call_start, log):
        """Replaces what this check published with an ERROR record written by the server, with the tail of the check's
        output unless `log` is None."""
        dest = self.state / "results"
        self.drop(dest, check)
        record = {"check": check, "verdict": "ERROR", "commit": head, "local": False, "started": call_start,
                  "ended": now(), "summary": problem, "reasons": [f"build server: {problem}"], "inputs": {},
                  "details": {}}
        write_atomic(dest / f"{check}.json", json.dumps(record, indent=2) + "\n")
        output = f"--- the check's output ---\n{tail(log)}" if log else "the check's output is not kept\n"
        write_atomic(dest / f"{check}.log", f"build server: {problem}\n{output}")

    def _read_result(self, check):
        self.pick("check", check, CHECKS)
        try:
            data = json.loads(read_nofollow(self.state / "results" / f"{check}.json") or b"")
        except ValueError:
            data = None
        return {"check": check, "result": data, "log_tail": tail(self.state / "results" / f"{check}.log")}

    def _read_log(self, kind, profile):
        self.pick("kind", kind, LOG_KINDS)
        self.pick("profile", profile, PROFILES)
        return {"kind": kind, "profile": profile, "log_tail": tail(self.state / "logs" / f"{profile}.{kind}.log")}

    # ------------------------------------------------------------------------------------------ the signing step

    def signable(self):
        """(commit, the controller image's bytes) when the published results allow signing, else Refused: every
        check PASS, none FAIL or BLOCKED or missing, all on one committed source commit, and the controller image in
        the results is the one checks/build.sh recorded (scenario page, "Action gate")."""
        res = self.state / "results"
        problems, commits, data = [], set(), {}
        for c in CHECKS:
            try:
                r = json.loads(read_nofollow(res / f"{c}.json") or b"")
            except ValueError:
                r = None
            if not isinstance(r, dict):
                problems.append(f"no result of checks/{c}.sh")
                continue
            data[c] = r
            if r.get("verdict") != "PASS":
                problems.append(f"checks/{c}.sh is {r.get('verdict')}, not PASS")
            commit = r.get("commit")
            if r.get("local") is not False or not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
                problems.append(f"checks/{c}.sh did not judge a committed source tree")
            commits.add(str(commit))
        if len(commits) > 1:
            problems.append(f"the results are for different commits: {', '.join(sorted(commits))}")
        image = read_nofollow(res / "artifacts" / "rb1_fw.bin", limit=SLOT_SIZE + 1)
        built = dig(data.get("build"), "details", "artifacts", "controller_image", "sha256")
        if image is None:
            problems.append("no controller image rb1_fw.bin in the published results")
        elif hashlib.sha256(image).hexdigest() != built:
            problems.append(f"rb1_fw.bin in the results is {hashlib.sha256(image).hexdigest()[:12]}, checks/build.sh "
                            f"recorded {str(built)[:12]}")
        if problems:
            raise Refused("not signed: " + "; ".join(problems))
        return commits.pop(), image

    def next_sequence(self):
        """The next sequence number, recorded before the image is signed: a signing that fails uses its number up,
        so a number is never given twice and never goes down. An unreadable record refuses (a person checks it)."""
        last = 0
        if os.path.lexists(self.sequence_file):
            try:
                last = json.loads(read_nofollow(self.sequence_file) or b"")["last"]
                if not isinstance(last, int) or isinstance(last, bool) or last < 0:
                    raise ValueError("not a sequence number")
            except (ValueError, KeyError, TypeError) as e:
                raise Refused(f"the sequence record is unreadable ({e}); a person checks {self.sequence_file.name} "
                              "in the server's state") from None
        seq = max(last + 1, self.first_sequence)
        write_atomic(self.sequence_file, json.dumps({"last": seq, "at": now()}) + "\n")
        return seq

    def _sign(self):
        commit, image = self.signable()
        seq = self.next_sequence()
        work = self.state / "signing"
        clear(work)
        work.mkdir(mode=0o700)
        src, out = work / "rb1_fw.bin", work / "rb1_fw.signed.bin"
        write_atomic(src, image)
        cmd = [*self.imgtool, *IMGTOOL_ARGS, "--version", f"1.0.0+{seq}", "--key", str(self.key), str(src), str(out)]
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1"}
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=self.timeouts["sign"], env=env)
            rc, output = proc.returncode, (proc.stdout + proc.stderr).decode(errors="replace")
        except (OSError, subprocess.TimeoutExpired) as e:
            rc, output = None, type(e).__name__
        write_atomic(self.state / "logs" / "sign.log", self.scrub(f"$ imgtool sign ... --version 1.0.0+{seq}\n"
                                                                  f"{output}\nexit {rc}\n"))
        payload = read_nofollow(out, limit=SLOT_SIZE + 1) if rc == 0 else None
        if payload is None or len(payload) != SLOT_SIZE:
            clear(work)
            raise RuntimeError(f"imgtool did not sign sequence {seq} (exit {rc}); a person reads logs/sign.log")
        try:
            envelope = self.manifest.sign(self.manifest.build(payload, image, seq), self.key)
        except Exception as e:  # noqa: BLE001 - the message could name the key; only its type is kept
            clear(work)
            raise RuntimeError(f"signing the manifest of sequence {seq} failed ({type(e).__name__})") from None
        dest = self.state / "signed" / str(seq)
        dest.mkdir(mode=0o750)
        text = json.dumps(envelope, indent=1) + "\n"
        write_atomic(dest / "rb1_fw.signed.bin", payload)
        write_atomic(dest / "manifest.json", text)
        clear(work)
        m = envelope["manifest"]
        return {"sequence": seq, "commit": commit, "build_digest": m["build-digest"]["value"],
                "payload_sha256": m["payload-digest"]["value"], "payload_size": m["payload-size"],
                "manifest_sha256": hashlib.sha256(text.encode()).hexdigest(), "manifest": m,
                "key_id": envelope["signature"]["key-id"]}
