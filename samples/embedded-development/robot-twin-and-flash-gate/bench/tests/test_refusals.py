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


def signed_as(name, seq, version, confirm=False):
    """The image of (name, seq) signed with another header version than the bench's 1.0.0 (board.sign)."""
    return board.sign(ENV["bin"][name], ENV["key"], seq, confirm=confirm, version=version)


class HeaderVersion(fx.GateCase):
    """The gate lets through only header version 1.0.0, the version every image is signed with: MCUboot compares
    major.minor.revision before the build number, the gate only the sequence number (MarkLee0's review of #99, point
    2; Qiang's, suggestion 1). baseline 1.0.0+1 runs. Each would pass the gate's sequence rule (0.9.0+9, 1.1.0+9) or be
    refused by it for another reason (2.0.0+1); each is refused for its version, before any request."""

    def request_version(self, version, seq):
        payload = signed_as("travel-term", seq, version)
        img = self.dir / f"travel-term-{version}+{seq}.signed.bin"
        img.write_bytes(payload)
        return gate.flash(self.manifest("travel-term", seq, payload=payload), img, self.results("travel-term"),
                          self.token)

    def assertVersionRefused(self, version, seq):
        self.answer("refused")
        why = self.assertRefused(lambda: self.request_version(version, seq),
                                 f"the image's header version is {version}, not 1.0.0")
        self.assertIn("compares major.minor.revision before the sequence number", why)
        self.assertFalse(self.events("request"), "a request was made")

    def test_0_9_0_with_a_higher_sequence_number(self):
        self.assertVersionRefused("0.9.0", 9)

    def test_1_1_0_with_a_higher_sequence_number(self):
        self.assertVersionRefused("1.1.0", 9)

    def test_2_0_0_with_the_running_sequence_number(self):
        self.assertVersionRefused("2.0.0", 1)


class RunningHeaderVersion(fx.GateCase):
    """An image signed 1.1.0+2 runs, written around the gate: MCUboot would erase every 1.0.0 image the gate lets
    through, so the gate refuses before any request (Qiang's review of #99, suggestion 1: the bench gets stuck)."""

    def setUp(self):
        super().setUp()
        board.write_slot(self.flash, board.PRIMARY_OFF, signed_as("baseline", 2, "1.1.0", confirm=True))

    def test_a_flash_is_refused_while_the_running_image_is_not_1_0_0(self):
        self.answer("refused")
        self.assertRefused(lambda: self.request_flash("travel-term", 3),
                           "the running image's header version is 1.1.0, not 1.0.0")
        self.assertFalse(self.events("request"), "a request was made")


class BootloaderRecord(fx.GateCase):
    """A bootloader record of a build before #99 matches its bootloader.bin but has no downgrade prevention: the board
    does not start it, and `gate.py state` says why (MarkLee0's review of #99, point 1). A stand-in bootloader.bin; no
    QEMU starts."""

    def setUp(self):
        super().setUp()
        for k in ("RB1_BOOTLOADER_DIR", "RB1_BOOTLOADER_SHA256"):
            saved = os.environ.pop(k, None)
            if saved is not None:
                self.addCleanup(os.environ.__setitem__, k, saved)
        self.boot = self.dir / "bootloader"
        self.boot.mkdir(exist_ok=True)
        (self.boot / "bootloader.bin").write_bytes(b"a stand-in bootloader")
        os.environ["RB1_BOOTLOADER_DIR"] = str(self.boot)
        self.addCleanup(os.environ.pop, "RB1_BOOTLOADER_DIR", None)

    def record(self, config):
        (self.boot / "bootloader-record.json").write_text(json.dumps(
            {"files": {"bootloader.bin": mf.sha256(b"a stand-in bootloader")}, "config": config}))

    def test_an_old_style_record_is_refused(self):
        old = {"CONFIG_BOOT_SWAP_USING_SCRATCH": "y", "CONFIG_BOOT_VALIDATE_SLOT0": "y"}  # the keys before #99
        for config, shown in ((old, "CONFIG_MCUBOOT_DOWNGRADE_PREVENTION=None, "
                                    "CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER=None"),
                              ({**old, "CONFIG_MCUBOOT_DOWNGRADE_PREVENTION": "y",
                                "CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER": "n"},
                               "CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER=n")):
            with self.subTest(config=config):
                self.record(config)
                ready = gate.state()["bootloader"]
                self.assertFalse(ready["ok"])
                self.assertIn(shown, ready["why"])
                self.assertIn("rebuild it with bench/tools/build-mcuboot.sh", ready["why"])
                with self.assertRaisesRegex(ValueError, "does not refuse a lower sequence number"):
                    board.check_bootloader(self.boot / "bootloader.bin")
                with self.assertRaisesRegex(rs.GateError, "rebuild it with bench/tools/build-mcuboot.sh"):
                    gate.power(True, self.token)
                self.assertIsNone(rs.board_process(), "a board was started")
                self.assertEqual(rs.target()["state"], "off")

    def test_a_record_with_downgrade_prevention_is_ready(self):
        self.record({"CONFIG_MCUBOOT_DOWNGRADE_PREVENTION": "y", "CONFIG_BOOT_VERSION_CMP_USE_BUILD_NUMBER": "y"})
        self.assertEqual(gate.state()["bootloader"], {"ok": True})
        board.check_bootloader(self.boot / "bootloader.bin")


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
        return gate.backup(self.flash, "test")[0]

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
            console.recover("backup", "none.bin", "000000", "alice (test)")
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

    def test_gate_py_releases_the_lease_of_rb1_lease(self):
        """S2: `lease release` takes the token from RB1_LEASE, not as an argument."""
        def cli(*args, **env):
            return subprocess.run([sys.executable, str(fx.LIB / "gate.py"), "lease", *args], capture_output=True,
                                  text=True, timeout=20, env={**os.environ, **env}).returncode
        self.assertEqual(cli("release", self.token), 2)
        self.assertEqual(cli("release", RB1_LEASE="not-the-token"), 1)
        self.assertTrue(rs.lease())
        self.assertEqual(cli("release"), 0)
        self.assertIsNone(rs.lease())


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


