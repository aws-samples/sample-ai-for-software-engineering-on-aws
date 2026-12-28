#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The flash gate, the test move and the board's power, on the emulated board (build plan item 4; scenario page,
"Action gate", "Physical gate", section 4). State and approvals: robotstate.py; the manifest: manifest.py; the board:
board/board.py. This is the agents' side of the bench (build plan item 6's `robot` server will call it): it reads the
robot state and asks for approvals, which only a person gives at the operator console (bench/console.py).

  gate.py state                                        robot, target, lease and pending requests (read only)
  gate.py lease acquire HOLDER | release               one session holds the robot at a time
  gate.py power on|off                                 start or stop the emulated board
  gate.py flash MANIFEST IMAGE --results DIR [--submit]
  gate.py move [--speed MM_S] [--turn DECI_DEG_S] [--seconds S] [--submit]
  gate.py status ID                                    pending, approved, refused, expired, done or failed (read only)
  gate.py log [-n N]

The lease's token (what `lease acquire` prints) comes from RB1_LEASE, never from the command line: a process's
arguments are readable by every user of the host (ps, /proc/<pid>/cmdline) for as long as it runs, and a flash waits
minutes for its answer. Its environment is readable only by its own user.

A flash or a move waits for the person's answer at the operator console, carries the action out and prints the entry
it appended to the action record. With --submit it returns once its request is in front of the console (or refused
without one): a gate process of its own waits for the answer and carries the action out, and `status` tells how it
ended. One request of a lease waits at a time.

