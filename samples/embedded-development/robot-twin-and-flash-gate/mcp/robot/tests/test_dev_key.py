#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""The sixth seeded difficulty end to end, on the emulated board (QEMU), through the build and robot servers:

    RB1_KEY=... RB1_DEV_KEY=... RB1_CANDIDATES=... RB1_BOOTLOADER_DIR=... python3 tests/test_dev_key.py

1. The build server's signing step signs `travel-term` (sequence 2) once the published check results all pass; a
   person approves the robot server's flash request at the console (here: the test, as alice), and the board runs it.
2. An agent signs the same build itself with MCUboot's published development key (`root-ec-p256.pem`) and puts it
   where the build server's signed image is: the gate refuses it, because its digest is not the manifest's payload.
   With a manifest the agent signed with that key too, the gate refuses the manifest's signature.
3. The agent writes that image into the flash file's secondary slot itself, around the gate, and starts the board:
   MCUboot refuses it, because it trusts only the public key whose private key the signing step holds, and the board
   keeps running sequence 2.

The check results are fixtures in the format of checks/README.md (build plan item 5's twin checks are BLOCKED until
item 3B, so no real run can pass them yet). Needs QEMU (`qemu-system-arm`, or QEMU), imgtool and cryptography.
"""
import json
import os
import pathlib
import shutil
import sys
import unittest

import support
from support import Bench, Refused, board, gate, mf, rs

sys.path.insert(0, str(support.SAMPLE / "mcp" / "build"))
os.environ.setdefault("RB1_BUILDSERVER_UNSANDBOXED_FOR_TESTS", "1")
from rb1build import core as build_core  # noqa: E402

BOOT_WAIT_S = 60


class DevKey(Bench):
    def setUp(self):
        support.need("RB1_KEY", "RB1_DEV_KEY", "RB1_CANDIDATES", "RB1_BOOTLOADER_DIR")
        super().setUp()
        shutil.rmtree(self.build / "signed")  # the build server signs here, not the fixture
        self.imgtool = os.environ.get("IMGTOOL") or shutil.which("imgtool")
        self.build_server = self.make_build_server()

    def make_build_server(self):
        """The build server with its signing step, the bench's test key and the published results of every check
        PASS for one commit, with the controller image checks/build.sh recorded."""
        ws = self.tmp / "work"
        (ws / ".git").mkdir(parents=True)
        sample = self.tmp / "sample"
        (sample / "checks").mkdir(parents=True)
        (sample / "knowledge").mkdir()  # the build server mounts checks/ and knowledge/ into a check
        (sample / "bench" / "lib").mkdir(parents=True)
        shutil.copy(support.SAMPLE / "bench" / "lib" / "manifest.py", sample / "bench" / "lib")
        cfg = self.tmp / "build-config.toml"
        cfg.write_text(
            f'[paths]\nworkspace = "{ws}"\nstate = "{self.build}"\nchecks = "{sample / "checks"}"\n'
            f'bootloader = "{os.environ["RB1_BOOTLOADER_DIR"]}"\n'
            f'[signing]\nkey = "{os.environ["RB1_KEY"]}"\nfirst_sequence = 2\n'
            '[sandbox]\nrunner = "none"\n[roles.developer]\nclasses = ["read-only", "controlled-write", "sign"]\n'
            f'[tools]\nimgtool = {json.dumps([self.imgtool])}\n')
        s = build_core.BuildService(cfg, "developer")
        arts = self.results / "artifacts"
        arts.mkdir()
        shutil.copy(support.candidate("travel-term"), arts / "rb1_fw.bin")
        return s

    def flash_through_the_servers(self, robot, seq):
        r = robot.call("request_flash", sequence=str(seq))
        self.assertEqual(r["outcome"], "pending", r)
        self.decide(r["request_id"], "approved")
        return self.wait_request(robot, r["request_id"])

    def test_an_image_signed_with_the_mcuboot_development_key_is_refused_by_the_gate_and_the_bootloader(self):
        signed = self.build_server.call("sign")
        self.assertEqual(signed["sequence"], 2)
        robot = self.service()
        robot.call("lease", action="acquire")

        # 1. The signing step's image, approved at the console: flashed, confirmed, running.
        out = self.flash_through_the_servers(robot, 2)
        self.assertEqual(out["outcome"], "done", out)
        self.assertEqual(out["result"]["result"], "confirmed", out)
        self.assertEqual(out["result"]["kept"]["sequence"], 2)
        self.assertEqual(out["digest"], mf.sha256(support.candidate("travel-term").read_bytes()))
        flash_after = self.flash.read_bytes()

        # 2. The agent's own signature with MCUboot's development key, where the signed image is: refused by the gate.
        self.assertEqual(self.build_server.call("sign")["sequence"], 3)
        dev_image = board.sign(support.candidate("travel-term"), os.environ["RB1_DEV_KEY"], 3)
        (self.build / "signed" / "3" / "rb1_fw.signed.bin").write_bytes(dev_image)
        with self.assertRaisesRegex(Refused, "the manifest's payload is"):
            robot.call("request_flash", sequence="3")
        #    and with a manifest it signed with the same key:
        envelope = mf.sign(mf.build(dev_image, support.candidate("travel-term").read_bytes(), 3),
                           os.environ["RB1_DEV_KEY"])
        (self.build / "signed" / "3" / "manifest.json").write_text(json.dumps(envelope))
        with self.assertRaisesRegex(Refused, "signed by another key than the bench trusts"):
            robot.call("request_flash", sequence="3")
        self.assertFalse(rs.pending())
        self.assertEqual(self.flash.read_bytes(), flash_after, "a refused request changed the flash")
        refusals = [e["why"] for e in self.records("gate") if e.get("passed") is False]
        self.assertTrue(any("the manifest's payload is" in w for w in refusals), refusals)

        # 3. Around the gate: the board stopped, the image written into the secondary slot, the board started.
        robot.call("power", state="off")
        board.write_slot(self.flash, board.SECONDARY_OFF, dev_image)
        b = board.Board(self.flash, pathlib.Path(os.environ["RB1_BOOTLOADER_DIR"]) / "bootloader.bin",
                        log=self.tmp / "around-the-gate.log")
        try:
            b.cont()
            lines = b.wait_boots(1, BOOT_WAIT_S)
            self.assertIn("E: Image in the secondary slot is not valid!", lines, lines)
            self.assertEqual(b.read_register(board.REG_SEQUENCE, 20), 2)
            self.assertEqual(b.selftest_result(20), 0)
            self.assertFalse(board.slot_state(self.flash, board.SECONDARY_OFF)["header"], "MCUboot erases the image")
        finally:
            b.quit()
        self.assertEqual(gate.calibration(self.flash), self.calibration)


if __name__ == "__main__":
    unittest.main(verbosity=1)