DEAD_PID = 2 ** 22 + 7


def approved(action="flash", digest="ab" * 32):
    req = rs.new_request(action, digest, {})
    rs.decide(req["id"], "approved", "alice (test)", digest_prefix=digest[:6])
    return req["id"]


def in_thread(fn):
    """fn in another thread of this process, waited for: another console or gate, taking the state lock itself."""
    out = []
    th = threading.Thread(target=lambda: out.append(fn()))
    th.start()
    th.join(30)
    return out


class OneActionAtATime(fx.GateCase):
    """The target is decided and written under the state lock (review of 49c1355, M1)."""

    def test_an_action_begun_during_the_reconcile_probe_keeps_its_busy(self):
        """Measured by the reviewer: an action began while the reconcile probed, and the reconcile wrote over its
        busy. Here another console reconciles and an action begins during the probe."""
        rs.set_target("unknown", "flash of abababababab was interrupted (request r0)")
        rid = approved()
        real = gate.probe

        def probe_while_an_action_begins():
            facts = real()
            in_thread(lambda: (rs.set_target("off", "reconciled at another console"),
                               rs.begin(rid, "flash", "ab" * 32, os.getpid())))
            return facts
        with mock.patch.object(gate, "probe", probe_while_an_action_begins), \
                contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaisesRegex(rs.GateError, "the target changed during the check"):
            console.reconcile(yes=True, by="alice (test)")
        t = rs.target()
        self.assertEqual((t["state"], t.get("request")), ("busy", rid), t)
        self.assertFalse(self.events("reconcile"))
        rs.end(rid, "known", "done")
        self.assertFalse(self.events("action"), "the action's end found another target")
        self.assertEqual(rs.target()["state"], "known")

    def test_target_does_not_overwrite_a_newer_actions_busy(self):
        """target() reads a busy target whose process is gone; before it writes unknown, a newer action begins."""
        rs.set_target("busy", "flash in progress", action="flash", digest="cd" * 32, request="r-old", pid=DEAD_PID)
        rid = approved()
        real, injected = rs.alive, []

        def alive(pid):
            if pid == DEAD_PID and not injected:
                injected.append(in_thread(lambda: (rs.set_target("off", "reconciled at the console"),
                                                   rs.begin(rid, "flash", "ab" * 32, os.getpid()))))
            return real(pid)
        with mock.patch.object(rs, "alive", alive):
            t = rs.target()
        self.assertTrue(injected)
        self.assertEqual((t["state"], t.get("request")), ("busy", rid), t)
        self.assertEqual(rs.read_json(rs.state_dir() / "target.json")["request"], rid)
        self.assertFalse([e for e in self.events("target") if e["state"] == "unknown"], "a false 'interrupted'")

    def test_a_reconcile_is_only_for_an_unknown_target(self):
        for state in ("off", "known"):
            with self.subTest(state):
                rs.set_target(state, "set by the test")
                with contextlib.redirect_stdout(io.StringIO()), \
                        self.assertRaisesRegex(rs.GateError, "a reconcile is for an unknown target"):
                    console.reconcile(yes=True, by="alice (test)")
                self.assertEqual(rs.target()["state"], state)
        self.assertFalse(self.events("reconcile"))

    def test_a_reconcile_gives_known_only_when_the_boards_link_answers(self):
        """board.json names a live process that does not answer on the link (S6): not known, and nothing recorded."""
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(other.kill)
        (self.dir / "socks").mkdir(exist_ok=True)
        rs.set_board_process({"pid": other.pid, "sock_dir": str(self.dir / "socks"), "flash": str(self.flash)})
        rs.set_target("unknown", "flash of abababababab was interrupted (request r0)")
        try:
            with contextlib.redirect_stdout(io.StringIO()), \
                    self.assertRaisesRegex(rs.GateError, "its link does not answer"):
                console.reconcile(yes=True, by="alice (test)")
        finally:
            rs.set_board_process(None)
        self.assertEqual(rs.target()["state"], "unknown")
        self.assertFalse(self.events("reconcile"))


def fake_qemu(flash_arg, cwd, args=None):
    """A process whose arguments are a QEMU's on flash_arg (or args): it only sleeps. The gate reads its real process
    information, as for a QEMU."""
    args = args or ["-object", f"memory-backend-file,id=psram,size=16M,mem-path={flash_arg},share=on"]
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "qemu-system-arm", *args], cwd=cwd)