Settings, from the environment: RB1_FLASH (the flash file), RB1_BOOTLOADER_DIR (bootloader.bin and its record),
RB1_BOOTLOADER_SHA256 (the bootloader's pinned digest; without it, the record's),
RB1_MANIFEST_KEY (the public key manifests are signed with), RB1_TWIN_VERSION (the current twin version),
RB1_BENCH_STATE, RB1_APPROVAL_TIMEOUT_S, RB1_TRIAL_TIMEOUT_S, RB1_SOCK_DIR, QEMU.
"""
import argparse
import contextlib
import hashlib
import json
import os
import pathlib
import re
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "board"))
import board  # noqa: E402
import manifest as mf  # noqa: E402
import robotstate as rs  # noqa: E402
from robotstate import GateError  # noqa: E402

# Wall-clock bounds. With -icount shift=5,align=on the guest's clock never runs ahead of the wall clock but can fall
# behind it on a loaded host, so a wall-clock bound gives the firmware at most that much of its own time, and the bound
# must leave room for a slow host. (Without align the guest ran about 3 times faster than the wall clock, and a bound
# chosen then would be too short now.)
BOOT_WAIT_S = 60  # one MCUboot start, a swap of 64 sectors included (board/tests/test_boot_paths.py uses the same)
# From MCUboot's jump to the trial image until it must have confirmed itself: the robot notes give the self-test 2 s
# of firmware time [RB1-NOTES p.6 §5.5]; 20 s is ten times that. On this bench the firmware confirmed within about a
# second of wall time (bench/README.md).
TRIAL_TIMEOUT_S = 20
SECTOR = 0x1000
CHECKS = ("build", "static", "unit", "size", "trace", "sbom", "fidelity", "twin")
TELEMETRY = 0x30
FRAME_DRIVE, FRAME_MOTION, FRAME_STOP = 0x10, 0x11, 0x12
FLAG_ON_STAND, FLAG_MOTION_ENABLED = 0x02, 0x10
# Bounds of a test move, checked before anything is asked. Speed: the scenario page's example of a test move limit, "a
# speed of at most 0.2 m/s" (README.md, "Optional AWS profile"). Turn rate: the actuator guard's limit for what the
# main computer commands, 180 deg/s [RB1-NOTES p.4 §3.3]; no fact sets a lower one for a test move. Duration: a design
# choice, no fact sets it; it leaves room for the tests' 20 s move stopped from the console.
MOVE_MAX_SPEED_MM_S = 200
MOVE_MAX_TURN_DECIDEG_S = 1800
MOVE_MAX_S = 30


def trial_timeout_s():
    return float(os.environ.get("RB1_TRIAL_TIMEOUT_S", TRIAL_TIMEOUT_S))


def flash_path():
    p = os.environ.get("RB1_FLASH")
    if not p:
        raise GateError("RB1_FLASH (the emulated board's flash file) is not set")
    return pathlib.Path(p)


def bootloader():
    d = os.environ.get("RB1_BOOTLOADER_DIR")
    if not d:
        raise GateError("RB1_BOOTLOADER_DIR is not set")
    path = pathlib.Path(d) / "bootloader.bin"
    want = bootloader_sha256()
    if not want or mf.sha256(path.read_bytes()) != want:
        source = "RB1_BOOTLOADER_SHA256" if os.environ.get("RB1_BOOTLOADER_SHA256") else "its bootloader-record.json"
        raise GateError(f"{path} does not have the SHA-256 of {source}")
    why = board.bootloader_config_problem(path.with_name("bootloader-record.json"))
    if why:
        raise GateError(why)
    return path


def bootloader_ready():
    """The bootloader as `gate.py state` shows it (the readiness an app reads): ok, or why the board would not start
    it."""
    try:
        bootloader()
        return {"ok": True}
    except (GateError, OSError) as e:
        return {"ok": False, "why": str(e)}


def bootloader_sha256():
    """RB1_BOOTLOADER_SHA256 when set: the digest a team pinned. Otherwise the record beside bootloader.bin, which only
    shows that the two files match."""
    return os.environ.get("RB1_BOOTLOADER_SHA256") or rs.read_json(
        pathlib.Path(os.environ["RB1_BOOTLOADER_DIR"]) / "bootloader-record.json", {}).get("files", {}).get(
        "bootloader.bin")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---- images in a slot -----------------------------------------------------------------------------------------------

# The header version every image is signed with: the build server's signing step (mcp/build/rb1build/core.py, `_sign`,
# `--version 1.0.0+<seq>`) and the bench's own (board.sign). MCUboot compares major.minor.revision before the build
# number, the sequence number; the gate compares only the sequence number, so it lets through only this version, and
# its rule and the bootloader's agree on every image it lets through (MarkLee0's review of #99, point 2).
HEADER_VERSION = "1.0.0"


def image_info(slot):
    """The MCUboot image at the start of a slot's bytes: header version (ih_ver: major.minor.revision), sequence
    number (its build number), the bytes of the image itself (the build, rb1_fw.bin) and its digest, and where its TLV
    area ends. None without a valid header."""
    if len(slot) < board.HEADER_SIZE or struct.unpack_from("<I", slot, 0)[0] != board.IMAGE_MAGIC:
        return None
    hdr_size, protect, img_size = struct.unpack_from("<HHI", slot, 8)
    major, minor, rev, seq = struct.unpack_from("<BBHI", slot, 20)
    off = hdr_size + img_size + protect
    if off + 4 > len(slot) or struct.unpack_from("<H", slot, off)[0] != 0x6907:
        return None
    end = off + struct.unpack_from("<H", slot, off + 2)[0]
    body = slot[hdr_size:hdr_size + img_size]
    return {"version": f"{major}.{minor}.{rev}", "sequence": seq, "build_digest": mf.sha256(body), "size": img_size,
            "end": end}


def slot_bytes(flash, off):
    return board.read(flash, off, board.SLOT_SIZE)


def running_image(flash):
    """What the primary slot holds: the image MCUboot starts."""
    info = image_info(slot_bytes(flash, board.PRIMARY_OFF))
    st = board.slot_state(flash, board.PRIMARY_OFF)
    if not info:
        return {"version": None, "sequence": None, "build_digest": None, "confirmed": False}
    confirmed = st["image_ok"] == 0x01 or st["magic"] == "erased"
    return {"version": info["version"], "sequence": info["sequence"], "build_digest": info["build_digest"],
            "confirmed": confirmed}


def calibration(flash):
    return mf.sha256(board.read(flash, board.CAL_OFF, board.CAL_SIZE))


# ---- what the gate checks -------------------------------------------------------------------------------------------

def check_results(results, build_digest, twin_version):
    """Problems with the check results for this build (scenario page, "Action gate"): every check PASS, none FAIL or
    BLOCKED, all on the same committed source, the controller image the checks built is the manifest's build, and the
    twin checks ran with the current twin version. Results in the format of checks/README.md: <results>/<check>.json."""
    if not results or not pathlib.Path(results).is_dir():
        return ["no check results directory"], None
    problems, commits, data = [], set(), {}
    for c in CHECKS:
        r = rs.read_json(pathlib.Path(results) / f"{c}.json")
        if not isinstance(r, dict):
            problems.append(f"no result of checks/{c}.sh")
            continue
        data[c] = r
        if r.get("verdict") != "PASS":
            problems.append(f"checks/{c}.sh is {r.get('verdict')}, not PASS")
        if r.get("local") or not r.get("commit") or str(r.get("commit")).endswith("-dirty"):
            problems.append(f"checks/{c}.sh did not judge a committed source tree")
        commits.add(r.get("commit"))
    if len(commits) > 1:
        problems.append(f"the results are for different commits: {', '.join(sorted(map(str, commits)))}")
    built = (data.get("build", {}).get("details", {}).get("artifacts", {}).get("controller_image") or {}).get("sha256")
    if "build" in data and built != build_digest:
        problems.append(f"the controller image checks/build.sh built is {str(built)[:12]}, the manifest's build is "
                        f"{build_digest[:12]}")
    if not twin_version:
        problems.append("the bench does not know the current twin version (RB1_TWIN_VERSION)")
    for c in ("fidelity", "twin"):
        v = data.get(c, {}).get("details", {}).get("twin_version")
        if c in data and twin_version and v != twin_version:
            problems.append(f"checks/{c}.sh ran with twin {v}, the current twin is {twin_version}")
    return problems, (commits.pop() if len(commits) == 1 else None)


def flash_conditions(r):
    """The physical gate for a flash [RB1-NOTES p.7 §6.1]."""
    out = []
    if r["battery_pct"] is None:
        out.append("the battery has not been set at the operator console")
    elif r["battery_pct"] < rs.FLASH_BATTERY_MIN_PCT:
        out.append(f"battery {r['battery_pct']:.0f} % is below {rs.FLASH_BATTERY_MIN_PCT} %")
    if not r["on_stand"]:
        out.append("the robot is not on its stand")
    if not r["person_present"]:
        out.append("nobody is present at the robot")
    if r["motion_switch"]:
        out.append("the motion switch is on")
    if r["moving"]:
        out.append("the robot is moving")
    return out


def move_conditions(r):
    """The physical gate for a test move (scenario page, "Physical gate"); the flash's battery threshold does not
    apply."""
    out = []
    if not r["motion_switch"]:
        out.append("the motion switch is off")
    if not r["on_stand"]:
        out.append("the robot is not on its stand")
    if not r["person_present"]:
        out.append("nobody is present at the robot")
    return out


def refuse(action, why, **fields):
    rs.record("gate", action=action, passed=False, why=why, **fields)
    raise GateError(why)


def ready_target(action):
    t = rs.target()
    if t["state"] == "busy":
        refuse(action, f"another action is in progress: {t['why']} (one action at a time)")
    if t["state"] not in ("off", "known"):
        refuse(action, f"the target is {t['state']}: {t['why']}. Only reads and a reconcile at the operator console")
    return t


# ---- the board: QEMU between actions --------------------------------------------------------------------------------

def attach(info, log=None):
    """The bench's running QEMU (board.json), reached again through its sockets."""
    try:
        return board.Board.attach(info["sock_dir"], info["pid"], log=log)
    except ConnectionError as e:
        raise GateError(f"the running board does not answer: {e}") from None


def detach(b):
    """Leaves QEMU running for the next action."""
    b.detach()


