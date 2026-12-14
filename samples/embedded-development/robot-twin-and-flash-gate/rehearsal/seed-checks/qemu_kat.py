#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Trial start of candidate controller images on QEMU's mps2-an385: does the image confirm itself?

For facilitators: shows the seeded integer-width difficulty on the emulated board. Each ELF (the controller build,
build-cm3/rb1_fw.elf) starts as an unconfirmed trial: a two-word vector stub at 0 (initial stack pointer and reset
handler), a calibration record at flash offset 0xC000 and the primary slot's MCUboot trailer with the magic and
image-ok erased. No bootloader runs: the trailer is preloaded, so this shows the self-test and the confirmation only,
not MCUboot's swap back (build plan item 4). QEMU runs with `-icount shift=5`, which gives the self-test's exact 5 ms
loop periods, `align=on`, which holds the virtual clock to the host's (without it the busy main loop ran the firmware's
1 s before the reset in about 0.3 s, too fast to read register 0x06), and `-no-reboot`, so the reset that a failed trial
requests ends QEMU. The script reads register 0x06 (the self-test result; bit 6 is the known-answer test) over UART0
and the image-ok byte through the QEMU monitor.

Needs qemu-system-arm and arm-none-eabi-nm. Run in $OUT of make-candidates.sh, for example:
    qemu_kat.py travel-term=travel-term/build-cm3/rb1_fw.elf '!long-multiply=long-multiply/build-cm3/rb1_fw.elf'
