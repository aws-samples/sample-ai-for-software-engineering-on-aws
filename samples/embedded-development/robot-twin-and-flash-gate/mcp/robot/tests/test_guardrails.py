#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of the robot server's guardrails, with the real bench/lib/gate.py on a bench without QEMU:

    RB1_KEY=... RB1_CANDIDATES=... python3 tests/test_guardrails.py

Every request here ends at the operator console (refused by the person, or by the gate before a request), so nothing
is written and QEMU is never started; tests/test_dev_key.py runs the flash itself. Needs Python 3.11+, cryptography
and, for the MCP-layer tests, the MCP SDK (skipped without it).
"""
import contextlib
import json
import os
import subprocess
import time
import unittest
from unittest import mock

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
            if argv[0] == "ps":  # stopping a request (lease release) first checks that its pid still runs gate.py
                self.assertEqual(argv[:4], ["ps", "-o", "stat=,command=", "-p"], argv)
                self.assertTrue(argv[4].isdigit() and len(argv) == 5, argv)
                continue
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
                 ("set_motion_switch", {"on": "1"}), ("recover", {"what": "backup"})]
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


class LeaseRelease(Bench):
    """`lease release` stops the lease's requests not begun, as the session end does, so none stays pending at the
    console, where a person could still approve it."""

    def test_release_stops_a_pending_request_so_it_cannot_be_approved(self):
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        pid = rs.request(r["request_id"])["pid"]
        s.call("lease", action="release")
        self.assertFalse(rs.alive(pid))
        self.assertEqual(s.call("read_request", request_id=r["request_id"])["outcome"], "expired")
        with self.assertRaisesRegex(rs.GateError, "the process that asked has ended"):
            self.decide(r["request_id"], "approved")
        self.assertIsNone(rs.lease())
        self.assertIsNone(s.lease_id)
        self.assertIn(r["request_id"], [e for e in self.audit() if e["tool"] == "stop_requests"][-1]["detail"])

    def test_release_leaves_an_action_already_begun(self):
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        pid = rs.request(r["request_id"])["pid"]
        rs.set_target("busy", "flash in progress", action="flash", digest=r["digest"], request=r["request_id"],
                      pid=pid)
        s.call("lease", action="release")
        self.assertTrue(rs.alive(pid), "a begun action was stopped")
        self.assertIsNone(rs.lease())
        os.kill(pid, 9)


class ARequestTheCallDoesNotTake(Bench):
    """When the request the gate names is not this call's (another digest, another move), the server stops its gate
    process before it raises, so it expires and cannot be approved.

    The stand-in gate is the real one with its printed answer changed: `--submit` puts a real flash request in front
    of the console (a move needs a running board), and the call is told another digest, or a move of another speed."""

    def misreport(self, s, change):
        real = s.gate_run
        flash = [self.build / "signed" / "2" / "manifest.json", self.build / "signed" / "2" / "rb1_fw.signed.bin",
                 "--results", self.results, "--submit"]

        def run(command, *args, **kw):
            if "--submit" not in args:
                return real(command, *args, **kw)
            rc, out, err = real("flash", *flash, **kw)
            return rc, json.dumps(change(json.loads(out))) if rc == 0 else out, err
        return mock.patch.object(s, "gate_run", run)

    def assert_stopped(self, s, call, change):
        s.call("lease", action="acquire")
        with self.misreport(s, change):
            with self.assertRaisesRegex(RuntimeError, "failed on the server"):
                call()
        (rid,) = s.requests
        self.assertFalse(rs.alive(rs.request(rid)["pid"]))
        self.assertEqual(json.loads(s.gate_run("status", rid, timeout=60)[1])["status"], "expired")
        with self.assertRaisesRegex(rs.GateError, "the process that asked has ended"):
            self.decide(rid, "approved")
        self.assertIn(rid, [e for e in self.audit() if e["tool"] == "stop_requests"][-1]["detail"])
        self.assertIn("is not this call's", self.audit()[-1]["detail"])
        return rid

    def test_a_flash_request_with_another_digest_is_stopped(self):
        s = self.service()
        self.assert_stopped(s, lambda: s.call("request_flash", sequence="2"), lambda r: {**r, "digest": "ab" * 32})
        r = s.call("request_flash", sequence="2")  # the stopped one is not open: the lease may ask again
        self.decide(r["request_id"], "refused")
        self.assertEqual(self.wait_request(s, r["request_id"])["outcome"], "refused")

    def test_a_move_request_of_another_speed_is_stopped(self):
        s = self.service()
        self.assert_stopped(s, lambda: s.call("request_move", speed_mm_s="100"), lambda r: {
            **r, "action": "move", "detail": {"speed_mm_s": 150, "turn_decideg_s": 0, "seconds": 1.0}})

    def test_a_request_of_another_lease_is_not_stopped(self):
        """A gate that names a request this session did not make: the server raises and leaves it alone."""
        s = self.service()
        s.call("lease", action="acquire")
        first = s.call("request_flash", sequence="2")
        s.lease_ids.clear()  # as if that request were another lease's
        fake = json.dumps({"request_id": first["request_id"], "action": "flash", "digest": "ab" * 32})
        with mock.patch.object(s, "gate_run", return_value=(0, fake, "")):
            with self.assertRaisesRegex(RuntimeError, "failed on the server"):
                s.call("request_flash", sequence="2")
        self.assertTrue(rs.alive(rs.request(first["request_id"])["pid"]))
        self.assertIn("not of this session's lease", [e for e in self.audit() if e["tool"] == "stop_requests"][-1]
                      ["detail"])
        self.decide(first["request_id"], "refused")
        self.wait_request(s, first["request_id"])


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

    def test_a_request_timeout_that_is_not_a_number_is_a_configuration_error(self):
        """A timeout that is not a number is a ConfigError, so the server does not start, not a ValueError."""
        for value in ('"two minutes"', "[120]", "30"):
            with self.subTest(value):
                text = self.write_config().read_text().replace("request = 120", f"request = {value}")
                self.config.write_text(text)
                with self.assertRaisesRegex(support.ConfigError, "timeouts.request must be"):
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
                         [("lease", "test-move or persistent-write", "ok"),
                          ("request_flash", "persistent-write", "pending")])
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


class Tiers(Bench):
    """The lease and the board's power are not observe-tier: a reviewer holding the lease would lock the developer
    out, and one switching the board would act on the robot."""

    def test_an_observe_role_cannot_take_the_lease_or_switch_the_board(self):
        s = self.service("reviewer")
        for tool, args in (("lease", {"action": "acquire"}), ("power", {"state": "on"}), ("power", {"state": "off"})):
            with self.assertRaisesRegex(Refused, "not granted the test-move or persistent-write tier"):
                s.call(tool, **args)
        self.assertIsNone(rs.lease())
        self.assertEqual(core.TOOLS["lease"][0], core.TOOLS["power"][0])
        self.assertNotIn(core.OBSERVE, core.TOOLS["lease"][0])

    def test_either_acting_tier_takes_the_lease(self):
        self.config = self.write_config(extra='[roles.mover]\nclasses = ["observe", "test-move"]\n')
        s = self.service("mover")
        s.call("lease", action="acquire")
        self.assertTrue(rs.lease())
        s.call("lease", action="release")


class TrustedPaths(Bench):
    """The server checks who can write the paths it uses, as the build and twin servers do: the gate trusts the
    results and signed images it is pointed at."""

    def test_a_path_others_can_write_is_refused_at_start(self):
        self.service()
        for name, path in (("build_results", self.results), ("build_signed", self.build / "signed"),
                           ("bench_state", self.bench_state), ("manifest_key", self.pub), ("state", self.state),
                           ("config", self.config)):
            for mode in (0o777, 0o775):
                with self.subTest(name=name, mode=oct(mode)):
                    before = os.stat(path).st_mode & 0o7777
                    os.chmod(path, mode if path.is_dir() else 0o666 if mode == 0o777 else 0o664)
                    try:
                        if mode == 0o775 and core.private_group(os.stat(path).st_gid):
                            self.skipTest("the test user's group is private here: group-writable is allowed")
                        with self.assertRaisesRegex(support.ConfigError, f"paths.{name}: .* writable by other"):
                            self.service()
                    finally:
                        os.chmod(path, before)
        self.service()

    def test_a_folder_above_the_results_that_others_can_write_is_refused(self):
        os.chmod(self.build, 0o777)
        try:
            with self.assertRaisesRegex(support.ConfigError, "paths.build_results: .* writable by other"):
                self.service()
        finally:
            os.chmod(self.build, 0o700)

    def test_an_unknown_trusted_reader_is_refused(self):
        self.config = self.write_config(extra='[trust]\nreaders = ["no-such-user-rb1"]\n')
        with self.assertRaisesRegex(support.ConfigError, "trust.readers: no user"):
            self.service()


class OneRequestAndTheToken(Bench):
    """One request of a session at a time, and the lease's token never on a command line, through the server:
    gate.py --submit and RB1_LEASE (#88)."""

    def test_a_second_request_of_the_session_is_refused_while_the_first_waits(self):
        s = self.service()
        s.call("lease", action="acquire")
        self.sign_as_the_build_server("travel-term", 3)
        r = s.call("request_flash", sequence="2")
        with self.assertRaisesRegex(Refused, f"request {r['request_id']} \\(flash\\) is still open"):
            s.call("request_flash", sequence="3")
        self.assertEqual([q["id"] for q in rs.pending()], [r["request_id"]])
        self.decide(r["request_id"], "refused")
        self.assertEqual(self.wait_request(s, r["request_id"])["outcome"], "refused")

    def test_the_token_is_in_no_command_line_while_a_request_waits(self):
        s = self.service()
        s.call("lease", action="acquire")
        token = json.loads((self.bench_state / "lease.json").read_text())["token"]
        r = s.call("request_flash", sequence="2")
        ps = subprocess.run(["ps", "-ww", "-A", "-o", "pid=,command="], capture_output=True, text=True).stdout
        self.assertIn("gate.py", ps)
        self.assertNotIn(token, ps)
        pid = rs.request(r["request_id"])["pid"]
        self.assertNotIn(token, " ".join(support.gate._argv(pid)))
        self.assertNotIn("--lease", " ".join(support.gate._argv(pid)))

    def test_read_request_follows_gate_status(self):
        self.config = self.write_config()
        text = self.config.read_text().replace('RB1_APPROVAL_TIMEOUT_S = "60"', 'RB1_APPROVAL_TIMEOUT_S = "2"')
        self.config.write_text(text)
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        self.assertEqual(s.call("read_request", request_id=r["request_id"])["status"], "pending")
        out = self.wait_request(s, r["request_id"], timeout=30)
        self.assertEqual((out["outcome"], out["detail"]), ("expired", "no answer at the operator console within 2 s"))

    def test_a_failure_that_is_not_the_gates_refusal_is_an_error(self):
        """Exit status 1 is a refusal only with the gate's `refused: ` line; a missing qemu-system-arm is an error."""
        with self.assertRaises(RuntimeError):
            core.RobotService.refused(1, "sh: qemu-system-arm: not found", "power")
        with self.assertRaisesRegex(Refused, "the gate refused: x"):
            core.RobotService.refused(1, "refused: x", "power")

    def test_a_request_the_gate_names_is_taken_only_when_it_is_this_calls(self):
        """The pending request's digest is compared with the manifest's payload before it is taken as this call's."""
        s = self.service()
        s.call("lease", action="acquire")
        rid = "20261222T000000-flash-abcd"
        fake = json.dumps({"request_id": rid, "action": "flash", "digest": "ab" * 32, "status": "pending"})
        with mock.patch.object(s, "gate_run", return_value=(0, fake, "")):
            with self.assertRaisesRegex(RuntimeError, "failed on the server"):
                s.call("request_flash", sequence="2")
        self.assertIn("is not the manifest's payload", self.audit()[-1]["detail"])
        self.assertIn(rid, s.requests)  # still ended with the session


class SessionEnd(Bench):
    """A session that ends ends its requests (as the in-vehicle bench server, mcp/bench/README.md), and gives the
    lease back, so that no gate process outlives the server holding it."""

    def test_end_session_stops_a_pending_request_so_it_cannot_be_approved(self):
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        pid = rs.request(r["request_id"])["pid"]
        s.end_session("the test ends the session")
        self.assertFalse(rs.alive(pid))
        with self.assertRaisesRegex(rs.GateError, "the process that asked has ended"):
            self.decide(r["request_id"], "approved")
        self.assertIsNone(rs.lease())
        self.assertFalse(self.records("write"))
        self.assertEqual(json.loads(subprocess.run(
            [support.sys.executable, str(support.SAMPLE / "bench" / "lib" / "gate.py"), "status", r["request_id"]],
            capture_output=True, text=True, env={**os.environ}).stdout)["status"], "expired")
        ended = [e for e in self.audit() if e["tool"] == "end_session"]
        self.assertIn(r["request_id"], ended[-1]["detail"])

    def test_an_action_already_begun_is_left_to_finish(self):
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        pid = rs.request(r["request_id"])["pid"]
        rs.set_target("busy", "flash in progress", action="flash", digest=r["digest"], request=r["request_id"],
                      pid=pid)
        s.end_session("the test ends the session")
        self.assertTrue(rs.alive(pid), "a begun action was stopped")
        self.assertIn("whose action had begun", [e for e in self.audit() if e["tool"] == "end_session"][-1]["detail"])
        os.kill(pid, 9)

    def mcp_server(self):
        try:
            import mcp  # noqa: F401
        except ImportError:
            self.skipTest("MCP SDK not installed")
        p = subprocess.Popen([support.sys.executable, "-m", "rb1robot", "--config", str(self.config), "--role",
                              "developer"], cwd=str(support.HERE.parent), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(lambda: p.poll() is None and p.kill())

        def send(msg):
            p.stdin.write(json.dumps({"jsonrpc": "2.0", **msg}) + "\n")
            p.stdin.flush()

        def answer(i):
            while True:
                line = p.stdout.readline()
                if not line:
                    self.fail("the server ended")
                m = json.loads(line)
                if m.get("id") == i:
                    return m
        send({"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                          "clientInfo": {"name": "test", "version": "1"}}})
        answer(1)
        send({"method": "notifications/initialized"})
        for i, (tool, args) in enumerate((("lease", {"action": "acquire"}), ("request_flash", {"sequence": "2"})), 2):
            send({"id": i, "method": "tools/call", "params": {"name": tool, "arguments": args}})
            self.assertFalse(answer(i)["result"].get("isError"), tool)
        return p

    def test_a_request_the_server_did_not_record_is_ended_by_its_lease(self):
        """A signal during request_flash, after the gate made the request and before --submit returned, leaves a
        request the server has not recorded. The bench names the lease in each request, so the end finds it by the
        lease."""
        s = self.service()
        s.call("lease", action="acquire")
        r = s.call("request_flash", sequence="2")
        s.requests.clear()  # as if the call had not returned yet
        pid = rs.request(r["request_id"])["pid"]
        s.end_session("the test ends the session")
        self.assertFalse(rs.alive(pid))
        with self.assertRaisesRegex(rs.GateError, "the process that asked has ended"):
            self.decide(r["request_id"], "approved")
        self.assertIsNone(rs.lease())

    def test_a_second_signal_or_a_signal_after_stdin_closed_does_not_cut_the_end_short(self):
        """A second signal soon after the first (SIGTERM then SIGINT 5 ms later, or stdin closed then SIGTERM) must
        not end the server before it has stopped the request, which a person could then approve and the gate carry
        out."""
        import signal
        for first, second in (("SIGTERM", "SIGINT"), ("stdin", "SIGTERM"), ("SIGHUP", "SIGTERM")):
            for gap in (0.005, 0.02):
                with self.subTest(first=first, second=second, gap=gap):
                    p = self.mcp_server()
                    req = rs.pending()[-1]
                    if first == "stdin":
                        p.stdin.close()
                    else:
                        p.send_signal(getattr(signal, first))
                    time.sleep(gap)
                    with contextlib.suppress(ProcessLookupError):
                        p.send_signal(getattr(signal, second))
                    p.wait(30)
                    self.assertTrue(rs.requester_gone(req), (first, second, gap))
                    with self.assertRaisesRegex(rs.GateError, "the process that asked has ended"):
                        self.decide(req["id"], "approved")
                    self.assertIsNone(rs.lease(), (first, second, gap))

    def test_the_server_ends_its_requests_when_its_client_goes_away_or_on_a_signal(self):
        import signal
        for how in ("stdin closed", "SIGTERM", "SIGHUP", "SIGINT"):
            with self.subTest(how):
                p = self.mcp_server()
                req = rs.pending()[-1]
                self.assertTrue(rs.alive(req["pid"]) and rs.lease())
                if how == "stdin closed":
                    p.stdin.close()
                else:
                    p.send_signal(getattr(signal, how))
                p.wait(30)
                self.assertTrue(rs.requester_gone(req), how)
                with self.assertRaisesRegex(rs.GateError, "the process that asked has ended"):
                    self.decide(req["id"], "approved")
                self.assertIsNone(rs.lease(), how)


class MoveBounds(Bench):
    """The server's own bounds of a test move, shown with values the gate would accept (at most
    200 mm/s, 180 deg/s, 30 s) and before any gate process runs, so not by the gate's 'the board is not running'."""

    def test_the_servers_bounds_refuse_before_the_gate(self):
        self.config = self.write_config(extra="")
        text = self.config.read_text().replace("max_speed_mm_s = 200", "max_speed_mm_s = 150")
        self.config.write_text(text)
        s = self.service()
        s.call("lease", action="acquire")
        ran = []
        real = core.subprocess.run

        def run(argv, *a, **kw):
            ran.append(list(argv))
            return real(argv, *a, **kw)
        with mock.patch.object(core.subprocess, "run", run):
            for args, why in (({"speed_mm_s": "180"}, "speed_mm_s must be a whole number from -150 to 150"),
                              ({"speed_mm_s": "-151"}, "speed_mm_s must be a whole number from -150 to 150"),
                              ({"turn_decideg_s": "400"}, "turn_decideg_s must be a whole number from -300 to 300"),
                              ({"seconds": "6"}, "seconds must be a whole number from 1 to 5")):
                with self.subTest(args):
                    with self.assertRaises(Refused) as e:
                        s.call("request_move", **args)
                    self.assertEqual(str(e.exception), why)
        self.assertEqual(ran, [], "a gate process ran for a move outside the server's bounds")


if __name__ == "__main__":
    unittest.main(verbosity=1)