def _procargs(pid):
    """macOS: a process's arguments from the kernel (sysctl KERN_PROCARGS2, what ps reads), as bytes; None when the
    kernel does not give them (the process ended, or it is another user's)."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    libc.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                            ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
    argmax, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
    if libc.sysctl((ctypes.c_int * 2)(1, 8), 2, ctypes.byref(argmax), ctypes.byref(size), None, 0):  # KERN_ARGMAX
        return None
    buf, size = ctypes.create_string_buffer(argmax.value), ctypes.c_size_t(argmax.value)
    if libc.sysctl((ctypes.c_int * 3)(1, 49, int(pid)), 3, buf, ctypes.byref(size), None, 0):  # KERN_PROCARGS2
        return None
    raw = buf.raw[:size.value]
    # argc, the executable's path, NUL padding, then argc NUL-terminated arguments (the environment after them).
    argc, rest = int.from_bytes(raw[:4], sys.byteorder), raw[4:]
    i = rest.find(b"\0")
    while 0 <= i < len(rest) and rest[i] == 0:
        i += 1
    args = rest[i:].split(b"\0") if i >= 0 else []
    return args[:argc] if argc and len(args) > argc else None


def _argv(pid):
    """A process's arguments, each whole as it was passed (a path with spaces is one argument): /proc/<pid>/cmdline on
    Linux, the kernel's KERN_PROCARGS2 on macOS. None when the process has ended. Raises GateError when it runs and its
    arguments cannot be read."""
    raw = None
    if os.path.isdir("/proc/self"):
        with contextlib.suppress(OSError):
            data = pathlib.Path(f"/proc/{pid}/cmdline").read_bytes()
            raw = data[:-1].split(b"\0") if data.endswith(b"\0") else None
    elif sys.platform == "darwin":
        raw = _procargs(pid)
    if raw:
        return [os.fsdecode(a) for a in raw]
    if not board.pid_alive(pid):
        return None
    raise GateError(f"QEMU {pid}: the bench cannot read its arguments, so not which file it uses")


def _options(arg):
    """A QEMU option list (`memory-backend-file,id=psram,mem-path=...`) as its key=value items; a comma in a value is
    written ",,"."""
    items, cur, i = [], [], 0
    while i < len(arg):
        if arg.startswith(",,", i):
            cur.append(",")
            i += 2
            continue
        if arg[i] == ",":
            items.append("".join(cur))
            cur = []
        else:
            cur.append(arg[i])
        i += 1
    return items + ["".join(cur)]


def _mem_paths(args):
    """The files QEMU's arguments map as guest memory: `-mem-path FILE`, and mem-path in an option list
    (`-object memory-backend-file,...,mem-path=FILE`) or in -object's JSON form."""
    out = []
    for i, a in enumerate(args):
        if a in ("-mem-path", "--mem-path"):
            out += args[i + 1:i + 2]
        elif a.startswith("{"):
            with contextlib.suppress(ValueError):
                v = json.loads(a)
                if isinstance(v, dict) and "mem-path" in v:
                    out.append(str(v["mem-path"]))
        else:
            out += [v for k, eq, v in (item.partition("=") for item in _options(a)) if eq and k == "mem-path"]
    return out


def _cwd(pid):
    """A process's working directory: /proc on Linux, lsof on macOS; None when neither tells."""
    with contextlib.suppress(OSError):
        return os.readlink(f"/proc/{pid}/cwd")
    with contextlib.suppress(OSError):
        out = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"], capture_output=True, text=True,
                             timeout=10).stdout
        return next((ln[1:] for ln in out.splitlines() if ln.startswith("n")), None)
    return None


def _strays(flash):
    """{pid: command line} of the QEMU processes that use this flash file, whoever started them. A QEMU's file is the
    mem-path of its memory backend, read from its arguments as they were passed (ps joins them with spaces, which cuts
    a path with a space in it), compared by file identity (st_dev, st_ino), so a symbolic link, a hard link or another
    spelling of the path is the same file; a relative path is taken from the process's working directory.
    Raises GateError for a QEMU whose file cannot be told (its arguments unreadable, a mem-path that cannot be
    stat'ed): it might be this one."""
    want = os.stat(flash)
    out = subprocess.run(["ps", "-ww", "-A", "-o", "pid=,command="], capture_output=True, text=True).stdout
    found = {}
    for ln in out.splitlines():
        pid, _, cmd = ln.strip().partition(" ")
        if "qemu" not in cmd:
            continue
        args = _argv(int(pid))
        for path in _mem_paths(args or []):
            if not os.path.isabs(path):
                cwd = _cwd(pid)
                if cwd is None:
                    raise GateError(f"QEMU {pid} uses mem-path {path} relative to a folder the bench cannot read")
                path = os.path.join(cwd, path)
            try:
                st = os.stat(path)
            except OSError as e:
                if not board.pid_alive(int(pid)):
                    break  # it ended: it uses no file now
                raise GateError(f"QEMU {pid} uses mem-path {path}, which the bench cannot stat ({e.strerror}): it "
                                "might be the flash file") from None
            if (st.st_dev, st.st_ino) == (want.st_dev, want.st_ino):
                found[int(pid)] = cmd
    return found


def stop_qemu(flash):
    """Stops every QEMU on the flash file and waits until none runs: the flash file is written only then. A stored
    pid is killed only while its command line is still that QEMU's (board._Running.kill)."""
    info = rs.board_process()
    if info:
        try:
            b = attach(info)
            b.quit()
        except (GateError, OSError):
            board._Running(info["pid"], marker=info["sock_dir"]).kill()
    for pid, cmd in _strays(flash).items():
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
        p = board._Running(pid, marker=cmd)
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
    rs.set_board_process(None)
    if _strays(flash):
        raise GateError("QEMU still runs on the flash file")


def logs_dir():
    d = rs.state_dir() / "logs"
    d.mkdir(mode=0o700, exist_ok=True)
    return d