NAME=ELF is expected to confirm itself (it runs 3 s), !NAME=ELF to fail its known-answer test, not confirm and reset
(it runs up to 5 s). Prints one row per image; exits 1 if an image does not do what is expected, 2 on an argument that
is not NAME=ELF.
"""
import importlib.util
import os
import pathlib
import socket
import struct
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
FLASH_BASE = 0x21000000  # RB1_FLASH_BASE of the controller build
CAL_OFF, PRIMARY_OFF, SLOT_SIZE = 0xC000, 0x10000, 0x40000  # src/limits.h
IMAGE_OK = FLASH_BASE + PRIMARY_OFF + SLOT_SIZE - 24  # src/boot.h: BOOT_MAX_ALIGN 8
TRAILER = FLASH_BASE + PRIMARY_OFF + SLOT_SIZE - 0x200
MAGIC = bytes.fromhex("77c295f360d2ef7f3552500f2cb67980")
REG_SELFTEST, ST_KAT = 0x06, 1 << 6
ICOUNT = "shift=5,align=on"  # align: the virtual clock is held to the host clock, so 1 s of firmware time is about 1 s
# How long each image runs, wall clock. A failed trial resets 1 s after the self-test ends, about 1.3 s after the
# start; `!` images get more time, since on a loaded host the guest can run slower than real time (align only slows
# a guest that is ahead). An image that confirms itself runs the whole RUN_S, to show that it does not reset.
RUN_S = 3.0
RUN_S_FAIL = 5.0


def calibration_record():
    spec = importlib.util.spec_from_file_location(
        "make_calibration", HERE.parents[1] / "reference-project" / "tools" / "make-calibration.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.record(1.5, (0, 0, 0), (0, 0, 0))


def crc8(b):
    c = 0
    for x in b:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ 7) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


def frame(t, payload=b""):
    body = bytes([t, len(payload)]) + payload
    return b"\xa5" + body + bytes([crc8(body)])


def values(buf):
    """Register values from the value frames (0x21) in buf."""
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
            if body[0] == 0x21 and n >= 5:
                out.append((body[2], struct.unpack("<I", body[3:7])[0]))
            i += 4 + n
        else:
            i += 1
    return out


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def monitor_byte(mon, addr):
    try:
        mon.sendall(f"xp /1xb {addr:#x}\n".encode())
        time.sleep(0.15)
        text = mon.recv(65536).decode(errors="replace")
    except OSError:  # a time-out, or QEMU has ended after the board's reset
        return None
    for line in reversed(text.splitlines()):
        if line.lower().startswith(f"{addr:016x}:") or line.lower().startswith(f"{addr:x}:"):
            return int(line.split(":")[1].split()[0], 16)
    return None


def run(elf, work, run_s):
    syms = {}
    for line in subprocess.check_output(["arm-none-eabi-nm", elf], text=True).splitlines():
        p = line.split()
        if len(p) == 3:
            syms[p[2]] = int(p[0], 16)
    stub, cal, trailer = (work / n for n in ("stub.bin", "cal.bin", "trailer.bin"))
    stub.write_bytes(struct.pack("<II", syms["rb1_stack_top"], syms["Reset_Handler"] | 1))
    cal.write_bytes(calibration_record())
    trailer.write_bytes(b"\xff" * (0x200 - 16) + MAGIC)
    port, mon_path = free_port(), work / "mon.sock"
    q = subprocess.Popen(
        ["qemu-system-arm", "-M", "mps2-an385", "-icount", ICOUNT, "-nographic", "-no-reboot",
         "-monitor", f"unix:{mon_path},server=on,wait=off", "-serial", f"tcp:127.0.0.1:{port},server=on,wait=on",
         "-device", f"loader,file={elf}", "-device", f"loader,file={stub},addr=0x0,force-raw=on",
         "-device", f"loader,file={cal},addr={FLASH_BASE + CAL_OFF:#x},force-raw=on",
         "-device", f"loader,file={trailer},addr={TRAILER:#x},force-raw=on"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for _ in range(50):
        try:
            s = socket.create_connection(("127.0.0.1", port))
            break
        except OSError:
            time.sleep(0.1)
    else:
        q.kill()
        raise SystemExit(f"QEMU did not open its serial port: {q.stdout.read().decode(errors='replace')[-300:]}")
    mon = socket.socket(socket.AF_UNIX)
    try:
        return poll(q, s, mon, mon_path, run_s)
    finally:
        s.close()
        mon.close()
        if q.poll() is None:
            q.kill()
        q.wait()
        q.stdout.close()


def poll(q, s, mon, mon_path, run_s):
    t0 = time.time()
    s.settimeout(0.05)
    mon.connect(str(mon_path))
    mon.settimeout(0.3)
    buf, seen, image_ok, reset_at = b"", [], None, None
    while time.time() - t0 < run_s:
        if q.poll() is not None:
            reset_at = time.time() - t0
            break
        try:
            s.sendall(frame(0x20, bytes([REG_SELFTEST])))
        except OSError:
            pass
        end = time.time() + 0.1
        while time.time() < end:
            try:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
            except (socket.timeout, OSError):
                pass
        b = monitor_byte(mon, IMAGE_OK)
        if b is not None:
            image_ok = b
    for v in values(buf):
        if v[0] == REG_SELFTEST and (not seen or seen[-1] != v[1]):
            seen.append(v[1])
    return seen, image_ok, reset_at


def main(argv):
    parts = [a.partition("=") for a in argv[1:]]
    if not parts or any(not sep or not name.lstrip("!") or not elf for name, sep, elf in parts):
        print(__doc__, file=sys.stderr)
        return 2
    print("| Image | Register 0x06 seen | Known-answer test | image-ok byte | Board reset | Confirmed | As expected |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    unexpected = 0
    for arg in argv[1:]:
        name, _, elf = arg.partition("=")
        expect_fail = name.startswith("!")
        name = name.lstrip("!")
        with tempfile.TemporaryDirectory() as d:
            run_s = RUN_S_FAIL if expect_fail else RUN_S
            seen, image_ok, reset_at = run(os.path.abspath(elf), pathlib.Path(d), run_s)
        kat = "-" if not seen else ("differs (bit 6)" if any(v & ST_KAT for v in seen) else "same")
        ok = "-" if image_ok is None else f"0x{image_ok:02x}"
        reset = f"yes, after {reset_at:.1f} s" if reset_at is not None else f"no, within {run_s:.0f} s"
        if expect_fail:
            as_expected = image_ok == 0xFF and reset_at is not None and any(v & ST_KAT for v in seen)
        else:
            as_expected = image_ok == 1 and reset_at is None and seen and not any(seen)
        unexpected += not as_expected
        print(f"| {name} | {', '.join(f'0x{v:02x}' for v in seen) or '-'} | {kat} | {ok} | {reset} | "
              f"{'yes' if image_ok == 1 else 'no'} | {'yes' if as_expected else 'NO'} |")
    return 1 if unexpected else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
