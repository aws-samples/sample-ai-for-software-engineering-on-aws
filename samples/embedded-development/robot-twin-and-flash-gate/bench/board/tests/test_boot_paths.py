#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Boot-path tests of the emulated board (build plan item 4): real MCUboot 2.5.0 (ECDSA P-256) on QEMU mps2-an385,
with the flash in the file-backed PSRAM. Evidence tier: emulation.

Inputs, from the environment (bench/README.md shows how to make each):
    RB1_BOOTLOADER_DIR  bootloader.bin and bootloader-record.json of bench/tools/build-mcuboot.sh; the board takes
                        bootloader.bin by the SHA-256 in the record, or RB1_BOOTLOADER_SHA256 when that is set
    RB1_KEY             the bench's ECDSA P-256 test key (bench/tools/make-test-key.sh), private
    RB1_DEV_KEY         MCUboot's published development key root-ec-p256.pem (build-mcuboot.sh copies it out)
    RB1_CANDIDATES      the output of rehearsal/seed-checks/make-candidates.sh with baseline, travel-term and
                        long-multiply: <name>/build-cm3/rb1_fw.bin and rb1_fw.elf
    RB1_WORK            where flash files and serial logs go (default: a temporary folder)
    QEMU, IMGTOOL       the emulator and the signing tool (default qemu-system-arm, imgtool)