def start_board(flash, name):
    """Starts QEMU on the flash file and lets it run. The controller restarted, so the motion switch is off."""
    b = board.Board(flash, bootloader(), log=logs_dir() / f"{name}.log", bootloader_sha256=bootloader_sha256())
    rs.set_board_process({"pid": b.proc.pid, "sock_dir": b.sock_dir, "flash": str(flash), "started": rs.utc()})
    rs.motion_off("the controller started")
    b.cont()
    return b


DOWNGRADE_REFUSED = "erased due to downgrade prevention"


def swap_type(lines):
    """MCUboot's swap type of one start. It logs `Swap type: test` (or `perm`) before its downgrade check
    (boot/bootutil/src/loader.c, check_downgrade_prevention()), so an image that check erased is not a swap."""
    if any(DOWNGRADE_REFUSED in ln for ln in lines):
        return "refused (downgrade prevention)"
    for ln in lines:
        if "Swap type:" in ln:
            return ln.rsplit(":", 1)[1].strip()
    return None


def running(b, flash):
    """The image the board runs: its sequence number and self-test result over the link, the primary slot's trailer.
    The self-test result is register 0x06 once it is final (Board.selftest_result): read at once it is 0 before the
    self-test has finished too, and a confirmed image's trailer says so before the firmware runs. The sequence number
    is read after that wait, and both values come from one start of the board: after a reset in between (a trial that
    fails during the wait, then MCUboot goes back) both are read again."""
    end = time.time() + BOOT_WAIT_S
    while True:
        starts = len(b.boots())
        st = b.selftest_result(20)
        seq = b.read_register(board.REG_SEQUENCE, 20)
        if len(b.boots()) == starts:
            break
        if time.time() > end:
            raise GateError("the board kept starting again while the running image was read")
    img = running_image(flash)
    return {"sequence": seq, "selftest": st, "build_digest": img["build_digest"], "confirmed": img["confirmed"],
            "slot_sequence": img["sequence"]}


def run_trial(b, flash, new_seq, new_build):
    """MCUboot's first start after a write: a test swap, then the image confirms itself, or the board resets (its
    failed self-test, the watchdog, or the gate's time-out through the monitor) and MCUboot goes back."""
    first = b.wait_boots(1, BOOT_WAIT_S)
    out = {"swap": [swap_type(first)], "timeout_s": trial_timeout_s()}
    if out["swap"][0] != "test":
        out["trial"] = "not started: the bootloader did not swap the image in"
        out["bootloader"] = [ln for ln in first if ln.startswith("E:") or DOWNGRADE_REFUSED in ln]
    else:
        t0 = time.time()
        while True:
            if len(b.boots()) >= 2:  # first: a revert in progress must not read as a confirmation
                out["trial"] = "the board reset itself before the image confirmed"
                break
            # The build too: with an equal sequence number, the old image back in the slot would look the same.
            img = running_image(flash)
            if (img["sequence"], img["build_digest"], img["confirmed"]) == (new_seq, new_build, True):
                out["trial"], out["confirm_after_s"] = "confirmed", round(time.time() - t0, 2)
                break
            if time.time() - t0 >= out["timeout_s"]:
                b.system_reset()
                out["trial"] = f"not confirmed within {out['timeout_s']:g} s: reset through the monitor"
                break
            time.sleep(0.02)
        if out["trial"] != "confirmed":
            out["swap"].append(swap_type(b.wait_boots(2, BOOT_WAIT_S)))
    out["kept"] = running(b, flash)
    kept = out["kept"]
    if (kept["sequence"], kept["build_digest"], kept["confirmed"]) == (new_seq, new_build, True):
        # The firmware confirms only after its whole self-test passed; a result that is not 0 is not taken as passed.
        out["result"] = "confirmed" if kept["selftest"] == 0 else "confirmed, self-test failed"
    else:
        out["result"] = "reverted" if out["swap"][-1] == "revert" else "not swapped"
    return out


@contextlib.contextmanager
def bench_action(action, why, token):
    """An action of the bench itself (power): one at a time, no approval, the lease checked under the lock that starts
    it; a failure leaves the target unknown."""
    with rs.locked():
        rs.check_lease(token)
        ready_target(action)
        rs.set_target("busy", why, action=action, digest="", request=None, pid=os.getpid())
    try:
        yield
    except BaseException as e:
        rs.end(None, "unknown", f"{action} failed: {e}")
        raise


def power(on, token):
    flash = flash_path()
    if on:
        bootloader()  # before the action: a bootloader the board would not start leaves the target as it is
    with bench_action("power", "starting the board" if on else "stopping the board", token):
        stop_qemu(flash)
        if not on:
            rs.end(None, "off", "the board was stopped")
            return {"state": "off"}
        b = start_board(flash, f"power-{rs.utc()}")
        try:
            lines = b.wait_boots(1, BOOT_WAIT_S)
            img = running(b, flash)
        finally:
            detach(b)
        rs.set_image(img)
        rs.end(None, "known", f"the board runs sequence {img['sequence']} (swap {swap_type(lines)})")
        return img


# ---- the flash ------------------------------------------------------------------------------------------------------

def authorize(action, digest, detail, conditions, token):
    """A person's approval at the console for this digest, with the physical gate before and after it. The request is
    the lease's only open one (rs.new_request)."""
    why = conditions(rs.robot())
    rs.record("gate", action=action, digest=digest, stage="before the request", passed=not why, why=why)
    if why:
        raise GateError("physical gate: " + "; ".join(why))
    req = rs.new_request(action, digest, detail, lease=token)
    dec = rs.wait_decision(req["id"])
    if dec["verdict"] != "approved":
        raise GateError(f"refused ({dec['by']}): {dec['reason'] or 'no reason given'}")
    if dec["digest"] != digest or dec["action"] != action:
        raise GateError("the approval is not for this action and digest")
    why = conditions(rs.robot())
    rs.record("gate", action=action, digest=digest, stage="after the approval", passed=not why, why=why, id=req["id"])
    if why:
        raise GateError("physical gate after the approval: " + "; ".join(why))
    return req["id"]


