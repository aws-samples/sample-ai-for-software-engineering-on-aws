#!/usr/bin/env python3
# SPDX-License-Identifier: MIT-0
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
"""Tests of the bench's gate and operator console, one or more per guardrail. No QEMU needed.

    python3 bench/tests/test_gate.py
"""
import importlib
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
BENCH = HERE.parent
sys.path.insert(0, str(BENCH / "lib"))
GATE, CONSOLE = BENCH / "lib" / "gate.py", BENCH / "console.py"
D, D2 = "a" * 64, "b" * 64


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["CC1_BENCH_STATE"] = self.tmp.name
        os.environ["CC1_APPROVAL_TIMEOUT_S"] = "3"
        fake = pathlib.Path(self.tmp.name) / "fake-cc1.sh"
        fake.write_text('#!/bin/sh\necho \'{"qemu_running":true,"reachable":true,"vstatd":"inactive"}\'\n')
        fake.chmod(0o755)
        os.environ["CC1_BENCH_SCRIPT"] = str(fake)
        import benchstate
        self.bs = importlib.reload(benchstate)

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, tool, *args):
        return subprocess.run([sys.executable, str(tool), *args], capture_output=True, text=True, timeout=20)

    def authorize_async(self, action="deploy", digest=D):
        return subprocess.Popen([sys.executable, str(GATE), "authorize", action, digest], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)

    def next_request(self):
        end = time.time() + 5
        while time.time() < end:
            p = self.bs.pending()
            if p:
                return p[0]
            time.sleep(0.05)
        self.fail("no request appeared")

    def ready(self, voltage=13.5, kl15="on"):
        self.bs.set_target("known", "test")
        self.bs.set_supply(voltage, kl15, by="test")

    def approved(self, action="deploy", digest=D):
        r = self.bs.new_request(action, digest)
        self.bs.decide(r["id"], "approved", "test", digest_prefix=digest[:6])
        return r["id"]

    # ---- physical gate (CC1-PN §8.1) ----
    def test_supply_not_set_refuses_without_a_request(self):
        self.bs.set_target("known", "test")
        r = self.run_tool(GATE, "authorize", "deploy", D)
        self.assertEqual(r.returncode, 1)
        self.assertIn("has not been set", r.stderr)
        self.assertEqual(self.bs.pending(), [])

    def test_voltage_limits(self):
        for v, ok in ((10.99, False), (11.0, True), (14.8, True), (14.81, False)):
            self.bs.set_supply(v, "on", by="test")
            self.assertEqual(self.bs.physical_check("deploy")[0], ok, v)

    def test_kl15_off_refuses_every_physical_action(self):
        self.bs.set_supply(13.5, "off", by="test")
        for action in ("deploy", "restart", "replay"):
            ok, why = self.bs.physical_check(action)
            self.assertFalse(ok)
            self.assertIn("KL15", why)

    def test_stop_and_reads_have_no_physical_precondition(self):
        self.assertTrue(self.bs.physical_check("stop-vstatd")[0])

    def test_supply_change_after_approval_is_caught(self):
        self.ready()
        p = self.authorize_async()
        r = self.next_request()
        self.bs.set_supply(kl15="off", by="test")
        self.bs.decide(r["id"], "approved", "test", digest_prefix=D[:6])
        out, err = p.communicate(timeout=10)
        self.assertEqual(p.returncode, 1)
        self.assertIn("after the approval", err)

    # ---- action gate: a person, the exact digest ----
    def test_approval_needs_the_digest(self):
        self.ready()
        p = self.authorize_async()
        r = self.next_request()
        for prefix in ("", "aaaaa", D2[:6]):
            res = self.run_tool(CONSOLE, "approve", r["id"], "--digest", prefix)
            self.assertEqual(res.returncode, 1, prefix)
        res = self.run_tool(CONSOLE, "approve", r["id"], "--digest", D[:8])
        self.assertEqual(res.returncode, 0, res.stderr)
        out, err = p.communicate(timeout=10)
        self.assertEqual(p.returncode, 0, err)
        self.assertEqual(out.strip(), r["id"])

    def test_refusal(self):
        self.ready()
        p = self.authorize_async()
        r = self.next_request()
        self.run_tool(CONSOLE, "refuse", r["id"], "--reason", "not this build")
        out, err = p.communicate(timeout=10)
        self.assertEqual(p.returncode, 1)
        self.assertIn("not this build", err)

    def test_no_answer_is_a_refusal(self):
        self.ready()
        p = self.authorize_async()
        r = self.next_request()
        out, err = p.communicate(timeout=15)
        self.assertEqual(p.returncode, 1)
        self.assertIn("within 3 s", err)
        self.assertEqual(self.bs.decision(r["id"])["by"], "bench (timeout)")
        res = self.run_tool(CONSOLE, "approve", r["id"], "--digest", D[:6])
        self.assertEqual(res.returncode, 1)

    def test_an_approval_for_another_digest_does_not_count(self):
        self.ready()
        p = self.authorize_async()
        r = self.next_request()
        (pathlib.Path(self.tmp.name) / "decisions" / f"{r['id']}.json").write_text(json.dumps(
            {"id": r["id"], "verdict": "approved", "action": "deploy", "digest": D2, "by": "x", "reason": ""}))
        out, err = p.communicate(timeout=10)
        self.assertEqual(p.returncode, 1)
        self.assertIn("not for this action and digest", err)

    def test_an_approval_is_used_once(self):
        self.ready()
        rid = self.approved()
        self.bs.begin(rid, "deploy", D, os.getpid())
        self.bs.end(rid, True, "test")
        with self.assertRaises(self.bs.GateError):
            self.bs.begin(rid, "deploy", D, os.getpid())

    def test_begin_needs_an_approval_for_this_action_and_digest(self):
        self.ready()
        rid = self.approved("deploy", D)
        for action, digest in (("deploy", D2), ("replay", D)):
            with self.assertRaises(self.bs.GateError):
                self.bs.begin(rid, action, digest, os.getpid())

    # ---- one action at a time, unknown after an interruption ----
    def test_one_action_at_a_time(self):
        self.ready()
        r1, r2 = self.approved(), self.approved()
        self.bs.begin(r1, "deploy", D, os.getpid())
        with self.assertRaises(self.bs.GateError) as e:
            self.bs.begin(r2, "deploy", D, os.getpid())
        self.assertIn("busy", str(e.exception))

    def test_interrupted_action_leaves_the_target_unknown(self):
        self.ready()
        rid = self.approved()
        dead = subprocess.Popen(["true"])
        dead.wait()
        self.bs.begin(rid, "deploy", D, dead.pid)
        t = self.bs.target()
        self.assertEqual(t["state"], "unknown")
        self.assertIn("interrupted", t["why"])
        r = self.run_tool(GATE, "authorize", "replay", D)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Only reads and a reconcile", r.stderr)
        self.assertEqual(self.run_tool(GATE, "can-power").returncode, 1)
        self.assertEqual(self.run_tool(GATE, "target").returncode, 1)

    def test_failed_action_leaves_the_target_unknown(self):
        self.ready()
        rid = self.approved()
        self.bs.begin(rid, "deploy", D, os.getpid())
        self.bs.end(rid, False, "digest mismatch")
        self.assertEqual(self.bs.target()["state"], "unknown")

    def test_reconcile_by_a_person(self):
        self.bs.set_target("unknown", "test")
        r = self.run_tool(CONSOLE, "reconcile", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.bs.target()["state"], "known")
        self.assertTrue(any(e["event"] == "reconcile" for e in self.bs.records()))

    def test_reconcile_waits_for_a_running_action(self):
        self.ready()
        self.bs.begin(self.approved(), "deploy", D, os.getpid())
        r = self.run_tool(CONSOLE, "reconcile", "--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("still running", r.stderr)

    # ---- reconcile: only from unknown, written under the lock (review of #76, M1 and S6) ----
    def fake_probe(self, out):
        pathlib.Path(os.environ["CC1_BENCH_SCRIPT"]).write_text(f"#!/bin/sh\n{out}\n")

    def reconcile_records(self):
        return [e for e in self.bs.records() if e["event"] == "reconcile"]

    def console(self):
        spec = importlib.util.spec_from_file_location("console_under_test", CONSOLE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_reconcile_only_from_unknown(self):
        for state in ("off", "known"):
            self.bs.set_target(state, "test")
            r = self.run_tool(CONSOLE, "reconcile", "--yes")
            self.assertEqual(r.returncode, 1, state)
            self.assertIn("only for an unknown target", r.stderr)
            self.assertEqual(self.bs.target()["state"], state)
        self.assertEqual(self.reconcile_records(), [])

    def test_reconcile_refuses_qemu_running_without_a_link(self):
        self.bs.set_target("unknown", "test")
        self.fake_probe("""echo '{"qemu_running":true,"reachable":false}'""")
        r = self.run_tool(CONSOLE, "reconcile", "--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("does not answer", r.stderr)
        self.assertEqual(self.bs.target()["state"], "unknown")
        self.assertEqual(self.reconcile_records(), [])

    def test_reconcile_refuses_a_failed_probe(self):
        self.bs.set_target("unknown", "test")
        self.fake_probe("echo 'docker: not running' >&2; exit 1")
        r = self.run_tool(CONSOLE, "reconcile", "--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("probe", r.stderr)
        self.assertEqual(self.bs.target()["state"], "unknown")
        self.assertEqual(self.reconcile_records(), [])

    def test_reconcile_records_off_when_no_qemu_runs(self):
        self.bs.set_target("unknown", "test")
        self.fake_probe("""echo '{"qemu_running":false,"reachable":false}'""")
        r = self.run_tool(CONSOLE, "reconcile", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.bs.target()["state"], "off")

    def test_reconcile_keeps_the_busy_of_an_action_begun_during_the_probe(self):
        self.bs.set_target("unknown", "test")
        self.bs.set_supply(13.5, "on", by="test")
        console = self.console()
        begun = []

        def probe():  # another console reconciled, and an action was requested and began, while this probe ran
            self.bs.set_target("known", "reconciled at the operator console by alice")
            begun.append(self.approved())  # a request is for the target as it is when made (cc1.sh lock follow-up)
            self.bs.begin(begun[0], "deploy", D, os.getpid())
            return {"qemu_running": True, "reachable": True}

        with mock.patch.object(console, "probe", probe), self.assertRaises(self.bs.GateError) as e:
            console.reconcile(yes=True, by="alice")
        self.assertIn("changed during the check", str(e.exception))
        t = self.bs.target()
        self.assertEqual((t["state"], t.get("request")), ("busy", begun[0]))
        self.assertEqual(self.reconcile_records(), [])

    def test_reconcile_refuses_when_the_unknown_changed_during_the_probe(self):
        self.bs.set_target("unknown", "test")
        console = self.console()

        def probe():
            time.sleep(0.01)
            self.bs.set_target("unknown", "another failure")
            return {"qemu_running": True, "reachable": True}

        with mock.patch.object(console, "probe", probe), self.assertRaises(self.bs.GateError):
            console.reconcile(yes=True, by="alice")
        self.assertEqual(self.bs.target()["why"], "another failure")
        self.assertEqual(self.reconcile_records(), [])

    # ---- target(): an interrupted busy becomes unknown under the lock (review of #76, M1) ----
    def dead_pid(self):
        p = subprocess.Popen(["true"])
        p.wait()
        return p.pid

    def replaced_during_the_check(self, newer):
        """target() on a busy target whose pid is dead, with `newer` written to target.json between its read and its
        write (as an action that begins or ends in another process would)."""
        self.ready()
        rid = self.approved()
        dead = self.dead_pid()
        self.bs.begin(rid, "deploy", D, dead)
        real, swapped = self.bs._alive, []

        def alive(pid):
            if pid == dead and not swapped:
                swapped.append(1)
                self.bs.write_json(pathlib.Path(self.tmp.name) / "target.json", newer)
            return real(pid)

        with mock.patch.object(self.bs, "_alive", alive):
            t = self.bs.target()
        self.assertTrue(swapped)
        return rid, t

    def test_target_keeps_a_newer_actions_busy(self):
        newer = {"state": "busy", "why": "replay in progress", "action": "replay", "digest": D2, "request": "r2",
                 "pid": os.getpid(), "since": self.bs.utc()}
        rid, t = self.replaced_during_the_check(newer)
        self.assertEqual((t["state"], t.get("request")), ("busy", "r2"))
        self.assertEqual(self.bs.target()["state"], "busy")
        self.assertFalse([e for e in self.bs.records() if e["event"] == "target" and "interrupted" in e.get("why", "")])

    def test_target_keeps_a_state_set_after_the_read(self):
        rid, t = self.replaced_during_the_check({"state": "known", "why": "done: test", "since": self.bs.utc()})
        self.assertEqual(t["state"], "known")
        self.assertEqual(self.bs.target()["state"], "known")

    def test_target_under_the_lock_does_not_wait_for_itself(self):
        code = ("import os, subprocess, sys; sys.path.insert(0, sys.argv[1]); import benchstate as bs\n"
                "p = subprocess.Popen(['true']); p.wait()\n"
                "bs.set_target('busy', 'deploy', action='deploy', digest='a' * 64, request='r1', pid=p.pid)\n"
                "with bs.locked():\n    print(bs.target()['state'])\n")
        r = subprocess.run([sys.executable, "-c", code, str(BENCH / "lib")], capture_output=True, text=True, timeout=20)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "unknown"), r.stderr)

    # ---- the action record ----
    def test_the_action_record_only_grows(self):
        self.ready()
        rid = self.approved()
        before = (pathlib.Path(self.tmp.name) / "actions.jsonl").read_text()
        self.bs.begin(rid, "deploy", D, os.getpid())
        self.bs.end(rid, True, "test")
        after = (pathlib.Path(self.tmp.name) / "actions.jsonl").read_text()
        self.assertTrue(after.startswith(before))
        events = [e["event"] for e in self.bs.records()]
        for ev in ("supply", "request", "decision", "target", "action"):
            self.assertIn(ev, events)

    def test_every_decision_names_who_and_the_digest(self):
        self.ready()
        self.approved()
        dec = [e for e in self.bs.records() if e["event"] == "decision"][-1]
        self.assertEqual(dec["digest"], D)
        self.assertEqual(dec["by"], "test")

    def test_scripted_scenario(self):
        f = pathlib.Path(self.tmp.name) / "drop.scenario"
        f.write_text("0 voltage 13.5\n0 kl15 on\n0.2 voltage 10.5  # supply dip\n")
        r = self.run_tool(CONSOLE, "scenario", str(f))
        self.assertEqual(r.returncode, 0, r.stderr)
        s = self.bs.supply()
        self.assertEqual((s["voltage_v"], s["kl15"], s["set_by"]), (10.5, "on", "scenario drop.scenario"))
        self.assertFalse(self.bs.physical_check("deploy")[0])

    def test_state_dir_is_private(self):
        self.bs.state_dir()
        self.assertEqual(os.stat(self.tmp.name).st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main(verbosity=2)
