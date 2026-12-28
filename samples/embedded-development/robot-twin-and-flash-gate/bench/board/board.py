#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The emulated controller board (build plan item 4): its flash file, signed images, and QEMU running MCUboot.

The flash is a 16 MiB host file that QEMU maps as mps2-an385's PSRAM at 0x21000000 (memory-backend-file,share=on);
MCUboot and the firmware see it through Zephyr's flash simulator. Offsets are those of the robot notes
[RB1-NOTES p.6 §5.1]. MCUboot is not in the file: QEMU loads bootloader.bin with -kernel at every start, and Board
starts only a bootloader.bin with the SHA-256 its bootloader-record.json records.

    board.py flash new FLASH                         16 MiB of 0xff, with a calibration record (make-calibration.py)
    board.py flash factory FLASH IMAGE.bin SEQ        IMAGE signed, written to the primary slot and marked confirmed
    board.py flash secondary FLASH IMAGE.bin SEQ      IMAGE signed as a test image, written to the secondary slot
    board.py flash show FLASH                         version, sequence number and trailer of both slots
    board.py run FLASH --bootloader bootloader.bin    start QEMU and print the serial output until Ctrl-C

The signing key is the bench's test key (--key, or RB1_KEY); `imgtool` is MCUboot's signing tool. Signing belongs to
the build server (build plan item 6); here the bench signs for its own tests.
"""
import argparse
import hashlib
import json
import os
import pathlib
import re
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
SAMPLE = HERE.parents[1]
MAKE_CALIBRATION = SAMPLE / "reference-project" / "tools" / "make-calibration.py"

PSRAM_BASE = 0x21000000
FLASH_SIZE = 16 * 1024 * 1024
CAL_OFF, CAL_SIZE = 0x0000C000, 0x1000
PRIMARY_OFF, SECONDARY_OFF, SLOT_SIZE = 0x00010000, 0x00050000, 0x00040000
SCRATCH_OFF, SCRATCH_SIZE = 0x00090000, 0x2000
HEADER_SIZE = 0x200
IMAGE_MAGIC = 0x96F3B83D
TRAILER_MAGIC = bytes.fromhex("77c295f360d2ef7f3552500f2cb67980")
# MCUboot 2.5.0, swap using scratch, BOOT_MAX_ALIGN 8: the magic ends the slot, image-ok is 8 bytes before it and
# copy-done 8 bytes before that (reference-project/src/boot.h).
IMAGE_OK_OFF = SLOT_SIZE - 16 - 8
COPY_DONE_OFF = IMAGE_OK_OFF - 8

# The firmware's link (RB1-NOTES §4): frames 0xA5 type length payload crc8.
FRAME_READ, FRAME_VALUE, FRAME_TELEMETRY = 0x20, 0x21, 0x30
REG_SEQUENCE, REG_SELFTEST = 0x02, 0x06
# A telemetry frame every 20 ms of firmware time [RB1-NOTES p.5 §4.3], and the self-test's result in register 0x06
# within 2 s of starting [RB1-NOTES p.6 §5.5]. Register 0x06 has no "pending" value: fw_init() clears it, so before
# the self-test (the known-answer test and the confirmation included) has finished it reads 0, "all passed", too.
TELEMETRY_PERIOD_S = 0.02
SELFTEST_BUDGET_S = 2.0

# -icount shift=5,align=on: one instruction is 32 ns of virtual time, and align keeps the virtual clock from running
# ahead of the wall clock (without it one second of firmware time took about 0.3 s). The guest can still fall behind
# on a loaded host, so every wall-clock wait here is an upper bound with margin, never a measurement.
ICOUNT = "shift=5,align=on"


# ---- the flash file ---------------------------------------------------------------------------------------------

def new_flash(path, balance_angle_deg=1.5):
    """A fresh flash file: 16 MiB erased to 0xff (a new file of zeros would read as a bad trailer) with a calibration
    record from reference-project/tools/make-calibration.py in the calibration area."""
    with tempfile.TemporaryDirectory() as tmp:
        cal = pathlib.Path(tmp) / "cal.bin"
        subprocess.run([sys.executable, str(MAKE_CALIBRATION), "--balance-angle-deg", str(balance_angle_deg),
                        "--out", str(cal)], check=True)
        area = cal.read_bytes()
    if len(area) != CAL_SIZE:
        raise ValueError(f"make-calibration.py wrote {len(area)} bytes, not {CAL_SIZE}")
    buf = bytearray(b"\xff" * FLASH_SIZE)
    buf[CAL_OFF:CAL_OFF + CAL_SIZE] = area
    pathlib.Path(path).write_bytes(buf)


def write_slot(path, off, image):
    """Writes a whole signed slot image (imgtool --pad makes it exactly one slot) at a slot's offset."""
    if off not in (PRIMARY_OFF, SECONDARY_OFF):
        raise ValueError(f"{off:#x} is not a slot")
    if len(image) != SLOT_SIZE:
        raise ValueError(f"a slot image is {SLOT_SIZE} bytes, this one {len(image)}")
    with open(path, "r+b") as f:
        f.seek(off)
        f.write(image)