def backup(flash, rid):
    """A copy of the whole flash file in backups/, checked against the file's SHA-256."""
    digest = sha256_file(flash)
    dst = rs.state_dir() / "backups" / f"{time.strftime('%Y%m%dT%H%M%S')}-{rid}-{digest[:12]}.bin"
    shutil.copyfile(flash, dst)
    os.chmod(dst, 0o600)
    if sha256_file(dst) != digest:
        raise GateError(f"the backup {dst.name} does not have the flash file's SHA-256")
    rs.record("backup", id=rid, file=dst.name, sha256=digest)
    return dst, digest


def write_secondary(flash, payload, rid):
    """Writes the payload into the secondary slot, one 4 KiB sector at a time (RB1_SECTOR_WRITE_S emulates a flash
    part's programming time; 0 by default), and reads it back. Never retried."""
    delay = float(os.environ.get("RB1_SECTOR_WRITE_S", "0"))
    rs.record("write", id=rid, slot="secondary", offset=board.SECONDARY_OFF, size=len(payload), stage="started")
    with open(flash, "r+b") as f:
        for i in range(0, len(payload), SECTOR):
            f.seek(board.SECONDARY_OFF + i)
            f.write(payload[i:i + SECTOR])
            f.flush()
            os.fsync(f.fileno())
            if delay:
                time.sleep(delay)
    back = mf.sha256(slot_bytes(flash, board.SECONDARY_OFF))
    rs.record("write", id=rid, slot="secondary", stage="read back", sha256=back)
    return back


class NotWritten(GateError):
    """A refusal after the approval but before anything was written."""


def sequence_problem(sequence, build_digest, now):
    """The sequence-number rule against the image in the primary slot: lower is refused; equal only for the same build
    (a re-flash), since the sequence number is also the MCUboot build number and two builds must not share it."""
    if now["sequence"] is None:
        return None
    if now.get("version") != HEADER_VERSION:
        # Written around the gate: MCUboot compares this version first, so it would erase every 1.0.0 image the gate
        # lets through (Qiang's review of #99, suggestion 1).
        return (f"the running image's header version is {now.get('version')}, not {HEADER_VERSION}: the bootloader "
                f"would refuse every {HEADER_VERSION} image; restore a backup at the operator console")
    if sequence < now["sequence"]:
        return f"sequence number {sequence} is lower than the running image's {now['sequence']}"
    if sequence == now["sequence"] and build_digest != now["build_digest"]:
        return (f"sequence number {sequence} is the running image's, for another build ({build_digest[:12]}, running "
                f"{str(now['build_digest'])[:12]}); only a re-flash of the same build may keep it")
    return None


def begin(action, rid, digest, token, check=None):
    """rs.begin at the time of use (target, lease, check() under the lock); a refusal is recorded like the others."""
    try:
        rs.begin(rid, action, digest, os.getpid(), token=token, check=check)
    except GateError as e:
        refuse(action, f"at the start, after the approval: {e}", digest=digest, id=rid)


def before_write(action, rid, conditions, flash):
    """The physical gate once more, right before the write, and no QEMU on the flash file (one may have been started
    since stop_qemu). Nothing is written yet, so a refusal raises NotWritten."""
    why = conditions(rs.robot())
    try:
        why += [f"QEMU {pid} runs on the flash file" for pid in _strays(flash)]
    except GateError as e:
        why.append(str(e))
    rs.record("gate", action=action, id=rid, stage="before the write", passed=not why, why=why)
    if why:
        raise NotWritten("physical gate before the write: " + "; ".join(why))


def not_written(action, rid, flash, e):
    """Ends an action refused before its write: the target goes back to its state before the action. QEMU was stopped
    for the write, so a board that ran is started again; then the refusal is recorded."""
    previous = rs.target().get("before", "off")
    b = None
    try:
        if previous == "known":
            b = start_board(flash, f"{rid}-restart")
            b.wait_boots(1, BOOT_WAIT_S)
            img = running(b, flash)
            rs.set_image(img)
            rs.end(rid, "known", f"{action} refused before the write; the board runs sequence {img['sequence']}")
        else:
            rs.end(rid, "off", f"{action} refused before the write")
    except BaseException as err:
        rs.end(rid, "unknown", f"{action} refused before the write, then the board did not start again: {err}")
        raise
    finally:
        if b:
            detach(b)
    refuse(action, str(e), id=rid)


