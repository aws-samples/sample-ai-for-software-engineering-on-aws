#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The flash gate, the test move and recovery on the emulated board: real MCUboot 2.5.0 on QEMU mps2-an385, with the
candidates of rehearsal/seed-checks/make-candidates.sh (build plan item 4). Evidence tier: emulation.

Run: python3 -m unittest -v bench/tests/test_flash.py   (inputs: bench/tests/fixtures.py, RB1_BOOTLOADER_DIR too)
"""
import json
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
from fixtures import board, console, gate, mf, rs  # noqa: E402
from unittest import mock  # noqa: E402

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
        """The trial image is held where it would confirm itself (a hardware breakpoint through QEMU's gdbstub, as in
        board/tests/test_boot_paths.py), so it cannot confirm whatever the timing; after the gate's time-out of 1 s
        the gate resets the board through the monitor and MCUboot goes back (review 🟡6)."""
        os.environ["RB1_TRIAL_TIMEOUT_S"] = "1"
        confirm = board.elf_symbols(fx.ENV["bin"]["travel-term"].with_suffix(".elf"))["boot_confirm_primary"]
        held = threading.Event()

        def start_held(flash, name):  # gate.start_board, with the gdbstub and the breakpoint
            b = board.Board(flash, gate.bootloader(), gdb=True, log=gate.logs_dir() / f"{name}.log")
            rs.set_board_process({"pid": b.proc.pid, "sock_dir": b.sock_dir, "flash": str(flash)})
            g = board.Gdb(b)
            self.addCleanup(g.close)
            g.break_at(confirm)
            g.cont()

            def hold():
                self.assertEqual(g.wait_stop(60), confirm)
                g.clear(confirm)
                held.set()
            threading.Thread(target=hold, daemon=True).start()
            reset = b.system_reset

            def reset_then_go_on():
                self.assertTrue(held.wait(60), "the image never reached boot_confirm_primary")
                reset()
                g.cont()
            b.system_reset = reset_then_go_on
            return b
        self.answer()
        t0 = time.time()
        with mock.patch.object(gate, "start_board", start_held):
            entry = self.request_flash("travel-term", 2)
        self.assertTrue(held.is_set())
        self.assertEqual(entry["result"], "reverted")
        self.assertEqual(entry["trial"], "not confirmed within 1 s: reset through the monitor")
        self.assertEqual(entry["swap"], ["test", "revert"])
        self.assertGreaterEqual(time.time() - t0, 1)
        self.assertRuns(1)

    def test_a_lower_sequence_approved_after_a_newer_flash_is_refused(self):
        """Two flash requests pending at once: the higher one approved and flashed first, then the lower one approved.
        The sequence rule is checked again at the time of use, so the lower one is refused and nothing is written
        (review 🔴1, the reviewer's probe P2). A lease now has one open request at a time (test_refusals.py
        `Submit.test_one_open_request_per_lease`); that rule is taken out here to show the one at the time of use."""
        os.environ["RB1_APPROVAL_TIMEOUT_S"] = "120"
        out = {}

        def request(seq):
            try:
                out[seq] = self.request_flash("travel-term", seq)
            except rs.GateError as e:
                out[seq] = e
        threads = [threading.Thread(target=request, args=(seq,)) for seq in (5, 3)]
        with mock.patch.object(rs, "is_open", return_value=False):
            for th in threads:
                th.start()
                self.threads.append(th)
            end = time.time() + 60
            while len(rs.pending()) < 2 and time.time() < end:
                time.sleep(0.05)
        by_seq = {q["detail"]["manifest"]["sequence-number"]: q for q in rs.pending()}
        self.assertEqual(sorted(by_seq), [3, 5])
        rs.decide(by_seq[5]["id"], "approved", "alice (test)", digest_prefix=by_seq[5]["digest"][:6])
        threads[0].join(90)
        self.assertEqual(out[5]["result"], "confirmed")
        after = gate.sha256_file(self.flash)
        writes = len(self.events("write"))
        rs.decide(by_seq[3]["id"], "approved", "alice (test)", digest_prefix=by_seq[3]["digest"][:6])
        threads[1].join(90)
        self.assertIsInstance(out[3], rs.GateError)
        self.assertIn("at the start, after the approval: sequence number 3 is lower than the running image's 5",
                      str(out[3]))
        self.assertIn("sequence number 3 is lower", self.events("gate")[-1]["why"])
        self.assertEqual(len(self.events("write")), writes, "the lower one was written")
        self.assertEqual(gate.sha256_file(self.flash), after)
        self.assertRuns(5)

    def test_a_refusal_right_before_the_write_starts_the_board_again(self):
        """The board ran (known), the gate stopped QEMU for the write, then nobody was present: nothing is written,
        the board is started again and the target is known, not unknown (review 🟡1)."""
        self.power_on()
        before = gate.sha256_file(self.flash)
        real = gate.backup

        def backup_then_person_leaves(fl, rid):
            out = real(fl, rid)
            rs.set_robot("alice (test)", person_present=False)
            return out
        self.answer()
        with mock.patch.object(gate, "backup", backup_then_person_leaves), \
                self.assertRaisesRegex(rs.GateError, "physical gate before the write: nobody is present"):
            self.request_flash("travel-term", 2)
        self.assertFalse(self.events("write"))
        self.assertEqual(gate.sha256_file(self.flash), before)
        rs.set_robot("alice (test)", person_present=True)
        self.assertRuns(1)

    def test_an_interrupted_write_leaves_the_target_unknown_and_the_backup_restores_it(self):
        self.power_on()
        before = self.flash.read_bytes()
        env = {**os.environ, "RB1_SECTOR_WRITE_S": "0.05"}
        p = subprocess.Popen([sys.executable, str(BENCH / "lib" / "gate.py"), "flash",
                              str(self.manifest("travel-term", 2)), str(self.image("travel-term", 2)),
                              "--results", str(self.results("travel-term"))],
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
            console.recover("backup", backups[0].name, gate.sha256_file(backups[0])[:6], "alice (test)")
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
            console.recover("backup", backups[0].name, "00000000", "alice (test)")
        out = subprocess.run([sys.executable, str(BENCH / "console.py"), "recover", "backup", "--backup",
                              backups[0].name, "--digest", digest[:6]], capture_output=True, text=True, timeout=90)
        self.assertEqual(out.returncode, 0, out.stderr)
        entry = self.events("recover")[-1]
        self.assertEqual(entry["result"], "restored")
        self.assertEqual(entry["digests"]["read_back"], digest)
        self.assertEqual(rs.request(entry["id"])["tier"], "recovery")
        self.assertRuns(1)
        self.assertEqual(mf.sha256(self.flash.read_bytes()), mf.sha256(before))

    def test_a_request_that_returned_at_once_is_carried_out_after_the_approval(self):
        """`gate.py flash --submit`: it returns with the request id; the gate's own process flashes after the
        approval at the console, and `gate.py status` reads the result."""
        self.power_on()

        def cli(*args, script="lib/gate.py"):
            out = subprocess.run([sys.executable, str(BENCH / script), *args], capture_output=True, text=True,
                                 timeout=30)
            self.assertEqual(out.returncode, 0, out.stderr)
            return out.stdout
        req = json.loads(cli("flash", str(self.manifest("travel-term", 2)), str(self.image("travel-term", 2)),
                             "--results", str(self.results("travel-term")), "--submit"))
        self.assertEqual(req["status"], "pending")
        cli("approve", req["request_id"], "--digest", req["digest"][:6], script="console.py")
        end = time.time() + 120
        while (s := json.loads(cli("status", req["request_id"])))["status"] == "approved" and time.time() < end:
            time.sleep(0.2)
        self.assertEqual((s["status"], s["target"]), ("done", "known"), s)
        self.assertEqual((s["result"]["result"], s["result"]["kept"]["sequence"]), ("confirmed", 2))
        self.assertRuns(2)

    def test_gate_py_flash_waits_for_the_result_and_prints_the_entry_it_appended(self):
        """`gate.py flash` with no option, as in 0578c3e: it ends only with the flash's result and prints the entry it
        appended to the action record (#83's app parses that output; the README's steps run it this way)."""
        self.power_on()
        p = subprocess.Popen([sys.executable, str(BENCH / "lib" / "gate.py"), "flash",
                              str(self.manifest("travel-term", 2)), str(self.image("travel-term", 2)),
                              "--results", str(self.results("travel-term"))], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        end = time.time() + 30
        while not [r for r in rs.pending() if r["pid"] == p.pid] and time.time() < end:
            self.assertIsNone(p.poll(), "gate.py flash returned before its request was answered")
            time.sleep(0.05)
        self.assertIsNone(p.poll(), "gate.py flash returned before its request was answered")
        self.answer()
        out, err = p.communicate(timeout=120)
        self.assertEqual(p.returncode, 0, err)
        entry = {k: v for k, v in self.events("flash")[-1].items() if k not in ("at", "event")}
        self.assertEqual(json.loads(out), entry)
        self.assertEqual((entry["result"], entry["kept"]["sequence"]), ("confirmed", 2))
        self.assertEqual(rs.target()["state"], "known")
        self.assertRuns(2)

    def test_the_previous_image_is_not_marked_for_the_next_start(self):
        """`recover previous` (#76) is gone: after `travel-term` 2 confirmed, the console refuses it with the reason and
        makes no request. What it wrote, `baseline` 1 (the previous image) as a test image in the secondary slot, is
        refused by the bootloader: written here around the console, it is erased at the next start and 2 runs."""
        self.answer()
        self.assertEqual(self.request_flash("travel-term", 2)["result"], "confirmed")
        self.assertEqual(board.slot_state(self.flash, board.SECONDARY_OFF)["sequence"], 1)
        with self.assertRaisesRegex(rs.GateError, "there is no `recover previous`"):
            console.recover("previous", None, "000000", "alice (test)")
        self.assertFalse(self.events("recover"))
        self.assertFalse([e for e in self.events("request") if e["action"] == "recover"])
        gate.power(False, self.token)
        board.write_slot(self.flash, board.SECONDARY_OFF, fx.signed("baseline", 1))
        img = gate.power(True, self.token)
        self.assertEqual((img["sequence"], img["selftest"], img["confirmed"]), (2, 0, True))
        logs = sorted(gate.logs_dir().glob("power-*.log"))
        self.assertIn(b"erased due to downgrade prevention", logs[-1].read_bytes())
        self.assertIn("(swap refused (downgrade prevention))", rs.target()["why"])
        self.assertFalse(board.slot_state(self.flash, board.SECONDARY_OFF)["header"], "MCUboot erases the image")
        self.assertRuns(2)

    def test_a_trial_names_the_bootloaders_downgrade_erase(self):
        """Qiang's review of #99, suggestion 2: run_trial's `or DOWNGRADE_REFUSED in ln`. A hand-signed 0.9.0+9 written
        into the secondary slot around the gate (the gate refuses its version): MCUboot logs the erase at INF level,
        not as an `E:` line, and the trial's bootloader lines name it; nothing swapped, 1 runs."""
        board.write_slot(self.flash, board.SECONDARY_OFF,
                         board.sign(fx.ENV["bin"]["travel-term"], fx.ENV["key"], 9, version="0.9.0"))
        b = gate.start_board(self.flash, "around-the-gate")
        try:
            out = gate.run_trial(b, self.flash, 9, mf.sha256(fx.ENV["bin"]["travel-term"].read_bytes()))
        finally:
            gate.detach(b)
        self.assertEqual(out["swap"], ["refused (downgrade prevention)"])
        self.assertEqual(out["trial"], "not started: the bootloader did not swap the image in")
        self.assertTrue([ln for ln in out["bootloader"] if gate.DOWNGRADE_REFUSED in ln], out["bootloader"])
        self.assertEqual(out["result"], "not swapped")
        self.assertEqual((out["kept"]["sequence"], out["kept"]["selftest"], out["kept"]["confirmed"]), (1, 0, True))
        self.assertFalse(board.slot_state(self.flash, board.SECONDARY_OFF)["header"], "MCUboot erases the image")
        self.assertCalibration()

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
        self.assertIn("motion switch", entry["stopped"])
        self.assertLess(time.time() - t0, 10)
        self.assertTrue(entry["answer"]["motion_disabled_after"])
        # A person leaving stops it too (review 🟢5).
        rs.set_robot("alice (test)", motion_switch=True)
        self.answer(action="move")
        threading.Timer(0.8, lambda: rs.set_robot("alice (test)", person_present=False)).start()
        t0 = time.time()
        entry = gate.move(self.token, seconds=20)
        self.assertEqual(entry["stopped"], "stopped: nobody is present at the robot")
        self.assertLess(time.time() - t0, 10)
        self.assertTrue(entry["answer"]["motion_disabled_after"])
        self.assertCalibration()


class Board(fx.GateCase):
    """The running board as the gate reads it (review of 49c1355, S1, S4, S6)."""

    def test_power_on_with_a_failing_trial_pending_records_the_image_that_runs(self):
        """long-multiply (sequence 3) pending as a test image: it starts, fails its self-test, the board resets and
        MCUboot goes back. The record is the image that runs, sequence 1, read after the self-test's wait."""
        board.write_slot(self.flash, board.SECONDARY_OFF, fx.signed("long-multiply", 3))
        img = gate.power(True, self.token)
        self.assertEqual((img["sequence"], img["slot_sequence"], img["selftest"], img["confirmed"]), (1, 1, 0, True))
        self.assertEqual(img["build_digest"], mf.sha256(fx.ENV["bin"]["baseline"].read_bytes()))
        self.assertEqual(rs.robot()["image"]["sequence"], 1)

    def test_a_qemu_started_through_a_symbolic_link_is_stopped(self):
        link = self.dir / "flash-link.bin"
        link.symlink_to(self.flash)
        b = board.Board(link, gate.bootloader())
        self.addCleanup(b.kill)
        b.cont()
        b.wait_boots(1, gate.BOOT_WAIT_S)
        self.assertIn(b.proc.pid, gate._strays(self.flash))
        gate.stop_qemu(self.flash)
        self.assertFalse(board.pid_alive(b.proc.pid), "the QEMU on the link still runs")
        self.assertEqual(gate._strays(self.flash), {})

    def test_a_qemu_on_a_path_with_spaces_is_refused_before_the_write_and_stopped(self):
        """Review of 0578c3e, S1': a QEMU on the flash file through a path with spaces in it. `ps` cut its mem-path at
        the first space, the cut path did not stat and the QEMU was skipped: before_write passed, stop_qemu left it."""
        (self.dir / "a dir  with spaces").mkdir(exist_ok=True)
        link = self.dir / "a dir  with spaces" / "flash link.bin"
        link.symlink_to(self.flash)
        b = board.Board(link, gate.bootloader())
        self.addCleanup(b.kill)
        b.cont()
        b.wait_boots(1, gate.BOOT_WAIT_S)
        self.assertIn(b.proc.pid, gate._strays(self.flash))
        with self.assertRaisesRegex(gate.NotWritten, f"QEMU {b.proc.pid} runs on the flash file"):
            gate.before_write("flash", "r-test", gate.flash_conditions, self.flash)
        gate.stop_qemu(self.flash)
        self.assertFalse(board.pid_alive(b.proc.pid), "the QEMU on the path with spaces still runs")
        self.assertEqual(gate._strays(self.flash), {})

    def test_a_reconcile_of_the_running_board_is_known(self):
        gate.power(True, self.token)
        rs.set_target("unknown", "flash of abababababab was interrupted (request r0)")
        out = subprocess.run([sys.executable, str(BENCH / "console.py"), "reconcile", "--yes"], capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(rs.target()["state"], "known")
        facts = self.events("reconcile")[-1]["facts"]
        self.assertEqual((facts["link"]["sequence"], facts["link"]["selftest"], facts["other_qemu"]), (1, 0, []))


class ConfirmedImageWithAFailingSelfTest(fx.GateCase):
    """`long-multiply` as the confirmed factory image. Register 0x06 reads 0 until its known-answer test has failed,
    and its trailer says confirmed before it runs; not being a trial, it stays halted and nothing resets it."""

    factory = ("long-multiply", 1)

    def test_is_not_reported_as_passed_after_power_on_for_a_move_or_after_a_recovery(self):
        img = gate.power(True, self.token)
        self.assertEqual((img["sequence"], img["confirmed"]), (1, True))
        self.assertTrue(img["selftest"] & 0x40, f"self-test {img['selftest']:#x} without the KAT bit")
        self.assertEqual(rs.robot()["image"]["selftest"], img["selftest"])
        # The test move is refused before anybody is asked to approve it.
        rs.set_robot("alice (test)", motion_switch=True)
        with self.assertRaisesRegex(rs.GateError, "self-test has not passed"):
            gate.move(self.token)
        self.assertFalse(rs.pending())
        # A backup of this flash restored at the console: the same image runs again, and the record says how.
        rs.set_robot("alice (test)", motion_switch=False)
        bak, digest = gate.backup(self.flash, "test")
        entry = console.recover("backup", bak.name, digest[:6], "alice (test)")
        self.assertEqual(entry["result"], "restored, self-test failed")
        self.assertEqual((entry["kept"]["sequence"], entry["kept"]["confirmed"]), (1, True))
        self.assertTrue(entry["kept"]["selftest"] & 0x40)
        self.assertCalibration()


if __name__ == "__main__":
    t0 = time.time()
    ok = unittest.main(verbosity=2, exit=False).result.wasSuccessful()
    print(f"{time.time() - t0:.1f} s")
    sys.exit(0 if ok else 1)