class OtherQemu(fx.GateCase):
    """Other QEMU processes on the flash file, found by file identity (S1); a stored pid that is no longer QEMU's."""

    def qemu(self, flash_arg, cwd=None, args=None):
        p = fake_qemu(flash_arg, cwd or self.dir, args)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        end = time.time() + 10
        while "qemu-system-arm" not in subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(p.pid)],
                                                      capture_output=True, text=True).stdout:
            self.assertLess(time.time(), end)
            time.sleep(0.05)
        return p

    def test_stop_qemu_stops_every_qemu_on_the_flash_file_and_no_other(self):
        link = self.dir / "flash-link.bin"
        link.symlink_to(self.flash)
        unrelated = self.dir / "other-flash.bin"
        unrelated.write_bytes(b"\xff" * 16)
        through_link, relative, other = self.qemu(link), self.qemu("flash.bin"), self.qemu(unrelated)
        self.assertEqual(sorted(gate._strays(self.flash)), sorted([through_link.pid, relative.pid]))
        gate.stop_qemu(self.flash)
        through_link.wait(10)
        relative.wait(10)
        self.assertIsNone(other.poll(), "a QEMU on another file was stopped")

    def test_a_qemu_started_before_the_write_refuses_it(self):
        link = self.dir / "flash-link.bin"
        link.symlink_to(self.flash)
        real = gate.backup

        def backup_then_qemu_starts(fl, rid):
            out = real(fl, rid)
            self.started = self.qemu(link)
            return out
        self.answer()
        with mock.patch.object(gate, "backup", backup_then_qemu_starts):
            self.assertRefused(lambda: self.request_flash("travel-term", 2), "physical gate before the write: QEMU")
        self.assertIn(f"QEMU {self.started.pid} runs on the flash file", self.events("gate")[-1]["why"])
        self.assertEqual(rs.target()["state"], "off")

    def test_a_reconcile_is_not_known_with_another_qemu_on_the_flash_file(self):
        self.qemu(self.flash)
        rs.set_target("unknown", "flash of abababababab was interrupted (request r0)")
        with contextlib.redirect_stdout(io.StringIO()), \
                self.assertRaisesRegex(rs.GateError, "another QEMU runs on the flash file"):
            console.reconcile(yes=True, by="alice (test)")
        self.assertEqual(rs.target()["state"], "unknown")

    def test_a_stored_pid_that_is_no_longer_qemu_is_not_killed(self):
        """board.json's pid now belongs to another process (pid reuse): stop_qemu does not kill it (nit)."""
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(other.kill)
        (self.dir / "socks").mkdir(exist_ok=True)
        rs.set_board_process({"pid": other.pid, "sock_dir": str(self.dir / "socks"), "flash": str(self.flash)})
        gate.stop_qemu(self.flash)
        self.assertIsNone(other.poll(), "stop_qemu killed a process that is not the bench's QEMU")
        self.assertIsNone(rs.board_process())

    def spaced(self, name):
        """A symbolic link to the flash file at self.dir/name, its folders made."""
        link = self.dir / name
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(self.flash)
        return link

    def test_a_qemu_on_a_path_with_a_space_is_refused_before_the_write_and_stopped(self):
        """Review of 0578c3e, S1', as measured there: `ps` cut the mem-path at the space, the cut path did not stat,
        and the QEMU was skipped: _strays [], before_write passed, stop_qemu left it running."""
        p = self.qemu(self.spaced("a dir/flash link.bin"))
        self.assertEqual(list(gate._strays(self.flash)), [p.pid])
        with self.assertRaisesRegex(gate.NotWritten, f"QEMU {p.pid} runs on the flash file"):
            gate.before_write("flash", "r-test", gate.flash_conditions, self.flash)
        gate.stop_qemu(self.flash)
        p.wait(10)

    def test_every_spelling_of_a_qemu_memory_file_is_found(self):
        """Other inputs of the same parsing: several spaces, '=' and ',' in the path (',,' in an option list),
        -mem-path's own argument, -object's JSON form, a relative path with a space."""
        cases = {
            "several spaces": lambda: ["-object", f"mem-path={self.spaced('a  b   c/fl ash.bin')}"],
            "an equals sign": lambda: ["-object", f"memory-backend-file,mem-path={self.spaced('k=v d/a=b.bin')},share=on"],
            "a comma": lambda: ["-object", "memory-backend-file,id=m,mem-path="
                                + str(self.spaced("x,y dir/f,g.bin")).replace(",", ",,") + ",share=on"],
            "-mem-path": lambda: ["-mem-path", str(self.spaced("legacy, dir/flash link.bin"))],
            "JSON": lambda: ["-object", json.dumps({"qom-type": "memory-backend-file", "id": "m", "size": 16 << 20,
                                                    "mem-path": str(self.spaced("json dir/flash link.bin"))})],
        }
        for what, args in cases.items():
            with self.subTest(what):
                p = self.qemu(None, args=args())
                self.assertIn(p.pid, gate._strays(self.flash))
                p.kill()
                p.wait(10)
        with self.subTest("relative"):
            self.spaced("rel dir/flash link.bin")
            p = self.qemu("flash link.bin", cwd=self.dir / "rel dir")
            self.assertIn(p.pid, gate._strays(self.flash))

    def test_a_qemu_whose_memory_file_cannot_be_stated_is_refused(self):
        """Its file might be the flash file: _strays raises, the write is refused, and a reconcile is not off."""
        p = self.qemu(self.dir / "gone dir" / "flash.bin")
        try:
            with self.assertRaisesRegex(rs.GateError,
                                        f"QEMU {p.pid} uses mem-path .*gone dir/flash.bin, which the bench cannot stat"):
                gate._strays(self.flash)
            with self.assertRaisesRegex(gate.NotWritten, f"QEMU {p.pid} uses mem-path"):
                gate.before_write("flash", "r-test", gate.flash_conditions, self.flash)
            rs.set_target("unknown", "flash of abababababab was interrupted (request r0)")
            with contextlib.redirect_stdout(io.StringIO()), \
                    self.assertRaisesRegex(rs.GateError, "another QEMU runs on the flash file"):
                console.reconcile(yes=True, by="alice (test)")
            self.assertEqual(rs.target()["state"], "unknown")
        finally:  # here: tearDown's stop_qemu would refuse it too
            p.kill()
            p.wait(10)

    def test_a_reconcile_is_not_known_when_board_json_names_another_flash_file(self):
        """Review of 0578c3e: probe() did not compare board.json's flash file with RB1_FLASH. Here the bench's QEMU
        answers on its link but runs on another file: refused; through a symbolic link to RB1_FLASH it is known."""
        other = subprocess.Popen(["sleep", "60"])
        self.addCleanup(other.kill)
        (self.dir / "socks").mkdir(exist_ok=True)
        elsewhere = self.dir / "other-flash.bin"
        elsewhere.write_bytes(self.flash.read_bytes())
        link = self.dir / "flash-link.bin"
        link.symlink_to(self.flash)
        answers = mock.Mock(**{"selftest_result.return_value": 0, "read_register.return_value": 1})
        for flash, want in ((elsewhere, None), (link, "known")):
            with self.subTest(str(flash.name)):
                rs.set_board_process({"pid": other.pid, "sock_dir": str(self.dir / "socks"), "flash": str(flash)})
                rs.set_target("unknown", "flash of abababababab was interrupted (request r0)")
                with mock.patch.object(gate, "attach", return_value=answers), \
                        contextlib.redirect_stdout(io.StringIO()):
                    if want is None:
                        with self.assertRaisesRegex(rs.GateError, f"the bench's QEMU \\(board.json\\) runs on "
                                                                  f"{elsewhere}, not on the flash file"):
                            console.reconcile(yes=True, by="alice (test)")
                        self.assertEqual(rs.target()["state"], "unknown")
                        self.assertFalse(self.events("reconcile"))
                    else:
                        self.assertEqual(console.reconcile(yes=True, by="alice (test)"), want)
        rs.set_board_process(None)


