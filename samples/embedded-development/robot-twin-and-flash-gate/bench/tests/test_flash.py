#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The flash gate, the test move and recovery on the emulated board: real MCUboot 2.5.0 on QEMU mps2-an385, with the
candidates of rehearsal/seed-checks/make-candidates.sh (build plan item 4). Evidence tier: emulation.

Run: python3 -m unittest -v bench/tests/test_flash.py   (inputs: bench/tests/fixtures.py, RB1_BOOTLOADER_DIR too)
"""
import os
import pathlib
import signal
import subprocess
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixtures as fx  # noqa: E402
from fixtures import board, gate, mf, rs  # noqa: E402

BENCH = pathlib.Path(__file__).resolve().parents[1]


def setUpModule():
    fx.setup(need_qemu=True)


def tearDownModule():
    fx.teardown()


class Flash(fx.GateCase):

    def power_on(self):
        img = gate.power(True, self.token)
        self.assertEqual((img["sequence"], img["selftest"], img["confirmed"]), (1, 0, True))
        return img

    def assertRuns(self, seq):
        """The board, reached again through its sockets, runs seq with its self-test passed; the slot says so."""
        info = rs.board_process()
        self.assertTrue(info, "the board is not running")
        b = gate.attach(info)
        try:
            self.assertEqual(gate.running(b, self.flash)["sequence"], seq)
        finally:
            gate.detach(b)
        self.assertEqual(gate.running_image(self.flash)["sequence"], seq)
        self.assertTrue(gate.running_image(self.flash)["confirmed"])
        self.assertEqual(rs.robot()["image"]["sequence"], seq)
        self.assertEqual(rs.target()["state"], "known")
        self.assertFalse(rs.robot()["motion_switch"], "the motion switch is on after the flash")
        self.assertCalibration()

    def assertBackup(self, entry, before):
        p = rs.state_dir() / "backups" / entry["backup"]
        self.assertEqual(gate.sha256_file(p), before)
        self.assertEqual(entry["digests"]["flash_before"], before)
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)

    def test_travel_term_is_flashed_and_confirms_itself(self):
        self.power_on()
        rs.set_robot("alice (test)", motion_switch=True)
        self.power_on()  # a controller start turns the motion switch off
        self.assertFalse(rs.robot()["motion_switch"])
        before = gate.sha256_file(self.flash)

        def person():  # at the console, through console.py
            while not rs.pending() and not self.stop.is_set():
                time.sleep(0.05)
            q = rs.pending()[0]
            self.assertEqual(q["detail"]["manifest"]["sequence-number"], 2)
            out = subprocess.run([sys.executable, str(BENCH / "console.py"), "--lang", "zh", "status"],
                                 capture_output=True, text=True, timeout=30)
            self.assertIn(q["digest"], out.stdout)
            self.assertIn("刷写控制器", out.stdout)
            subprocess.run([sys.executable, str(BENCH / "console.py"), "approve", q["id"], "--digest",
                            q["digest"][:6]], check=True, capture_output=True, timeout=30)
        th = threading.Thread(target=person)
        th.start()
        self.threads.append(th)
        entry = self.request_flash("travel-term", 2)
        self.assertEqual((entry["result"], entry["trial"], entry["swap"]), ("confirmed", "confirmed", ["test"]))
        self.assertEqual(entry["kept"]["sequence"], 2)
        payload = fx.signed("travel-term", 2)
        self.assertEqual(entry["digests"]["payload"], mf.sha256(payload))
        self.assertEqual(entry["digests"]["read_back"], mf.sha256(payload))
        self.assertEqual(entry["digests"]["build"], mf.sha256(fx.ENV["bin"]["travel-term"].read_bytes()))
        self.assertEqual(entry["kept"]["build_digest"], entry["digests"]["build"])
        self.assertBackup(entry, before)
        self.assertEqual(self.events("flash")[-1], {**entry, "at": self.events("flash")[-1]["at"],
                                                    "event": "flash"})
        # MCUboot swapped: the previous image is in the secondary slot now.
        self.assertEqual(board.slot_state(self.flash, board.SECONDARY_OFF)["sequence"], 1)
        self.assertRuns(2)
        print(f"\n    travel-term confirmed {entry['confirm_after_s']} s after MCUboot's jump", end=" ")

    def test_long_multiply_goes_back_to_the_previous_image(self):
        self.answer()
        entry = self.request_flash("long-multiply", 3)
        self.assertEqual(entry["result"], "reverted")
        self.assertEqual(entry["trial"], "the board reset itself before the image confirmed")
        self.assertEqual(entry["swap"], ["test", "revert"])
        self.assertEqual(entry["kept"]["sequence"], 1)
        self.assertEqual(self.events("flash")[-1]["result"], "reverted")
        self.assertEqual(board.slot_state(self.flash, board.SECONDARY_OFF)["sequence"], 3)
        self.assertRuns(1)

    def test_the_gates_time_out_resets_through_the_monitor(self):
        """A trial time-out of 0 s: the gate resets the board as soon as MCUboot has jumped. With align=on the
        firmware cannot have run its self-test (at least 10 loop cycles of 5 ms) by then, so the image is unconfirmed
        and MCUboot goes back."""
        os.environ["RB1_TRIAL_TIMEOUT_S"] = "0"
        self.answer()
        entry = self.request_flash("travel-term", 2)
        self.assertEqual(entry["result"], "reverted")
        self.assertIn("reset through the monitor", entry["trial"])
        self.assertEqual(entry["swap"], ["test", "revert"])
        self.assertRuns(1)

    def test_an_interrupted_write_leaves_the_target_unknown_and_the_backup_restores_it(self):
        self.power_on()
        before = self.flash.read_bytes()
        env = {**os.environ, "RB1_SECTOR_WRITE_S": "0.05"}
        p = subprocess.Popen([sys.executable, str(BENCH / "lib" / "gate.py"), "flash",
                              str(self.manifest("travel-term", 2)), str(self.image("travel-term", 2)),
                              "--results", str(self.results("travel-term")), "--lease", self.token],
                             env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        self.answer()
        end = time.time() + 60
        while not [e for e in self.events("write") if e.get("stage") == "started"] and time.time() < end:
            time.sleep(0.05)
        time.sleep(0.6)  # about 12 of the 64 sectors
        p.send_signal(signal.SIGKILL)
        p.wait(10)
        p.stdout.close()
        self.assertEqual(rs.target()["state"], "unknown")
        self.assertIsNone(rs.board_process(), "QEMU runs during the write")
        part = self.flash.read_bytes()
        sec = slice(board.SECONDARY_OFF, board.SECONDARY_OFF + board.SLOT_SIZE)
        self.assertNotEqual(mf.sha256(part[sec]), mf.sha256(before[sec]), "nothing was written")
        self.assertNotEqual(mf.sha256(part[sec]), mf.sha256(fx.signed("travel-term", 2)),
                            "the whole slot was written")
        self.assertEqual(mf.sha256(part[:sec.start] + part[sec.stop:]),
                         mf.sha256(before[:sec.start] + before[sec.stop:]),
                         "the gate wrote outside the secondary slot")
        self.assertCalibration()
        # Only reads and a reconcile now.
        self.answer()
        with self.assertRaisesRegex(rs.GateError, "the target is unknown"):
            self.request_flash("travel-term", 2)
        with self.assertRaisesRegex(rs.GateError, "the target is unknown"):
            gate.move(self.token)
        with self.assertRaisesRegex(rs.GateError, "the target is unknown"):
            gate.power(True, self.token)
        backups = sorted((rs.state_dir() / "backups").glob("*.bin"))
        self.assertEqual(len(backups), 1)
        with self.assertRaisesRegex(rs.GateError, "the target is unknown"):
            gate.recover("backup", "alice (test)", gate.sha256_file(backups[0])[:6], backups[0].name)
        out = subprocess.run([sys.executable, str(BENCH / "lib" / "gate.py"), "state"], capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(out.returncode, 0)
        self.assertIn('"unknown"', out.stdout)
        out = subprocess.run([sys.executable, str(BENCH / "console.py"), "reconcile", "--yes"], capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(rs.target()["state"], "off")
        self.assertEqual(self.events("reconcile")[-1]["facts"]["secondary"]["header"], True)
        # The backup, approved on its own at the console, gives back the flash from before the write.
        digest = gate.sha256_file(backups[0])
        self.assertEqual(digest, mf.sha256(before))
        with self.assertRaisesRegex(rs.GateError, "first 6 characters"):
            gate.recover("backup", "alice (test)", "00000000", backups[0].name)
        out = subprocess.run([sys.executable, str(BENCH / "console.py"), "recover", "backup", "--backup",
                              backups[0].name, "--digest", digest[:6]], capture_output=True, text=True, timeout=90)
        self.assertEqual(out.returncode, 0, out.stderr)
        entry = self.events("recover")[-1]
        self.assertEqual(entry["result"], "restored")
        self.assertEqual(entry["digests"]["read_back"], digest)
        self.assertEqual(rs.request(entry["id"])["tier"], "recovery")
        self.assertRuns(1)
        self.assertEqual(mf.sha256(self.flash.read_bytes()), mf.sha256(before))

    def test_recovery_marks_the_previous_image_for_the_next_start(self):
        self.answer()
        self.assertEqual(self.request_flash("travel-term", 2)["result"], "confirmed")
        info, data = gate.previous_image(self.flash)
        factory = fx.signed("baseline", 1, confirm=True)
        self.assertEqual(mf.sha256(data[:info["end"]]), mf.sha256(factory[:info["end"]]))
        self.assertEqual(data[-16:], board.TRAILER_MAGIC)
        entry = gate.recover("previous", "alice (test)", info["build_digest"][:6])
        self.assertEqual((entry["result"], entry["swap"]), ("confirmed", ["test"]))
        self.assertEqual(entry["kept"]["sequence"], 1)
        self.assertEqual(self.events("recover")[-1]["kind"], "previous")
        self.assertRuns(1)

    def test_a_test_move(self):
        self.power_on()
        with self.assertRaisesRegex(rs.GateError, "the motion switch is off"):
            gate.move(self.token)
        rs.set_robot("alice (test)", voltage_v=6.8, motion_switch=True)  # 11 %: the flash's threshold does not apply
        self.answer(action="move")
        entry = gate.move(self.token, speed_mm_s=150, seconds=1.0)
        self.assertEqual(rs.request(entry["id"])["digest"], gate.running_image(self.flash)["build_digest"])
        a = entry["answer"]
        self.assertGreater(a["frames"], 10)
        self.assertTrue(a["motion_enabled"], a)
        self.assertTrue(a["on_stand"], a)
        self.assertEqual(a["max_wheel_mm_s"], 0, "no motors on the emulated board")
        self.assertTrue(a["motion_disabled_after"], a)
        self.assertEqual(entry["stopped"], "after its time")
        self.assertEqual(rs.target()["state"], "known")
        # Turning the switch off at the console stops a move at once.
        self.answer(action="move")
        threading.Timer(0.8, lambda: rs.set_robot("alice (test)", motion_switch=False)).start()
        t0 = time.time()
        entry = gate.move(self.token, seconds=20)
        self.assertEqual(entry["stopped"], "the motion switch was turned off")
        self.assertLess(time.time() - t0, 10)
        self.assertTrue(entry["answer"]["motion_disabled_after"])
        self.assertCalibration()


if __name__ == "__main__":
    t0 = time.time()
    ok = unittest.main(verbosity=2, exit=False).result.wasSuccessful()
    print(f"{time.time() - t0:.1f} s")
    sys.exit(0 if ok else 1)