def flash(manifest_path, image_path, results, token):
    """The flash gate. Returns the entry it appended to the action record; raises GateError when it refuses."""
    rs.check_lease(token)
    ready_target("flash")
    fl = flash_path()
    key = os.environ.get("RB1_MANIFEST_KEY")
    if not key:
        refuse("flash", "RB1_MANIFEST_KEY (the key manifests are signed with) is not set")
    try:
        m = mf.load(manifest_path, key)
    except mf.ManifestError as e:
        refuse("flash", f"manifest: {e}", manifest=str(manifest_path))
    payload = pathlib.Path(image_path).read_bytes()  # what is checked is what is written: these bytes, read once
    digest = mf.sha256(payload)
    if digest != m["payload-digest"] or len(payload) != m["payload-size"]:
        refuse("flash", f"the image is {digest[:12]} ({len(payload)} bytes), the manifest's payload is "
                        f"{m['payload-digest'][:12]} ({m['payload-size']} bytes)")
    info = image_info(payload)
    if not info or info["sequence"] != m["sequence-number"] or info["build_digest"] != m["build-digest"]:
        refuse("flash", "the image's header and contents are not the manifest's sequence number and build",
               digest=digest)
    if info["version"] != HEADER_VERSION:
        refuse("flash", f"the image's header version is {info['version']}, not {HEADER_VERSION}: images are signed "
                        f"{HEADER_VERSION}+<sequence>, and the bootloader compares major.minor.revision before the "
                        "sequence number, so the gate's sequence rule would not be the bootloader's", digest=digest)
    now = running_image(fl)
    why = sequence_problem(m["sequence-number"], m["build-digest"], now)
    if why:
        refuse("flash", why, digest=digest)
    problems, commit = check_results(results, m["build-digest"], os.environ.get("RB1_TWIN_VERSION"))
    if problems:
        refuse("flash", "check results: " + "; ".join(problems), digest=digest)
    detail = {"manifest": m["manifest"], "manifest_sha256": m["manifest-sha256"],
              "source_commit": commit, "running": now}
    try:
        rid = authorize("flash", digest, detail, flash_conditions, token)
    except GateError as e:
        refuse("flash", str(e), digest=digest)

    def still():  # at the time of use, under the lock: the image may have changed during the approval wait
        problem = sequence_problem(m["sequence-number"], m["build-digest"], running_image(fl))
        if problem:
            raise GateError(problem)
    begin("flash", rid, digest, token, still)
    b = None
    try:
        stop_qemu(fl)
        rs.record("qemu", id=rid, state="stopped")
        cal = calibration(fl)
        bak, before = backup(fl, rid)
        before_write("flash", rid, flash_conditions, fl)
        back = write_secondary(fl, payload, rid)
        if back != digest:
            raise GateError(f"read back {back[:12]}, the manifest's payload is {digest[:12]}; not retried")
        if calibration(fl) != cal:
            raise GateError("the calibration area changed")
        b = start_board(fl, rid)
        trial = run_trial(b, fl, m["sequence-number"], m["build-digest"])
        if calibration(fl) != cal:
            raise GateError("the calibration area changed during the trial start")
        rs.motion_off("after the flash")
        rs.set_image(trial["kept"])
        entry = {"id": rid, "result": trial["result"], "trial": trial["trial"], "swap": trial["swap"],
                 "kept": trial["kept"], "timeout_s": trial["timeout_s"],
                 "digests": {"manifest": m["manifest-sha256"], "payload": digest, "build": m["build-digest"],
                             "read_back": back, "flash_before": before, "backup": before, "calibration": cal},
                 "backup": bak.name, "sequence": m["sequence-number"], "source_commit": commit}
        if "confirm_after_s" in trial:
            entry["confirm_after_s"] = trial["confirm_after_s"]
        rs.record("flash", **entry)
        rs.end(rid, "known", f"flash {trial['result']}: the board runs sequence {trial['kept']['sequence']}")
        return entry
    except NotWritten as e:
        not_written("flash", rid, fl, e)
    except BaseException as e:
        rs.motion_off("after a failed flash")
        rs.record("flash", id=rid, result="failed", why=str(e), digests={"payload": digest})
        rs.end(rid, "unknown", f"flash failed: {e}")
        raise
    finally:
        if b:
            detach(b)


# ---- the test move ---------------------------------------------------------------------------------------------------

def telemetry(buf):
    """(tilt 0.01 deg, rate 0.1 deg/s, left mm/s, right mm/s, travel mm, battery mV, flags) of every telemetry frame
    [RB1-NOTES p.5 §4.3]."""
    out, i = [], 0
    while i + 4 <= len(buf):
        if buf[i] != 0xA5:
            i += 1
            continue
        n = buf[i + 2]
        if i + 4 + n > len(buf):
            break
        body = buf[i + 1:i + 3 + n]
        if board.crc8(body) == buf[i + 3 + n]:
            if body[0] == TELEMETRY and n == 16:
                out.append(struct.unpack_from("<hhhhiHH", body, 2))
            i += 4 + n
        else:
            i += 1
    return out


def move(token, speed_mm_s=100, turn=0, seconds=1.0):
    """A test move: the drive command over the link while the motion switch is on, and the firmware's answer in its
    telemetry. The emulated board has no sensors or motors: its IMU stand-in reads the robot on its stand, where the
    firmware does not balance, so it enables motion but ignores the drive target. Turning the switch off at the console,
    taking the robot off its stand or leaving stops the move at once."""
    rs.check_lease(token)
    if not (abs(speed_mm_s) <= MOVE_MAX_SPEED_MM_S and abs(turn) <= MOVE_MAX_TURN_DECIDEG_S
            and 0 < seconds <= MOVE_MAX_S):
        refuse("move", f"a test move is at most {MOVE_MAX_SPEED_MM_S} mm/s, {MOVE_MAX_TURN_DECIDEG_S / 10:g} deg/s and "
                       f"{MOVE_MAX_S} s: {speed_mm_s} mm/s, {turn / 10:g} deg/s, {seconds:g} s asked")
    ready_target("move")
    info = rs.board_process()
    if not info:
        refuse("move", "the board is not running")
    img = running_image(flash_path())
    if not img["build_digest"] or not img["confirmed"]:
        refuse("move", "the board runs no confirmed image")
    # The self-test result the bench read, once final, when it last started this image (power, flash, recovery).
    known = rs.robot()["image"] or {}
    if known.get("build_digest") != img["build_digest"] or known.get("selftest") != 0:
        refuse("move", f"the running image's self-test has not passed (register 0x06 = {known.get('selftest')})")
    detail = {"build_digest": img["build_digest"], "sequence": img["sequence"], "speed_mm_s": speed_mm_s,
              "turn_decideg_s": turn, "seconds": seconds}
    try:
        rid = authorize("move", img["build_digest"], detail, move_conditions, token)
    except GateError as e:
        refuse("move", str(e), digest=img["build_digest"])

    def still():  # the board still runs the approved build, and the physical gate holds
        now = running_image(flash_path())
        if not rs.board_process() or now["build_digest"] != img["build_digest"]:
            raise GateError("the board no longer runs the approved build")
        why = move_conditions(rs.robot())
        if why:
            raise GateError("physical gate: " + "; ".join(why))
    begin("move", rid, img["build_digest"], token, still)
    b = None
    try:
        b = attach(info, logs_dir() / f"{rid}.log")
        drive = board.frame(FRAME_DRIVE, struct.pack("<hh", speed_mm_s, turn))
        start, stopped, sent = len(b.output()), "after its time", False
        t0 = time.time()
        try:
            while time.time() - t0 < seconds:
                why = move_conditions(rs.robot())  # before every frame, the first `motion 1` included
                if why:
                    stopped = "stopped: " + "; ".join(why)
                    break
                if not sent:
                    b.serial.sendall(board.frame(FRAME_MOTION, b"\x01"))
                    sent = True
                b.serial.sendall(drive)
                time.sleep(0.1)
        finally:  # whatever ended the move, an exception included
            b.serial.sendall(board.frame(FRAME_STOP) + board.frame(FRAME_MOTION, b"\x00"))
        during = telemetry(b.output()[start:])
        # Telemetry sent before the firmware read `motion 0` still shows motion on: wait for the last frame to clear.
        mark, end, after = len(b.output()), time.time() + 2, []
        while time.time() < end:
            time.sleep(0.1)
            after = telemetry(b.output()[mark:])
            if after and not after[-1][6] & FLAG_MOTION_ENABLED:
                break
        answer = {"frames": len(during), "motion_enabled": any(f[6] & FLAG_MOTION_ENABLED for f in during),
                  "on_stand": bool(during) and bool(during[-1][6] & FLAG_ON_STAND),
                  "max_wheel_mm_s": max((max(abs(f[2]), abs(f[3])) for f in during), default=None),
                  "battery_mv": during[-1][5] if during else None,
                  "motion_disabled_after": bool(after) and not after[-1][6] & FLAG_MOTION_ENABLED}
        entry = {"id": rid, "build_digest": img["build_digest"], "sequence": img["sequence"], "stopped": stopped,
                 "command": {"speed_mm_s": speed_mm_s, "turn_decideg_s": turn, "seconds": seconds}, "answer": answer}
        rs.record("move", **entry)
        rs.end(rid, "known", f"test move done ({stopped})")
        return entry
    except BaseException as e:
        rs.record("move", id=rid, result="failed", why=str(e))
        rs.end(rid, "unknown", f"test move failed: {e}")
        raise
    finally:
        if b:
            detach(b)