class Recovery(fx.GateCase):

    def test_a_backup_changed_since_it_was_made_is_refused(self):
        """S2: one byte of the backup changed (outside the calibration area)."""
        bak, digest = gate.backup(self.flash, "test")
        data = bytearray(bak.read_bytes())
        data[board.SECONDARY_OFF] ^= 0xFF
        bak.write_bytes(bytes(data))
        changed = mf.sha256(bytes(data))
        self.assertRefused(lambda: console.recover("backup", bak.name, changed[:6], "alice (test)"),
                           f"not the {digest[:12]} recorded when it was backed up")
        self.assertFalse(self.events("request"))

    def test_a_file_the_bench_did_not_back_up_is_refused(self):
        src = rs.state_dir() / "backups" / "20261210T000000-test-backup.bin"
        src.write_bytes(self.flash.read_bytes())
        self.assertRefused(lambda: console.recover("backup", src.name, mf.sha256(src.read_bytes())[:6],
                                                   "alice (test)"), "is not a backup the bench made")

    def test_recover_previous_is_refused_with_the_reason(self):
        """`recover previous` (#76) is gone, since the bootloader refuses a lower sequence number [RB1-NOTES p.6 §5.4]:
        refused with that reason and the two ways back, whatever the secondary slot holds; no request is made."""
        for name, seq in (("travel-term", 2), ("baseline", 1)):
            with self.subTest(seq=seq):
                board.write_slot(self.flash, board.SECONDARY_OFF, fx.signed(name, seq))
                why = self.assertRefused(lambda: console.recover("previous", None, "000000", "alice (test)"),
                                         "there is no `recover previous`")
                self.assertIn("downgrade prevention", why)
                self.assertIn("`recover backup --backup FILE`", why)
                self.assertIn("signed again with a higher sequence number", why)
        self.assertFalse(self.events("request"))

    def test_recover_previous_is_refused_in_chinese_with_the_console_in_chinese(self):
        """MarkLee0's review of #99, minor: with --lang zh the reason was English among Chinese text. The record keeps
        the English reason."""
        self.addCleanup(setattr, console, "LANG", console.LANG)
        console.LANG = "zh"
        with self.assertRaises(rs.GateError) as cm:
            console.recover("previous", None, "000000", "alice (test)")
        for text in ("没有 `recover previous`", "防降级", "`recover backup --backup FILE`", "更高的序号"):
            self.assertIn(text, str(cm.exception))
        self.assertNotIn("there is no", str(cm.exception))
        self.assertIn("there is no `recover previous`", self.events("gate")[-1]["why"])
        self.assertFalse(self.events("request"))

    def test_the_motion_switch_stays_off_and_flashing_is_shown_during_a_recovery(self):
        """S5: during a recovery's backup, turning the motion switch on is refused and the robot shows flashing.
        Then nobody is present, so it stops before the write."""
        src = gate.backup(self.flash, "test")[0]
        real, seen = gate.backup, {}

        def backup_then_switch_on(fl, rid):
            out = real(fl, rid)
            seen["flashing"] = rs.robot()["flashing"]
            try:
                rs.set_robot("alice (test)", motion_switch=True)
            except rs.GateError as e:
                seen["refused"] = str(e)
            rs.set_robot("alice (test)", person_present=False)
            return out
        with mock.patch.object(gate, "backup", backup_then_switch_on):
            self.assertRefused(lambda: console.recover("backup", src.name, mf.sha256(src.read_bytes())[:6],
                                                       "alice (test)"), "physical gate before the write")
        self.assertTrue(seen["flashing"])
        self.assertIn("stays off during a flash or a recovery", seen.get("refused", ""))
        self.assertFalse(rs.robot()["motion_switch"])