def read(path, off, n):
    with open(path, "rb") as f:
        f.seek(off)
        return f.read(n)


def slot_state(path, off):
    """What MCUboot and the firmware read in a slot: the header's version and build number (the notes' sequence
    number), the trailer magic, image-ok and copy-done."""
    hdr = read(path, off, 32)
    magic, = struct.unpack_from("<I", hdr, 0)
    state = {"header": magic == IMAGE_MAGIC}
    if state["header"]:
        major, minor, rev, build = struct.unpack_from("<BBHI", hdr, 20)
        state.update(version=f"{major}.{minor}.{rev}", sequence=build)
    tail = read(path, off + COPY_DONE_OFF, SLOT_SIZE - COPY_DONE_OFF)
    m = tail[-16:]
    state["magic"] = "good" if m == TRAILER_MAGIC else "erased" if m == b"\xff" * 16 else "bad"
    state["copy_done"] = tail[0]
    state["image_ok"] = tail[8]
    return state


# ---- images -----------------------------------------------------------------------------------------------------

def sign(image_bin, key, sequence, confirm=False, imgtool=None, version="1.0.0"):
    """The signed slot image of a firmware .bin, as the robot notes give it [RB1-NOTES p.6 §5.3]: MCUboot's 512-byte
    header (--pad-header, since the image is linked 0x200 bytes into the slot), the build number as the sequence
    number, padded to the slot with the trailer magic (--pad: a pending test swap) and, for a factory image in the
    primary slot, image-ok set (--confirm). The version is always 1.0.0; only the boot-path tests give another, to
    show that MCUboot compares major.minor.revision before the build number."""
    imgtool = imgtool or os.environ.get("IMGTOOL", "imgtool")
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "signed.bin"
        cmd = [imgtool, "sign", "--key", str(key), "--header-size", "0x200", "--pad-header", "--pad",
               "--align", "4", "--slot-size", "0x40000", "--version", f"{version}+{sequence}"]
        if confirm:
            cmd.append("--confirm")
        subprocess.run(cmd + [str(image_bin), str(out)], check=True, stdout=subprocess.DEVNULL)
        return out.read_bytes()