# ---- a request that returns at once, and its status ------------------------------------------------------------------

SUBMIT_WAIT_S = 60  # until the gate process has made its request: the checks before it only read files
REQUEST_ID = re.compile(r"[0-9]{8}T[0-9]{6}-(flash|move|recover)-[0-9a-f]{4}")


def _request_of(pid, since):
    """The request the process pid made at or after `since` (the request ids' time format), or None."""
    for p in sorted((rs.state_dir() / "requests").glob("*.json")):
        if p.name >= since:
            r = rs.read_json(p)
            if r and r.get("pid") == pid:
                return r
    return None


def submit(action, argv):
    """`gate.py flash|move --submit`: the same command without --submit runs as a process in a session of its own,
    which makes the request, waits for the person's answer and carries the action out (or refuses), exactly as the
    blocking command does. It inherits this environment, RB1_LEASE included: the token is never on its command line.
    This returns once that process has made its request, or raises GateError when it refused without one. The request's
    pid is that process: a request whose process ended expires (rs.requester_gone), and a busy target whose process was
    killed becomes unknown (rs.target)."""
    since = time.strftime("%Y%m%dT%H%M%S")
    log = logs_dir() / f"{since}-{action}-{secrets.token_hex(4)}.out"
    with open(log, "x") as f:
        p = subprocess.Popen([sys.executable, *(["-I"] if sys.flags.isolated else []), str(pathlib.Path(__file__)),
                              *(a for a in argv if a != "--submit")], stdin=subprocess.DEVNULL, stdout=f,
                             stderr=subprocess.STDOUT, start_new_session=True)
    end = time.time() + SUBMIT_WAIT_S
    while True:
        ended = p.poll() is not None  # first: a process seen ended has made every request it will make
        req = _request_of(p.pid, since)
        if req:
            os.replace(log, logs_dir() / f"{req['id']}.out")
            return {**status(req["id"]), "tier": req["tier"], "detail": req["detail"],
                    "expires": rs.utc(req["expires"])}
        if ended:
            lines = log.read_text(errors="replace").strip().splitlines()
            last = lines[-1] if lines else ""
            if p.returncode == 1 and last.startswith("refused: "):
                raise GateError(last[len("refused: "):])
            raise GateError(f"the gate process ended with exit {p.returncode}: {last} (logs/{log.name})")
        if time.time() > end:
            p.kill()
            p.wait()
            raise GateError(f"the gate process made no request within {SUBMIT_WAIT_S} s (logs/{log.name})")
        time.sleep(0.05)


def status(rid):
    """Where request rid stands: pending, approved (being carried out), refused, expired, done or failed, with why and
    the target's state. Read in this order: whether the process that carries it out still runs, the target, the
    decision, the action record; a process seen ended has written everything it will, so what is read after is
    complete."""
    if not isinstance(rid, str) or not REQUEST_ID.fullmatch(rid):
        raise GateError("not a request id")
    r = rs.request(rid)
    if not r:
        raise GateError(f"no request {rid}")
    gone = rs.requester_gone(r)
    t = rs.target()
    dec = rs.decision(rid)
    mine = [e for e in rs.records() if e.get("id") == rid]
    out = {"request_id": rid, "action": r["action"], "digest": r["digest"], "target": t["state"]}
    if t["state"] == "busy" and t.get("request") == rid:  # its result may be recorded already; the action ends after
        return {**out, "status": "approved", "why": f"approved by {dec['by']}; the gate carries it out"}
    final = [e for e in mine if e["event"] == r["action"]]
    if final:
        if final[-1].get("result") == "failed":
            return {**out, "status": "failed", "why": final[-1].get("why")}
        return {**out, "status": "done", "result": final[-1]}
    refusals = [e for e in mine if e["event"] == "gate" and e.get("passed") is False]
    if refusals:
        e = refusals[-1]
        why = e["why"] if isinstance(e["why"], str) else f"physical gate {e.get('stage')}: " + "; ".join(e["why"])
        return {**out, "status": "refused", "why": why}
    if not dec:
        if gone:
            return {**out, "status": "expired", "why": "the process that asked has ended"}
        if time.time() >= r["expires"]:
            return {**out, "status": "expired", "why": f"no answer at the operator console within {r['timeout_s']:g} s"}
        return {**out, "status": "pending", "expires_in_s": round(r["expires"] - time.time(), 1)}
    if dec["verdict"] == "refused":
        if dec["by"] == rs.TIMED_OUT:
            return {**out, "status": "expired", "why": dec["reason"]}
        return {**out, "status": "refused", "why": f"refused ({dec['by']}): {dec['reason'] or 'no reason given'}"}
    if not gone:
        return {**out, "status": "approved", "why": f"approved by {dec['by']}; the gate carries it out"}
    return {**out, "status": "failed", "why": f"approved, but the process carrying it out ended without a result; the "
                                              f"target is {t['state']}: {t['why']}"}