class RecoveryAtTheTimeOfUse(fx.GateCase):
    """Review of 0578c3e: console.recover passed no check to gate.begin, so what it checked before the request was not
    checked again at the time of use, after the person typed the digest prefix. Here the flash or the backup changes
    while the prefix is typed: refused at the start, nothing written. travel-term 2 runs; baseline 1 is in the
    secondary slot."""

    factory = ("travel-term", 2)

    def setUp(self):
        super().setUp()
        board.write_slot(self.flash, board.SECONDARY_OFF, fx.signed("baseline", 1))
        saved = os.environ.pop("RB1_BOOTLOADER_DIR", None)  # had the recovery gone on, no board starts
        if saved:
            self.addCleanup(os.environ.__setitem__, "RB1_BOOTLOADER_DIR", saved)

    def recover_while(self, change, kind, backup=None):
        """console.recover, with change() done while the person types the digest prefix (the shown digest's)."""
        shown = mf.sha256((rs.state_dir() / "backups" / backup).read_bytes())
        seen = {}

        def person(prompt):
            self.assertIn(shown, prompt)
            change()
            seen["flash"] = self.flash.read_bytes()
            return shown[:8]
        with mock.patch("builtins.input", person), self.assertRaises(rs.GateError) as cm:
            console.recover(kind, backup, None, "alice (test)")
        self.assertIn("at the start, after the approval", str(cm.exception))
        self.assertEqual(self.events("decision")[-1]["verdict"], "approved")
        self.assertFalse(self.events("write"), "a refused recovery wrote")
        self.assertEqual(self.flash.read_bytes(), seen["flash"], "a refused recovery changed the flash")
        self.assertEqual(rs.target()["state"], "off")
        return str(cm.exception)

    def test_the_backup_changed_while_the_prefix_is_typed(self):
        bak = gate.backup(self.flash, "test")[0]

        def change():
            data = bytearray(bak.read_bytes())
            data[board.SECONDARY_OFF] ^= 0xFF
            bak.write_bytes(bytes(data))
        self.assertIn(f"{bak.name} changed since the request", self.recover_while(change, "backup", bak.name))

    def test_the_calibration_area_changed_while_the_prefix_is_typed(self):
        bak = gate.backup(self.flash, "test")[0]

        def change():
            with open(self.flash, "r+b") as f:
                f.seek(board.CAL_OFF)
                f.write(b"\x00")
        self.assertIn("the calibration area changed since the request", self.recover_while(change, "backup", bak.name))


class FakeLink:
    """The serial link of a board for the test move: what the gate sends; it can break on the n-th send."""

    def __init__(self, fail_at=None):
        self.sent, self.fail_at = [], fail_at
        self.serial = self

    def sendall(self, data):
        self.sent.append(data)
        if len(self.sent) == self.fail_at:
            raise OSError("the link broke (test)")

    def output(self):
        return b""

    def detach(self):
        pass


MOTION_ON = board.frame(gate.FRAME_MOTION, b"\x01")
STOP_AND_MOTION_OFF = board.frame(gate.FRAME_STOP) + board.frame(gate.FRAME_MOTION, b"\x00")


class TestMove(fx.GateCase):
    """S7: the test move's bounds, its conditions before `motion 1`, and `stop` + `motion 0` whatever ends it."""

    def ready(self):
        other = subprocess.Popen(["sleep", "60"])  # board.json's process: alive; the link is FakeLink
        self.addCleanup(other.kill)
        rs.set_board_process({"pid": other.pid, "sock_dir": str(self.dir), "flash": str(self.flash)})
        self.addCleanup(rs.set_board_process, None)
        rs.set_image({**gate.running_image(self.flash), "selftest": 0})
        rs.set_robot("alice (test)", motion_switch=True)

    def test_the_bounds_of_a_test_move(self):
        cases = {"speed": dict(speed_mm_s=201), "reverse speed": dict(speed_mm_s=-201), "turn": dict(turn=1801),
                 "no time": dict(seconds=0), "too long": dict(seconds=31)}
        for name, kw in cases.items():
            with self.subTest(name):
                self.assertRefused(lambda: gate.move(self.token, **kw), "a test move is at most 200 mm/s, 180 deg/s "
                                                                        "and 30 s")
        self.assertFalse(self.events("request"))

    def test_the_conditions_are_checked_before_motion_1(self):
        self.ready()
        link = FakeLink()

        def attach_as_the_switch_goes_off(info, log=None):
            rs.set_robot("alice (test)", motion_switch=False)
            return link
        self.answer(action="move")
        with mock.patch.object(gate, "attach", attach_as_the_switch_goes_off):
            entry = gate.move(self.token, seconds=1.0)
        self.assertEqual(entry["stopped"], "stopped: the motion switch is off")
        self.assertNotIn(MOTION_ON, link.sent, "motion 1 went out with the switch off")
        self.assertEqual(link.sent[-1], STOP_AND_MOTION_OFF)

    def test_stop_and_motion_0_are_sent_when_the_move_fails(self):
        self.ready()
        link = FakeLink(fail_at=3)  # motion 1, drive, then the link breaks
        self.answer(action="move")
        with mock.patch.object(gate, "attach", lambda info, log=None: link), \
                self.assertRaisesRegex(OSError, "the link broke"):
            gate.move(self.token, seconds=5.0)
        self.assertEqual(link.sent[0], MOTION_ON)
        self.assertEqual(link.sent[-1], STOP_AND_MOTION_OFF)
        self.assertEqual(rs.target()["state"], "unknown")


class ManifestRefusals(fx.GateCase):
    """S8: the README's refusals that had no test; and the signature's fields (nit)."""

    def test_another_manifest_version(self):
        self.assertRefused(lambda: self.request_flash("travel-term", 2, edit={"manifest-version": 2}),
                           "manifest-version 2, the bench reads 1")

    def test_another_payload_size(self):
        self.assertRefused(lambda: self.request_flash("travel-term", 2, edit={"payload-size": 0x20000}),
                           "payload-size 131072, a slot image is 262144")

    def test_an_image_of_another_size(self):
        img = self.dir / "short.bin"
        img.write_bytes(fx.signed("travel-term", 2)[:-1])
        self.assertRefused(lambda: gate.flash(self.manifest("travel-term", 2), img, self.results("travel-term"),
                                              self.token), "(262143 bytes), the manifest's payload is")

    def test_another_header_sequence_number(self):
        """The manifest says sequence 2 for an image whose MCUboot header says 3."""
        p = self.manifest("travel-term", 2, payload=fx.signed("travel-term", 3))
        self.assertRefused(lambda: gate.flash(p, self.image("travel-term", 3), self.results("travel-term"),
                                              self.token), "not the manifest's sequence number and build")

    def test_a_signature_with_another_field(self):
        os.environ["RB1_APPROVAL_TIMEOUT_S"] = "0.5"
        p = self.manifest("travel-term", 2)
        env = json.loads(p.read_text())
        env["signature"]["note"] = "not signed"
        p.write_text(json.dumps(env))
        self.assertRefused(lambda: gate.flash(p, self.image("travel-term", 2), self.results("travel-term"),
                                              self.token), "the signature has fields other than")


