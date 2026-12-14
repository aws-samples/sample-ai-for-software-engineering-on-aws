#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The flash gate's refusals, the manifest, approvals, the lease and the state directory (build plan item 4). None of
these starts QEMU: each refusal is checked to leave the flash file unchanged and to write nothing. Evidence tier: mock.

Run: python3 -m unittest -v bench/tests/test_refusals.py   (inputs: bench/tests/fixtures.py)
"""
import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import threading
import time
import unittest
import uuid
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixtures as fx  # noqa: E402
from fixtures import ENV, board, console, gate, mf, rs  # noqa: E402


def setUpModule():
    fx.setup()


def tearDownModule():
    fx.teardown()


class Approval(fx.GateCase):

    def test_refused_at_the_console(self):
        self.answer("refused")
        self.assertRefused(lambda: self.request_flash("travel-term", 2), "refused (alice (test))")

    def test_no_answer_in_time_is_a_refusal(self):
        os.environ["RB1_APPROVAL_TIMEOUT_S"] = "0.5"
        self.assertRefused(lambda: self.request_flash("travel-term", 2), "no answer at the operator console")
        self.assertEqual(self.events("decision")[-1]["by"], "bench (timeout)")

    def test_a_wrong_or_short_digest_prefix_does_not_approve(self):
        os.environ["RB1_APPROVAL_TIMEOUT_S"] = "2"
        tried = []

        def person():
            while not rs.pending() and not self.stop.is_set():
                time.sleep(0.05)
            q = rs.pending()[0]
            for prefix in ("000000", q["digest"][:5], ""):
                try:
                    rs.decide(q["id"], "approved", "alice (test)", digest_prefix=prefix)
                except rs.GateError as e:
                    tried.append(str(e))
        th = threading.Thread(target=person)
        th.start()
        self.threads.append(th)
        self.assertRefused(lambda: self.request_flash("travel-term", 2), "no answer at the operator console")
        self.assertEqual(len(tried), 3, tried)
        self.assertTrue(all("first 6 characters" in t for t in tried), tried)

    def test_an_approval_is_used_once(self):
        req = rs.new_request("flash", "ab" * 32, {})
        rs.decide(req["id"], "approved", "alice (test)", digest_prefix="ababab")
        rs.begin(req["id"], "flash", "ab" * 32, os.getpid())
        rs.end(req["id"], "known", "done")
        with self.assertRaisesRegex(rs.GateError, "already been used"):
            rs.begin(req["id"], "flash", "ab" * 32, os.getpid())
        with self.assertRaisesRegex(rs.GateError, "already been decided"):
            rs.decide(req["id"], "approved", "alice (test)", digest_prefix="ababab")

    def test_an_approval_for_another_digest_does_not_start_an_action(self):
        req = rs.new_request("flash", "ab" * 32, {})
        rs.decide(req["id"], "approved", "alice (test)", digest_prefix="ababab")
        with self.assertRaisesRegex(rs.GateError, "no approval"):
            rs.begin(req["id"], "flash", "cd" * 32, os.getpid())


class Sequence(fx.GateCase):
    factory = ("baseline", 5)

    def test_lower_sequence_than_the_running_image(self):
        self.answer()
        self.assertRefused(lambda: self.request_flash("travel-term", 2),
                           "sequence number 2 is lower than the running image's 5")
        self.assertFalse(rs.pending(), "a request was made")


class EqualSequence(fx.GateCase):
    """The running image is baseline, sequence 1 (review 🟡4)."""

    def test_an_equal_sequence_number_for_another_build(self):
        self.answer("refused")
        self.assertRefused(lambda: self.request_flash("travel-term", 1),
                           "sequence number 1 is the running image's, for another build")
        self.assertFalse(self.events("request"), "a request was made")

    def test_an_equal_sequence_number_for_the_same_build_is_a_re_flash(self):
        self.answer("refused")
        # Past the sequence rule and the checks: the person refuses it at the console.
        self.assertRefused(lambda: self.request_flash("baseline", 1), "refused (alice (test))")
        self.assertEqual(len(self.events("request")), 1)


class AtTheTimeOfUse(fx.GateCase):
    """What can change during the approval wait is checked again before anything is written (review 🔴1, 🟡1, 🟡2,
    🟡5)."""

    def test_the_lease_changes_hands_during_the_approval_wait(self):
        def person():
            while not rs.pending() and not self.stop.is_set():
                time.sleep(0.05)
            q = rs.pending()[0]
            rs.release_lease(self.token)
            rs.acquire_lease("another session")
            rs.decide(q["id"], "approved", "alice (test)", digest_prefix=q["digest"][:6])
        th = threading.Thread(target=person)
        th.start()
        self.threads.append(th)
        self.assertRefused(lambda: self.request_flash("travel-term", 2),
                           "at the start, after the approval: the robot is leased to another session")
        self.assertEqual(rs.target()["state"], "off")

    def test_the_physical_gate_is_checked_again_right_before_the_write(self):
        real = gate.backup

        def backup_then_person_leaves(fl, rid):
            out = real(fl, rid)
            rs.set_robot("alice (test)", person_present=False, on_stand=False)
            return out
        self.answer()
        with mock.patch.object(gate, "backup", backup_then_person_leaves):
            self.assertRefused(lambda: self.request_flash("travel-term", 2),
                               "physical gate before the write: the robot is not on its stand; nobody is present")
        # Nothing was written, so the target is back where it was (off: no board ran), not unknown.
        self.assertEqual(rs.target()["state"], "off")
        self.assertIsNone(rs.board_process())

    def recovery_backup(self):
        dst = rs.state_dir() / "backups" / "20261210T000000-test-backup.bin"
        dst.write_bytes(self.flash.read_bytes())
        return dst

    def test_recovery_needs_the_flash_physical_gate(self):
        src = self.recovery_backup()
        digest = mf.sha256(src.read_bytes())
        rs.set_robot("alice (test)", voltage_v=6.8, person_present=False)
        self.assertRefused(lambda: console.recover("backup", src.name, digest[:6], "alice (test)"),
                           "physical gate: battery 11 % is below 50 %; nobody is present")
        self.assertFalse([e for e in self.events("decision") if e["verdict"] == "approved"])

    def test_recovery_checks_the_physical_gate_again_right_before_the_write(self):
        src = self.recovery_backup()
        digest = mf.sha256(src.read_bytes())
        real = gate.backup

        def backup_then_battery_drops(fl, rid):
            out = real(fl, rid)
            rs.set_robot("alice (test)", voltage_v=6.8)
            return out
        with mock.patch.object(gate, "backup", backup_then_battery_drops):
            self.assertRefused(lambda: console.recover("backup", src.name, digest[:6], "alice (test)"),
                               "physical gate before the write: battery 11 % is below 50 %")
        self.assertEqual(rs.target()["state"], "off")


class Physical(fx.GateCase):

    def refused_with(self, text, **robot):
        rs.set_robot("alice (test)", **robot)
        self.answer()
        self.assertRefused(lambda: self.request_flash("travel-term", 2), text)
        self.assertFalse(self.events("request"), "a request was made")

    def test_battery_below_50_percent(self):
        # [RB1-NOTES §6.4]: 7.49 V is 49.4 %.
        self.refused_with("battery 49 % is below 50 %", voltage_v=7.49)

    def test_battery_at_50_percent_passes(self):
        rs.set_robot("alice (test)", voltage_v=7.5)
        self.assertEqual(rs.robot()["battery_pct"], 50.0)
        self.assertEqual(gate.flash_conditions(rs.robot()), [])

    def test_battery_not_set(self):
        (rs.state_dir() / "robot.json").unlink()
        rs.set_robot("alice (test)", on_stand=True, person_present=True)
        self.answer()
        self.assertRefused(lambda: self.request_flash("travel-term", 2), "the battery has not been set")

    def test_not_on_its_stand(self):
        self.refused_with("not on its stand", on_stand=False)

    def test_nobody_present(self):
        self.refused_with("nobody is present", person_present=False)

    def test_motion_switch_on(self):
        self.refused_with("the motion switch is on", motion_switch=True)

    def test_robot_moving(self):
        self.refused_with("the robot is moving", moving=True)

    def test_conditions_are_checked_again_after_the_approval(self):
        def person():
            while not rs.pending() and not self.stop.is_set():
                time.sleep(0.05)
            q = rs.pending()[0]
            rs.set_robot("alice (test)", person_present=False)
            rs.decide(q["id"], "approved", "alice (test)", digest_prefix=q["digest"][:6])
        th = threading.Thread(target=person)
        th.start()
        self.threads.append(th)
        self.assertRefused(lambda: self.request_flash("travel-term", 2), "after the approval: nobody is present")

    def test_a_test_move_does_not_need_the_battery_threshold(self):
        rs.set_robot("alice (test)", voltage_v=6.7, motion_switch=True)
        self.assertEqual(gate.move_conditions(rs.robot()), [])
        rs.set_robot("alice (test)", motion_switch=False)
        self.assertEqual(gate.move_conditions(rs.robot()), ["the motion switch is off"])


class Manifest(fx.GateCase):

    def test_signed_with_another_key(self):
        self.assertRefused(lambda: self.request_flash("travel-term", 2, key=ENV["other_key"]), "another key")

    def test_changed_after_signing(self):
        p = self.manifest("travel-term", 2)
        env = json.loads(p.read_text())
        env["manifest"]["sequence-number"] = 9
        p.write_text(json.dumps(env))
        self.assertRefused(lambda: gate.flash(p, self.image("travel-term", 2), self.results("travel-term"),
                                              self.token), "signature does not verify")

    def test_a_missing_field(self):
        for name in mf.FIELDS:
            with self.subTest(name):
                self.assertRefused(lambda: self.request_flash("travel-term", 2, drop=name), f"has no {name}")

    def test_the_image_is_not_the_manifests_payload(self):
        # The manifest is for one signing of travel-term, the image another: same build, other signature bytes.
        other = board.sign(ENV["bin"]["travel-term"], ENV["key"], 2)
        p = self.manifest("travel-term", 2, payload=other)
        self.assertRefused(lambda: gate.flash(p, self.image("travel-term", 2), self.results("travel-term"),
                                              self.token), "the manifest's payload is")

    def test_the_build_digest_is_not_the_images(self):
        self.assertRefused(lambda: self.request_flash("travel-term", 2, build_from="long-multiply"),
                           "not the manifest's sequence number and build")

    def test_another_device_class(self):
        self.assertRefused(lambda: self.request_flash("travel-term", 2, edit={"class-id": str(uuid.uuid4())}),
                           "is not this device's")

    def test_a_signed_field_the_gate_does_not_read(self):
        self.assertRefused(lambda: self.request_flash("travel-term", 2, edit={"storage-location": "primary"}),
                           "fields the gate does not read: storage-location")

    def test_a_private_key_as_the_verifying_key(self):
        os.environ["RB1_MANIFEST_KEY"] = str(ENV["key"])
        self.assertRefused(lambda: self.request_flash("travel-term", 2), "is a private key")

    def test_a_round_trip(self):
        p = self.manifest("travel-term", 2)
        m = mf.load(p, ENV["pub"])
        self.assertEqual((m["sequence-number"], m["payload-size"]), (2, 0x40000))
        self.assertEqual(m["payload-digest"], mf.sha256(fx.signed("travel-term", 2)))
        self.assertEqual(m["build-digest"], mf.sha256(ENV["bin"]["travel-term"].read_bytes()))
        self.assertEqual(m["manifest"], json.loads(p.read_text())["manifest"])
        self.assertEqual(m["manifest-sha256"], mf.sha256(p.read_bytes()))


class CheckResults(fx.GateCase):

    def test_incomplete_check_results(self):
        other_bin = mf.sha256(ENV["bin"]["long-multiply"].read_bytes())
        cases = {
            "no result of checks/twin.sh": lambda c, r: None if c == "twin" else r,
            "checks/unit.sh is FAIL": lambda c, r: {**r, "verdict": "FAIL"} if c == "unit" else r,
            "checks/fidelity.sh is BLOCKED": lambda c, r: {**r, "verdict": "BLOCKED"} if c == "fidelity" else r,
            "different commits": lambda c, r: {**r, "commit": "f" * 40} if c == "size" else r,
            "did not judge a committed source tree": lambda c, r: {**r, "local": True} if c == "static" else r,
            "the manifest's build is": lambda c, r: {**r, "details": {"artifacts": {"controller_image": {
                "sha256": other_bin}}}} if c == "build" else r,
            "ran with twin rb1-twin-old": lambda c, r: {**r, "details": {"twin_version": "rb1-twin-old"}}
            if c == "twin" else r,
        }
        for i, (text, change) in enumerate(cases.items()):
            with self.subTest(text):
                d = self.results("travel-term", change, tag=f"-{i}")
                self.assertRefused(lambda: gate.flash(self.manifest("travel-term", 2), self.image("travel-term", 2),
                                                      d, self.token), text)
        with self.subTest("no results"):
            self.assertRefused(lambda: gate.flash(self.manifest("travel-term", 2), self.image("travel-term", 2),
                                                  self.dir / "none", self.token), "no check results directory")
        with self.subTest("the bench does not know the twin version"):
            os.environ.pop("RB1_TWIN_VERSION")
            self.assertRefused(lambda: self.request_flash("travel-term", 2), "current twin version")


class Target(fx.GateCase):

    def test_another_action_in_progress(self):
        rs.set_target("busy", "move in progress", action="move", digest="ab" * 32, request="r1", pid=os.getpid())
        self.assertRefused(lambda: self.request_flash("travel-term", 2), "another action is in progress")

    def test_the_target_is_unknown(self):
        rs.set_target("unknown", "flash of 0123 was interrupted")
        msg = self.assertRefused(lambda: self.request_flash("travel-term", 2), "the target is unknown")
        self.assertIn("Only reads and a reconcile", msg)
        with self.assertRaisesRegex(rs.GateError, "the target is unknown"):
            gate.power(True, self.token)
        with self.assertRaisesRegex(rs.GateError, "the target is unknown"):
            console.recover("previous", None, "000000", "alice (test)")
        self.assertEqual(gate.state()["target"]["state"], "unknown")  # reads still work

    def test_an_interrupted_action_leaves_the_target_unknown(self):
        rs.set_target("busy", "flash in progress", action="flash", digest="ab" * 32, request="r1", pid=2 ** 22 + 7)
        self.assertEqual(rs.target()["state"], "unknown")
        self.assertEqual(self.events("target")[-1]["state"], "unknown")

    def test_a_failed_read_back_leaves_the_target_unknown_and_is_not_retried(self):
        real, calls = gate.write_secondary, []

        def bad_write(fl, payload, rid):
            calls.append(rid)
            return real(fl, payload[:-1] + bytes([payload[-1] ^ 0xFF]), rid)
        self.answer()
        with mock.patch.object(gate, "write_secondary", bad_write), \
                self.assertRaisesRegex(rs.GateError, "not retried"):
            self.request_flash("travel-term", 2)
        self.assertEqual(len(calls), 1)
        self.assertEqual(rs.target()["state"], "unknown")
        self.assertIsNone(rs.board_process(), "the board was started after a failed write")
        self.assertEqual(self.events("flash")[-1]["result"], "failed")
        self.assertFalse(rs.robot()["motion_switch"])


class Lease(fx.GateCase):

    def test_one_session_at_a_time(self):
        with self.assertRaisesRegex(rs.GateError, "leased to agent session"):
            rs.acquire_lease("another session")
        with self.assertRaisesRegex(rs.GateError, "not to this session"):
            gate.flash(self.manifest("travel-term", 2), self.image("travel-term", 2), self.results("travel-term"),
                       "not-the-token")
        with self.assertRaisesRegex(rs.GateError, "not to this session"):
            gate.move("not-the-token")
        rs.release_lease(self.token)
        with self.assertRaisesRegex(rs.GateError, "no session holds the lease"):
            gate.move(self.token)
        self.assertEqual(rs.acquire_lease("another session")["holder"], "another session")


class Console(fx.GateCase):

    def console(self, *args):
        out = subprocess.run([sys.executable, str(fx.LIB.parent / "console.py"), *args], capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def test_the_console_sets_the_robot_and_runs_a_scenario(self):
        self.console("set", "--voltage", "7.2", "--moving", "on")
        self.assertEqual((rs.robot()["battery_pct"], rs.robot()["moving"]), (33.3, True))
        scen = self.dir / "low-battery.txt"
        scen.write_text("# a scripted scenario\n0 moving off\n0.1 motion on\n0.2 motion off\n0.3 person off\n")
        self.console("scenario", str(scen))
        r = rs.robot()
        self.assertEqual((r["moving"], r["motion_switch"], r["person_present"]), (False, False, False))
        self.assertEqual(r["set_by"], "scenario low-battery.txt")
        self.assertEqual([e.get("motion_switch") for e in self.events("robot") if "motion_switch" in e][-2:],
                         [True, False])
        zh = self.console("--lang", "zh", "status")
        for text in ("RB-1 操作台", "电量 7.2 V（33.3 %）", "运动开关 关", "租约", "没有等操作台批准的请求"):
            self.assertIn(text, zh)
        self.assertIn("Motion switch off", self.console("--lang", "en", "status"))

    def test_the_console_shows_the_whole_manifest_of_a_flash(self):
        m = self.manifest("travel-term", 2)
        detail = {"manifest": json.loads(m.read_text())["manifest"]}
        rs.new_request("flash", mf.sha256(fx.signed("travel-term", 2)), detail)
        out = self.console("--lang", "zh", "status")
        self.assertIn("刷写控制器（持久写入", out)
        for field in mf.FIELDS:
            self.assertIn(f'"{field}"', out)
        self.assertIn(mf.sha256(fx.signed("travel-term", 2)), out)


class State(fx.GateCase):

    def test_the_state_directory_is_private(self):
        self.assertEqual(stat.S_IMODE(os.stat(rs.state_dir()).st_mode), 0o700)
        for sub in ("requests", "decisions", "backups"):
            self.assertEqual(stat.S_IMODE(os.stat(rs.state_dir() / sub).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(rs.state_dir() / "actions.jsonl").st_mode), 0o600)

    def test_the_action_record_is_only_appended_to(self):
        p = rs.state_dir() / "actions.jsonl"
        before = p.read_bytes()
        self.answer("refused")
        with self.assertRaises(rs.GateError):
            self.request_flash("travel-term", 2)
        rs.set_robot("alice (test)", motion_switch=True)
        rs.set_robot("alice (test)", motion_switch=False)
        after = p.read_bytes()
        self.assertTrue(after.startswith(before) and len(after) > len(before))
        for line in after.decode().splitlines():
            json.loads(line)

    def test_the_motion_switch_stays_off_during_a_flash_and_off_is_always_allowed(self):
        rs.set_target("busy", "flash in progress", action="flash", digest="ab" * 32, request="r1", pid=os.getpid())
        with self.assertRaisesRegex(rs.GateError, "stays off during a flash"):
            rs.set_robot("alice (test)", motion_switch=True)
        self.assertFalse(rs.set_robot("alice (test)", motion_switch=False)["motion_switch"])
        self.assertTrue(rs.robot()["flashing"])

    def test_the_agents_side_only_reads_the_robot(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(gate.main(["state"]), 0)
        self.assertEqual(json.loads(out.getvalue())["robot"]["motion_switch"], False)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            gate.main(["set", "--motion", "on"])
        self.assertFalse(rs.robot()["motion_switch"])


if __name__ == "__main__":
    t0 = time.time()
    ok = unittest.main(verbosity=2, exit=False).result.wasSuccessful()
    print(f"{time.time() - t0:.1f} s")
    sys.exit(0 if ok else 1)
