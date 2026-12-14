#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of the robot server's guardrails, with the real bench/lib/gate.py on a bench without QEMU:

    RB1_KEY=... RB1_CANDIDATES=... python3 tests/test_guardrails.py

Every request here ends at the operator console (refused by the person, or by the gate before a request), so nothing
is written and QEMU is never started; tests/test_dev_key.py runs the flash itself. Needs Python 3.11+, cryptography
and, for the MCP-layer tests, the MCP SDK (skipped without it).
"""
import json
import os
import subprocess
import time
import unittest

import support
from support import Bench, Refused, core, rs

FORBIDDEN = ("approve", "decide", "refuse", "motion", "switch", "recover", "reconcile", "set", "scenario", "console")


class NoToolCanApproveOrChangeTheRobot(Bench):
    def test_the_tools_are_reads_the_lease_power_and_requests_only(self):
        self.assertEqual(sorted(core.TOOLS), ["lease", "power", "read_records", "read_request", "request_flash",
                                              "request_move", "state"])
        for name in core.TOOLS:
            self.assertFalse(any(w in name for w in FORBIDDEN), name)
        self.assertNotIn("recovery", core.CLASSES)

    def test_every_tool_runs_a_fixed_gate_command_and_never_the_console(self):
        s = self.service()
        seen = []
        real_run, real_popen = subprocess.run, subprocess.Popen

        def run(argv, *a, **kw):
            seen.append(list(argv))
            return real_run(argv, *a, **kw)

        def popen(argv, *a, **kw):
            seen.append(list(argv))
            return real_popen(argv, *a, **kw)
        core.subprocess.run, core.subprocess.Popen = run, popen
        try:
            s.call("state")
            s.call("read_records", count="5")
            s.call("lease", action="acquire")
            r = s.call("request_flash", sequence="2")
            self.decide(r["request_id"], "refused")
            self.wait_request(s, r["request_id"])
            with self.assertRaises(Refused):
                s.call("request_move")
            s.call("lease", action="release")
        finally:
            core.subprocess.run, core.subprocess.Popen = real_run, real_popen
        self.assertTrue(seen)
        for argv in seen:
            self.assertEqual(argv[1:3], ["-I", str(support.SAMPLE / "bench" / "lib" / "gate.py")], argv)
            self.assertIn(argv[3], core.GATE_COMMANDS)
            self.assertFalse(any("console" in a for a in argv), argv)
        with self.assertRaises(Refused):
            s.argv("approve")

    def test_no_call_changes_the_robots_inputs_or_turns_the_motion_switch_on(self):
        rs.set_robot("alice (test)", motion_switch=False)
        before = self.robot_inputs()
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        self.decide(r["request_id"], "refused")
        self.wait_request(s, r["request_id"])
        for tool, args in (("state", {}), ("read_records", {}), ("request_move", {"speed_mm_s": "200"})):
            try:
                s.call(tool, **args)
            except Refused:
                pass
        self.assertEqual(self.robot_inputs(), before)
        self.assertFalse(rs.robot()["motion_switch"])
        self.assertFalse([e for e in self.records("robot") if e.get("by") != "alice (test)"])

    def test_a_request_is_never_approved_by_the_server(self):
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        self.assertEqual(r["outcome"], "pending")
        time.sleep(1.0)
        self.assertIsNone(rs.decision(r["request_id"]), "the server decided its own request")
        self.assertEqual(s.call("read_request", request_id=r["request_id"])["outcome"], "waiting")
        self.decide(r["request_id"], "refused")
        out = self.wait_request(s, r["request_id"])
        self.assertEqual(out["outcome"], "refused")
        self.assertIn("alice (test)", out["detail"])
        self.assertFalse(self.records("write"))


class DenyByDefault(Bench):
    def test_an_observe_role_cannot_request_a_flash_or_a_move(self):
        s = self.service("reviewer")
        s.call("state")
        for tool, args in (("request_flash", {"sequence": "2"}), ("request_move", {})):
            with self.assertRaisesRegex(Refused, "not granted"):
                s.call(tool, **args)
        self.assertFalse(rs.pending())

    def test_an_unknown_role_gets_nothing(self):
        s = self.service("nobody")
        with self.assertRaises(Refused):
            s.call("state")


class ClosedArguments(Bench):
    def test_no_tool_takes_a_path_a_key_or_results(self):
        s = self.service()
        s.call("lease", action="acquire")
        cases = [("request_flash", {"sequence": "../2"}), ("request_flash", {"sequence": "2 --results /x"}),
                 ("request_flash", {"sequence": "0"}), ("request_flash", {"sequence": "2", "manifest": "/x"}),
                 ("request_flash", {"sequence": "2", "results": str(self.results)}),
                 ("request_flash", {"sequence": "2", "image": "/x"}), ("request_flash", {"sequence": 2}),
                 ("request_move", {"speed_mm_s": "201"}), ("request_move", {"seconds": "6"}),
                 ("request_move", {"seconds": "0"}), ("request_move", {"turn_decideg_s": "1e3"}),
                 ("lease", {"action": "steal"}), ("power", {"state": "reset"}), ("read_records", {"count": "1000"}),
                 ("read_request", {"request_id": "../../x"}), ("approve", {"request_id": "x"}),
                 ("set_motion_switch", {"on": "1"}), ("recover", {"what": "previous"})]
        for tool, args in cases:
            with self.assertRaises(Refused, msg=(tool, args)):
                s.call(tool, **args)
        self.assertFalse(rs.pending())

    def test_a_sequence_the_build_server_did_not_sign_or_a_link_is_refused(self):
        s = self.service()
        s.call("lease", action="acquire")
        with self.assertRaisesRegex(Refused, "signed no image with sequence number 3"):
            s.call("request_flash", sequence="3")
        d = self.build / "signed" / "4"
        d.mkdir()
        (d / "manifest.json").symlink_to(self.build / "signed" / "2" / "manifest.json")
        (d / "rb1_fw.signed.bin").symlink_to(self.build / "signed" / "2" / "rb1_fw.signed.bin")
        with self.assertRaisesRegex(Refused, "signed no image with sequence number 4"):
            s.call("request_flash", sequence="4")


class Lease(Bench):
    def test_a_request_needs_this_sessions_lease_and_the_token_is_never_returned(self):
        s = self.service()
        with self.assertRaisesRegex(Refused, "does not hold the lease"):
            s.call("request_flash", sequence="2")
        out = [s.call("lease", action="acquire")]
        token = json.loads((self.bench_state / "lease.json").read_text())["token"]
        other = self.service()
        with self.assertRaisesRegex(Refused, "leased to agent"):
            other.call("lease", action="acquire")
        out.append(s.call("state"))
        r = s.call("request_flash", sequence="2")
        out.append(r)
        self.decide(r["request_id"], "refused")
        out.append(self.wait_request(s, r["request_id"]))
        self.assertNotIn(token, json.dumps(out))
        self.assertNotIn(token, (self.state / "audit.jsonl").read_text())


class TheGateDecides(Bench):
    def test_a_flash_the_gate_refuses_returns_its_reason_and_makes_no_request(self):
        self.write_results("travel-term", lambda c, r: {**r, "verdict": "BLOCKED"} if c == "twin" else r)
        s = self.service()
        s.call("lease", action="acquire")
        before = self.flash.read_bytes()
        with self.assertRaisesRegex(Refused, "checks/twin.sh is BLOCKED, not PASS"):
            s.call("request_flash", sequence="2")
        self.assertFalse(rs.pending())
        self.assertEqual(self.flash.read_bytes(), before)

    def test_the_twin_version_is_the_configurations(self):
        self.config = self.write_config(twin="rb1-twin-other0000000")
        s = self.service()
        s.call("lease", action="acquire")
        with self.assertRaisesRegex(Refused, "the current twin is rb1-twin-other0000000"):
            s.call("request_flash", sequence="2")

    def test_a_pending_flash_shows_the_manifest_and_its_build_digest(self):
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        m = json.loads((self.build / "signed" / "2" / "manifest.json").read_text())["manifest"]
        self.assertEqual(r["digest"], m["payload-digest"]["value"])
        self.assertEqual(r["build_digest"], m["build-digest"]["value"])
        self.assertEqual(r["detail"]["manifest"], m)
        self.assertEqual(r["tier"], "persistent write")
        self.decide(r["request_id"], "refused")
        self.wait_request(s, r["request_id"])

    def test_a_move_without_a_running_board_is_refused_by_the_gate(self):
        s = self.service()
        s.call("lease", action="acquire")
        with self.assertRaisesRegex(Refused, "the board is not running"):
            s.call("request_move")
        self.assertFalse(rs.pending())


class CleanEnvironment(Bench):
    def test_the_gate_sees_only_the_configured_bench(self):
        os.environ["RB1_KEY_LEAK_PROBE"] = "x"
        saved = os.environ.get("RB1_MANIFEST_KEY")
        os.environ["RB1_MANIFEST_KEY"] = "/elsewhere.pem"
        try:
            env = self.service().env()
        finally:
            os.environ.pop("RB1_KEY_LEAK_PROBE")
            if saved is None:
                os.environ.pop("RB1_MANIFEST_KEY")
            else:
                os.environ["RB1_MANIFEST_KEY"] = saved
        self.assertNotIn("RB1_KEY", env)
        self.assertNotIn("RB1_KEY_LEAK_PROBE", env)
        self.assertEqual(env["RB1_MANIFEST_KEY"], str(self.pub))
        self.assertEqual(env["RB1_BENCH_STATE"], str(self.bench_state))
        self.assertEqual(env["RB1_TWIN_VERSION"], support.TWIN)

    def test_a_private_manifest_key_or_an_unknown_gate_setting_is_refused_at_start(self):
        self.config = self.write_config(manifest_key=os.environ["RB1_KEY"])
        with self.assertRaisesRegex(support.ConfigError, "private key"):
            self.service()
        self.config = self.write_config(extra="")
        text = self.config.read_text().replace('RB1_APPROVAL_TIMEOUT_S = "60"', 'RB1_KEY = "/x"')
        self.config.write_text(text)
        with self.assertRaisesRegex(support.ConfigError, "not a setting of the gate"):
            self.service()


class Audit(Bench):
    def test_every_call_with_its_tier_result_and_build_digest(self):
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        self.decide(r["request_id"], "refused")
        self.wait_request(s, r["request_id"])
        with self.assertRaises(Refused):
            s.call("request_move", speed_mm_s="999")
        a = self.audit()
        self.assertEqual([(e["tool"], e["tier"], e["outcome"]) for e in a[:2]],
                         [("lease", "observe", "ok"), ("request_flash", "persistent-write", "pending")])
        self.assertEqual({e["outcome"] for e in a if e["tool"] == "read_request"} - {"waiting"}, {"refused"})
        flash = [e for e in a if e["tool"] == "request_flash"][0]
        self.assertEqual(flash["build_digest"], r["build_digest"])
        self.assertEqual(flash["request_id"], r["request_id"])
        self.assertEqual((a[-1]["tool"], a[-1]["tier"], a[-1]["outcome"]), ("request_move", "test-move", "refused"))


class McpLayer(Bench):
    def setUp(self):
        super().setUp()
        try:
            from mcp import Client  # noqa: F401
            from rb1robot.server import make_server  # noqa: F401
        except ImportError:
            self.skipTest("MCP SDK not installed")

    def test_exactly_the_documented_tools(self):
        import asyncio
        from mcp import Client
        from rb1robot.server import make_server

        async def go():
            async with Client(make_server(self.service())) as c:
                tools = (await c.list_tools()).tools
                try:
                    r = await c.call_tool("request_flash", {"sequence": "2", "results": "/x"})
                    refused = r.is_error
                except Exception:  # noqa: BLE001
                    refused = True
                return sorted(t.name for t in tools), refused
        names, refused = asyncio.run(go())
        self.assertEqual(names, sorted(core.TOOLS))
        self.assertTrue(refused)
        self.assertEqual(self.audit()[-1]["outcome"], "refused")


if __name__ == "__main__":
    unittest.main(verbosity=1)