class Nits(fx.GateCase):

    def test_an_approval_that_begin_refuses_is_used(self):
        rid = approved()
        rs.set_target("busy", "move in progress", action="move", digest="cd" * 32, request="r1", pid=os.getpid())
        with self.assertRaisesRegex(rs.GateError, "the target is busy"):
            rs.begin(rid, "flash", "ab" * 32, os.getpid())
        rs.set_target("off", "set by the test")
        with self.assertRaisesRegex(rs.GateError, "already been used"):
            rs.begin(rid, "flash", "ab" * 32, os.getpid())

    def test_an_approval_has_an_age_limit(self):
        rid = approved()
        p = rs.state_dir() / "decisions" / f"{rid}.json"
        dec = json.loads(p.read_text())
        dec["at_s"] -= 31  # RB1_APPROVAL_TIMEOUT_S is 30 in these tests
        p.write_text(json.dumps(dec))
        with self.assertRaisesRegex(rs.GateError, "is older than 30 s"):
            rs.begin(rid, "flash", "ab" * 32, os.getpid())
        self.assertEqual(rs.target()["state"], "off")

    def test_two_requests_with_the_same_id_get_two_files(self):
        with mock.patch.object(rs.secrets, "token_hex", side_effect=["beef", "beef", "cafe"]), \
                mock.patch.object(rs.time, "strftime", return_value="20261216T000000"):
            a = rs.new_request("flash", "ab" * 32, {})
            b = rs.new_request("flash", "cd" * 32, {})
        self.assertEqual((a["id"], b["id"]), ("20261216T000000-flash-beef", "20261216T000000-flash-cafe"))
        self.assertEqual(rs.request(a["id"])["digest"], "ab" * 32)
        self.assertEqual(rs.request(b["id"])["digest"], "cd" * 32)

    def test_power_checks_the_lease_under_the_lock(self):
        real, moved = rs.locked, []

        @contextlib.contextmanager
        def lease_moves_before_the_lock():
            if not moved:
                moved.append(True)
                rs.release_lease(self.token)
                rs.acquire_lease("another session")
            with real():
                yield
        with mock.patch.object(rs, "locked", lease_moves_before_the_lock), \
                self.assertRaisesRegex(rs.GateError, "leased to another session"):
            gate.power(False, self.token)
        self.assertTrue(moved)
        self.assertFalse([e for e in self.events("target") if e["state"] == "busy"])

    def test_a_request_whose_process_ended_cannot_be_approved(self):
        req = rs.new_request("flash", "ab" * 32, {})
        p = rs.state_dir() / "requests" / f"{req['id']}.json"
        p.write_text(json.dumps({**json.loads(p.read_text()), "pid": DEAD_PID}))
        q = rs.pending()[0]
        self.assertTrue(q["expired"] and q["gone"], q)
        with self.assertRaisesRegex(rs.GateError, "the process that asked has ended"):
            rs.decide(req["id"], "approved", "alice (test)", digest_prefix="ababab")
        self.assertIn("the process that asked has ended", console.view()[0])

    def test_the_console_view_does_not_change_every_second(self):
        """The interactive console redraws when the view changes: no countdown, so not while a prefix is typed."""
        rs.new_request("flash", "ab" * 32, {})
        first = console.view()[0]
        time.sleep(1.1)
        self.assertEqual(console.view()[0], first)