# ---- reads for the console: the facts for a reconcile (recovery itself is in console.py) ---------------------------

def probe():
    """The facts a person checks before a reconcile: QEMU (the bench's, and any other on the flash file), both slots,
    the calibration area, the running image over the link."""
    fl = flash_path()
    info = rs.board_process()
    try:
        others = sorted(set(_strays(fl)) - {info and int(info["pid"])})
    except GateError as e:
        others = [str(e)]
    on_flash = False
    if info:  # board.json's flash file is RB1_FLASH, by file identity
        with contextlib.suppress(OSError, KeyError, TypeError):
            on_flash = os.path.samefile(info["flash"], fl)
    facts = {"flash": str(fl), "flash_sha256": sha256_file(fl), "calibration_sha256": calibration(fl),
             "primary": board.slot_state(fl, board.PRIMARY_OFF), "secondary": board.slot_state(fl, board.SECONDARY_OFF),
             "primary_image": running_image(fl), "qemu_running": bool(info) or bool(others),
             "bench_qemu": info and int(info["pid"]), "bench_qemu_flash": info and info.get("flash"),
             "bench_qemu_on_flash": on_flash, "other_qemu": others}
    if info:
        try:
            b = attach(info)
            try:
                st = b.selftest_result(5)  # first: both values after its wait (running())
                facts["link"] = {"sequence": b.read_register(board.REG_SEQUENCE, 5), "selftest": st}
            finally:
                detach(b)
        except (GateError, TimeoutError, OSError) as e:
            facts["link"] = f"no answer: {e}"
    return facts


def reconciled(facts):
    """The state a reconcile records from the facts: off when no QEMU runs on the flash file; known when only the
    bench's runs, board.json gives RB1_FLASH as its flash file, and its link answers. Anything else is not a state the
    bench can name (GateError)."""
    if not facts["qemu_running"]:
        return "off"
    if facts["bench_qemu"] and not facts.get("bench_qemu_on_flash"):
        raise GateError(f"the bench's QEMU (board.json) runs on {facts.get('bench_qemu_flash')}, not on the flash file "
                        f"{facts['flash']} (RB1_FLASH): stop it, then reconcile again")
    if facts["bench_qemu"] and not facts["other_qemu"] and isinstance(facts.get("link"), dict):
        return "known"
    if facts["other_qemu"]:
        raise GateError(f"another QEMU runs on the flash file ({facts['other_qemu']}): stop it, then reconcile again")
    raise GateError(f"the bench's QEMU runs, but its link does not answer ({facts.get('link')}): stop it, then "
                    "reconcile again")


# ---- command line ---------------------------------------------------------------------------------------------------

def state():
    return {"robot": rs.robot(), "target": rs.target(), "lease": rs.lease() and {
        k: rs.lease()[k] for k in ("holder", "acquired", "expires")}, "pending": rs.pending(),
        "bootloader": bootloader_ready()}


def main(argv=None):
    # No abbreviations: submit() takes --submit out by its exact spelling.
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0], allow_abbrev=False)
    ap.add_argument("cmd", choices=("state", "lease", "power", "flash", "move", "status", "log"))
    ap.add_argument("args", nargs="*")
    ap.add_argument("--results")
    ap.add_argument("--speed", type=int, default=100)
    ap.add_argument("--turn", type=int, default=0)
    ap.add_argument("--seconds", type=float, default=1.0)
    ap.add_argument("--submit", action="store_true", help="return once the request is made; `status` tells the rest")
    ap.add_argument("-n", type=int, default=20)
    argv = sys.argv[1:] if argv is None else list(argv)
    a = ap.parse_args(argv)
    token = os.environ.get("RB1_LEASE", "")
    try:
        if a.cmd in ("flash", "move") and a.submit and (a.cmd == "move" or len(a.args) == 2):
            print(json.dumps(submit(a.cmd, argv), indent=1))
            return 0
        if a.cmd == "state":
            print(json.dumps(state(), indent=1))
        elif a.cmd == "lease" and len(a.args) == 2 and a.args[0] == "acquire":
            print(json.dumps(rs.acquire_lease(a.args[1])))
        elif a.cmd == "lease" and a.args == ["release"]:
            rs.release_lease(token)
        elif a.cmd == "power" and a.args in (["on"], ["off"]):
            print(json.dumps(power(a.args[0] == "on", token)))
        elif a.cmd == "flash" and len(a.args) == 2:
            print(json.dumps(flash(a.args[0], a.args[1], a.results, token), indent=1))
        elif a.cmd == "move":
            print(json.dumps(move(token, a.speed, a.turn, a.seconds), indent=1))
        elif a.cmd == "status" and len(a.args) == 1:
            print(json.dumps(status(a.args[0]), indent=1))
        elif a.cmd == "log":
            for e in rs.records()[-a.n:]:
                print(json.dumps(e))
        else:
            ap.print_usage(sys.stderr)
            return 2
    except GateError as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