def elf_symbols(path):
    """Function and object symbols of a 32-bit little-endian ELF, name -> address (Thumb bit cleared)."""
    data = pathlib.Path(path).read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        raise ValueError(f"{path} is not a 32-bit little-endian ELF")
    shoff, = struct.unpack_from("<I", data, 0x20)
    shentsize, shnum = struct.unpack_from("<HH", data, 0x2E)
    sections = [struct.unpack_from("<IIIIIIIIII", data, shoff + i * shentsize) for i in range(shnum)]
    syms = {}
    for sh in sections:
        if sh[1] != 2:  # SHT_SYMTAB
            continue
        strtab = sections[sh[6]]
        for i in range(sh[5] // 16):
            name_off, value, _size, info, _other, _shndx = struct.unpack_from("<IIIBBH", data, sh[4] + i * 16)
            if info & 0xF in (1, 2):  # STT_OBJECT, STT_FUNC
                start = strtab[4] + name_off
                name = data[start:data.index(b"\0", start)].decode()
                syms[name] = value & ~1 if info & 0xF == 2 else value
    return syms


# ---- the link -----------------------------------------------------------------------------------------------------

def crc8(body):
    c = 0
    for x in body:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def frame(ftype, payload=b""):
    body = bytes([ftype, len(payload)]) + payload
    return b"\xa5" + body + bytes([crc8(body)])


def frames(buf):
    """(type, payload) of every frame in buf with a good CRC, in order."""
    out, i = [], 0
    while i + 4 <= len(buf):
        if buf[i] != 0xA5:
            i += 1
            continue
        n = buf[i + 2]
        if i + 4 + n > len(buf):
            break
        body = buf[i + 1:i + 3 + n]
        if crc8(body) == buf[i + 3 + n]:
            out.append((body[0], bytes(body[2:])))
            i += 4 + n
        else:
            i += 1
    return out


def value_frames(buf):
    """(register, value) of every value frame in buf, in order."""
    return [(p[0], struct.unpack_from("<I", p, 1)[0]) for t, p in frames(buf) if t == FRAME_VALUE and len(p) == 5]


# ---- QEMU ---------------------------------------------------------------------------------------------------------

# The settings the bench relies on for the sequence rule [RB1-NOTES p.6 §5.4] (bench/tools/mcuboot/mcuboot.conf).
DOWNGRADE_CONFIG = ("CONFIG_MCUBOOT_DOWNGRADE_PREVENTION", "CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER")


def bootloader_config_problem(record):
    """Why the bootloader of a bootloader-record.json lacks downgrade prevention, or None. A record written before #99
    matches its bootloader.bin but was built without it (MarkLee0's review of #99, point 1). The record is what
    build-mcuboot.sh wrote: this catches an old build, not an edited record."""
    try:
        config = json.loads(pathlib.Path(record).read_text())["config"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        return f"no config in {record}: {e}; rebuild the bootloader with bench/tools/build-mcuboot.sh"
    if not isinstance(config, dict):
        return f"no config in {record}; rebuild the bootloader with bench/tools/build-mcuboot.sh"
    off = [f"{k}={config.get(k)}" for k in DOWNGRADE_CONFIG if config.get(k) != "y"]
    if off:
        return (f"{record} records {', '.join(off)}: this bootloader does not refuse a lower sequence number; rebuild "
                "it with bench/tools/build-mcuboot.sh")
    return None


def check_bootloader(path, sha256=None):
    """Refuses a bootloader.bin whose SHA-256 is not the expected one: sha256 when given, else the one its
    bootloader-record.json (bench/tools/build-mcuboot.sh, in the same folder) records. Refuses it too when that
    record does not have downgrade prevention on (bootloader_config_problem)."""
    path = pathlib.Path(path)
    record = path.with_name("bootloader-record.json")
    if sha256 is None:
        try:
            sha256 = json.loads(record.read_text())["files"]["bootloader.bin"]
        except (OSError, ValueError, KeyError) as e:
            raise ValueError(f"no SHA-256 of bootloader.bin in {record}: {e}") from None
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual != sha256:
        raise ValueError(f"{path} has SHA-256 {actual}, not {sha256}: the board does not start it")
    why = bootloader_config_problem(record)
    if why:
        raise ValueError(why)


class Board:
    """One QEMU process on a flash file. It starts paused (-S) so the serial port, the monitor and, with gdb=True,
    the gdbstub are connected before the first instruction; then cont() (or Gdb.cont()) starts it."""

    def __init__(self, flash, bootloader, qemu=None, gdb=False, log=None, extra=(), bootloader_sha256=None):
        check_bootloader(bootloader, bootloader_sha256)
        self.qemu = qemu or os.environ.get("QEMU", "qemu-system-arm")
        # Unix socket paths must stay short (about 100 bytes), so they go to /tmp or a short RB1_SOCK_DIR.
        self.sock_dir = tempfile.mkdtemp(prefix="rb1-board-", dir=os.environ.get("RB1_SOCK_DIR", "/tmp"))
        self.mon_path = os.path.join(self.sock_dir, "mon")
        self.serial_path = os.path.join(self.sock_dir, "serial")
        self.gdb_path = os.path.join(self.sock_dir, "gdb") if gdb else None
        self.cmd = [
            self.qemu, "-machine", "mps2-an385,memory-backend=psram", "-cpu", "cortex-m3",
            "-object", f"memory-backend-file,id=psram,size=16M,mem-path={flash},share=on",
            "-kernel", str(bootloader), "-icount", ICOUNT, "-nographic", "-S",
            "-chardev", f"socket,id=ser0,path={self.serial_path},server=on,wait=off", "-serial", "chardev:ser0",
            "-chardev", f"socket,id=mon0,path={self.mon_path},server=on,wait=off", "-mon", "chardev=mon0",
        ]
        if gdb:
            self.cmd += ["-chardev", f"socket,id=gdb0,path={self.gdb_path},server=on,wait=off",
                         "-gdb", "chardev:gdb0"]
        self.cmd += list(extra)
        self.log = open(log, "wb") if log else None
        self.buf = bytearray()
        self.lock = threading.Lock()
        # QEMU's own messages go to a file: a pipe nobody reads could fill up and stall the guest.
        self.qemu_out = os.path.join(self.sock_dir, "qemu.out")
        with open(self.qemu_out, "wb") as out:
            self.proc = subprocess.Popen(self.cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        self.serial = self._connect(self.serial_path)
        self.mon = self._connect(self.mon_path)
        self.mon.settimeout(10)
        self._mon_read()
        self.reader = threading.Thread(target=self._read_serial, daemon=True)
        self.reader.start()

    def _connect(self, path):
        end = time.time() + 10
        while True:
            s = socket.socket(socket.AF_UNIX)
            try:
                s.connect(path)
                return s
            except OSError:
                s.close()
                if self.proc.poll() is not None or time.time() > end:
                    with open(self.qemu_out, "rb") as f:
                        out = f.read().decode(errors="replace")
                    self.kill()
                    raise RuntimeError(f"QEMU did not open {path}: {out[-500:]}") from None
                time.sleep(0.05)

    def _read_serial(self):
        while True:
            try:
                chunk = self.serial.recv(4096)
            except OSError:
                return
            if not chunk:
                return
            with self.lock:
                self.buf += chunk
            if self.log:
                self.log.write(chunk)
                self.log.flush()

    def _mon_read(self):
        out = b""
        while not out.endswith(b"(qemu) "):
            chunk = self.mon.recv(65536)
            if not chunk:
                break
            out += chunk
        return out.decode(errors="replace")

    def monitor(self, command):
        """One HMP command; returns its output."""
        self.mon.sendall(command.encode() + b"\n")
        return self._mon_read()

    def cont(self):
        self.monitor("cont")

    def system_reset(self):
        self.monitor("system_reset")

    def read_word(self, addr):
        """A 32-bit word of guest memory, through the monitor (xp, a physical address)."""
        text = self.monitor(f"xp /1xw {addr:#x}")
        # QEMU 8.2 pads the address to 16 digits, 11.1 does not.
        for m in re.finditer(r"(?m)^\s*([0-9a-fA-F]+):\s+0x([0-9a-fA-F]+)", text.replace("\r", "\n")):
            if int(m.group(1), 16) == addr:
                return int(m.group(2), 16)
        raise RuntimeError(f"no value in monitor output {text!r}")

    def output(self):
        with self.lock:
            return bytes(self.buf)

    def text(self):
        return self.output().decode("ascii", errors="replace")

    def wait_for(self, predicate, timeout, what):
        end = time.time() + timeout
        while time.time() < end:
            if predicate():
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.05)
        raise TimeoutError(f"{what} not seen within {timeout} s; serial tail: {self.text()[-1500:]!r}")

    def boots(self):
        """MCUboot's log of each start so far: the lines of one start, from its banner to the next."""
        parts = self.text().split("*** Booting MCUboot")[1:]
        return [[ln.strip() for ln in p.splitlines() if ln.startswith(("I:", "W:", "E:"))] for p in parts]

    def wait_boots(self, n, timeout=60):
        """Waits until MCUboot has started n times and jumped to the image the last time."""
        self.wait_for(lambda: len(self.boots()) >= n and any("Jumping to the first image slot" in ln
                                                             for ln in self.boots()[n - 1]),
                      timeout, f"MCUboot start {n}")
        return self.boots()[n - 1]

    def read_register(self, reg, timeout=20):
        """Reads a register over the link [RB1-NOTES p.5 §4.5]: sends `read` until a value frame for it arrives
        after the request."""
        end = time.time() + timeout
        while time.time() < end:
            start = len(self.output())
            self.serial.sendall(frame(FRAME_READ, bytes([reg])))
            t = time.time() + 0.3
            while time.time() < t:
                got = [v for r, v in value_frames(self.output()[start:]) if r == reg]
                if got:
                    return got[0]
                time.sleep(0.02)
        raise TimeoutError(f"no value frame for register {reg:#04x} within {timeout} s")

    def firmware_time_s(self):
        """A lower bound of the firmware time the running image has had: 20 ms for each telemetry frame since
        MCUboot's last jump to it, or since this Board connected when that jump is not in its output. 0 while
        MCUboot runs. The frames come from the main loop, so a hung loop adds no time."""
        out = self.output()
        banner = out.rfind(b"*** Booting MCUboot")
        if banner >= 0:
            jump = out.find(b"Jumping to the first image slot", banner)
            if jump < 0:
                return 0.0
            out = out[jump:]
        return TELEMETRY_PERIOD_S * sum(1 for t, _ in frames(out) if t == FRAME_TELEMETRY)

    def selftest_result(self, timeout=20):
        """Register 0x06 once it is final: read after the running image has had the 2 s of firmware time the robot
        notes give the self-test [RB1-NOTES p.6 §5.5]. Read at once it can be 0 for an image whose self-test then
        fails: for a trial image the wait for image-ok covers that, for a confirmed one (a factory image, the image
        after a revert, any later start) image-ok is set before the firmware runs. Raises TimeoutError when the
        image does not run that long within timeout s of wall time. A reset during the wait is not reported: the
        value is then the next start's, so a caller that needs one start compares boots() before and after (the
        flash gate's running() does)."""
        self.wait_for(lambda: self.firmware_time_s() >= SELFTEST_BUDGET_S, timeout,
                      f"{SELFTEST_BUDGET_S:g} s of firmware time")
        return self.read_register(REG_SELFTEST, timeout)

    def quit(self):
        if self.proc.poll() is None:
            try:
                self.mon.sendall(b"quit\n")
            except OSError:
                pass
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.kill()
        self.close()

    def kill(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        self.close()

    def close(self):
        for s in ("serial", "mon"):
            if hasattr(self, s):
                getattr(self, s).close()
        if self.log:
            self.log.close()
            self.log = None
        for p in (self.mon_path, self.serial_path, self.gdb_path, self.qemu_out):
            if p and os.path.exists(p):
                os.unlink(p)
        if os.path.isdir(self.sock_dir):
            os.rmdir(self.sock_dir)

    # ---- a QEMU that keeps running between processes (the flash gate, bench/lib/gate.py) ----

    @classmethod
    def attach(cls, sock_dir, pid, log=None, timeout=5):
        """A Board on a QEMU that already runs (started by Board in this or another process): its serial port and
        monitor connected again. QEMU's socket chardevs (server=on) take a new client after the last one left; the
        output before this call is not in output()."""
        b = cls.__new__(cls)
        b.qemu, b.cmd = None, None
        b.sock_dir = str(sock_dir)
        b.mon_path, b.serial_path = os.path.join(b.sock_dir, "mon"), os.path.join(b.sock_dir, "serial")
        b.qemu_out = os.path.join(b.sock_dir, "qemu.out")
        gdb = os.path.join(b.sock_dir, "gdb")
        b.gdb_path = gdb if os.path.exists(gdb) else None
        b.log = open(log, "ab") if log else None
        b.buf, b.lock, b.proc = bytearray(), threading.Lock(), _Running(pid, marker=b.sock_dir)
        b.serial = _connect_unix(b.serial_path, timeout)
        b.mon = _connect_unix(b.mon_path, timeout)
        b.mon.settimeout(10)
        b._mon_read()
        b.reader = threading.Thread(target=b._read_serial, daemon=True)
        b.reader.start()
        return b

    def detach(self):
        """Leaves QEMU running: closes this process's connections only (close() also removes the sockets)."""
        _DETACHED.append(self.proc)  # a Popen kept, so it is not collected (and warned about) while QEMU runs
        for s in (self.serial, self.mon):
            try:
                s.close()
            except OSError:
                pass
        if self.log:
            self.log.close()
            self.log = None


_DETACHED = []


def _connect_unix(path, timeout):
    end = time.time() + timeout
    while True:
        s = socket.socket(socket.AF_UNIX)
        try:
            s.connect(path)
            return s
        except OSError:
            s.close()
            if time.time() > end:
                raise ConnectionError(f"nothing answers on {path}") from None
            time.sleep(0.05)


def pid_alive(pid):
    """Whether a process runs; a zombie (exited, not yet reaped by its parent) counts as gone, and a zombie child of
    this process is reaped."""
    if pid <= 0:
        return False
    try:
        if os.waitpid(pid, os.WNOHANG)[0] == pid:
            return False
    except ChildProcessError:
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(st) and not st.startswith("Z")


class _Running:
    """The part of subprocess.Popen that Board uses, for a QEMU this Board did not start. kill() signals the pid only
    while its command line still contains marker (the QEMU's socket folder, say): a pid stored earlier may belong to
    another process by now."""

    def __init__(self, pid, marker=None):
        self.pid, self.stdout, self.marker = int(pid), None, marker

    def poll(self):
        return None if pid_alive(self.pid) else 0

    def wait(self, timeout=None):
        end = time.time() + (timeout or 1e9)
        while pid_alive(self.pid):
            if time.time() > end:
                raise subprocess.TimeoutExpired("qemu", timeout)
            time.sleep(0.05)
        return 0

    def kill(self):
        if self.marker is not None:
            cmd = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(self.pid)], capture_output=True,
                                 text=True).stdout
            if self.marker not in cmd:
                return  # gone, or another process with that pid now
        try:
            os.kill(self.pid, 9)
        except ProcessLookupError:
            pass
        self.wait(10)


class Gdb:
    """The few gdbstub (remote serial protocol) requests the tests need: hardware breakpoints, continue, wait for a
    stop, write a register. QEMU's HMP monitor reads memory (xp) but has no command that writes it or a register;
    the gdbstub does, and the tests use it to make the firmware's main loop hang."""

    PC = 15

    def __init__(self, board):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.connect(board.gdb_path)
        self.s.settimeout(30)
        self.pending = b""
        self.request("?")

    def _packet(self):
        data = self.pending
        while True:
            start = data.find(b"$")
            end = data.find(b"#", start) if start >= 0 else -1
            if start >= 0 and end >= 0 and len(data) >= end + 3:
                self.pending = data[end + 3:]
                self.s.sendall(b"+")
                return data[start + 1:end].decode()
            chunk = self.s.recv(4096)
            if not chunk:
                raise RuntimeError("the gdbstub closed the connection")
            data += chunk

    def send(self, body):
        self.s.sendall(b"$" + body.encode() + b"#" + b"%02x" % (sum(body.encode()) & 0xFF))

    def request(self, body):
        self.send(body)
        return self._packet()

    def break_at(self, addr):
        if self.request(f"Z1,{addr:x},2") != "OK":
            raise RuntimeError(f"no hardware breakpoint at {addr:#x}")

    def clear(self, addr):
        self.request(f"z1,{addr:x},2")

    def cont(self):
        self.send("c")

    def wait_stop(self, timeout):
        """Waits for the stop reply after cont(); returns the PC."""
        self.s.settimeout(timeout)
        reply = self._packet()
        self.s.settimeout(30)
        if not reply.startswith(("T", "S")):
            raise RuntimeError(f"unexpected stop reply {reply!r}")
        return self.read_pc()

    def read_pc(self):
        return struct.unpack("<I", bytes.fromhex(self.request(f"p{self.PC:x}")))[0]

    def write_pc(self, value):
        if self.request(f"P{self.PC:x}={struct.pack('<I', value).hex()}") != "OK":
            raise RuntimeError("the gdbstub refused to write the PC")

    def close(self):
        self.s.close()


# ---- command line -------------------------------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    fl = sub.add_parser("flash")
    fl.add_argument("action", choices=("new", "factory", "secondary", "show"))
    fl.add_argument("flash")
    fl.add_argument("image", nargs="?")
    fl.add_argument("sequence", nargs="?", type=int)
    fl.add_argument("--key", default=os.environ.get("RB1_KEY"))
    run = sub.add_parser("run")
    run.add_argument("flash")
    run.add_argument("--bootloader", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        b = Board(a.flash, a.bootloader)
        b.cont()
        shown = 0
        try:
            while b.proc.poll() is None:
                out = b.output()
                sys.stdout.write(out[shown:].decode("ascii", errors="replace"))
                sys.stdout.flush()
                shown = len(out)
                time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        b.quit()
        return 0
    if a.action == "new":
        new_flash(a.flash)
    elif a.action == "show":
        for name, off in (("primary", PRIMARY_OFF), ("secondary", SECONDARY_OFF)):
            print(name, slot_state(a.flash, off))
    else:
        if not (a.image and a.sequence is not None and a.key):
            ap.error("factory and secondary need IMAGE, SEQ and --key (or RB1_KEY)")
        confirm = a.action == "factory"
        write_slot(a.flash, PRIMARY_OFF if confirm else SECONDARY_OFF, sign(a.image, a.key, a.sequence, confirm))
    return 0


if __name__ == "__main__":
    sys.exit(main())