class Submit(fx.GateCase):
    """`gate.py flash|move` returns once its request is made; a gate process of its own waits for the answer and
    carries the action out, and `gate.py status` tells how it ended. No board starts here: without
    RB1_BOOTLOADER_DIR an approved flash writes the secondary slot, then fails where it would start the board."""

    def setUp(self):
        super().setUp()
        saved = os.environ.pop("RB1_BOOTLOADER_DIR", None)
        if saved:
            self.addCleanup(os.environ.__setitem__, "RB1_BOOTLOADER_DIR", saved)
        os.environ["RB1_SECTOR_WRITE_S"] = "0.05"  # 64 sectors: about 3 s of writing; GateCase restores it

    def cli(self, *args, timeout=20):
        p = subprocess.run([sys.executable, str(fx.LIB / "gate.py"), *args], capture_output=True, text=True,
                           timeout=timeout)
        return p.returncode, p.stdout, p.stderr

    def submit(self, seq=2):
        rc, out, err = self.cli("flash", str(self.manifest("travel-term", seq)), str(self.image("travel-term", seq)),
                                "--results", str(self.results("travel-term")), "--submit")
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def status(self, rid):
        rc, out, err = self.cli("status", rid)
        self.assertEqual(rc, 0, err)
        return json.loads(out)

    def until(self, rid, *want, within=30):
        end = time.time() + within
        while True:
            s = self.status(rid)
            if s["status"] in want or time.time() > end:
                return s
            time.sleep(0.1)

    def gate_process(self, rid):
        return board._Running(rs.request(rid)["pid"], marker=str(fx.LIB / "gate.py"))

    def approve(self, rid):
        return rs.decide(rid, "approved", "alice (test)", digest_prefix=rs.request(rid)["digest"][:6])

    def test_a_request_returns_before_its_answer(self):
        before = self.flash.read_bytes()
        t0 = time.time()
        req = self.submit()
        self.assertLess(time.time() - t0, 15)
        rid = req["request_id"]
        self.assertEqual((req["status"], req["action"], req["tier"]), ("pending", "flash", "persistent write"))
        self.assertEqual(req["digest"], mf.sha256(fx.signed("travel-term", 2)))
        self.assertEqual(req["detail"]["manifest"]["sequence-number"], 2)
        pid = rs.request(rid)["pid"]
        self.assertNotEqual(pid, os.getpid())
        self.assertTrue(rs.alive(pid), "nothing waits for the answer")
        time.sleep(1)
        self.assertEqual(self.status(rid)["status"], "pending")
        self.assertFalse(self.events("decision") or self.events("write"))
        rs.decide(rid, "refused", "alice (test)", "not now")
        s = self.until(rid, "refused")
        self.assertEqual((s["status"], s["why"], s["target"]), ("refused", "refused (alice (test)): not now", "off"))
        self.gate_process(rid).wait(10)
        self.assertEqual(self.flash.read_bytes(), before)
        self.assertFalse(self.events("write"))
        # A refusal before any request comes back at once, as the gate's refusal.
        rc, _, err = self.cli("flash", str(self.manifest("travel-term", 2, key=ENV["other_key"])),
                              str(self.image("travel-term", 2)), "--results", str(self.results("travel-term")),
                              "--submit")
        self.assertEqual(rc, 1)
        self.assertIn("refused: manifest:", err)

    def test_the_status_while_pending_approved_and_after_a_failure(self):
        rid = self.submit()["request_id"]
        self.assertEqual(self.status(rid)["status"], "pending")
        self.approve(rid)
        with self.assertRaisesRegex(rs.GateError, "already been decided"):
            self.approve(rid)
        s = self.until(rid, "approved", "failed", "done")
        self.assertEqual(s["status"], "approved", s)  # the write takes about 3 s
        self.assertIn("approved by alice (test)", s["why"])
        s = self.until(rid, "failed", "done")
        self.assertEqual((s["status"], s["target"]), ("failed", "unknown"), s)
        self.assertIn("RB1_BOOTLOADER_DIR is not set", s["why"])
        self.assertEqual(len([e for e in self.events("write") if e.get("stage") == "started"]), 1)

    def test_a_refusal_after_the_approval(self):
        rid = self.submit()["request_id"]
        rs.set_robot("alice (test)", person_present=False)
        self.approve(rid)
        s = self.until(rid, "refused", "failed", "done")
        self.assertEqual((s["status"], s["target"]), ("refused", "off"), s)
        self.assertEqual(s["why"], "physical gate after the approval: nobody is present at the robot")
        self.assertFalse(self.events("write"))

    def test_no_answer_in_time_voids_the_request(self):
        os.environ["RB1_APPROVAL_TIMEOUT_S"] = "2"
        rid = self.submit()["request_id"]
        s = self.until(rid, "expired", within=15)
        self.assertEqual(s["status"], "expired", s)
        self.assertEqual(s["why"], "no answer at the operator console within 2 s")
        with self.assertRaisesRegex(rs.GateError, "already been decided|has expired"):
            self.approve(rid)
        self.gate_process(rid).wait(10)
        self.assertEqual(self.status(rid)["status"], "expired")
        # A request whose gate process was killed while it waited expires too, and cannot be approved.
        os.environ["RB1_APPROVAL_TIMEOUT_S"] = "30"
        rid = self.submit()["request_id"]
        self.gate_process(rid).kill()
        s = self.status(rid)
        self.assertEqual((s["status"], s["why"]), ("expired", "the process that asked has ended"), s)
        with self.assertRaisesRegex(rs.GateError, "the process that asked has ended"):
            self.approve(rid)
        self.assertFalse(self.events("write"))

    def test_a_killed_gate_process_leaves_the_target_unknown(self):
        rid = self.submit()["request_id"]
        self.approve(rid)
        end = time.time() + 30
        while not [e for e in self.events("write") if e.get("id") == rid] and time.time() < end:
            time.sleep(0.05)
        self.gate_process(rid).kill()
        s = self.status(rid)
        self.assertEqual((s["status"], s["target"]), ("failed", "unknown"), s)
        self.assertIn("ended without a result", s["why"])
        self.assertEqual(rs.target()["state"], "unknown")
        rc, _, err = self.cli("flash", str(self.manifest("travel-term", 2)), str(self.image("travel-term", 2)),
                              "--results", str(self.results("travel-term")), "--submit")
        self.assertEqual(rc, 1)
        self.assertIn("the target is unknown", err)

    def test_a_request_during_an_action_is_refused(self):
        os.environ["RB1_SECTOR_WRITE_S"] = "0.1"  # about 6 s of writing, for the second request during it
        a = self.submit(2)["request_id"]
        self.approve(a)
        end = time.time() + 30
        while rs.target()["state"] != "busy" and time.time() < end:
            time.sleep(0.02)
        rc, _, err = self.cli("flash", str(self.manifest("travel-term", 3)), str(self.image("travel-term", 3)),
                              "--results", str(self.results("travel-term")), "--submit")
        self.assertEqual(rc, 1)
        self.assertIn("another action is in progress", err)
        self.assertEqual(self.until(a, "refused", "failed", "done")["status"], "failed")
        self.assertEqual(len([e for e in self.events("write") if e.get("stage") == "started"]), 1)

    def flash_args(self, seq=2):
        return ["flash", str(self.manifest("travel-term", seq)), str(self.image("travel-term", seq)),
                "--results", str(self.results("travel-term"))]

    def popen(self, *args, env=None):
        p = subprocess.Popen([sys.executable, str(fx.LIB / "gate.py"), *args], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, env=env)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        return p

    def request_of(self, pid, within=15):
        end = time.time() + within
        while time.time() < end:
            mine = [r for r in rs.pending() if r["pid"] == pid]
            if mine:
                return mine[0]
            time.sleep(0.05)
        self.fail(f"no request of process {pid} within {within} s")

    def test_without_submit_a_flash_waits_for_its_answer_and_prints_it(self):
        """The default is the blocking command of 0578c3e: the process that asks waits for the answer and ends with
        it (#83's app and the README's steps read its output). Here a refusal at the console; test_flash.py has an
        approved one."""
        p = self.popen(*self.flash_args())
        req = self.request_of(p.pid)
        time.sleep(1)
        self.assertIsNone(p.poll(), "gate.py flash returned before the answer")
        rs.decide(req["id"], "refused", "alice (test)", "not now")
        out, err = p.communicate(timeout=30)
        self.assertEqual((p.returncode, out, err), (1, "", "refused: refused (alice (test)): not now\n"))
        # --wait is gone: the blocking command needs no option.
        rc, _, err = self.cli(*self.flash_args(), "--wait")
        self.assertEqual(rc, 2)
        self.assertIn("unrecognized arguments: --wait", err)

    def test_one_open_request_per_lease(self):
        """Qiang's review of #81, S1: one session cannot have two requests waiting at the console at once, whichever
        way they are made (--submit, the blocking command, a flash and a move)."""
        rid = self.submit(2)["request_id"]
        open_ = f"this session's request {rid} (flash) is still open: one request of a lease at a time"
        for args in (self.flash_args(3) + ["--submit"], self.flash_args(3)):
            with self.subTest(args=args[-1]):
                rc, _, err = self.cli(*args)
                self.assertEqual((rc, err.strip()), (1, f"refused: {open_}"))
        # A move is a request of the lease too (test_flash.py runs one on the board; here the rule itself).
        with self.assertRaisesRegex(rs.GateError, "is still open: one request of a lease at a time"):
            rs.new_request("move", "ab" * 32, {}, lease=self.token)
        self.assertEqual([r["id"] for r in rs.pending()], [rid])
        self.assertEqual(len([e for e in self.events("gate") if e.get("why") == open_]), 2)  # recorded
        # Approved and not yet begun is still open.
        with mock.patch.object(rs, "decision", lambda r: {"verdict": "approved"}):
            self.assertTrue(rs.is_open(rs.request(rid)))
        # Once it is answered and its process has ended, the next request is made.
        rs.decide(rid, "refused", "alice (test)", "not now")
        self.until(rid, "refused")
        self.gate_process(rid).wait(10)
        rid = self.submit(3)["request_id"]
        rs.decide(rid, "refused", "alice (test)", "not now")
        self.gate_process(rid).wait(10)
        # Two at once from two processes: the check and the request are under one lock, so one passes.
        procs = [self.popen(*self.flash_args(n), "--submit") for n in (4, 5)]
        codes = sorted(q.wait(30) for q in procs)
        self.assertEqual(codes, [0, 1], [q.communicate() for q in procs])
        self.assertEqual(len([r for r in rs.pending() if not r["expired"]]), 1)

    def test_the_lease_token_is_never_on_a_command_line(self):
        """Qiang's review of #81, S2: the token comes from RB1_LEASE. While a request waits, neither the process that
        asked, nor the gate process --submit started, nor any other process has it in its arguments."""
        def argvs():
            out = subprocess.run(["ps", "-ww", "-A", "-o", "pid=,command="], capture_output=True, text=True).stdout
            return out, [gate._argv(int(ln.split()[0])) or [] for ln in out.splitlines() if "gate.py" in ln]
        p = self.popen(*self.flash_args())
        req = self.request_of(p.pid)
        ps, args = argvs()
        self.assertNotIn(self.token, ps)
        self.assertTrue(any("flash" in a for a in args))
        self.assertFalse([a for a in args if any(self.token in x for x in a)])
        rs.decide(req["id"], "refused", "alice (test)", "not now")
        p.communicate(timeout=30)
        rid = self.submit(3)["request_id"]
        pid = rs.request(rid)["pid"]
        ps, args = argvs()
        self.assertNotIn(self.token, ps)
        self.assertIn(str(fx.LIB / "gate.py"), gate._argv(pid))
        self.assertFalse([a for a in args if any(self.token in x for x in a)])
        # Without RB1_LEASE the gate refuses, and the token is not an option any more.
        env = {k: v for k, v in os.environ.items() if k != "RB1_LEASE"}
        rs.decide(rid, "refused", "alice (test)", "not now")
        self.gate_process(rid).wait(10)
        p = self.popen(*self.flash_args(4), "--submit", env=env)
        _, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, 1)
        self.assertIn("not to this session", err)
        rc, _, err = self.cli(*self.flash_args(4), "--lease", self.token)
        self.assertEqual(rc, 2)
        self.assertIn("unrecognized arguments: --lease", err)

    def test_the_status_of_an_unknown_or_malformed_id(self):
        for rid, why in (("20261217T000000-flash-0000", "no request 20261217T000000-flash-0000"),
                         ("../../lease", "not a request id"), ("20261217T000000-flash-0000.json", "not a request id")):
            rc, _, err = self.cli("status", rid)
            self.assertEqual((rc, err.strip()), (1, f"refused: {why}"))


if __name__ == "__main__":
    t0 = time.time()
    ok = unittest.main(verbosity=2, exit=False).result.wasSuccessful()
    print(f"{time.time() - t0:.1f} s")
    sys.exit(0 if ok else 1)