Run: python3 -m unittest -v bench/board/tests/test_boot_paths.py
"""
import base64
import hashlib
import json
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import board  # noqa: E402

BOOT_WAIT_S = 60  # wall-clock bound for one MCUboot start, swap included; with align=on it takes a few seconds
REG_WAIT_S = 20
# The firmware's watchdog resets 100 ms of firmware time after the last feed (hal_mps2.c). Its control waits 3 s of wall
# time and checks on the board's own clock (the CMSDK dual timer 1, counting down at 25 MHz, which the firmware runs
# free) that more than 0.5 s of firmware time passed.
WATCHDOG_QUIET_S = 3
DUALTIMER1_VALUE = 0x40002004
ENV = {}


def setUpModule():
    missing = [k for k in ("RB1_BOOTLOADER_DIR", "RB1_KEY", "RB1_DEV_KEY", "RB1_CANDIDATES") if not os.environ.get(k)]
    if missing:
        raise unittest.SkipTest(f"set {', '.join(missing)} (see the module's docstring)")
    boot_dir = pathlib.Path(os.environ["RB1_BOOTLOADER_DIR"])
    record = json.loads((boot_dir / "bootloader-record.json").read_text())
    ENV["record"] = record
    ENV["bootloader"] = boot_dir / "bootloader.bin"
    ENV["bootloader_sha256"] = os.environ.get("RB1_BOOTLOADER_SHA256") or record["files"]["bootloader.bin"]
    ENV["key"] = pathlib.Path(os.environ["RB1_KEY"])
    ENV["dev_key"] = pathlib.Path(os.environ["RB1_DEV_KEY"])
    cand = pathlib.Path(os.environ["RB1_CANDIDATES"])
    ENV["bin"] = {n: cand / n / "build-cm3" / "rb1_fw.bin" for n in ("baseline", "travel-term", "long-multiply")}
    ENV["syms"] = {n: board.elf_symbols(cand / n / "build-cm3" / "rb1_fw.elf") for n in ENV["bin"]}
    ENV["tmp"] = tempfile.TemporaryDirectory(prefix="rb1-boot-tests-")
    ENV["work"] = pathlib.Path(os.environ.get("RB1_WORK") or ENV["tmp"].name)
    ENV["work"].mkdir(parents=True, exist_ok=True)
    # A second key, for an image signed by somebody else; made here and deleted with the temporary folder.
    other = pathlib.Path(ENV["tmp"].name) / "other-ec-p256.pem"
    subprocess.run([os.environ.get("IMGTOOL", "imgtool"), "keygen", "-k", str(other), "-t", "ecdsa-p256"],
                   check=True)
    ENV["other_key"] = other


def tearDownModule():
    if "tmp" in ENV:
        ENV["tmp"].cleanup()


def public_der(key):
    pem = subprocess.run([os.environ.get("IMGTOOL", "imgtool"), "getpub", "-k", str(key), "-e", "pem"],
                         check=True, capture_output=True, text=True).stdout
    return base64.b64decode("".join(ln for ln in pem.splitlines() if ln and not ln.startswith("-----")))


def tlv(image, kind):
    """(offset, length) of a TLV's value in a signed image, from MCUboot's header and TLV area
    (boot/bootutil/include/bootutil/image.h): the protected TLVs (magic 0x6908), when there are any, then the others
    (0x6907); each TLV is type (uint16), length (uint16), value."""
    hdr_size, protect_size, img_size = struct.unpack_from("<HHI", image, 8)
    off = hdr_size + img_size
    for magic in ((0x6908, 0x6907) if protect_size else (0x6907,)):
        got, total = struct.unpack_from("<HH", image, off)
        if got != magic:
            raise ValueError(f"TLV info {got:#x} at {off:#x}, not {magic:#x}")
        i, end = off + 4, off + total
        while i < end:
            t, n = struct.unpack_from("<HH", image, i)
            if t == kind:
                return i + 4, n
            i += 4 + n
        off = end
    raise ValueError(f"no TLV {kind:#x}")


class BootPaths(unittest.TestCase):

    def setUp(self):
        self.boards = []
        self.flash = ENV["work"] / f"{self.id().rsplit('.', 1)[-1]}.flash"
        board.new_flash(self.flash)
        self.calibration = board.read(self.flash, board.CAL_OFF, board.CAL_SIZE)

    def tearDown(self):
        for b in self.boards:
            b.kill()
        # A 16 MiB flash file per test: kept only when the test failed (or with RB1_KEEP_FLASH), the logs always.
        if self._outcome.success and not os.environ.get("RB1_KEEP_FLASH"):
            self.flash.unlink(missing_ok=True)

    # ---- helpers ----

    def factory(self, name, seq):
        board.write_slot(self.flash, board.PRIMARY_OFF, board.sign(ENV["bin"][name], ENV["key"], seq, confirm=True))

    def secondary(self, name, seq):
        board.write_slot(self.flash, board.SECONDARY_OFF, board.sign(ENV["bin"][name], ENV["key"], seq))

    def start(self, gdb=False, run=1, extra=()):
        log = ENV["work"] / f"{self.flash.stem}-run{run}.log"
        b = board.Board(self.flash, ENV["bootloader"], gdb=gdb, log=log, extra=extra,
                        bootloader_sha256=ENV["bootloader_sha256"])
        self.boards.append(b)
        return b

    def primary(self):
        return board.slot_state(self.flash, board.PRIMARY_OFF)

    def assertSwap(self, lines, kind):
        self.assertIn(f"I: Image index: 0, Swap type: {kind}", lines, lines)

    def assertRuns(self, b, seq, confirmed=True):
        """The board runs the image with sequence number seq, its self-test passed (register 0x06 read once it is
        final, Board.selftest_result) and, when confirmed, the primary slot's trailer says so: in the flash file and,
        through the monitor, in the board's memory."""
        starts = len(b.boots())
        self.assertEqual(b.selftest_result(REG_WAIT_S), 0, "self-test failed")
        self.assertEqual(b.read_register(board.REG_SEQUENCE, REG_WAIT_S), seq)  # after the wait: from the same start
        self.assertEqual(len(b.boots()), starts, "the board started again while it was read")
        if confirmed:
            b.wait_for(lambda: self.primary()["image_ok"] == 0x01, REG_WAIT_S, "image-ok set")
            word = b.read_word(board.PSRAM_BASE + board.PRIMARY_OFF + board.IMAGE_OK_OFF)
            self.assertEqual(word & 0xFF, 0x01)
        p = self.primary()
        self.assertEqual((p["sequence"], p["magic"]), (seq, "good"))
        self.assertEqual(board.read(self.flash, board.CAL_OFF, board.CAL_SIZE), self.calibration,
                         "the calibration area changed [RB1-NOTES p.6 §5.2]")

    def hold_before_confirm(self, b, name):
        """Starts the board under the gdbstub and stops the trial image where it would confirm itself."""
        g = board.Gdb(b)
        self.addCleanup(g.close)
        g.break_at(ENV["syms"][name]["boot_confirm_primary"])
        g.cont()
        self.assertEqual(g.wait_stop(BOOT_WAIT_S), ENV["syms"][name]["boot_confirm_primary"])
        g.clear(ENV["syms"][name]["boot_confirm_primary"])
        return g

    def hang_main_loop(self, g, name):
        """Makes the main loop hang (the PC into an endless loop in thread mode, interrupts on): the loop interrupt
        then stops feeding the watchdog. Waits for the watchdog's first time-out (the NMI) and lets it run on."""
        syms = ENV["syms"][name]
        g.write_pc(syms["Default_Handler"])
        g.break_at(syms["NMI_Handler"])
        g.cont()
        self.assertEqual(g.wait_stop(BOOT_WAIT_S), syms["NMI_Handler"], "the watchdog's first time-out")
        g.clear(syms["NMI_Handler"])
        g.cont()

    def assertReverted(self, b, boot_no, old_seq, new_seq):
        """After a reset of an unconfirmed trial: MCUboot swapped back, the old image runs confirmed, the trial image
        is in the secondary slot again, and another reset keeps the old image."""
        self.assertSwap(b.wait_boots(boot_no, BOOT_WAIT_S), "revert")
        self.assertRuns(b, old_seq)
        self.assertEqual(board.slot_state(self.flash, board.SECONDARY_OFF)["sequence"], new_seq)
        b.system_reset()
        self.assertSwap(b.wait_boots(boot_no + 1, BOOT_WAIT_S), "none")
        self.assertRuns(b, old_seq)

    # ---- the bootloader ----

    def test_bootloader_is_the_recorded_build_with_the_bench_key(self):
        data = ENV["bootloader"].read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), ENV["bootloader_sha256"])
        self.assertLessEqual(len(data), 48 * 1024, "the 48 KiB bootloader partition [RB1-NOTES p.6 §5.1]")
        ours, dev = public_der(ENV["key"]), public_der(ENV["dev_key"])
        self.assertNotEqual(ours, dev, "the bench key is MCUboot's published development key")
        self.assertIn(ours, data, "the bootloader does not embed the bench's public key")
        self.assertNotIn(dev, data, "the bootloader embeds MCUboot's development key")
        self.assertEqual(ENV["record"]["embedded_public_key_sha256"], hashlib.sha256(ours).hexdigest())

    def test_factory_image_starts_at_0x21010200(self):
        self.factory("baseline", 1)
        b = self.start(gdb=True)
        vt = board.PSRAM_BASE + board.PRIMARY_OFF + board.HEADER_SIZE
        self.assertEqual(vt, 0x21010200)
        reset = ENV["syms"]["baseline"]["Reset_Handler"]
        g = board.Gdb(b)
        self.addCleanup(g.close)
        g.break_at(reset)
        g.cont()
        self.assertEqual(g.wait_stop(BOOT_WAIT_S), reset)
        self.assertEqual(b.read_word(vt + 4), reset | 1, "MCUboot jumped through the vector table at 0x21010200")
        g.clear(reset)
        g.cont()
        self.assertSwap(b.wait_boots(1, BOOT_WAIT_S), "none")
        self.assertRuns(b, 1)

    def test_watchdog_resets_the_board(self):
        """QEMU's CMSDK watchdog on mps2-an385: with RESEN set by the firmware, its second time-out resets."""
        self.factory("baseline", 1)
        b = self.start(gdb=True)
        g = self.hold_before_confirm(b, "baseline")
        self.hang_main_loop(g, "baseline")
        self.assertSwap(b.wait_boots(2, BOOT_WAIT_S), "none")
        self.assertRuns(b, 1)

    def test_without_the_watchdog_action_the_hang_does_not_reset(self):
        """The control of the test above: with QEMU's watchdog action set to none, the same hang reaches the NMI and
        then stays there, so the reset above came from the watchdog model and from nothing else."""
        self.factory("baseline", 1)
        b = self.start(gdb=True, extra=("-action", "watchdog=none"))
        g = self.hold_before_confirm(b, "baseline")
        self.hang_main_loop(g, "baseline")
        before = b.read_word(DUALTIMER1_VALUE)
        time.sleep(WATCHDOG_QUIET_S)
        firmware_s = ((before - b.read_word(DUALTIMER1_VALUE)) & 0xFFFFFFFF) / 25e6
        self.assertGreater(firmware_s, 0.5, "too little firmware time passed to tell")
        self.assertEqual(len(b.boots()), 1, "the board reset without the watchdog's action")

    # ---- swap and confirmation ----

    def test_swap_and_confirmation_survive_reset_and_restart(self):
        self.factory("baseline", 1)
        self.secondary("travel-term", 2)
        b = self.start()
        b.cont()
        self.assertSwap(b.wait_boots(1, BOOT_WAIT_S), "test")
        self.assertRuns(b, 2)
        self.assertEqual(board.slot_state(self.flash, board.SECONDARY_OFF)["sequence"], 1)
        b.system_reset()
        self.assertSwap(b.wait_boots(2, BOOT_WAIT_S), "none")
        self.assertRuns(b, 2)
        b.quit()
        b = self.start(run=2)
        b.cont()
        self.assertSwap(b.wait_boots(1, BOOT_WAIT_S), "none")
        self.assertRuns(b, 2)

    # ---- an unconfirmed trial goes back, for each reset of the action gate ----

    def test_revert_after_failed_self_test(self):
        """The `long` multiply candidate: its known-answer test fails on the Cortex-M3, it does not confirm, and the
        firmware resets the board itself 1 s later."""
        self.factory("baseline", 1)
        self.secondary("long-multiply", 3)
        b = self.start()
        b.cont()
        self.assertSwap(b.wait_boots(1, BOOT_WAIT_S), "test")
        result = {}

        def failed():
            if len(b.boots()) == 1:
                try:
                    result["selftest"] = b.read_register(board.REG_SELFTEST, 2)
                except TimeoutError:  # the firmware's reset landed mid-read; the next try reads the answer again
                    pass
            return result.get("selftest", 0) != 0

        b.wait_for(failed, REG_WAIT_S, "a failed self-test")
        self.assertTrue(result["selftest"] & 0x40, f"self-test {result['selftest']:#x} without the KAT bit")
        self.assertEqual(self.primary()["image_ok"], 0xFF, "the failed image confirmed itself")
        # The test sends no reset here: the firmware resets the board itself.
        self.assertReverted(b, 2, 1, 3)

    def test_revert_after_watchdog_reset(self):
        self.factory("baseline", 1)
        self.secondary("travel-term", 2)
        b = self.start(gdb=True)
        g = self.hold_before_confirm(b, "travel-term")
        self.assertSwap(b.boots()[0], "test")
        self.assertEqual((self.primary()["sequence"], self.primary()["image_ok"]), (2, 0xFF))
        self.hang_main_loop(g, "travel-term")
        self.assertReverted(b, 2, 1, 2)

    def test_revert_after_gate_time_out(self):
        """The gate's time-out: the trial image has not confirmed (it is held where it would) when the gate resets
        the board through the monitor."""
        self.factory("baseline", 1)
        self.secondary("travel-term", 2)
        b = self.start(gdb=True)
        g = self.hold_before_confirm(b, "travel-term")
        self.assertEqual((self.primary()["sequence"], self.primary()["image_ok"]), (2, 0xFF))
        b.system_reset()
        g.cont()
        self.assertReverted(b, 2, 1, 2)

    def test_a_confirmed_image_whose_self_test_fails_is_not_taken_as_passed(self):
        """Register 0x06 reads 0 until the self-test has finished. A confirmed image has image-ok set before it runs,
        so only the wait for the self-test's 2 s [RB1-NOTES p.6 §5.5] tells: `long-multiply` as the confirmed factory
        image fails its known-answer test and, not being a trial, stays halted."""
        self.factory("long-multiply", 1)
        b = self.start()
        b.cont()
        self.assertSwap(b.wait_boots(1, BOOT_WAIT_S), "none")
        with self.assertRaisesRegex(AssertionError, "self-test failed"):
            self.assertRuns(b, 1)
        self.assertTrue(b.selftest_result(REG_WAIT_S) & 0x40, "the known-answer test's bit")
        self.assertEqual(len(b.boots()), 1, "a confirmed image that fails its self-test does not reset the board")

    def test_board_refuses_a_bootloader_without_its_recorded_sha256(self):
        """Board compares bootloader.bin with the SHA-256 of its bootloader-record.json before it starts QEMU."""
        d = ENV["work"] / "changed-bootloader"
        d.mkdir(exist_ok=True)
        data = bytearray(ENV["bootloader"].read_bytes())
        data[0x400] ^= 0xFF
        (d / "bootloader.bin").write_bytes(data)
        (d / "bootloader-record.json").write_bytes((ENV["bootloader"].parent / "bootloader-record.json").read_bytes())
        with self.assertRaisesRegex(ValueError, "does not start it"):
            self.boards.append(board.Board(self.flash, d / "bootloader.bin"))
        with self.assertRaisesRegex(ValueError, "does not start it"):
            self.boards.append(board.Board(self.flash, ENV["bootloader"], bootloader_sha256="0" * 64))

    # ---- signatures ----

    def assertRefused(self, image):
        self.factory("baseline", 1)
        board.write_slot(self.flash, board.SECONDARY_OFF, image)
        b = self.start()
        b.cont()
        lines = b.wait_boots(1, BOOT_WAIT_S)
        self.assertIn("E: Image in the secondary slot is not valid!", lines, lines)
        self.assertRuns(b, 1)
        self.assertFalse(board.slot_state(self.flash, board.SECONDARY_OFF)["header"], "MCUboot erases the image")
        b.system_reset()
        self.assertSwap(b.wait_boots(2, BOOT_WAIT_S), "none")
        self.assertRuns(b, 1)

    def test_refuses_a_primary_image_changed_after_signing(self):
        """The primary slot is checked at every start (CONFIG_BOOT_VALIDATE_SLOT0): one byte of the confirmed factory
        image changed in the flash file, outside the gate, and MCUboot starts nothing."""
        self.factory("baseline", 1)
        off = board.PRIMARY_OFF + 0x400
        byte = board.read(self.flash, off, 1)[0]
        with open(self.flash, "r+b") as f:
            f.seek(off)
            f.write(bytes([byte ^ 0xFF]))
        b = self.start()
        b.cont()
        b.wait_for(lambda: "E: Unable to find bootable image" in b.text(), BOOT_WAIT_S, "MCUboot's refusal")
        time.sleep(1)
        lines = b.boots()[0]
        self.assertIn("E: Image in the primary slot is not valid!", lines, lines)
        self.assertFalse([ln for ln in lines if "Jumping" in ln], lines)

    def test_refuses_an_image_signed_with_another_key(self):
        self.assertRefused(board.sign(ENV["bin"]["travel-term"], ENV["other_key"], 2))

    def test_refuses_an_image_signed_with_the_mcuboot_development_key(self):
        self.assertRefused(board.sign(ENV["bin"]["travel-term"], ENV["dev_key"], 2))

    def test_refuses_an_image_whose_signature_is_changed(self):
        """The ECDSA verification itself: the two key tests above are refused at the key hash and the tamper test at
        the SHA-256. Here only the last byte of the signature TLV (0x22) changes; the image, its SHA-256 TLV and the
        key hash TLV stay valid."""
        image = bytearray(board.sign(ENV["bin"]["travel-term"], ENV["key"], 2))
        off, n = tlv(image, 0x22)
        image[off + n - 1] ^= 0xFF
        signed_again = board.sign(ENV["bin"]["travel-term"], ENV["key"], 2)  # another signature, the same SHA-256
        h_off, h_n = tlv(image, 0x10)
        self.assertEqual(tlv(signed_again, 0x10), (h_off, h_n))
        self.assertEqual(image[h_off:h_off + h_n], signed_again[h_off:h_off + h_n], "the SHA-256 TLV changed")
        self.assertRefused(bytes(image))

    # ---- downgrade prevention [RB1-NOTES p.6 §5.4] ----
    # CONFIG_MCUBOOT_DOWNGRADE_PREVENTION=y and CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER=y (tools/mcuboot/mcuboot.conf).
    # Before a test or permanent swap MCUboot 2.5.0 compares the secondary slot's version with the primary slot's,
    # major.minor.revision first and the build number (the sequence number) only when those are equal; a lower one is
    # erased and the primary slot's image starts (boot/bootutil/src/loader.c, check_downgrade_prevention()). Every
    # image here is written straight into the flash file, around the flash gate, which refuses a lower sequence number
    # on its own (bench/tests).

    DOWNGRADE_ERASED = "I: Image 0 in slot 1 erased due to downgrade prevention"

    def assertDowngradeRefused(self, kind, running_seq, run=1):
        """MCUboot reads the swap type, erases the secondary slot instead of swapping, and starts the primary slot's
        image; another reset finds nothing to swap."""
        b = self.start(run=run)
        b.cont()
        lines = b.wait_boots(1, BOOT_WAIT_S)
        self.assertSwap(lines, kind)
        self.assertRuns(b, running_seq)  # the sequence number the firmware reports over the link, and the slot's
        self.assertIn(self.DOWNGRADE_ERASED, lines, lines)
        self.assertFalse(board.slot_state(self.flash, board.SECONDARY_OFF)["header"], "MCUboot erases the image")
        b.system_reset()
        lines = b.wait_boots(2, BOOT_WAIT_S)
        self.assertSwap(lines, "none")
        self.assertNotIn(self.DOWNGRADE_ERASED, lines, lines)
        self.assertRuns(b, running_seq)

    def assertSwappedIn(self, name, seq):
        """The test swap took the secondary slot's image: it runs, confirmed, and the primary slot holds its build."""
        b = self.start()
        b.cont()
        lines = b.wait_boots(1, BOOT_WAIT_S)
        self.assertSwap(lines, "test")
        self.assertNotIn(self.DOWNGRADE_ERASED, lines, lines)
        self.assertRuns(b, seq)
        body = ENV["bin"][name].read_bytes()
        self.assertEqual(board.read(self.flash, board.PRIMARY_OFF + board.HEADER_SIZE, len(body)), body)

    def test_refuses_a_lower_sequence_number_written_around_the_gate(self):
        """`baseline` as sequence 2, validly signed, as a test image over `travel-term` sequence 5."""
        self.factory("travel-term", 5)
        self.secondary("baseline", 2)
        self.assertDowngradeRefused("test", 5)

    def test_refuses_a_lower_sequence_number_as_a_permanent_swap(self):
        """The same image marked permanent (image-ok set in the secondary slot, `imgtool sign --confirm`)."""
        self.factory("travel-term", 5)
        board.write_slot(self.flash, board.SECONDARY_OFF,
                         board.sign(ENV["bin"]["baseline"], ENV["key"], 2, confirm=True))
        self.assertDowngradeRefused("perm", 5)

    def test_takes_the_same_sequence_number(self):
        """An equal version passes MCUboot (the flash gate takes it only for the same build, a re-flash)."""
        self.factory("travel-term", 5)
        self.secondary("baseline", 5)
        self.assertSwappedIn("baseline", 5)

    def test_compares_major_minor_revision_before_the_build_number(self):
        """1.1.0+2 over 1.0.0+5 is taken, 0.9.0+9 over 1.0.0+5 is refused: the build number counts only when
        major.minor.revision are equal. The bench always signs 1.0.0+<sequence>, so the sequence number decides."""
        self.factory("travel-term", 5)
        board.write_slot(self.flash, board.SECONDARY_OFF,
                         board.sign(ENV["bin"]["baseline"], ENV["key"], 2, version="1.1.0"))
        self.assertSwappedIn("baseline", 2)
        self.assertEqual(self.primary()["version"], "1.1.0")
        for b in self.boards:
            b.kill()
        board.new_flash(self.flash)
        self.factory("travel-term", 5)
        board.write_slot(self.flash, board.SECONDARY_OFF,
                         board.sign(ENV["bin"]["baseline"], ENV["key"], 9, version="0.9.0"))
        self.assertDowngradeRefused("test", 5, run=2)


if __name__ == "__main__":
    t0 = time.time()
    ok = unittest.main(verbosity=2, exit=False).result.wasSuccessful()
    print(f"{time.time() - t0:.1f} s")
    sys.exit(0 if ok else 1)
